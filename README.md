# SeekMail

在 Telegram 私聊里管理多个邮箱。直接点标题读信、发关键词搜索，收到验证邮件后可以一键复制验证码，不必在几个邮箱客户端之间切换。

**Python 3.12** · **aiogram 3** · **SQLite** · 单用户自托管 · 无需公网入站端口

[部署指南](docs/INSTALL.md) · [接入其他邮箱](docs/ACCOUNTS.md) · [MCP 配置](docs/INSTALL.md#可选-mcp) · [隐私说明](docs/INSTALL.md#隐私)

## 界面预览

| 最近来信 | 查看邮件与复制验证码 | 管理邮箱 |
| :---: | :---: | :---: |
| [![最近来信](docs/screenshots/home.png)](docs/screenshots/home.png) | [![邮件详情](docs/screenshots/detail.png)](docs/screenshots/detail.png) | [![我的邮箱](docs/screenshots/boxes.png)](docs/screenshots/boxes.png) |

<sub>点击查看大图。截图来自使用示例数据运行的本地界面预览，消息和按钮由机器人生成，非 Telegram 客户端实拍。</sub>

## 日常使用

| 想做什么 | 怎么操作 |
| --- | --- |
| 快速读信 | `/start` 显示最近三封来信，点击标题阅读，支持切换上一封、下一封。 |
| 等验证码 | `/codes` 筛选近期验证邮件。等待模式下约每 5 秒检查一次 Seek.li，两分钟后恢复。 |
| 找邮件 | 私聊发送关键词搜索，或用 `/stars` 找回本地收藏。 |
| 整理邮箱 | `/boxes` 查找、复制地址，按用途添加备注和分组。 |
| 新建地址 | `/new` 选择 Seek.li 域名，自定义或随机生成前缀，检查可用性后再确认。 |
| 控制提醒 | `/pause` 暂停，`/resume` 恢复。只推送新增未读数量，首次同步不补发。 |

## 快速开始

使用 Linux、Python 3.12 和 [uv](https://docs.astral.sh/uv/)。准备一个专用 Telegram Bot、自己的数字用户 ID 以及 Seek.li API Key。

```bash
git clone https://github.com/xiaowenzhou/SeekMail.git
cd SeekMail
uv venv --python 3.12 .venv
uv pip install -r requirements.lock
.venv/bin/python src/main.py setup
.venv/bin/python src/main.py bot
```

只读模式需要 `mailbox:read`、`mail:read`、`storage:read`。仅在需要创建邮箱时增加 `mailbox:write`。在终端输入凭据，不要发送给机器人。长期运行请按 [systemd 部署指南](docs/INSTALL.md) 配置，不要同时运行两个实例。

> **升级提示**：旧版根目录的 Python 入口已移至 `src/`，服务文件移至 `deploy/`。请保留根目录下的 `private/`，更新 systemd 和 MCP 启动路径。若旧配置缺少 `private/accounts.json`，先初始化空列表再启动服务。

## 账户与隐私

- **Seek.li** 是主账户。默认约每 30 秒检查新增未读；检查前已读的邮件可能不会触发提醒。
- **外部 IMAP** 为可选只读接入，可使用应用专用密码或配置 Gmail、Outlook OAuth。仅合并每个 INBOX 最近 100 封邮件，正文读取上限 320 KiB，外部未读单独展示，暂不主动推送。兼容性以账户实测为准。
- **Telegram Bot 私聊不是端到端加密**。查看邮件时，正文、验证码复制按钮和链接会发送给 Telegram。点击前请核对域名。不要公开 `private/`、数据库、备份或真实邮件截图。

## 目录结构

```text
SeekMail/
├── src/                  # 机器人、邮件接口、通知与 MCP
├── tests/                # 离线测试，使用模拟账户
├── deploy/               # systemd 服务文件
├── docs/                 # 部署、授权指南与截图
├── pytest.ini            # 测试配置
└── requirements.lock     # 固定版本依赖
```

运行测试：`.venv/bin/python -m pytest -q`。无需配置真实邮箱或 Telegram 凭据。
