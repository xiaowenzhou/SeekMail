"""Count-only unread notifications. Use one poller per database."""

import asyncio
import sqlite3
import time

FULL_INTERVAL = 3600
MAX_PAGES = 1000


class Store:
    def __init__(self, path):
        self._lock = asyncio.Lock()
        self._db = sqlite3.connect(path)
        with self._db as db:
            db.execute('''CREATE TABLE IF NOT EXISTS notify_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                paused INTEGER NOT NULL, revision INTEGER NOT NULL,
                watermark INTEGER, last_full REAL)''')
            db.execute('INSERT OR IGNORE INTO notify_state VALUES (1, 0, 0, NULL, NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS notify_unread (id INTEGER PRIMARY KEY)')

    def paused(self) -> bool:
        return bool(self._db.execute('SELECT paused FROM notify_state').fetchone()[0])

    def pause(self, value: bool):
        # A transition invalidates in-flight scans and forces a silent snapshot.
        with self._db as db:
            db.execute('''UPDATE notify_state SET paused=?, revision=revision+1,
                          last_full=NULL WHERE paused != ?''', (bool(value), bool(value)))

    def close(self):
        self._db.close()

    def _state(self):
        return self._db.execute(
            'SELECT paused, revision, watermark, last_full FROM notify_state'
        ).fetchone()

    def _commit(self, revision, watermark, last_full, full, ids):
        with self._db as db:
            changed = db.execute('''UPDATE notify_state SET watermark=?, last_full=?,
                revision=revision+1 WHERE revision=? AND paused=0''',
                                 (watermark, last_full, revision))
            if not changed.rowcount:
                return
            if full:
                db.execute('DELETE FROM notify_unread')
            db.executemany('INSERT OR IGNORE INTO notify_unread VALUES (?)',
                           ((i,) for i in ids))


async def _scan(mail, after_id):
    cursor = ''
    cursors = set()
    ids = set()
    for page in range(MAX_PAGES):
        rows, cursor = await mail.unread(after_id=after_id, cursor=cursor, limit=100)
        if not isinstance(rows, list) or not isinstance(cursor, str):
            raise ValueError('Invalid unread page')
        for row in rows:
            i = row.get('id') if isinstance(row, dict) else None
            if type(i) is not int or not 0 <= i < 2**63:
                raise ValueError('Invalid unread ID')
            ids.add(i)
        if page == 0:
            high = max(ids, default=None)
        if not cursor:
            return ids, high
        if cursor in cursors or not rows:
            raise RuntimeError('Invalid unread pagination')
        cursors.add(cursor)
    raise RuntimeError('Unread page limit exceeded')


async def sync(mail, store, send):
    """Poll once. Failed sends retry; delivery and SQLite cannot commit atomically."""
    async with store._lock:
        paused, revision, watermark, last_full = store._state()
        if paused:
            return
        now = time.time()
        baseline = last_full is None
        full = baseline or watermark is None or not 0 <= now - last_full < FULL_INTERVAL
        ids, high = await _scan(mail, None if full else watermark)
        if store._state()[1] != revision:
            return
        if high is not None and (watermark is None or high > watermark):
            watermark = high
        if not baseline and ids:
            # Only a complete scan can establish that an ID stopped being unread.
            known = {row[0] for row in store._db.execute('SELECT id FROM notify_unread')}
            count = len(ids - known)
            if count:
                await send(f'新增未读邮件：{count} 封')
        store._commit(revision, watermark, now if full else last_full, full, ids)
