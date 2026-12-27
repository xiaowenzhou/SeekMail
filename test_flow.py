import pytest,httpx
from aiogram import Bot
from aiogram.types import Update
from aiogram.client.default import DefaultBotProperties
from core import Mail
from bot import make_dispatcher
from notify import Store

@pytest.mark.asyncio
async def test_real_dispatch(tmp_path,monkeypatch):
    calls=[];out=[]
    async def post(self,method,**kw):
        out.append(method);return True
    monkeypatch.setattr(Bot,'__call__',post)
    def get(req):
        calls.append(req.url.path)
        return httpx.Response(200,json={'data':{'id':8,'bodyText':'测试正文','subject':'消息','fromAddress':'user@example.org'}})
    mail=Mail('dummy',httpx.MockTransport(get));s=Store(tmp_path/'s.db');dp=make_dispatcher(42,mail,s)
    async with Bot('123456:offline',default=DefaultBotProperties(protect_content=True,link_preview_is_disabled=True)) as b:
        for chat,typ in [(-1,'group'),(70,'private'),(42,'private')]:
            msg={'message_id':8,'date':100,'chat':{'id':chat,'type':typ},'text':'列表'}
            cb={'id':'x','from':{'id':42,'is_bot':False,'first_name':'Test'},'chat_instance':'x','message':msg,'data':'dt:8'}
            await dp.feed_update(b,Update.model_validate({'update_id':1,'callback_query':cb}))
        assert calls==['/openapi/v1/mails/8'] and out[-1].chat_id==42 and '测试正文' in out[-1].text
    s.close();await mail.close()
