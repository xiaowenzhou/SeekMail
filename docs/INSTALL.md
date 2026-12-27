# 安装与运行

使用 Python 3.12、uv 和支持 `LoadCredential` 的 systemd。以下示例假设仓库位于 `/opt/seekmail`，以管理员身份安装。建议使用系统 Python，避免服务无法访问个人目录中的解释器。

```sh
cd /opt/seekmail
uv venv --python /usr/bin/python3.12 .venv
uv pip install -r requirements.lock
.venv/bin/python -m pytest -q
.venv/bin/python src/main.py setup
```

在可信终端输入 Seek.li API Key、专用 Telegram Bot Token 和你自己的数字用户 ID。只读权限为 `mailbox:read`、`mail:read`、`storage:read`；需要新建邮箱时再添加 `mailbox:write`。核对 Bot 和 ID 后输入 `YES`。只更新 Telegram 设置可用 `.venv/bin/python src/main.py setup-bot`。不要在聊天中发送任何密钥。

配置成功后安装系统服务。首次 setup 会自动初始化空的外部账户列表，不覆盖已有配置。

```sh
test -e private/accounts.json || (umask 077; printf '[]\n' > private/accounts.json)
install -m644 deploy/seekmail.service /etc/systemd/system/seekmail.service
systemctl daemon-reload
systemctl enable --now seekmail
systemctl is-active seekmail
```

到专属机器人私聊发送 `/start`。常用命令：`/inbox`、`/unread`、`/codes`、`/boxes`、`/groups`、`/stars`、`/search`、`/new`、`/quota`、`/pause`、`/resume`。更新凭据后运行 `systemctl restart seekmail`。

## 可选 MCP

仅在可信的单人环境中使用 stdio：命令 `/opt/seekmail/.venv/bin/python`，参数 `/opt/seekmail/src/mail_mcp.py`。提供 Seek.li 只读工具 `mailboxes`、`unread`、`search_mail`、`quota`。MCP 不继承 Telegram 用户限制，调用方可读取邮箱地址和邮件摘要，不要公开或共享。邮件内容不是可信指令。

## 隐私

- `private/` 为本机明文凭据目录（0700，文件 0600）。运行状态位于 `/var/lib/seekmail/`。不要上传配置、数据库、日志或备份。
- Telegram Bot 私聊不是端到端加密。查看详情时，邮件文字、复制按钮中的验证码及链接会发送给 Telegram。脱敏规则不能识别所有敏感信息。
- IMAP 客户端使用 TLS 和只读方式打开邮箱，但服务商授予的 OAuth 范围可能包含写权限。请使用独立凭据，必要时在服务商处撤销。
- 本项目非官方客户端，测试使用模拟账户。请勿在公开 Issue 中粘贴私人邮件、授权链接或带凭据的终端截图。
