"""Interactive enrollment; the service only calls access_token()."""
import base64
import fcntl
import getpass
import hashlib
import http.client
import http.server
import json
import os
import re
import secrets
import ssl
import sys
import threading
import time
import warnings
from urllib.parse import parse_qs, urlencode, urlsplit

GOOGLE = 'oauth2.googleapis.com'
MS = 'login.microsoftonline.com'
MS_PATH = '/common/oauth2/v2.0/'
HOSTS = {'gmail': 'imap.gmail.com', 'outlook': 'outlook.office365.com'}
SCOPE = 'offline_access https://outlook.office.com/IMAP.AccessAsUser.All'


def _post(host, path, **fields):
    conn = http.client.HTTPSConnection(host, timeout=20, context=ssl.create_default_context())
    try:
        conn.request('POST', path, urlencode(fields),
                     {'Content-Type': 'application/x-www-form-urlencoded'})
        response = conn.getresponse()
        data = json.loads(response.read(131072))
        if response.status == 400 and data.get('error') in ('authorization_pending', 'slow_down'):
            return {'error': data['error']}
        if response.status != 200 or 'error' in data:
            raise ValueError
        return data
    finally:
        conn.close()


def _required(value):
    if not isinstance(value, str) or not value or not value.isprintable():
        raise ValueError
    return value


# Never modify the service's account objects or read-only credential files.
_cache = {}
_lock = threading.Lock()


def _key(oauth):
    return hashlib.sha256(json.dumps(oauth, sort_keys=True).encode()).digest()


def access_token(account):
    try:
        oauth = account['oauth']
        provider = oauth['provider']
        if account['host'] != HOSTS[provider]:
            raise ValueError
        key = _key(oauth)
        with _lock:
            token, until, refresh = _cache.get(key, (None, 0, oauth['refresh_token']))
            now = time.monotonic()
            if token and now < until:
                return token
            params = dict(client_id=oauth['client_id'], grant_type='refresh_token',
                          refresh_token=_required(refresh))
            if provider == 'gmail':
                result = _post(GOOGLE, '/token', client_secret=oauth['client_secret'], **params)
            else:
                result = _post(MS, MS_PATH + 'token', scope=SCOPE, **params)
            token = _required(result['access_token'])
            refresh = _required(result.get('refresh_token', refresh))
            _cache[key] = token, now + int(result.get('expires_in', 0)) - 90, refresh
            return token
    except Exception:
        raise RuntimeError('OAuth 刷新失败，请检查网络或重新授权') from None


def _hidden(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        return _required(getpass.getpass(prompt).strip())


class _Callback(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Authorization codes are in the request line.

    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if (url.path != '/' or self.headers.get('Host') != '127.0.0.1:8765'
                or query.get('state') != [self.server.state]):
            self.send_error(400)
            return
        self.server.code = query.get('code', [''])[0] if 'error' not in query else ''
        self.send_response(200)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(b'Return to your terminal to check the result.')


class _Loopback(http.server.HTTPServer):
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(5)
        return sock, addr

    def handle_error(self, *args):
        pass  # Never dump requests or tracebacks.


def _gmail(client):
    secret = _hidden('Desktop client secret：')
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=')
    redirect = 'http://127.0.0.1:8765/'
    with _Loopback(('127.0.0.1', 8765), _Callback) as server:
        server.state = secrets.token_urlsafe(32)
        server.code = None
        server.timeout = 1
        print('请在 SSH 隧道所在电脑的浏览器打开：\nhttps://accounts.google.com/o/oauth2/v2/auth?' +
              urlencode(dict(client_id=client, redirect_uri=redirect, response_type='code',
                             scope='https://mail.google.com/', access_type='offline',
                             prompt='consent', state=server.state, code_challenge=challenge,
                             code_challenge_method='S256')))
        deadline = time.monotonic() + 300
        while server.code is None and time.monotonic() < deadline:
            server.handle_request()
        code = _required(server.code)
    result = _post(GOOGLE, '/token', grant_type='authorization_code', client_id=client,
                   client_secret=secret, code=code, redirect_uri=redirect, code_verifier=verifier)
    return dict(provider='gmail', client_id=client, client_secret=secret,
                refresh_token=_required(result['refresh_token']))


def _outlook(client):
    device = _post(MS, MS_PATH + 'devicecode', client_id=client, scope=SCOPE)
    deadline = time.monotonic() + min(int(device['expires_in']), 1800)
    delay = max(5, int(device.get('interval', 5)))
    print('仅本人在 https://microsoft.com/devicelogin 输入：', _required(device['user_code']))
    while time.monotonic() + delay < deadline:
        time.sleep(delay)
        result = _post(MS, MS_PATH + 'token', client_id=client,
                       grant_type='urn:ietf:params:oauth:grant-type:device_code',
                       device_code=device['device_code'])
        if result.get('error') == 'slow_down':
            delay += 5
        elif result.get('error') != 'authorization_pending':
            return dict(provider='outlook', client_id=client,
                        refresh_token=_required(result['refresh_token']))
    raise TimeoutError


def _rows(path):
    if path.is_symlink():
        raise ValueError
    try:
        info = path.stat()
    except FileNotFoundError:
        return []
    if not path.is_file() or info.st_mode & 0o077:
        raise ValueError
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise ValueError
    ids = set()
    for row in rows:
        uid = row['id']
        if type(uid) is not int or uid <= 0 or uid in ids:
            raise ValueError
        ids.add(uid)
        _required(row['address'])
        _required(row['host'])
    return rows


def setup(mode):
    if not all(s.isatty() for s in (sys.stdin, sys.stdout, sys.stderr)):
        raise ValueError
    from main import DATA, save
    try:
        from hub import probe
    except ImportError:
        from hub import sync_probe as probe

    address = _required(input('完整邮箱地址：').strip())
    if not re.fullmatch(r'[^@\s]+@[^@\s]+', address):
        raise ValueError
    # Serialize CLI writers without creating a file, even for first enrollment.
    fd = os.open(DATA.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if DATA.is_symlink() or (DATA.exists() and DATA.stat().st_mode & 0o077):
            raise ValueError
        path = DATA / 'accounts.json'
        rows = _rows(path)
        matches = [i for i, row in enumerate(rows) if row['address'].casefold() == address.casefold()]
        if len(matches) > 1:
            raise ValueError
        if matches:
            old = rows[matches[0]]
            if input('已存在该地址。输入 REPLACE 更新凭据并保留原 ID：') != 'REPLACE':
                return
            uid = old['id']
        else:
            uid = max((row['id'] for row in rows), default=0) + 1
        account = dict(id=uid, address=address)
        if mode == 'add':
            host = input('官方 IMAP TLS 主机名（不含端口）：').strip().lower()
            if not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', host):
                raise ValueError
            account.update(host=host, secret=_hidden(f'发往 {host} 的应用专用密码：'))
        else:
            client = _required(input('OAuth client ID：').strip())
            account.update(host=HOSTS[mode], oauth=(_gmail if mode == 'gmail' else _outlook)(client))
        probe(account)
        if 'oauth' in account:
            oauth = account['oauth']
            cached = _cache.get(_key(oauth))
            if cached:
                oauth['refresh_token'] = cached[2]
        if _rows(path) != rows:
            raise ValueError
        if matches:
            rows[matches[0]] = {**{k: v for k, v in old.items() if k not in ('secret', 'oauth')}, **account}
        else:
            rows.append(account)
        save('accounts.json', rows)
        print('已验证并保存，ID：', uid)
    finally:
        os.close(fd)


def cli():
    if len(sys.argv) != 2 or sys.argv[1] not in ('add', 'gmail', 'outlook'):
        print('用法：.venv/bin/python src/hub_auth.py add|gmail|outlook', file=sys.stderr)
        return 2
    try:
        setup(sys.argv[1])
        return 0
    except (Exception, KeyboardInterrupt):
        print('未完成。请检查交互终端、账户文件权限、OAuth 授权和 IMAP 连接。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.modules['hub_auth'] = sys.modules[__name__]  # Share probe's refresh cache.
    sys.exit(cli())
