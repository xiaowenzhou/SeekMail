# 可选 IMAP 账户

仅在自己的可信交互终端操作，使用有权管理 `/opt/seekmail/private` 的账户，先 `cd /opt/seekmail`。不要通过聊天、命令参数、录屏或日志传递密码、令牌、授权链接或设备码。不要使用他人发来的设备码。只接入自己有权访问的邮箱。

- **应用专用密码**：运行 `.venv/bin/python src/hub_auth.py add`，输入完整邮箱地址、从邮箱服务商核对过的 IMAP TLS 主机名（993，不含协议和端口），再输入专用密码或授权码（隐藏输入）。不要输入网页登录密码。先在邮箱设置中开启 IMAP。若服务商禁用密码登录，请使用支持的 OAuth 方式。
- **Gmail**：在 Google Cloud 配置 OAuth 同意屏幕、Gmail API 和 `https://mail.google.com/` 范围；测试应用需添加本人为测试用户。创建 **Desktop app** 客户端，而非 Web 客户端。在浏览器所在电脑执行 `ssh -o ExitOnForwardFailure=yes -L 127.0.0.1:8765:127.0.0.1:8765 用户@服务器`。在这个 SSH 会话中进入上述目录，运行 `.venv/bin/python src/hub_auth.py gmail`，输入邮箱、客户端 ID 和客户端密钥。用这台电脑的浏览器打开终端显示的 Google 链接，选择对应邮箱并同意。五分钟内通过 SSH 隧道自动回调，无需复制授权码，不要开放公网端口。若本机直接运行则无需隧道。外部应用处于测试状态时刷新令牌通常七天后失效。
- **Outlook / Microsoft 365**：在 Microsoft Entra 注册支持相应账户类型的应用（使用 `/common`，建议多租户及个人 Microsoft 账户），开启允许公共客户端流，配置 Office 365 Exchange Online 委托权限 `IMAP.AccessAsUser.All` 及 `offline_access`，不是 Graph `Mail.Read`。运行 `.venv/bin/python src/hub_auth.py outlook`，输入邮箱、应用程序（客户端）ID；无需客户端密钥。在自己的浏览器打开 `https://microsoft.com/devicelogin`，输入本次终端显示的短码并核对应用和账户。租户策略可能要求管理员同意、启用 IMAP 或禁止设备流。

以终端验证结果为准。OAuth 邮件权限范围可能包含写入能力，并非提供商层面的只读授权。验证成功后才通过 `main.save` 原子保存到 `private/accounts.json`（目录 0700、文件 0600，明文敏感数据）。新账户按最大 ID 加一；地址相同需输入 `REPLACE` 才会换凭据并保留 ID。不要同时手工编辑。更新后由管理员按现有服务流程重新加载凭据；使用 systemd LoadCredential 时需重启服务以获取新快照。

服务只读凭据。访问令牌只缓存在进程内；验证期间收到的新刷新令牌随账户保存，运行期间的轮换只在当前进程内生效，不回写。若旧令牌被撤销、过期或因轮换失效，其他进程或重启后可能无法刷新。请在终端重新运行对应命令，用相同地址更新并重新加载服务。替换本地凭据不会撤销旧授权；如有泄露，请在提供商处撤销。
