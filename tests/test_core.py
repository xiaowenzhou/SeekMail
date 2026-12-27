import httpx,pytest,asyncio,sys,os
from core import Mail,MailError,safe
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from pathlib import Path
pytestmark=pytest.mark.asyncio
async def test_routes():
    reqs=[]
    def mock(r):
        assert r.url.host=='seek.li' and r.method=='GET' and r.headers['Authorization']=='Bearer test'
        reqs.append(r);p=r.url.path.removeprefix('/openapi/v1/');row=dict(id=8,bodyText='private',subject='OTP ABCxyz',verificationCode='ABCxyz')
        return httpx.Response(200,json={'data':{'storage':{},'mailboxes':{}} if p=='quotas' else row if p=='mails/8' else [row],'page':{'nextCursor':'next','hasMore':True},'pagination':{'total':1}})
    m=Mail('test',httpx.MockTransport(mock));assert (await m.boxes())[0]['id']==8
    r,c=await m.unread(3,'start');assert c=='next' and 'ABCxyz' not in str(r) and reqs[-1].url.params['after_id']=='3'
    rows,n=await m.inbox('tag',5);assert n==1 and 'private' not in str(rows) and reqs[-1].url.params['mailbox_id']=='5'
    assert 'private' not in str(await m.detail(8));assert 'storage' in await m.quota()
    with pytest.raises(MailError):await m.detail(-1)
    await m.close()
@pytest.mark.parametrize('status',[302,401,403,429,503,200])
async def test_fail_closed(status):
    requests=[]
    def mock(r):
        requests.append(r);return httpx.Response(status,headers={'Location':'https://example.org'},text='secret')
    m=Mail('test',httpx.MockTransport(mock))
    with pytest.raises(MailError) as e:await m.unread()
    assert 'secret' not in str(e.value)
    if status==429:
        with pytest.raises(MailError):await m.boxes()
    assert len(requests)==1;await m.close()
async def test_mask():
    for x in ['123456','765 321','https://example.com/reset','OTP: B95MY','sk_live_TEST']:
        assert x not in safe(x)
async def test_stdio(tmp_path):
    import shutil
    tmp_path=tmp_path/'src';tmp_path.mkdir()
    for f in ['main.py','core.py','mail_mcp.py']:shutil.copy(Path(__file__).resolve().parents[1]/'src'/f,tmp_path/f)
    async with asyncio.timeout(30),stdio_client(StdioServerParameters(command=sys.executable,args=[str(tmp_path/'mail_mcp.py')])) as (r,w):
        async with ClientSession(r,w) as s:
            await s.initialize();assert {x.name for x in (await s.list_tools()).tools}=={'quota','unread','mailboxes','search_mail'}
            v=await s.call_tool('quota',{});assert '未配置' in str(v)
