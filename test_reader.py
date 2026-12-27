import pytest,httpx
from core import Mail

@pytest.mark.asyncio
async def test_nested_html():
    m=Mail('test',httpx.MockTransport(lambda r:httpx.Response(200,json={'data':{'mail':{'id':9,'bodyHtml':'<style>bad</style><p>Hello &amp; welcome</p><script>bad</script>'}}})))
    assert (await m.detail(9))['bodyText']=='Hello & welcome'
    await m.close()

@pytest.mark.asyncio
async def test_private_popup(monkeypatch):
    from aiogram import Bot
    from aiogram.types import Update
    from bot import make_dispatcher
    out=[];calls=[]
    async def send(self,method,**kw):out.append(method);return True
    monkeypatch.setattr(Bot,'__call__',send)
    def get(r):
        calls.append(r.url.path)
        return httpx.Response(200,json={'data':{'mail':{'id':7,'subject':'测试','bodyText':'登录验证码：012345，请勿分享'}}})
    m=Mail('test',httpx.MockTransport(get));dp=make_dispatcher(42,m,None)
    async with Bot('1234:fake') as bot:
        for user,action in [(33,'code:7'),(42,'dt:7'),(42,'code:7')]:
            cb={'id':'a','from':{'id':user,'first_name':'test','is_bot':False},'chat_instance':'q','data':action,'message':{'message_id':1,'date':1,'chat':{'id':user,'type':'private'}}}
            await dp.feed_update(bot,Update.model_validate({'update_id':2,'callback_query':cb}))
            if user!=42:assert not calls and not out
            elif action=='dt:7':
                assert '012345' not in out[-1].text and 'code:7' in str(out)
                assert out[-1].reply_markup.inline_keyboard[0][0].copy_text.text=='012345'
            else:assert out[-1].show_alert and '012345' in out[-1].text
    await m.close()
