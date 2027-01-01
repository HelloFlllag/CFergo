# CFergo MCP Docker 镜像与 Web 管理后台

镜像默认同时启动两个服务：

| 端口 | 服务 | 说明 |
| --- | --- | --- |
| `8000` | MCP（streamable-http） | 接口 `http://<主机>:8000/mcp`，默认开启 Bearer 鉴权 |
| `8080` | Web 管理后台 | 密码登录，管理 MCP 接口（工具组）与 API 密钥、账号设置（头像 / 密码）、调用轨迹 |

配置与数据持久化在容器内 `/data`（配置文件 `/data/CFergo/config.json`）。

## 界面截图

界面按 Apple HIG 风格设计，跟随系统自动切换浅色 / 深色外观；窄屏下侧边栏转为底部标签栏。

| 登录页 | 概览（浅色） |
| --- | --- |
| ![登录页](../docs/screenshots/webui-login.png) | ![概览](../docs/screenshots/webui-dashboard.png) |

| 概览（深色） |
| --- |
| ![概览（深色）](../docs/screenshots/webui-dashboard-dark.png) |

| API 密钥 | MCP 接口 |
| --- | --- |
| ![API 密钥](../docs/screenshots/webui-keys.png) | ![MCP 接口](../docs/screenshots/webui-tools.png) |

## 快速开始

```bash
# 方式一：拉取已发布镜像
docker pull ghcr.io/helloflllag/cfergo-mcp:latest
docker run -d --name cfergo-mcp -p 8000:8000 -p 8080:8080 \
  -v cfergo-data:/data --restart unless-stopped ghcr.io/helloflllag/cfergo-mcp:latest

# 方式二：docker compose
docker compose up -d --build

# 方式三：手动构建并运行
docker build -f docker/Dockerfile -t cfergo-mcp:latest .
docker run -d --name cfergo-mcp -p 8000:8000 -p 8080:8080 \
  -v cfergo-data:/data --restart unless-stopped cfergo-mcp:latest

# 查看初始密码（首次启动会打印管理员密码与初始 MCP 密钥）
docker logs cfergo-mcp
```

首次启动日志示例：

```
[CFergo-WebUI] CFergo Web 管理后台已启动（首次启动，生成随机管理员密码）
[CFergo-WebUI]   地址     : http://<本机IP>:8080/
[CFergo-WebUI]   用户名   : admin
[CFergo-WebUI]   初始密码 : <随机密码>
```

> 初始密码只在首次生成时输出到容器日志。登录后点击头像即可打开账号设置弹窗修改密码；
> 修改后旧会话全部失效，配置中只保存 PBKDF2-SHA256 摘要与盐，不保存明文。
> 忘记密码时：设置 `CFERGO_UI_PASSWORD` 重启容器（会按该值重置），
> 或删除 `/data/CFergo/config.json` 后重启（会重新生成密码与 MCP 密钥）。

国内网络构建可替换基础镜像与 PyPI 源：

```bash
docker build -f docker/Dockerfile \
  --build-arg PYTHON_IMAGE=docker.1ms.run/library/python:3.12-slim \
  --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
  -t cfergo-mcp:latest .
```

compose 方式可通过环境变量覆盖：`PYTHON_IMAGE=... PIP_INDEX_URL=... docker compose up -d --build`。

## Web 管理后台

访问 `http://<主机>:8080/`，使用 `admin` + 容器日志中的初始密码登录。

- **概览**：MCP 运行状态、接口地址、健康信息、重启 MCP 服务。
- **API 密钥**：查看 / 自动生成 / 自定义 / 删除密钥池；至少保留一把密钥；
  变更后 MCP 子进程自动重启，新密钥立即生效、被删密钥立即失效。
- **游客 / 临时密钥**：「API 密钥」页同时提供管理员约束策略（是否允许游客自助生成、
  允许的工具组 / op 或一次性全部 `*`、最短 / 默认 / 最长有效期、默认 / 最大调用次数、
  同时有效密钥上限）与临时密钥列表 / 签发 / 撤销 / 恢复 / 重置次数 / 删除。
  游客可通过公开页面 `http://<主机>:8080/guest` 自助申请，页面按管理员策略限制
  可选范围、生效时间、过期时间与调用次数；临时密钥增删改与策略修改**立即生效**
  （无需重启 MCP 子进程），已签发密钥会同步受策略收紧约束。
- **MCP 接口**：按工具组勾选启用 / 禁用（对应 `mcp_server.disabled_groups`），
  `cn_help` 恒启用；保存后自动重启 MCP。
- **账号设置**：点击头像（窄屏为右上角头像）弹出居中表单：可自定义头像
  （PNG / JPG / WebP / GIF，自动裁剪为 256×256，存入 `webui.avatar`），
  或校验当前密码后修改管理员密码，修改后全部会话与「记住我」令牌失效。
- **调用轨迹**：对接 MCP 的 `GET /__traces` 只读端点，展示调用者汇总与调用明细
  （工具 / op / 参数摘要 / 成败 / 耗时），支持按 session_id、工具、op、结果筛选与自动刷新。

登录会话保存在服务端内存中，Cookie 为 `HttpOnly` + `SameSite=Lax`，
有效期 12 小时；登录页勾选「记住我 30 天」会额外签发 HS256 JWT Cookie
（`cfergo_ui_remember`，有效期 30 天，签名密钥持久化在 `webui.jwt_secret`），
登出或修改密码后失效；连续 5 次密码错误锁定该 IP 30 秒。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CFERGO_UI_HOST` | `0.0.0.0` | Web 管理后台监听地址 |
| `CFERGO_UI_PORT` | `8080` | Web 管理后台端口 |
| `CFERGO_UI_USER` | `admin` | 管理员用户名 |
| `CFERGO_UI_PASSWORD` | 空 | 指定管理员密码；设置后每次启动按该值重置（不设则首次随机生成并打印日志） |
| `CFERGO_MCP_HOST` | `0.0.0.0` | MCP 服务监听地址 |
| `CFERGO_MCP_PORT` | `8000` | MCP 服务端口 |
| `XDG_CONFIG_HOME` | `/data` | 配置目录（配置文件 `$XDG_CONFIG_HOME/CFergo/config.json`） |

## 验证 MCP

```bash
# 未带密钥应返回 401
curl -i http://<主机>:8000/__health

# 带密钥（在 Web 后台「API 密钥」页复制，或看首次启动日志）
curl -s http://<主机>:8000/__health \
  -H "Authorization: Bearer <密钥>"

# 游客自助：查看管理员约束范围并申请临时密钥
curl -s http://<主机>:8000/__guest/policy
curl -s -X POST http://<主机>:8000/__guest/keys \
  -H "Content-Type: application/json" \
  -d '{"name":"demo","allowed_tools":["cn_codec"],"ttl_seconds":600,"max_calls":10}'

# 用临时密钥调用 MCP；查询剩余次数 / 过期时间
curl -s http://<主机>:8000/__guest/me -H "Authorization: Bearer <临时密钥>"
```

临时密钥也可通过 Web 后台同源接口申请 / 管理（`http://<主机>:8080`）：

- 公开：`GET /api/guest/policy`、`POST /api/guest/keys`、`GET /api/guest/me`
  （与 MCP 端口的 `GET /__guest/policy`、`POST /__guest/keys`、`GET /__guest/me` 等价）；
- 需要管理员登录会话：`/keys` 页的策略表单与临时密钥签发 / 撤销 / 删除按钮；
- 管理员 Bearer 接口（MCP 端口）：`GET/POST /__admin/guest/keys`、
  `POST /__admin/guest/keys/{id}/revoke|reset|delete`、
  `GET/PUT /__admin/guest/policy`（临时密钥访问这些路由返回 403）。

配置持久化在 `/data/CFergo/config.json`：管理员固定密钥 `mcp_server.auth_tokens`
（全量权限、不限额）、管理员约束策略 `mcp_server.guest_policy`、
临时密钥记录 `mcp_server.guest_keys`（调用次数由 MCP 服务跨进程加锁写回）。

MCP 宿主（Cursor / Cherry Studio / 自研 Agent）选择 `streamable-http`，
URL 填 `http://<主机>:8000/mcp`，请求头加 `Authorization: Bearer <密钥>`。

## 实现说明

- 启动器：`docker/webui/server.py`。负责首次初始化配置、打印初始密码、
  以子进程方式拉起 `mcp/server.py --http --host 0.0.0.0 --port 8000`，
  MCP 日志直接继承容器 stdout/stderr；保存密钥或工具组后自动重启子进程。
- 镜像不安装 PySide6 / 桌面 GUI 依赖，仅安装 MCP 与后台所需包
  （见 `docker/requirements.txt`）。
- 健康检查：`GET /healthz` 返回 200 表示后台与 MCP 均已就绪。
- 本镜像按 CTF 工具用途设计，容器内以 root 运行且后台为 HTTP 明文传输；
  公网部署请在前方加 HTTPS 反向代理并限制来源 IP。
