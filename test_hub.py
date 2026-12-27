import asyncio
from email.message import EmailMessage
from unittest.mock import patch

import pytest

from core import MailError
from hub import Hub, _imap_id, _mailbox_id, sync_probe


class FakeIMAP:
    def __init__(self, host, port, timeout,ssl_context):
        assert ssl_context.check_hostname and ssl_context.verify_mode==2
        assert port == 993
        assert timeout
        self.auth = False
        self.logged_out = False

    def login(self, address, secret):
        assert address.endswith('@example.test') and isinstance(secret, str)
        self.auth = True
        return 'OK', [b'logged']

    def select(self, mailbox,readonly):
        assert readonly is True
        assert mailbox == 'INBOX'
        return 'OK', [b'1']

    def response(self, name):
        assert name == 'UIDVALIDITY'
        return 'UIDVALIDITY', [b'777']

    def uid(self, command, uid, query):
        assert command in ('SEARCH', 'FETCH')
        if command == 'SEARCH':
            assert uid is None and query in ('UNSEEN','ALL')
            return 'OK', [b'11 12']
        assert 'BODY.PEEK' in query
        msg = EmailMessage()
        msg['From'] = 'sender@example.test'
        msg['Subject'] = 'Hello'
        msg['Date'] = 'Wed, 01 Jan 2025 00:00:00 +0000'
        msg.set_content('body')
        return 'OK', [(('1 (UID '+n+' BODY').encode(), msg.as_bytes()) for n in uid.split(',')]

    def logout(self):
        self.logged_out = True
        return 'BYE', [b'logged out']


class Base:
    def __init__(self):
        self.calls = []

    async def boxes(self):
        return [{'id': 1}]

    async def inbox(self, *args):
        self.calls.append(('inbox', args))
        return [{'id': 3, 'receivedAt': '2025-01-01T00:00:00+00:00'}], 1

    async def unread(self, *args):
        self.calls.append(('unread', args))
        return [{'id': 4}], 'cursor'

    async def _message(self, ident):
        return {'id': ident, 'subject': 'seek'}

    async def private_code(self, ident):
        return '1234'

    async def quota(self):
        return {'storage': {}, 'mailboxes': {}}

    async def close(self):
        self.calls.append(('close', ()))

    @staticmethod
    def preview(x):
        return x


@pytest.mark.asyncio
async def test_external_unread_is_read_only_and_stable_ids():
    account = {'id': 2, 'host': 'imap.example.test', 'address': 'a@example.test', 'secret': 'app-password'}
    with patch('hub.imaplib.IMAP4_SSL', FakeIMAP):
        hub = Hub(Base(), [account])
        rows = await hub.external_unread(10)
        assert len(rows) == 2
        assert rows[0]['id'] == _imap_id(2, 777, 12)
        assert rows[0]['mailboxId'] == _mailbox_id(2, 777)
        assert rows[0]['subject'] == 'Hello'
        assert rows[0]['fromAddress'] == 'sender@example.test'
        assert (await hub.detail(rows[0]['id']))['bodyText'].strip()=='body'
        assert (await hub.inbox())[1]==3
        assert (await hub.inbox(mailbox_id=(await hub.boxes())[-1]['id']))[1]==2
        with pytest.raises(MailError):await hub.detail(_imap_id(2,888,12))
        await hub.close()


def test_sync_probe_raises_and_closes_on_failure():
    class Broken(FakeIMAP):
        def select(self, mailbox,readonly):
            return 'NO', [b'no']

    account = {'id': 1, 'host': 'imap.example.test', 'address': 'a@example.test', 'secret': 'x'}
    with patch('hub.imaplib.IMAP4_SSL', Broken), pytest.raises(MailError):
        sync_probe(account)


@pytest.mark.asyncio
async def test_seek_unread_delegated_unchanged_and_outage_is_partial():
    good = {'id': 2, 'host': 'imap.example.test', 'address': 'a@example.test', 'secret': 'x'}
    bad = {'id': 3, 'host': 'bad.example.test', 'address': 'b@example.test', 'secret': 'x'}
    with patch('hub.imaplib.IMAP4_SSL', FakeIMAP):
        hub = Hub(Base(), [good, bad])
        result = await hub.unread(9, 'seek-cursor', 8)
        assert result == ([{'id': 4}], 'cursor')
        assert hub.base.calls == [('unread', (9, 'seek-cursor', 8))]
        # Make only the bad host fail while the good account remains available.
        original = FakeIMAP
        class Selective(original):
            def __init__(self, host, port, timeout,ssl_context):
                if host.startswith('bad'):
                    raise OSError('offline')
                super().__init__(host, port, timeout,ssl_context)
        with patch('hub.imaplib.IMAP4_SSL', Selective):
            rows = await hub.external_unread(10)
        assert len(rows) == 2 and hub.failures == {3}
        await hub.close()


@pytest.mark.asyncio
async def test_seek_facade_methods_and_invalid_limit():
    base = Base()
    hub = Hub(base, [])
    assert await hub.boxes() == [{'id': 1}]
    assert (await hub.inbox())[1] == 1
    assert await hub.private_code(8) == '1234'
    assert await hub.quota() == {'storage': {}, 'mailboxes': {}}
    with pytest.raises(MailError):
        await hub.external_unread(0)
    await hub.close()
