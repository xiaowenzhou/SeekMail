import copy
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
import hub_auth as auth


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    auth._cache.clear()
    monkeypatch.setattr(auth.http.client, 'HTTPSConnection', lambda *a, **k: pytest.fail('network'))
    monkeypatch.setattr(auth, '_Loopback', Mock(side_effect=AssertionError('no listener')))
    yield
    auth._cache.clear()


@pytest.fixture
def enrollment(monkeypatch, tmp_path):
    data = tmp_path / 'dummy'
    data.mkdir(mode=0o700)
    path = data / 'accounts.json'
    path.write_text(json.dumps([dict(id=4, address='old@example.org', host='imap.example.org', secret='old')]))
    path.chmod(0o600)
    save, probe = Mock(), Mock()
    monkeypatch.setitem(sys.modules, 'main', SimpleNamespace(DATA=data, save=save))
    monkeypatch.setitem(sys.modules, 'hub', SimpleNamespace(probe=probe))
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        monkeypatch.setattr(stream, 'isatty', lambda: True)
    monkeypatch.setattr('builtins.input', Mock(side_effect=['me@example.org', 'imap.example.org']))
    monkeypatch.setattr(auth.getpass, 'getpass', lambda prompt: 'dummy-secret')
    return path, save, probe


def test_append(enrollment):
    path, save, probe = enrollment
    auth.setup('add')
    row = dict(id=5, address='me@example.org', host='imap.example.org', secret='dummy-secret')
    probe.assert_called_once_with(row)
    save.assert_called_once_with('accounts.json', json.loads(path.read_text()) + [row])


def test_fail_closed(enrollment, monkeypatch, capsys):
    path, save, probe = enrollment
    probe.side_effect = RuntimeError('dummy-secret')
    monkeypatch.setattr(sys, 'argv', ['hub_auth.py', 'add'])
    assert auth.cli() == 1
    assert 'dummy-secret' not in str(capsys.readouterr())
    save.assert_not_called()


def test_non_tty(enrollment, monkeypatch):
    monkeypatch.setattr(sys.stdout, 'isatty', lambda: False)
    with pytest.raises(ValueError):
        auth.setup('add')
    enrollment[1].assert_not_called()


def test_malformed(enrollment):
    path, save, probe = enrollment
    path.write_text('{}')
    with pytest.raises(ValueError):
        auth.setup('add')
    probe.assert_not_called()
    save.assert_not_called()


def test_concurrent_change(enrollment):
    path, save, probe = enrollment
    probe.side_effect = lambda row: path.write_text('[]')
    with pytest.raises(ValueError):
        auth.setup('add')
    save.assert_not_called()


def test_replace_with_rotated_refresh(enrollment, monkeypatch):
    path, save, probe = enrollment
    monkeypatch.setattr('builtins.input', Mock(side_effect=['OLD@example.org', 'REPLACE', 'client']))
    monkeypatch.setattr(auth, '_outlook', lambda client: dict(provider='outlook', client_id=client, refresh_token='r'))
    monkeypatch.setattr(auth, '_post', Mock(return_value=dict(access_token='short', refresh_token='new')))
    probe.side_effect = auth.access_token
    auth.setup('outlook')
    row, = save.call_args.args[1]
    assert row['id'] == 4 and 'secret' not in row
    assert row['oauth']['refresh_token'] == 'new' and 'short' not in str(row)


def test_refresh(monkeypatch):
    account = dict(host='outlook.office365.com', oauth=dict(provider='outlook', client_id='client', refresh_token='r'))
    before = copy.deepcopy(account)
    post = Mock(side_effect=[dict(access_token='a', refresh_token='r2', expires_in=3600), dict(access_token='b')])
    monkeypatch.setattr(auth, '_post', post)
    monkeypatch.setattr(auth.time, 'monotonic', Mock(side_effect=[0, 1, 3601]))
    assert [auth.access_token(account) for _ in range(3)] == ['a', 'a', 'b']
    assert post.call_args.kwargs['refresh_token'] == 'r2'
    assert account == before
    account['host'] = 'wrong.example.org'
    with pytest.raises(RuntimeError):
        auth.access_token(account)
    assert post.call_count == 2


def test_device(monkeypatch, capsys):
    post = Mock(side_effect=[dict(user_code='DISPLAY', device_code='PRIVATE', expires_in=90),
                             dict(error='authorization_pending'), dict(error='slow_down'), dict(refresh_token='r')])
    monkeypatch.setattr(auth, '_post', post)
    sleep = Mock()
    monkeypatch.setattr(auth.time, 'sleep', sleep)
    assert auth._outlook('client')['refresh_token'] == 'r'
    assert [call.args for call in sleep.call_args_list] == [(5,), (5,), (10,)]
    output = capsys.readouterr().out
    assert 'DISPLAY' in output and 'PRIVATE' not in output


def test_google(monkeypatch, capsys):
    server = SimpleNamespace(handle_request=lambda: setattr(server, 'code', 'private-code'))
    listener = Mock(return_value=__import__('contextlib').nullcontext(server))
    monkeypatch.setattr(auth, '_Loopback', listener)
    monkeypatch.setattr(auth, '_hidden', lambda prompt: 'private-secret')
    post = Mock(return_value=dict(refresh_token='r'))
    monkeypatch.setattr(auth, '_post', post)
    assert auth._gmail('client')['refresh_token'] == 'r'
    listener.assert_called_once_with(('127.0.0.1', 8765), auth._Callback)
    output = capsys.readouterr().out
    assert 'private-' not in output
    query = parse_qs(urlsplit(output.splitlines()[-1]).query)
    assert query['state'] == [server.state] and query['access_type'] == ['offline']
    params = post.call_args.kwargs
    assert query['redirect_uri'] == [params['redirect_uri']]
    digest = auth.hashlib.sha256(params['code_verifier'].encode()).digest()
    assert query['code_challenge'] == [auth.base64.urlsafe_b64encode(digest).decode().rstrip('=')]


def test_bad_state():
    request = Mock(path='/?code=private&state=wrong', headers={'Host': '127.0.0.1:8765'})
    request.server = SimpleNamespace(state='correct', code=None)
    auth._Callback.do_GET(request)
    request.send_error.assert_called_once_with(400)
    assert request.server.code is None
