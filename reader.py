import re
from html.parser import HTMLParser

class Plain(HTMLParser):
    def __init__(self):
        super().__init__();self.hidden=0;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('head','style','script','noscript','svg'):self.hidden+=1
        if tag in ('br','p','div','tr','li','h1','h2','td'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('head','style','script','noscript','svg'):self.hidden=max(0,self.hidden-1)
    def handle_data(self,data):
        if not self.hidden:self.parts.append(data)

def body(x):
    plain=(x.get('bodyText') or '').strip()
    if plain:return plain
    p=Plain();p.feed(x.get('bodyHtml') or '');p.close()
    return '\n'.join(' '.join(s.split()) for s in ''.join(p.parts).splitlines() if s.strip())

label=r'验证码|动态码|校验码|安全码|确认码|登录码|一次性密码|\b(?:verification code|one.time (?:code|password)|passcode|login code|security code|otp|code)\b'
def detect(x):
    direct=str(x.get('verificationCode') or '')
    if re.fullmatch('[A-Za-z0-9-]{4,16}',direct):return direct
    text=str(x.get('subject') or '')+'\n'+body(x)
    if not re.search(label,text,re.I):return None
    matches=set()
    for pat in [r'(?:'+label+r')[\s:：为是,，。-]*(?:is\s+)?([A-Za-z0-9]{4,10})(?![a-zA-Z0-9])',r'(?<![a-zA-Z0-9])([A-Za-z0-9]{4,10})\s*(?:is your|是您的|是你的)\s*(?:'+label+r')']:
        matches.update(v for v in re.findall(pat,text,re.I) if any(c.isdigit() for c in v))
    if not matches:matches=set(re.findall(r'(?<![\w-])([0-9]{6})(?![\w-])',text))
    return next(iter(matches)) if len(matches)==1 else None
