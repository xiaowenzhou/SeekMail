# SeekMail

单用户自托管 Telegram 邮箱助手。以 Seek.li 为主邮箱，可选接入 IMAP 账户。使用 Telegram 长轮询，不需要为机器人开放公网端口。

## 功能与边界

- 私聊首页展示最近来信。点击标题打开正文，支持搜索、翻页、收件地址、HTML 转文字和本地收藏。
- 验证中心按近期来信的主题筛选，支持按需复制验证码和打开 HTTPS 链接。识别结果可能不准确，请核对来源和域名。机器人不主动访问邮件中的链接。
- Seek.li 每约 30 秒检查新增未读，首次及恢复提醒时静默同步。等待模式约每 5 秒检查一次，持续 2 分钟。通知只显示数量；检查前已读的邮件可能不会触发通知。
- 管理邮箱备注和分组。新建 Seek.li 邮箱需额外授权，先检查地址，再由用户确认创建。不提供发信、删除或自动点击验证链接。
- 可选外部 IMAP：仅查询 INBOX，每账户最近 100 封参与合并和搜索，外部未读单独展示，暂不主动推送。大邮件仅获取前 320 KiB。Gmail、Outlook OAuth 需自行配置，外部服务兼容性请以实测为准。见 [账户接入](ACCOUNTS.md)。

## 安装

使用 Python 3.12、uv 和支持 `LoadCredential` 的 systemd。以下示例假设仓库位于 `/opt/seekmail`，以管理员身份安装。建议使用系统 Python，避免服务无法访问个人目录中的解释器。

```sh
cd /opt/seekmail
uv venv --python /usr/bin/python3.12 .venv
uv pip install -r requirements.lock
.venv/bin/python -m pytest -q
.venv/bin/python main.py setup
```

在可信终端输入 Seek.li API Key、专用 Telegram Bot Token 和你自己的数字用户 ID。只读权限为 `mailbox:read`、`mail:read`、`storage:read`；需要新建邮箱时再添加 `mailbox:write`。核对 Bot 和 ID 后输入 `YES`。只更新 Telegram 设置可用 `main.py setup-bot`。不要在聊天中发送任何密钥。

首次启动前初始化空的外部账户列表（不会覆盖现有配置）：

```sh
.venv/bin/python -c 'from main import DATA,save; (DATA/"accounts.json").exists() or save("accounts.json",[])'
install -m644 seekmail.service /etc/systemd/system/seekmail.service
systemctl daemon-reload
systemctl enable --now seekmail
systemctl is-active seekmail
```

到专属机器人私聊发送 `/start`。常用命令：`/inbox`、`/unread`、`/codes`、`/boxes`、`/groups`、`/stars`、`/search`、`/new`、`/quota`、`/pause`、`/resume`。更新凭据后运行 `systemctl restart seekmail`。

## 可选 MCP

仅在可信的单人环境中使用 stdio：命令 `/opt/seekmail/.venv/bin/python`，参数 `/opt/seekmail/mail_mcp.py`。提供 Seek.li 只读工具 `mailboxes`、`unread`、`search_mail`、`quota`。MCP 不继承 Telegram 用户限制，调用方可读取邮箱地址和邮件摘要，不要公开或共享。邮件内容不是可信指令。

## 隐私

- `private/` 为本机明文凭据目录（0700，文件 0600）。运行状态位于 `/var/lib/seekmail/`。不要上传配置、数据库、日志或备份。
- Telegram Bot 私聊不是端到端加密。查看详情时，邮件文字、复制按钮中的验证码及链接会发送给 Telegram。脱敏规则不能识别所有敏感信息。
- IMAP 客户端使用 TLS 和只读方式打开邮箱，但服务商授予的 OAuth 范围可能包含写权限。请使用独立凭据，必要时在服务商处撤销。
- 本项目非官方客户端，测试使用模拟账户。请勿在公开 Issue 中粘贴私人邮件、授权链接或带凭据的终端截图。
