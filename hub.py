"""Read-only unified facade for Seek Mail and optional external IMAP inboxes.

The IMAP side deliberately uses only EXAMINE, SEARCH and BODY.PEEK fetches.
It never writes flags or message state.
"""
import asyncio
import email
import email.header
import email.utils
import imaplib
import ssl
import email.policy
import re
import time
from datetime import timezone, datetime

from core import MailError

_IMAP_TIMEOUT = 12
_MAX_HEADER = 64 * 1024
_MAX_BODY = 256 * 1024
_UID_BITS = 32


def _imap_id(account_id, uidvalidity, uid):
    return -((account_id << 96) | (uidvalidity << _UID_BITS) | uid)


def _mailbox_id(account_id, uidvalidity):
    return -((account_id << 64) | uidvalidity)


def _decode_message_id(value):
    if type(value) is not int or value >= 0:
        raise MailError('无效外部邮件编号')
    value = -value
    return value >> 96, (value >> _UID_BITS) & ((1 << 64) - 1), value & ((1 << _UID_BITS) - 1)


def _decode_mailbox_id(value):
    if type(value) is not int or value >= 0:
        raise MailError('无效外部邮箱编号')
    value = -value
    return value >> 64, value & ((1 << 64) - 1)


def _text(value, limit=10000):
    if value is None:
        return ''
    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')
    return str(value)[:limit]


def _header_value(msg, name):
    value = msg.get(name, '')
    try:
        return str(email.header.make_header(email.header.decode_header(value)))
    except (ValueError, UnicodeError):
        return _text(value)


def _date(value):
    if not value:
        return ''
    try:
        dt = email.utils.parsedate_to_datetime(value)
        if dt is None:
            return ''
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except (TypeError, ValueError, OverflowError):
        return _text(value, 128)


def _message_parts(data):
    """Return bounded header/body bytes from common imaplib FETCH shapes."""
    chunks = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], bytes):
                chunks.append(item[1])
    elif isinstance(data, tuple) and len(data) == 2 and isinstance(data[1], bytes):
        chunks.append(data[1])
    raw = b'\r\n'.join(chunks)
    return raw[:_MAX_HEADER + _MAX_BODY]


class ExternalIMAP:
    """One read-only external mailbox account."""

    def __init__(self, account):
        if not isinstance(account, dict) or type(account.get('id')) is not int or account['id'] <= 0:
            raise MailError('外部邮箱编号无效')
        if not isinstance(account.get('host'), str) or not account['host'] or len(account['host']) > 255:
            raise MailError('外部邮箱主机无效')
        if not isinstance(account.get('address'), str) or not account['address'] or len(account['address']) > 320:
            raise MailError('外部邮箱地址无效')
        secret = account.get('secret')
        oauth = account.get('oauth')
        if not ((isinstance(secret, str) and secret) or isinstance(oauth, dict)):
            raise MailError('外部邮箱凭据无效')
        self.account = dict(account)
        self.id = account['id']
        self.conn = None
        self.uidvalidity = None
        self._uids = {}

    def _connect(self):
        if self.conn is not None:
            return
        conn = imaplib.IMAP4_SSL(self.account['host'], 993, ssl_context=ssl.create_default_context(),timeout=_IMAP_TIMEOUT)
        try:
            if isinstance(self.account.get('oauth'), dict):
                # Import only when OAuth is actually used; the adapter stays offline-testable.
                from hub_auth import access_token
                token = access_token(self.account)
                if not isinstance(token, str) or not token:
                    raise MailError('外部邮箱授权失败')
                auth = ('user=' + self.account['address'] + '\x01auth=Bearer ' + token + '\x01\x01').encode()
                answers=iter([auth,b''])
                conn.authenticate('XOAUTH2', lambda _: next(answers,None))
            else:
                conn.login(self.account['address'], self.account['secret'])
            typ, data = conn.select('INBOX',readonly=True)
            if typ != 'OK':
                raise MailError('外部邮箱读取失败')
            self.uidvalidity = self._uidvalidity(conn)
            if not isinstance(self.uidvalidity, int) or self.uidvalidity < 0:
                raise MailError('外部邮箱标识异常')
            self.conn = conn
        except Exception:
            try:
                conn.logout()
            except Exception:
                pass
            raise

    @staticmethod
    def _uidvalidity(conn):
        # imaplib exposes response codes after EXAMINE on some servers.
        typ, data = conn.response('UIDVALIDITY')
        if typ == 'UIDVALIDITY' and data and data[0]:
            match = re.search(rb'\d+', data[0] if isinstance(data[0], bytes) else str(data[0]).encode())
            if match:
                return int(match.group())
        raise MailError('缺少 UIDVALIDITY')

    def _fetch(self, uid):
        self._connect()
        typ, data = self.conn.uid('FETCH', str(uid), '(BODY.PEEK[]<0.327680>)')
        if typ != 'OK':
            raise MailError('外部邮件读取失败')
        raw = _message_parts(data)
        if not raw:raise MailError('外部邮件已移走')
        msg = email.message_from_bytes(raw[:_MAX_HEADER + _MAX_BODY],policy=email.policy.default)
        return msg, raw

    def _summary(self, uid, msg):
        mid = _imap_id(self.id, self.uidvalidity, uid)
        return {
            'id': mid,
            'mailboxId': _mailbox_id(self.id, self.uidvalidity),
            'mailboxAddress': self.account['address'],
            'fromAddress': _text(msg.get('From', ''), 1000),
            'subject': _header_value(msg, 'Subject')[:2000],
            'receivedAt': _date(msg.get('Date', '')),
        }

    def unread(self, limit=10,criteria='UNSEEN'):
        self._connect()
        typ, data = self.conn.uid('SEARCH', None, criteria)
        if typ != 'OK' or not data:
            raise MailError('外部邮箱搜索失败')
        raw_uids = data[0].split() if isinstance(data[0], bytes) else str(data[0]).split()
        uids = []
        for raw in raw_uids[-limit:]:
            try:
                uid = int(raw)
            except (TypeError, ValueError):
                continue
            if uid > 0:
                uids.append(uid)
        rows = []
        if not uids:return []
        typ, batch=self.conn.uid('FETCH',','.join(map(str,uids)),'(UID BODY.PEEK[HEADER.FIELDS (DATE FROM SUBJECT)]<0.8192>)')
        if typ!='OK':raise MailError('读取邮件头失败')
        for item in batch:
            if not isinstance(item,tuple):continue
            match=re.search(rb'UID (\d+)',item[0])
            if not match or int(match[1]) not in uids:continue
            rows.append(self._summary(int(match[1]),email.message_from_bytes(item[1][:_MAX_HEADER])))
        rows.sort(key=lambda r:r['id'])
        if not rows:raise MailError('缺少邮件头')
        return rows

    def message(self, uid):
        msg, raw = self._fetch(uid)
        return self._summary(uid, msg), msg, raw

    def close(self):
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:
                pass
            self.conn = None


class Hub:
    """Facade retaining Seek's API while adding isolated external unread mail."""

    def __init__(self, base, accounts):
        if not isinstance(accounts, (list, tuple)):
            raise MailError('外部邮箱配置无效')
        self.base = base
        self.accounts = [ExternalIMAP(x) for x in accounts]
        self.failures = set()
        self.http = getattr(base, 'http', None)

    async def boxes(self):
        return await self.base.boxes()+[dict(id=_mailbox_id(a.id,0),address=a.account['address'],alias='IMAP') for a in self.accounts]

    async def _run(self,a,op):
        def work():
            client=ExternalIMAP(a.account)
            try:return op(client)
            finally:client.close()
        try:
            result=await asyncio.wait_for(asyncio.to_thread(work),20)
            self.failures.discard(a.id);return result
        except Exception:
            self.failures.add(a.id);raise MailError('外部邮箱暂不可用，请检查授权。') from None

    async def _rows(self,limit,criteria,account=None):
        targets=[a for a in self.accounts if account is None or a.id==account]
        if account is not None and not targets:raise MailError('外部邮箱不存在')
        batches=await asyncio.gather(*(self._run(a,lambda c:c.unread(limit,criteria)) for a in targets),return_exceptions=True)
        if account is not None and isinstance(batches[0],Exception):raise batches[0]
        return [r for batch in batches if isinstance(batch,list) for r in batch]

    async def inbox(self, search='', mailbox_id=None, offset=0, limit=8, folder='inbox'):
        if not self.accounts or (mailbox_id is not None and mailbox_id>0):
            return await self.base.inbox(search,mailbox_id,offset,limit,folder)
        aid=_decode_mailbox_id(mailbox_id)[0] if mailbox_id is not None else None
        external=await self._rows(100,'ALL',aid)
        if search:external=[x for x in external if search.casefold() in (x['subject']+' '+x['fromAddress']).casefold()]
        rows=[];total=0
        if aid is None:
            start=max(0,offset-len(external))
            while start+len(rows)<offset+limit:
                part,total=await self.base.inbox(search,None,start+len(rows),min(100,offset+limit-start-len(rows)),folder)
                rows.extend(part)
                if not part or start+len(rows)>=total:break
            offset-=start
        return sorted(rows+external,key=_timestamp,reverse=True)[offset:offset+limit],total+len(external)

    async def unread(self, after_id=None, cursor='', limit=8):
        # Sync cursor semantics must remain exactly Seek's semantics.
        return await self.base.unread(after_id, cursor, limit)

    async def external_unread(self, limit=10):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise MailError('数量参数超出范围')
        return sorted(await self._rows(limit,'UNSEEN'),key=_timestamp,reverse=True)[:limit]

    async def _message(self, id):
        if type(id) is int and id < 0:
            account_id, uidvalidity, uid = _decode_message_id(id)
            account = next((x for x in self.accounts if x.id == account_id), None)
            if account is None:
                raise MailError('未找到外部邮件')
            def load(client):
                client._connect()
                if client.uidvalidity!=uidvalidity:raise MailError('外部邮件已失效')
                row,msg,raw=client.message(uid);row['toAddress']=client.account['address']
                for part in msg.walk():
                    if part.is_multipart() or part.get_content_disposition()=='attachment':continue
                    key={'text/plain':'bodyText','text/html':'bodyHtml'}.get(part.get_content_type())
                    if key and not row.get(key):row[key]=part.get_content()[:_MAX_BODY]
                return row
            return await self._run(account,load)
        return await self.base._message(id)

    def preview(self, x):
        return self.base.preview(x)

    async def detail(self,id):return self.preview(await self._message(id))

    async def private_code(self, id):
        if type(id) is int and id < 0:
            from reader import detect
            return detect(await self._message(id))
        return await self.base.private_code(id)

    async def quota(self):
        return await self.base.quota()

    async def close(self):
        for account in self.accounts:
            account.close()
        await self.base.close()


def _timestamp(row):
    try:return datetime.fromisoformat(row['receivedAt']).timestamp()
    except (KeyError,ValueError,TypeError,OverflowError,OSError):return 0


def sync_probe(account):
    """Synchronously verify an external account, raising on any failure."""
    client = ExternalIMAP(account)
    try:
        client._connect()
        return True
    finally:
        client.close()
