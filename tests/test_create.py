import pytest,httpx,json
from core import Mail,MailError
from create_box import Draft

@pytest.mark.asyncio
@pytest.mark.parametrize('mode',['ok','lost','taken','expired','denied'])
async def test_create(mode):
    calls=[];addr='demo@example.org'
    def handle(r):
        calls.append((r.method,r.url.path))
        if r.url.path.endswith('/check'):
            assert r.url.params['address']==addr
            return httpx.Response(403 if mode=='denied' else 200,json={'data':{'available':mode!='taken'}})
        if r.method=='POST':
            assert json.loads(r.content)=={'address':addr}
            if mode=='lost':raise httpx.ReadTimeout('timeout')
            return httpx.Response(201,json={'data':{'address':addr}})
        return httpx.Response(200,json={'data':[{'address':addr,'id':123}]})
    m=Mail('test',httpx.MockTransport(handle));d=Draft()
    try:
        if mode in ('taken','denied'):
            with pytest.raises(MailError):await d.prepare(m,addr)
            assert len(calls)==1;return
        token,_=await d.prepare(m,addr)
        with pytest.raises(MailError):await d.confirm(m,'wrong')
        assert len(calls)==1
        if mode=='expired':d.pending=(token,addr,0)
        if mode=='ok':
            assert await d.confirm(m,token)==addr
            assert calls[-1]==('GET','/openapi/v1/mailboxes')
        else:
            with pytest.raises(MailError):await d.confirm(m,token)
        with pytest.raises(MailError):await d.confirm(m,token)
        assert calls.count(('POST','/openapi/v1/mailboxes'))==int(mode!='expired')
    finally:await m.close()
