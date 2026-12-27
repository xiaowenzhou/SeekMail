"""Only reachable through the private bot's two-step confirmation."""
import re,secrets,time
import httpx
from core import MailError


def address(raw):
    s=raw.strip().lower()
    local,sep,domain=s.partition('@')
    if (not sep or len(s)>254 or not re.fullmatch(r'[a-z0-9][a-z0-9._+-]{0,63}',local)
        or '..' in local or local.endswith('.') or '.' not in domain
        or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in domain.split('.'))):
        raise MailError('请输入完整的邮箱地址，例如 name@域名。')
    return s


async def check(mail,addr):
    try:
        r=await mail.http.post('mailboxes/check',params={'address':address(addr)})
        if r.status_code==403:raise MailError('请检查密钥的 mailbox:write 权限。')
        if r.status_code==429:raise MailError('检查过于频繁，请稍后再试。')
        if r.status_code!=200:raise ValueError
        available=r.json()['data']['available']
        if type(available)!=bool:raise ValueError
    except (httpx.HTTPError,KeyError,ValueError,TypeError):
        raise MailError('暂时无法核验地址，未创建。') from None
    if not available:raise MailError('这个地址不可用，请换一个试试。')


class Draft:
    def __init__(self):self.pending=None
    async def prepare(self,mail,raw):
        self.pending=None
        addr=address(raw)
        await check(mail,addr)
        token=secrets.token_urlsafe(12)
        self.pending=(token,addr,time.monotonic()+120)
        return token,addr
    async def confirm(self,mail,token):
        p=self.pending
        if not p or p[0]!=token or time.monotonic()>=p[2]:
            raise MailError('确认已失效，请先查看我的邮箱。')
        self.pending=None
        addr=p[1]
        await check(mail,addr)
        try:
            r=await mail.http.post('mailboxes',json={'address':addr})
            if r.status_code in (400,401,403,409,422,429):
                raise MailError('服务拒绝创建，请检查地址、权限或配额。')
            if r.status_code!=201 or r.json()['data']['address'].lower()!=addr:raise ValueError
            if not any(x['address'].lower()==addr for x in await mail.boxes()):raise ValueError
        except (httpx.HTTPError,KeyError,ValueError,TypeError,AttributeError,MailError) as e:
            if isinstance(e,MailError) and str(e).startswith('服务拒绝'):raise
            raise MailError('创建结果还没核实。请先刷新邮箱列表，不要重复提交。') from None
        return addr
