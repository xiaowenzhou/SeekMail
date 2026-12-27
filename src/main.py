import asyncio, os, sys, json, getpass, tempfile, logging, fcntl
from pathlib import Path
from core import Mail, MailError
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'private'

def config(bot=False,*,accounts=False):
    file=Path(os.getenv('CREDENTIALS_DIRECTORY') or DATA)/('accounts.json' if accounts else 'telegram.json' if bot else 'mail.json')
    if accounts and not file.exists():return []
    managed=(file.parent==Path('/run/credentials/seekmail.service') and not file.parent.is_symlink() and file.is_file() and file.stat().st_uid==0 and file.stat().st_mode&0o777==0o440 and os.access(file,os.R_OK))
    if file.is_symlink() or not file.is_file() or (file.stat().st_mode&0o077 and not managed):raise MailError('未配置或凭据权限异常，请运行 setup')
    return json.loads(file.read_text())

def save(name,values):
    DATA.mkdir(mode=0o700,exist_ok=True)
    if DATA.is_symlink() or DATA.stat().st_mode&0o077:raise MailError('private 必须是 0700 私有目录')
    with tempfile.NamedTemporaryFile('w',dir=DATA,delete=False) as f:json.dump(values,f)
    os.replace(f.name,DATA/name)

async def setup():
    if not sys.stdin.isatty():raise MailError('请通过个人 SSH 交互终端执行')
    key=getpass.getpass('新的只读 Seek.li API Key（输入不显示）：').strip()
    m=Mail(key)
    try:
        boxes=await m.boxes(); await m.unread(limit=1);await m.quota()
        print('只读连接成功，邮箱数量：',len(boxes))
    finally:await m.close()
    save('mail.json',{'key':key})
    if not (DATA/'accounts.json').exists():save('accounts.json',[])
    await setup_bot()

async def setup_bot():
    if not sys.stdin.isatty():raise MailError('请通过个人 SSH 交互终端执行')
    config()
    from aiogram import Bot
    token=getpass.getpass('专用 Bot Token（留空只配置 MCP）：').strip()
    if not token:
        print('未更改 Telegram 配置。');return
    raw=input('你的 Telegram 数字用户 ID：').strip()
    if not raw.isdecimal() or not 0<int(raw)<2**52:raise MailError('用户 ID 必须是正整数')
    owner=int(raw)
    async with Bot(token) as b:
        me=await b.get_me();print('连接到 @'+me.username)
        if (await b.get_webhook_info()).url:raise MailError('已有 Webhook，请新建专用 Bot')
    if input(f'确认仅允许用户 {owner} 使用，输入 YES 保存：').strip().upper()!='YES':
        raise MailError('未确认，Telegram 配置未保存。')
    save('telegram.json',dict(token=token,owner=owner))
    if config(True)!=dict(token=token,owner=owner):raise MailError('配置验证失败')
    print('Telegram 配置已保存并验证。')

async def serve():
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from bot import make_dispatcher,keys,btn
    from notify import Store,sync
    state=Path(os.getenv('STATE_DIRECTORY') or DATA)
    cfg=config(True);owner=cfg['owner']
    if type(owner)!=int or owner<=0:raise MailError('无效的用户 ID')
    lock=(state/'bot.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    from hub import Hub
    m=Hub(Mail(config()['key']),config(accounts=True));store=Store(state/'state.sqlite')
    async with Bot(cfg['token'],default=DefaultBotProperties(protect_content=True,link_preview_is_disabled=True)) as b:
        dp=make_dispatcher(owner,m,store)
        org=dp['organizer']
        async def send(text):await b.send_message(owner,text,protect_content=True,reply_markup=keys([btn('查看未读','unread:0'),btn('验证中心','codes')]))
        async def poll():
            delay=30
            while True:
                try:
                    await sync(m,store,send);delay=5 if org.waiting() else 30
                except Exception as e:
                    org.fast_until=0;org.wake.clear();delay=max(30,delay)
                    delay=min(900,delay*2);print('sync:',type(e).__name__,'retry',delay,file=sys.stderr,flush=True)
                try:await asyncio.wait_for(org.wake.wait(),delay)
                except asyncio.TimeoutError:pass
                org.wake.clear()
        task=asyncio.create_task(poll())
        try:await dp.start_polling(b,close_bot_session=False,handle_as_tasks=False)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True);store.close();await m.close();lock.close()

if __name__=='__main__':
    os.umask(0o077);logging.disable(logging.CRITICAL)
    try:
        if sys.argv[1:]==['setup']:asyncio.run(setup())
        elif sys.argv[1:]==['setup-bot']:asyncio.run(setup_bot())
        elif sys.argv[1:]==['bot']:asyncio.run(serve())
        else:raise SystemExit('用法：src/main.py setup | setup-bot | bot')
    except MailError as e:raise SystemExit(str(e)) from None
    except Exception as e:raise SystemExit('启动或验证失败：'+type(e).__name__) from None
