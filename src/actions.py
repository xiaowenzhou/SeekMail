"""Private Telegram detail actions only. Never resolve or fetch mail links."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from aiogram.types import InlineKeyboardButton as Button, CopyTextButton
from reader import detect

class Anchors(HTMLParser):
    def __init__(self):
        super().__init__();self.rows=[];self.current=None
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            self.current=[dict(attrs).get('href') or '', ''];self.rows.append(self.current)
    def handle_endtag(self,tag):
        if tag=='a':self.current=None
    def handle_data(self,s):
        if self.current is not None:self.current[1]+=s

verify=re.compile(r'verif|confirm|activat|magic[-_ ]?link|sign[-_ ]?in|log[-_ ]?in|reset|authenticate|验证|确认|激活|登录|重置',re.I)
ignore=re.compile(r'unsubscribe|opt-out|退订|取消订阅|privacy|preferences|隐私政策',re.I)

def links(x):
    p=Anchors();p.feed(x.get('bodyHtml') or '');p.close()
    text=x.get('bodyText') or ''
    for m in re.finditer(r'''https://[^\s<>"'，。；！）】]+''',text,re.I):
        p.rows.append((m.group().rstrip('.,)!'),text[max(0,m.start()-40):m.start()].split('\n')[-1]))
    results={}
    for url,label in p.rows:
        url=url.strip()
        if not 1<=len(url)<=2048 or not url.isascii() or re.search(r'[\x00-\x20\x7f\\]',url):continue
        try:
            u=urlsplit(url);host=u.hostname or ''
            if u.scheme!='https' or u.netloc.lower()!=host or len(host)>75 or '.' not in host:continue
            if not re.fullmatch('[a-z]{2,24}',host.split('.')[-1]) or any(not re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part) for part in host.split('.')):continue
            if host.endswith(('.local','.internal','.localhost','.lan')) or ignore.search(u.path+' '+label):continue
        except ValueError:continue
        priority=0 if verify.search(label+' '+u.path) else 1
        results[url]=min(priority,results.get(url,1))
    return sorted(results,key=results.get)[:3]

def copy(label,value):return Button(text=label,copy_text=CopyTextButton(text=value))

def buttons(mid,code,urls):
    rows=[]
    if code:rows.append([copy('📋 复制验证码',code),Button(text='查看',callback_data=f'code:{mid}')])
    else:rows.append([Button(text='查看验证码',callback_data=f'code:{mid}')])
    for i,url in enumerate(urls):
        host=urlsplit(url).hostname
        rows.append([Button(text=f'↗ {i+1} · {host}',url=url)])
        rows.append([copy(f'复制链接 {i+1}',url) if len(url)<=256 else Button(text=f'显示长链接 {i+1} 以复制',callback_data=f'long:{mid}:{i}')])
    return rows
