import pytest
import bot as botmod


class Store:
    def __init__(self):
        self.value = False
    def paused(self):
        return self.value
    def pause(self, value):
        self.value = value


class Mail:
    async def boxes(self):
        return [{"id": "1", "address": "a@example.test", "alias": "主邮箱"}]
    async def inbox(self, **kwargs):
        return ([{"id": "m1", "mailboxId": "1", "fromAddress": "x@example.test", "subject": "你好", "receivedAt": "now"}], 1)
    async def unread(self, **kwargs):
        return ([], "")
    async def detail(self, ident):
        return {"bodyText": "正文", "subject": "你好", "fromAddress": "x@example.test"}
    async def quota(self):
        return {"storage": {"used": 1, "quota": 2, "usagePercent": 50}, "mailboxes": {"count": 1}}


def test_dispatcher_and_menu_are_constructed():
    dp = botmod.make_dispatcher(42, Mail(), Store())
    assert dp is not None
    assert len(dp.sub_routers) == 1
    assert botmod.back().callback_data=='home'


@pytest.mark.asyncio
async def test_list_masks_and_has_detail_callback(monkeypatch):
    from aiogram import Bot
    from aiogram.types import Update
    from core import Mail as Client
    import httpx,json
    out=[];created=[]
    async def send(self,method,**kwargs):out.append(method);return True
    monkeypatch.setattr(Bot,'__call__',send)
    def mock(req):
        path=req.url.path.split('/')[-1];data={}
        if path=='quotas':data={'storage':{'used':12,'quota':500,'usagePercent':2},'mailboxes':{'count':1}}
        if path=='mails':return httpx.Response(200,json={'data':[{'id':12,'subject':'测试 123456'},{'id':13,'subject':'订单通知'}],'pagination':{'total':2}})
        if path=='check':data={'available':True}
        if path=='mailboxes':
            if req.method=='POST':
                created.append(dict(json.loads(req.content),id=2));return httpx.Response(201,json={'data':created[-1]})
            data=[{'id':1,'address':'a@example.org'}]+created
        return httpx.Response(200,json={'data':data})
    client=Client('offline',httpx.MockTransport(mock));dp=botmod.make_dispatcher(42,client,Store())
    async with Bot('12345:offline') as b:
        async def click(data):
            u={'id':42,'is_bot':False,'first_name':'test'};msg={'date':1,'chat':{'type':'private','id':42},'message_id':3,'from':u,'text':data}
            update={'message':msg} if data.startswith('/') or data in ('订单','example.org') else {'callback_query':{'message':msg,'data':data,'id':'q','from':u,'chat_instance':'x'}}
            await dp.feed_update(b,Update.model_validate(dict(update,update_id=1)))
            return out[-1]
        home=await click('/start');assert 'SeekMail' in home.text and home.reply_markup.inline_keyboard[0][0].callback_data=='dt:12'
        assert 'MiB' in (await click('/quota')).text
        assert '搜索结果' in (await click('订单')).text
        await click('findbox');result=await click('example.org')
        assert result.reply_markup.inline_keyboard[0][1].copy_text.text=='a@example.org'
        r=await click('inbox:0');rows=r.reply_markup.inline_keyboard
        assert '123456' not in str(r) and '编号' not in r.text
        assert [len(row) for row in rows[:2]]==[1,1]
        assert '测试' in rows[0][0].text and rows[0][0].callback_data=='dt:12'
        assert '订单通知' in rows[1][0].text and rows[1][0].callback_data=='dt:13'
        await click('new');await click('domain:0');r=await click('random');assert not created
        token=r.reply_markup.inline_keyboard[0][-1].callback_data
        assert '已创建并核实' in (await click(token)).text
        await click(token);assert len(created)==1
        r=await click('/new hello@example.org');token=r.reply_markup.inline_keyboard[0][-1].callback_data
        await click('home');await click(token);assert len(created)==1
    await client.close()


@pytest.mark.asyncio
async def test_owner_middleware_rejects_other_user_callback():
    seen = []
    middleware = botmod.OwnerMiddleware(42)

    class User:
        id = 7
    class Event:
        from_user = User()
    async def handler(*args, **kwargs):
        seen.append(True)
    assert await middleware(handler, Event(), {}) is None
    assert not seen
