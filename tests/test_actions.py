from actions import links,buttons

def test_html_link():
    x={'bodyHtml':'<a href="https://example.org/about">about</a><a href="https://auth.example.org/v?a=1&amp;b=2">验证</a>', 'bodyText':'https://auth.example.org/v?a=1&b=2'}
    urls=links(x);assert len(urls)==2 and urls[0]=='https://auth.example.org/v?a=1&b=2'
    rows=buttons(5,'010234',urls);assert rows[1][0].url==rows[2][0].copy_text.text==urls[0]

def test_reject():
    assert not links({'bodyText':'https://a@example.org/confirm https://127.0.0.1/ https://a.example/unsubscribe http://a.com/'})

def test_limit():
    url='https://example.org/verify?key=';url+='a'*(256-len(url))
    rows=buttons(8,None,[url,url+'x']);assert rows[2][0].copy_text.text==url and rows[4][0].callback_data=='long:8:1' and rows[3][0].url==url+'x'
