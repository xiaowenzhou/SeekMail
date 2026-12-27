import re,time,asyncio
from datetime import datetime,timezone
from core import safe

GROUPS=['未分组','VPS','AI 服务','财务','购物','个人','临时','重要']
RULES=[('账单',r'invoice|renewal|续费|账单|到期|payment due|expiration'),('验证',r'验证码|验证链接|安全码|登录码|确认邮箱|激活|动态码|校验码|验证邮件|verification|verify|security code|sign.in|passcode|confirm|one.time|magic link|\botp\b|password reset|login code|验证邮箱|activate'),('运维',r'维护|故障|maintenance|incident|outage|downtime')]

def category(row):
    s=str(row.get('subject') or '')
    return next((k for k,p in RULES if re.search(p,s,re.I)),'')

class Organizer:
    def __init__(self,db):
        self.db=db;self.fast_until=0;self.wake=asyncio.Event()
        with db:
            db.execute('create table if not exists labels(box text primary key,note text default "",grp integer default 0)')
            db.execute('create table if not exists stars(mail text primary key)')
    def mark(self,mid,on):
        with self.db:self.db.execute('insert or ignore into stars values(?)' if on else 'delete from stars where mail=?',(str(mid),))
    def starred(self,mid):return bool(self.db.execute('select 1 from stars where mail=?',(str(mid),)).fetchone())
    def stars(self):return [int(x[0]) for x in self.db.execute('select mail from stars order by rowid desc')]
    def label(self,bid,note=None,grp=None):
        row=self.db.execute('select note,grp from labels where box=?',(str(bid),)).fetchone() or ('',0)
        if note is None and grp is None:return row
        values=(row[0] if note is None else safe(note,32).replace('\n',' '),row[1] if grp is None else grp)
        if not 0<=values[1]<len(GROUPS):raise ValueError
        with self.db:self.db.execute('insert or replace into labels values(?,?,?)',(str(bid),*values))
        return values
    def fast(self,enabled):
        self.fast_until=time.monotonic()+120 if enabled else 0
        self.wake.set()
    def waiting(self):return self.fast_until>time.monotonic()

async def candidates(mail):
    rows,_=await mail.inbox(limit=25)
    unread,_=await mail.unread(limit=25)
    matches={}
    for r in rows+unread:
        if category(r)!='验证':continue
        try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(r['receivedAt'])).total_seconds()
        except (ValueError,TypeError,KeyError):continue
        if -300<=age<=86400:matches[r['id']]=(age,r)
    return [r for age,r in sorted(matches.values(),key=lambda x:x[0])[:6]]
