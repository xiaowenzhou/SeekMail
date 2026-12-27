import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, call, patch
from tempfile import TemporaryDirectory
from pathlib import Path

import notify


def page(*ids, cursor=''):
    return [dict(id=i, subject='PRIVATE', mailboxAddress='PRIVATE',
                 fromAddress='PRIVATE', verificationCode='PRIVATE') for i in ids], cursor


class Notifications(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.db'
        self.store = notify.Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.send = AsyncMock()
        self.mail = AsyncMock()

    def restart(self):
        self.store.close()
        self.store = notify.Store(self.path)

    async def poll(self, *pages):
        self.mail.unread.reset_mock()
        self.mail.unread.side_effect = pages
        await notify.sync(self.mail, self.store, self.send)

    async def test_pages_restart_privacy(self):
        await self.poll(page(10, cursor='a'), page(1))
        self.send.assert_not_awaited()
        self.restart()
        await self.poll(page(15, 14, cursor='b'), page(16, 14, 13))
        self.assertEqual(self.mail.unread.await_args_list, [
            call(after_id=10, cursor=c, limit=100) for c in ('', 'b')])
        self.send.assert_awaited_once_with('新增未读邮件：4 封')
        self.restart()
        await self.poll(page(16))
        self.mail.unread.assert_awaited_once_with(after_id=15, cursor='', limit=100)
        self.send.assert_awaited_once()
        self.assertNotIn(b'PRIVATE', self.path.read_bytes())

    async def test_empty_baseline(self):
        await self.poll(page())
        self.restart()
        await self.poll(page(1))
        self.send.assert_awaited_once_with('新增未读邮件：1 封')

    async def test_full_reappearance(self):
        await self.poll(page(9, 3))
        with patch.object(notify, 'FULL_INTERVAL', 0):
            await self.poll(page(9, 3))
            await self.poll(page(3))
            self.send.assert_not_awaited()
            self.restart()
            await self.poll(page(9, 3, 2))
            self.mail.unread.assert_awaited_once_with(after_id=None, cursor='', limit=100)
            await self.poll(page(9, 3, 2))
            self.send.assert_awaited_once_with('新增未读邮件：2 封')
            await self.poll(page())
        await self.poll(page())
        self.mail.unread.assert_awaited_once_with(after_id=9, cursor='', limit=100)

    async def test_errors_leave_checkpoint_intact(self):
        with self.assertRaises(OSError):
            await self.poll(page(8, cursor='a'), OSError())
        await self.poll(page(8))
        for pages in [(page(12, cursor='a'), OSError()),
                      (page(12, cursor='a'), page(11, cursor='b'), page(10, cursor='a')),
                      (page(12, cursor='a'), page('bad'))]:
            with self.assertRaises((OSError, RuntimeError, ValueError)):
                await self.poll(*pages)
        with patch.object(notify, 'MAX_PAGES', 1), self.assertRaises(RuntimeError):
            await self.poll(page(12, cursor='a'))
        self.send.assert_not_awaited()
        self.send.side_effect = OSError()
        with self.assertRaises(OSError):
            await self.poll(page(12))
        self.restart()
        self.send = AsyncMock()
        await self.poll(page(12))
        self.mail.unread.assert_awaited_once_with(after_id=8, cursor='', limit=100)
        self.send.assert_awaited_once()

    async def test_pause_resume(self):
        await self.poll(page(2))
        self.store.pause(True)
        self.restart()
        self.assertTrue(self.store.paused())
        await self.poll()
        self.mail.unread.assert_not_awaited()
        self.store.pause(False)
        self.restart()
        await self.poll(page(30, 29, 2))
        self.send.assert_not_awaited()
        self.store.pause(False)
        await self.poll(page(31))
        self.send.assert_awaited_once_with('新增未读邮件：1 封')

    async def test_inflight_pause(self):
        await self.poll(page(1))
        async def interrupt(**kwargs):
            self.store.pause(True)
            self.store.pause(False)
            return page(2)
        self.mail.unread.side_effect = interrupt
        await notify.sync(self.mail, self.store, self.send)
        await self.poll(page(3, 2, 1))
        self.send.assert_not_awaited()

    async def test_overlapping_polls(self):
        await self.poll(page(1))
        async def delayed(**kwargs):
            await asyncio.sleep(0)
            return page(2)
        self.mail.unread.side_effect = delayed
        await asyncio.gather(*(notify.sync(self.mail, self.store, self.send) for _ in range(2)))
        self.send.assert_awaited_once()
