"""Read-only Seek.li client. Network destination is not caller configurable."""
import re, time, asyncio, unicodedata
import httpx

BASE='https://seek.li/openapi/v1/'
class MailError(Exception):
    pass

def safe(value,limit=160):
    text=''.join(c for c in str(value or '') if c=='\n' or unicodedata.category(c)[0]!='C')
    text=re.sub(r'(?i)(?:https?://|www\.|sk_live_|bearer +)\S+', '[已隐藏]', text)
    text=re.sub(r'(?i)(?:验证码|校验码|动态码|一次性密码|one.time password|otp|security code|verification code|passcode|login code|密码)\s*(?:is|为|是|[:：])?\s*[A-Za-z0-9_-]{3,}', '[敏感信息]',text)
    text=re.sub(r'(?<!\d)(?:\d[ -]?){4,}(?!\d)|[A-Za-z0-9_-]{30,}', '[已隐藏]',text)
    return text[:limit]+('…' if len(text)>limit else '')

def number(n,lo=1,hi=2**63-1):
    if type(n)!=int or not lo<=n<=hi: raise MailError('数字参数超出范围')
    return n

class Mail:
    def __init__(self,key,transport=None):
        if not key or not key.isascii() or any(x.isspace() for x in key): raise MailError('请先配置 API Key')
        self.http=httpx.AsyncClient(base_url=BASE,headers={'Authorization':'Bearer '+key},transport=transport,follow_redirects=False,trust_env=False,timeout=18)
        self.lock=asyncio.Lock();self.until=0
    async def close(self):await self.http.aclose()
    async def _get(self,path,**params):
        async with self.lock:
            if time.time()<self.until: raise MailError('请求过于频繁，请稍后重试')
            try:r=await self.http.get(path,params={k:v for k,v in params.items() if v is not None and v!=''})
            except httpx.HTTPError:raise MailError('邮箱服务连接失败') from None
            if r.status_code==429 or r.headers.get('x-ratelimit-remaining')=='0':
                try: delay=int(r.headers['x-ratelimit-reset'])-time.time()
                except (KeyError,ValueError,OverflowError):delay=60
                self.until=time.time()+min(3600,max(5,delay))
            if r.status_code!=200:
                raise MailError({401:'密钥无效或已撤销',403:'权限不足',404:'未找到记录',429:'请求过于频繁，请稍后重试'}.get(r.status_code,'邮箱服务返回异常'))
            try:d=r.json()
            except (ValueError,UnicodeError):raise MailError('响应格式异常') from None
            if not isinstance(d,dict) or 'data' not in d:raise MailError('响应缺少数据')
            return d
    @staticmethod
    def _list(d):
        rows=d['data']
        if not isinstance(rows,list) or any(not isinstance(x,dict) or type(x.get('id'))!=int or x['id']<=0 for x in rows):raise MailError('列表格式异常')
        return rows
    async def boxes(self):
        return [{k:x.get(k) for k in ('id','address','alias')} for x in self._list(await self._get('mailboxes'))]
    async def inbox(self,search='',mailbox_id=None,offset=0,limit=8,folder='inbox'):
        if folder not in ('inbox','sent','trash','spam') or len(search)>150:raise MailError('查询条件不合法')
        d=await self._get('mails',search=search,mailbox_id=None if mailbox_id is None else number(mailbox_id),offset=number(offset,0),limit=number(limit,1,100),folder=folder)
        total=number((d.get('pagination') or {}).get('total'),0)
        return [self._summary(x) for x in self._list(d)],total
    @staticmethod
    def _summary(x):
        out={k:x.get(k) for k in ('id','mailboxId','mailboxAddress','fromAddress','subject','receivedAt')}
        if x.get('verificationCode'):out['subject']='[验证邮件，内容已隐藏]'
        return out
    async def unread(self,after_id=None,cursor='',limit=8):
        if not isinstance(cursor,str) or len(cursor)>4096:raise MailError('无效游标')
        d=await self._get('mails/unread',after_id=None if after_id is None else number(after_id),cursor=cursor,limit=number(limit,1,100))
        page=d.get('page'); rows=self._list(d)
        if not isinstance(page,dict) or not isinstance(page.get('nextCursor'),str) or page.get('hasMore') is not bool(page['nextCursor']) or (not rows and page['hasMore']):raise MailError('分页数据异常')
        return [self._summary(x) for x in rows],page['nextCursor']
    async def _message(self,id):
        x=(await self._get(f'mails/{number(id)}'))['data']
        if isinstance(x,dict) and 'mail' in x:x=x['mail']
        if not isinstance(x,dict) or x.get('id')!=id:raise MailError('邮件详情不匹配')
        return x
    async def private_code(self,id):
        from reader import detect
        x=await self._message(id)
        code=detect(x)
        if code:return code
        d=await self._get('mails/unread',limit=100)
        return next((detect(r) for r in self._list(d) if r['id']==id),None)
    async def detail(self,id):
        x=await self._message(id)
        return self.preview(x)
    @classmethod
    def preview(self,x):
        from reader import body,detect
        out=self._summary(x);out['bodyText']=body(x) or '没有可显示的文字，请在原邮箱查看图片或附件。'
        code=detect(x)
        if code and not x.get('verificationCode'):
            out['bodyText']=out['bodyText'].replace(code,'[已隐藏]')
            out['subject']=str(out.get('subject') or '').replace(code,'[已隐藏]')
            return out
        if re.search(r'验证码|动态码|校验码|重置密码|verification code|one.time|passcode|login code|security code|\botp\b|password reset',str(out['subject'])+str(out['bodyText']),re.I) or x.get('verificationCode'):
            out.update(subject='[安全邮件]',bodyText='敏感正文已隐藏。可点下方「查看验证码」，或在原邮箱查看。')
        return out
    async def quota(self):
        x=(await self._get('quotas'))['data']
        if not isinstance(x,dict) or any(not isinstance(x.get(k),dict) for k in ('storage','mailboxes')): raise MailError('配额格式异常')
        return x
