"""SeekMail mobile UI. Single private owner; serial update processing."""
from datetime import datetime
from zoneinfo import ZoneInfo
from html import escape
from contextlib import suppress
import secrets
from aiogram import BaseMiddleware, Dispatcher, Router
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramBadRequest, TelegramAPIError
from core import MailError,safe
from create_box import Draft
from organize import Organizer,GROUPS,category,candidates
import sqlite3
from actions import links,buttons as action_buttons,detect,copy


def btn(text,data,style=None):return InlineKeyboardButton(text=text,callback_data=data,style=style)
def keys(*rows):return InlineKeyboardMarkup(inline_keyboard=[r for r in rows if r])
def back():return btn('⌂  首页','home')
def clean(s,n=80):return ' '.join(safe(s,n).split())
def stamp(x):
    try:return datetime.fromisoformat(str(x)).astimezone(ZoneInfo('Asia/Shanghai')).strftime('%m/%d  %H:%M')
    except (ValueError,OverflowError):return ''

def nav(page,more,prefix):
    return ([btn('‹ 上一页',f'{prefix}:{page-1}')] if page else [])+[back()]+([btn('下一页 ›',f'{prefix}:{page+1}')] if more else [])

class OwnerMiddleware(BaseMiddleware):
    def __init__(self,owner):self.owner=owner
    async def __call__(self,handler,event,data):
        if getattr(getattr(event,'from_user',None),'id',None)!=self.owner:return
        m=event.message if isinstance(event,CallbackQuery) else event
        if not isinstance(m,Message) or m.chat.type!='private' or m.chat.id!=self.owner:return
        return await handler(event,data)


def make_dispatcher(owner,mail,store):
    dp=Dispatcher();router=Router();draft=Draft()
    org=Organizer(getattr(store,'_db',None) or sqlite3.connect(':memory:'))
    dp['organizer']=org
    state={'wait':None,'query':'','cursors':{0:''},'last':'inbox:0'}
    async def route(event):
        cb=isinstance(event,CallbackQuery)
        m=event.message if cb else event
        text=(m.text or '').strip()
        if cb:
            if (event.data or '').startswith('code:'):
                import asyncio
                try:
                    code=await asyncio.wait_for(mail.private_code(int(event.data[5:])),6)
                    message=f'验证码：{code}\n请勿分享给他人。' if code else '没有识别出唯一验证码，请打开 Seek.li 原邮件核对。'
                except Exception:message='暂时无法读取，请稍后重试。'
                return await event.answer(message,show_alert=True,cache_time=0)
            with suppress(TelegramAPIError):await event.answer()
            action=event.data or ''
        else:
            if not text:return
            cmd,_,arg=text.partition(' ')
            action={'/start':'home','/help':'help','/inbox':'inbox:0','/boxes':'boxes:0','/unread':'unread:0','/quota':'home','/pause':'pause','/resume':'resume','/search':'search','/new':'new','/cancel':'home','收件箱':'inbox:0','未读邮件':'unread:0','邮箱列表':'boxes:0','搜索邮件':'search','帮助':'help','配额':'home','暂停':'pause','恢复':'resume'}.get(cmd.split('@')[0],'')
            if cmd in ('/quota','配额'):action='settings'
            if cmd in ('/codes','/stars','/groups'):action={'/codes':'codes','/stars':'stars:0','/groups':'groups'}[cmd]
            if action in ('search','new') and arg.strip():text=arg.strip();action+='Input';state.pop('domain',None)
            if not action:action=((state['wait'] or 'search')+'Input') if not text.startswith('/') else 'help'
            if cmd=='/start':
                with suppress(TelegramAPIError,AttributeError):
                    tmp=await m.answer('正在打开邮箱…',reply_markup=ReplyKeyboardRemove())
                    await tmp.delete()
        async def panel(body,*rows):
            kw=dict(reply_markup=keys(*rows),parse_mode='HTML')
            if cb:
                try:return await m.edit_text(body,**kw)
                except TelegramBadRequest as e:
                    if 'not modified' in str(e):return
                    if 'message to edit not found' not in str(e) and "can't be edited" not in str(e):raise
            return await m.answer(body,**kw)
        state['wait']=None
        if not action.startswith('ok:'):draft.pending=None
        try:
            if action in ('pause','resume'):org.fast(False);store.pause(action=='pause');action='settings'
            if action in ('fast','slow','codes'):
                if action=='fast' and store.paused():return await panel('提醒已暂停，请先恢复提醒。',[btn('设置','settings'),back()])
                if action!='codes':org.fast(action=='fast')
                recent=await candidates(mail);state.update(last='codes',siblings=[r['id'] for r in recent])
                boxes={x['id']:x['address'] for x in await mail.boxes()}
                items=[]
                for r in recent:
                    sender=clean(r.get('fromAddress'),90).partition('@')[-1]
                    box=r.get('mailboxAddress') or boxes.get(r.get('mailboxId'),'')
                    items.append([btn(f"{stamp(r['receivedAt'])[-5:]} · {sender[:20]} → {box[:20]}",f"dt:{r['id']}")])
                return await panel('<b>验证中心</b> · 近 24 小时\n'+('点邮件查看并复制，未列出的请查收件箱。' if items else '最近来信未匹配到验证邮件。')+'\n'+('正在加速检查 Seek.li，新未读会提醒。' if org.waiting() else '等待模式：Seek.li 每 5 秒检查，2 分钟后恢复。'),*items,[btn('刷新','codes'),btn('停止等待','slow') if org.waiting() else btn('等待验证码','fast')],[btn('全部邮件','inbox:0'),back()])
            if action.startswith('star:'):
                _,ident,on=action.split(':');org.mark(int(ident),on=='1');action='dt:'+ident
            if action.startswith('stars:'):
                page=int(action.split(':')[1]);ids=org.stars();part=ids[page*5:page*5+5];items=[]
                for ident in part:
                    try:
                        r=await mail.detail(ident);items.append([btn(clean(r.get('subject'),46) or '无主题',f'dt:{ident}')])
                    except MailError:items.append([btn('暂不可读 · 移出收藏',f'unstar:{ident}')])
                state.update(last=action,siblings=part)
                return await panel(f'<b>收藏</b> · {len(ids)} 封\n仅在本机器人保存邮件编号，不改原邮箱。',*items,nav(page,len(ids)>(page+1)*5,'stars'))
            if action.startswith('unstar:'):
                org.mark(int(action.split(':')[1]),False);return await panel('已移出收藏。',[btn('返回收藏','stars:0'),back()])
            if action=='groups':
                boxes=await mail.boxes();labels=[org.label(x['id'])[1] for x in boxes]
                opts=[btn(f'{name} · {labels.count(i)}',f'group:{i}:0') for i,name in enumerate(GROUPS)]
                return await panel('<b>邮箱分组</b>\n打开单个邮箱，点「备注与分组」调整。',*[opts[i:i+2] for i in range(0,len(opts),2)],[btn('全部邮箱','boxes:0'),back()])
            if action.startswith('edit:'):
                bid=int(action.split(':')[1]);note,g=org.label(bid)
                opts=[btn(('✓ ' if i==g else '')+name,f'groupSet:{bid}:{i}') for i,name in enumerate(GROUPS)]
                return await panel(f'<b>备注与分组</b>\n备注：{escape(note or "未设置")}\n选择分组立即保存，只在本机生效。',[btn('修改备注',f'note:{bid}')],*[opts[i:i+2] for i in range(0,len(opts),2)],[btn('返回邮箱',f'box:{bid}:0'),back()])
            if action.startswith('note:'):
                state.update(wait='note',bid=int(action[5:]));return await panel('发送用途备注，最多 32 字。发送 - 清除。不要填写密码。',[back()])
            if action=='noteInput' or action.startswith('groupSet:'):
                if action=='noteInput':bid=state['bid'];org.label(bid,note='' if text=='-' else text)
                else:
                    _,bid,g=action.split(':');org.label(int(bid),grp=int(g))
                return await panel('已保存。',[btn('返回邮箱',f'box:{bid}:0'),btn('查看分组','groups')])
            if action=='settings':
                q=await mail.quota();s=q['storage'];p=min(100,max(0,int(s['usagePercent'])));n=round(p/10);paused=store.paused()
                return await panel(f"<b>SeekMail</b>   ·   我的邮箱\n\n<b>{int(q['mailboxes']['count'])}</b> 个邮箱     {'🔕 提醒暂停' if paused else '🔔 提醒开启'}\n\n<code>{'▰'*n}{'▱'*(10-n)}</code>  {p}%\n已用 {s['used']/1048576:.1f} / {s['quota']/1048576:g} MiB",
                  [btn('恢复提醒','resume') if paused else btn('暂停提醒','pause'),btn('使用说明','help')],[back()])
            if action=='home':
                recent,total=await mail.inbox(limit=3)
                shortcuts=[[btn((stamp(r.get('receivedAt'))+'  '+(clean(r.get('subject'),42) or '无主题')).strip(),f"dt:{r['id']}")] for r in recent]
                state['last']='home'
                state['siblings']=[r['id'] for r in recent]
                return await panel('<b>SeekMail</b>   ·   最近来信'+('   🔕' if store.paused() else '')+'\n'+('点标题读信，直接发关键词搜索' if recent else '收件箱暂无邮件'),*shortcuts,
                    [btn('📥 全部邮件','inbox:0','primary'),btn('✉️ 未读','unread:0','primary')],
                    [btn('外部邮箱未读'+(' · 部分离线' if mail.failures else ''),'external:0')] if getattr(mail,'accounts',[]) else [],
                    [btn('🔐 验证中心','codes'),btn('⭐ 收藏','stars:0')],
                    [btn('我的邮箱','boxes:0'),btn('＋ 新建邮箱','new')],
                    [btn('刷新','home'),btn('搜索','search'),btn('设置与容量','settings')])
            if action=='findbox':
                state['wait']='findbox'
                return await panel('发送邮箱地址的一部分或别名。',[btn('‹ 我的邮箱','boxes:0')])
            if action=='findboxInput':
                state['boxfilter']=text.casefold();action='matches:0'
            if action=='help':return await panel('<b>使用说明</b>\n\n点邮件标题看正文，点邮箱地址只看该邮箱。\n时间为北京时间。新邮件只提醒数量。\n\n/search 关键词  ·  搜索收件箱\n/new 完整邮箱地址  ·  先检查，确认后创建\n/start  ·  回到首页',[back()])
            if action in ('new','search'):
                state.pop('domain',None)
                state['wait']=action
                if action=='new':
                    domains=sorted({x['address'].split('@')[-1] for x in await mail.boxes() if int(x['id'])>0})
                    state['domains']=domains
                    return await panel('<b>新建邮箱</b>\n\n选择已有域名，或直接发送完整邮箱地址。\n确认前只检查可用性。',*[[btn('@'+x,f'domain:{i}')] for i,x in enumerate(domains[:8])],[btn('取消','home')])
                else:body='<b>搜索收件箱</b>\n\n请发送发件人或主题关键词。'
                return await panel(body,[btn('取消','home')])
            if action.startswith('domain:'):
                domain=state['domains'][int(action[7:])];state.update(domain=domain,wait='new')
                return await panel(f'<b>自定义邮箱</b>\n\n发送 @ 前面的名称，或随机生成。\n<code>名称@{escape(domain)}</code>',[btn('随机生成','random')],[btn('‹ 重选域名','new'),back()])
            if action=='random':
                if not state.get('domain'):raise ValueError
                text='m'+secrets.token_hex(5);action='newInput'
            if action=='newInput':
                domain=state.pop('domain',None)
                if domain and '@' not in text:text+='@'+domain
                token,addr=await draft.prepare(mail,text)
                return await panel(f'<b>确认新建邮箱？</b>\n\n<code>{escape(addr)}</code>\n\n地址可用。确认后将创建 1 个真实邮箱，占用账号名额。两分钟内有效。',[btn('取消','home'),btn('确认创建','ok:'+token,'success')])
            if action.startswith('ok:'):
                addr=await draft.confirm(mail,action[3:]);return await panel(f'<b>已创建并核实</b>\n\n<code>{escape(addr)}</code>',[copy('复制邮箱地址',addr)],[btn('我的邮箱','boxes:0'),back()])
            if action=='searchInput':
                if len(text)>150:raise MailError('搜索词请控制在 150 字以内。')
                state['query']=text;action='results:0'
            if action.startswith('long:'):
                _,mid,index=action.split(':');mid=int(mid)
                url=links(await mail._message(mid))[int(index)]
                return await panel(f'<b>长链接</b> · 点下方文字复制，使用前请核对域名\n\n<code>{escape(url)}</code>',[btn('‹ 返回邮件',f'dt:{mid}'),back()])
            if action.startswith('dt:'):
                args=action.split(':');mid=int(args[1]);page=int(args[2]) if len(args)>2 else 0
                raw=await mail._message(mid);row=mail.preview(raw);content=row.get('bodyText') or '';content=safe(content,len(content)*4+100)
                urls=links(raw);code=detect(raw)
                if not code and row.get('subject')=='[安全邮件]':
                    with suppress(MailError):code=await mail.private_code(mid)
                actions=action_buttons(mid,code,urls)
                if not code and category(raw)!='验证' and row.get('subject')!='[安全邮件]':actions=actions[1:]
                if not 0<=page<=len(content)//1500:raise ValueError
                body=content[page*1500:(page+1)*1500]
                pages=([btn('‹ 上一段',f'dt:{mid}:{page-1}')] if page else [])+([btn('下一段 ›',f'dt:{mid}:{page+1}')] if len(content)>(page+1)*1500 else [])
                note='\n\n请核对链接域名后再打开：\n'+'\n'.join(f'{i+1}. <code>{escape(url.split("/")[2])}</code>' for i,url in enumerate(urls)) if urls else ''
                ids=state.get('siblings',[]);near=[]
                if mid in ids:
                    pos=ids.index(mid)
                    if pos:near.append(btn('‹ 上一封',f'dt:{ids[pos-1]}'))
                    if pos+1<len(ids):near.append(btn('下一封 ›',f'dt:{ids[pos+1]}'))
                dest=state['last'] if state['last']!='home' else 'inbox:0'
                recipient=raw.get('toAddress') or ''
                target=f'\n收件：{escape(str(recipient)[:120])}' if recipient else ''
                starred=org.starred(mid)
                return await panel(f"<b>{escape(clean(row.get('subject'),120) or '无主题')}</b>\n{escape(clean(row.get('fromAddress'),100))}{target}\n{stamp(row.get('receivedAt'))}\n\n{escape(body)}{note}",*actions,pages,near,[btn('‹ 返回列表',dest),btn('取消收藏' if starred else '☆ 收藏',f'star:{mid}:{int(not starred)}'),back()])
            kind,idx=action.rsplit(':',1);page=int(idx)
            if not 0<=page<=100000:raise ValueError
            if kind in ('boxes','matches') or kind.startswith('group:'):
                boxes=await mail.boxes()
                if kind.startswith('group:'):boxes=[x for x in boxes if org.label(x['id'])[1]==int(kind[6:])]
                if kind=='matches':boxes=[x for x in boxes if state['boxfilter'] in (x['address']+' '+(x.get('alias') or '')+' '+org.label(x['id'])[0]).casefold()]
                rows=boxes[page*7:page*7+7];state['boxes_back']=action
                return await panel(f'<b>我的邮箱</b>   ·   {len(boxes)} 个\n点地址收信，点右侧复制',*[[btn((org.label(x['id'])[0]+' '+x['address']).strip(),f"box:{x['id']}:0"),copy('复制',x['address'])] for x in rows],[btn('找邮箱','findbox'),btn('分组','groups'),btn('全部邮箱','boxes:0') if kind!='boxes' else btn('＋ 新建','new')],nav(page,len(boxes)>(page+1)*7,kind))
            if kind=='external':
                batch=await mail.external_unread(limit=100);rows=batch[page*5:page*5+5];more=len(batch)>(page+1)*5;title='外部未读 · 最近 100 封'
            elif kind=='unread':
                cs=state['cursors']
                if page not in cs:raise ValueError
                rows,c=await mail.unread(cursor=cs[page],limit=5);more=bool(c);title='未读邮件'
                state['cursors']={k:v for k,v in cs.items() if k<=page}
                if c:state['cursors'][page+1]=c
            else:
                if kind not in ('inbox','results') and not kind.startswith('box:'):raise ValueError
                query=state['query'] if kind=='results' else ''
                if kind=='results' and not query:raise ValueError
                mid=int(kind[4:]) if kind.startswith('box:') else None
                rows,total=await mail.inbox(search=query,mailbox_id=mid,offset=page*5,limit=5)
                more=total>(page+1)*5;title=('搜索结果' if query else '收件箱')+f'   ·   {total} 封'
                if mid:
                    title=next((escape(x['address']) for x in await mail.boxes() if x['id']==mid),'邮箱')+f'   ·   {total} 封'
            state['last']=action
            state['siblings']=[x['id'] for x in rows]
            lines=[f'<b>{title}</b>   ·   第 {page+1} 页'];buttons=[]
            if getattr(mail,'failures',set()):lines.append('部分外部邮箱暂时不可用，结果不完整。')
            for row in rows:
                subject=clean(row.get('subject'),42) or '无主题'
                sender=clean(row.get('fromAddress'),60).partition('@')[-1].split('.')[0][:10]
                when=stamp(row.get('receivedAt'))
                if when.startswith(datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%m/%d')):when=when[-5:]
                else:when=when[:5]
                label=' · '.join(v for v in (when,category(row),sender,subject) if v)
                buttons.append([btn(label,f"dt:{row['id']}")])
            if not buttons:lines.append('这里暂时没有邮件。')
            return await panel('\n\n'.join(lines),*buttons,nav(page,more,kind),[btn('刷新最新',kind+':0'),btn('‹ 我的邮箱',state.get('boxes_back','boxes:0')) if kind.startswith('box:') else btn('搜索','search')],[btn('备注与分组',f'edit:{mid}')] if kind.startswith('box:') else [])
        except MailError as e:
            return await panel(escape(str(e)),[btn('我的邮箱','boxes:0'),back()])
        except (ValueError,KeyError,IndexError,TypeError,AttributeError):return await panel('页面已过期或数据异常，请重新打开。',[back()])
    router.message.middleware(OwnerMiddleware(owner));router.callback_query.middleware(OwnerMiddleware(owner))
    router.message.register(route);router.callback_query.register(route);dp.include_router(router)
    return dp
