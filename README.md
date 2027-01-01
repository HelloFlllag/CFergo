# CFergo

> 代码仓库：[https://github.com/HelloFlllag/CFergo](https://github.com/HelloFlllag/CFergo)
>
> 项目主页：[https://bots.lvlv.asia](https://bots.lvlv.asia)

Hello World CTF 编解码 / 密码学工具箱 —— 把比赛中高频用到的编解码、哈希、国密、进制转换、
字符串处理、古典密码、JWT、图片隐写、压缩包分析、Web 信息收集、局域网传输等
**65 个工具**（含快捷访问、待办、MCP 服务等辅助入口）收进一个桌面程序，开箱即用、
无需联网（仅 OCR / Web / 大模型类工具需要网络）。

除桌面 GUI 外，还提供 **CLI 调度入口**、**MCP streamable-http 服务（17 个工具组 / 291 个 op）**
与 **Docker 容器 + Web 管理后台**：同一套 `lib` 纯函数在 GUI / CLI / MCP 之间复用。

---

## 一、功能概览

主窗口采用「左侧导航 + 右侧内容区」布局，侧边栏只保留**三个工具入口**
（密码学 / Web 安全 / Misc）以及独立的快捷访问、Payload、MCP 服务、关于、设置；
具体工具在入口内用顶部 chips 切换（chips 自动换行），不再一个工具占一条导航。

| 入口 | 说明 |
| --- | --- |
| **首页** | 功能统计卡、全部工具网格（按细分分类）、最近操作与快捷入口；点卡片自动跳到所属入口并选中该工具 |
| **密码学** | 密码 Fuzz、编解码（Base / ROT）、哈希（含 MD5 / SHA1 / SHA256 爆破与长度扩展）、国密（SM2 / SM3 / SM4）、进制互转、字符串工具、字符加解密、JWT 工具、RSA 攻击 |
| **Web 安全** | Web Fuzz、JSFinder、指纹探测、DNS / 子域名 / 历史收录、参数爆破、主机探针、源码泄露、目录扫描、端口爆破、MySQL 弱口令审计、多地 Ping、微信凭证校验、SSTI 子类枚举、SQL 注入 Payload、攻击面测绘、漏洞扫描编排器、WAF 识别、OSS 桶探测、弱口令检测 |
| **Misc** | 工具箱（图片 / 压缩包 / 文件 Hex / 时间戳 / 文件哈希 / 思维导图 / Markdown 编辑）、番茄时钟、待办、局域网传输 |
| **Payload** | Java / PHP / Python payload 的存储、编译与运行，SQLite 记录历史 |
| **MCP 服务** | 管理 CFergo MCP HTTP 服务：启动 / 停止 / 重启、状态检测、实时日志、活跃连接、调用轨迹与鉴权密钥池 |
| **快捷访问** | 链接收藏夹：自定义分组、图标 + 标题网格、自动抓取网站 favicon，点击用系统默认浏览器打开 |
| **关于 / 设置** | 版本更新、代理池（Web 工具代理池）、大模型配置（OpenAI 兼容）、外观与主题 |

**项目截图**

**首页（深色主题）**

![首页（深色）](docs/screenshots/home-dark.png)

| Web 工具（深色） | Web 工具（浅色） |
| --- | --- |
| ![Web 工具（深色）](docs/screenshots/web-tools-dark.png) | ![Web 工具（浅色）](docs/screenshots/web-tools-light.png) |

| 工具箱（深色） | 工具箱（浅色） |
| --- | --- |
| ![工具箱（深色）](docs/screenshots/misc-tools-dark.png) | ![工具箱（浅色）](docs/screenshots/misc-tools-light.png) |

**Docker 容器与 Web 管理后台（v1.1.0+）**

容器默认开启 MCP HTTP 服务与 Web 管理后台，可在浏览器中管理 MCP 接口、API 密钥、
管理员密码、自定义头像，并查看 MCP 调用轨迹。
界面按 Apple 人机界面指南（HIG）风格设计，随系统自动切换浅色 / 深色外观。

| 登录页 | 概览（浅色） |
| --- | --- |
| ![Web 管理后台登录页](docs/screenshots/webui-login.png) | ![Web 管理后台概览](docs/screenshots/webui-dashboard.png) |

| 概览（深色） | API 密钥 |
| --- | --- |
| ![Web 管理后台概览（深色）](docs/screenshots/webui-dashboard-dark.png) | ![API 密钥管理](docs/screenshots/webui-keys.png) |

| MCP 接口 |
| --- |
| ![MCP 接口管理](docs/screenshots/webui-tools.png) |

### 工具清单（已实现 65 个工具）

按侧边栏入口与分类统计：

| 入口 | 分类 | 数量 | 工具 |
| --- | --- | --- | --- |
| 密码学 | Fuzz | 1 | 密码 Fuzz |
| 密码学 | 编解码 | 3 | ROT13、ROT47、baseX 工具 |
| 密码学 | 哈希 | 5 | 哈希工具、MD5 爆破、SHA1 爆破、SHA256 爆破、哈希长度扩展攻击 |
| 密码学 | 国密 | 1 | 国密工具（SM2 / SM3 / SM4） |
| 密码学 | 进制互转 | 1 | 进制互转（2 / 8 / 10 / 16） |
| 密码学 | 字符串工具 | 15 | URL 编码、ASCII 转换、实体编码、esolang、大小写转换、文本字数统计、文本对比器、文本去重排序、去重统计、JSON 工具、SQL 格式化、字符串逆序、字符串重复、Leet 变换、小写转大写 |
| 密码学 | 字符加解密 | 3 | 凯撒密码、猪圈密码、摩斯密码 |
| 密码学 | JWT | 1 | JWT 工具（解析 / 校验 / 创建 / 修改重签） |
| 密码学 | RSA 攻击 | 1 | RSA 攻击（分解 / 私钥恢复 / 共模、低指数、Wiener、广播等） |
| Web 安全 | Web 信息收集 | 21 | Web Fuzz、JSFinder、指纹探测、DNS 解析、域名解析历史、字典子域名爆破、参数爆破、主机探针、源码泄露、目录扫描、端口爆破、MySQL 弱口令审计、多地 Ping、微信凭证校验、SSTI 子类枚举、SQL 注入 Payload、攻击面测绘、漏洞扫描编排器、WAF 识别、OSS 桶探测、弱口令检测 |
| Misc | 工具箱 | 7 | 图片工具、压缩包工具、文件 Hex 互转、时间戳转换、文件哈希分析、思维导图、Markdown 编辑 |
| Misc | 效率工具 | 2 | 番茄时钟、待办 |
| Misc | 局域网传输 | 1 | 局域网传输 |
| Payload | Payload | 1 | Payload 管理器 |
| MCP 服务 | MCP 服务 | 1 | MCP 服务管理 |
| 快捷访问 | 快捷访问 | 1 | 快捷访问 |

### 密码学工具明细

| 工具 | 说明 |
| --- | --- |
| **密码 Fuzz** | 输入密文 + 已知 key + 偏移量，一次跑完全部可解密算法，按可读性从高到低排序 |
| **ROT13 / ROT47** | 英文字母 13 位循环移位 / ASCII 33~126 可见字符 47 位循环移位，加解密同一套逻辑 |
| **baseX 工具** | 11 个子标签：Base64 / URLSafe / Base32 / Base16 / Base58 / Base62 / Base85（b85 / a85）/ Base91 / Base92 / UUencode / XXencode |
| **哈希工具** | MD5 / SHA1 / SHA256 / SHA512 / SHA3-256 标签页切换，输出十六进制小写摘要 |
| **MD5 / SHA1 / SHA256 爆破** | 排列枚举（长度范围 + 字符集）与字典爆破，支持前后缀预测，多进程枚举 + 多线程验证，可随时停止 |
| **哈希长度扩展攻击** | md5 / sha1 / sha256 的 `H(secret‖data)` MAC 伪造（纯 Python 实现） |
| **国密工具** | SM3 摘要（文本 / 十六进制）、SM4（ECB / CBC + PKCS7 + 随机密钥）、SM2（密钥对生成、加解密 C1C3C2 / C1C2C3、签名验签），纯 Python 实现，无第三方依赖 |
| **进制互转** | 2 / 8 / 10 / 16 两两互转；容错首尾空白、数字内部空格 / 下划线 / 冒号 / 连字符、正负号、与所选源进制一致时才剥离的 `0b` / `0o` / `0x` 前缀 |
| **URL 编码工具** | URL 编码 / URL 全编码（含英文）/ URL 解码，标签页切换 |
| **ASCII 转换工具** | 字符串转 ASCII（十进制码点）/ ASCII 转字符串（十进制 / 0x），标签页切换 |
| **实体编码工具** | HTML 实体 / Unicode 转义 / Quoted-printable / GBK·UTF-16 互转（均可编码 / 解码） |
| **esolang 工具** | Brainfuck / Ook! / jother 执行器 + JSFuck 编码 / 解码 |
| **文本工具** | 大写转小写、小写转大写、文本字数统计、文本对比器（红 / 绿 / 黄语义高亮、相似度）、文本去重排序（行 / 词 / 字符粒度，保持原序或升序 / 降序）、去重统计、字符串逆序、字符串重复、Leet 变换 |
| **JSON 工具** | 解析 / 格式化（2 / 4 空格）/ 压缩 / 结构报告（根类型、深度、重复键、访问路径）/ 键值行编辑构建器 |
| **SQL 格式化** | SQL 语句格式化 / 压缩：关键字大写、子句换行、括号对齐，字符串 / 注释整体保留 |
| **凯撒 / 猪圈 / 摩斯密码** | 凯撒位移 0~25；猪圈符号表 U+2340~U+2359；摩斯电码字母 / 数字 / 常用标点，解码兼容 `\|` 与 Unicode 圆点 / 长横线 |
| **JWT 工具** | 解析 / 校验、创建、修改重签；支持 HS256/384/512、RS256/384/512、ES256/384/512 与 `none`；ECDSA 自动完成 DER ↔ 裸 `R‖S` 转换 |
| **RSA 攻击** | 大整数分解（试除 / Fermat / Pollard rho / p-1）、由 ed 恢复 pq、共模攻击、低指数攻击、Wiener、Håstad 广播、基础大数运算 |

#### 密码 Fuzz 约定（新增工具必须遵守）

Fuzz 的目标列表**不是写死的**，而是从注册表里自动推导：

| 工具形态 | 要做什么 |
| --- | --- |
| 双向工具（有 `dec`，加解密互逆） | **什么都不用做**，`ToolSpec.fuzz_participates` 会自动把它算进去 |
| 单向解码器（只有 `enc` 语义，如 URL 解码） | 传 `fuzz=fuzz_decoder(函数)` 显式声明 |
| 参数复杂、需要自定义遍历 | 传 `fuzz=自定义函数(ctx) -> [(标签, 输出), ...]` |
| 明确不该参与（如 Fuzz 入口本身、哈希这类不可逆算法） | 传 `fuzzable=False` |

约定落在 `lib/cipher_fuzz.py`（`FuzzContext` / `fuzz_decoder` / `run`）与
`app/registry.py`（`ToolSpec.fuzz` / `fuzzable` / `fuzz_targets()`）里。

### Web 安全工具明细

| 工具 | 说明 |
| --- | --- |
| **Web Fuzz** | 输入 URL 一次抓全：基本信息、安全响应头、页面内容、技术栈指纹、同页链接 / 脚本 / 邮箱 / 手机号 / IP / 子域名、robots.txt 与 sitemap.xml，可合并导出 txt |
| **JSFinder** | 抓取页面与全部 `<script>`，用 LinkFinder 正则提取同主域 URL 与子域名；支持深度模式（最多 50 个链接） |
| **指纹探测** | 兼容 observer_ward / FingerprintHub 的 YAML 指纹规则：关键词、正则、favicon（mmh3 + md5），支持版本提取与自定义规则目录 |
| **DNS 解析 / 域名解析历史 / 字典子域名爆破** | A / AAAA / CNAME 记录交叉校准；hackertarget 历史收录查询；字典逐个拼主域名做 DNS A 查询（速率限制 + 代理开关） |
| **参数爆破** | 自动发现 URL 接受的 HTTP 参数名（GET / POST / JSON / XML，整合 Arjun 引擎） |
| **主机探针** | CIDR 网段多线程 Web 主机发现（状态码 / Web 容器 / 标题 / 最终 URL），可选中止、导出 CSV |
| **源码泄露** | 域名自动检测 `/.git/`、`/.svn/`、`/.DS_Store` 与敏感文件清单（`.swp` / `.bak` / `.env` 等）并还原源码；未命中可转目录扫描 |
| **目录扫描** | 字典逐条探测隐藏路径：软 404 过滤、限速防 WAF、请求头可用 `dict/Contents/http_headers.json` 自定义 |
| **端口爆破** | 走代理池扫端口，封禁即换代理；内置端口字典（常见端口 178 条 / 1-1024 全量 1157 条 / 高危端口 79 条）、自定义字典、手动范围；含假代理否定测试 |
| **MySQL 弱口令审计** | 合规分流：内网 IP 完整弱口令爆破，公网 / 域名仅纯被动指纹；纯标准库手写协议，支持 `mysql_native_password` 与 `caching_sha2_password` |
| **多地 Ping** | 接口盒子（apihz.cn）免费 API 多节点 ICMP Ping：地区、解析 IP、延迟、线路、状态 |
| **微信凭证校验** | 校验公众号 AppID / AppSecret 是否有效，支持单组与批量 |
| **SSTI 子类枚举** | 遍历 `object.__subclasses__()` 检查 `__init__.__globals__` 中的 `os` / `system` / `popen` / `eval`，给出利用 payload |
| **SQL 注入 Payload** | 参考 sqlmap 生成逻辑：布尔 / 报错 / 时间盲注、UNION、堆叠 payload，多 DBMS 闭合边界 × tamper 绕过链 |
| **攻击面测绘** | 一键全链路编排：子域名 → 端口 → 指纹 → WAF → 目录 → 源码泄露 → 参数 → OSS 桶，逐步汇总成报告 |
| **漏洞扫描编排器** | 内置检测器（安全响应头等）+ Nuclei 模板兼容层统一编排，直接跑 Nuclei YAML 模板，输出统一 JSON / txt / Markdown 报告 |
| **WAF 识别** | 对比正常与攻击特征请求的差异，识别 Cloudflare / 宝塔 / 安全狗 / ModSecurity / D 盾 / 云锁 / 阿里云盾 / 创宇盾等，并给出绕过建议 |
| **OSS 桶探测** | 检测阿里云 OSS / 腾讯 COS / AWS S3 桶的公开读与可列举（ListBucket）越权，只做匿名只读探测 |
| **弱口令检测** | Redis / FTP 弱口令爆破 + SSH banner 指纹（内网爆破、公网仅指纹，合规授权） |

### Misc 工具明细

| 工具 | 说明 |
| --- | --- |
| **图片工具** | 添加可见水印（位置 / 字号 / RGBA / 字体 / 四角 / 平铺）、LSB 隐写嵌入与提取、图片 ↔ Base64、OCR 文字识别（OpenAI 兼容多模态接口） |
| **压缩包工具** | ZIP 伪加密识别修复、CRC32 碰撞（≤6 字节小文件枚举还原明文）、字典爆破（内置字典 + 0~N 位数字 + 自定义字典） |
| **文件 Hex 互转** | 文件 ↔ 十六进制互转，自定义分隔符 / 前缀，hex 编辑器风格三栏视图 |
| **时间戳转换** | 时间戳 ↔ 日期时间互转，秒 / 毫秒 / 微秒 / 纳秒自动识别，本地 / UTC 双时区 |
| **文件哈希分析** | 文件 MD5 / SHA1 / SHA256 / SHA512 / SHA3-256 / CRC32 一键计算，大文件流式读取 |
| **思维导图** | 输入 Mermaid 语法实时渲染思维导图，支持导出 SVG / PNG |
| **Markdown 编辑** | 编辑 Markdown 源码实时渲染，支持导出 HTML / PDF / Word |
| **番茄时钟 / 待办** | 专注 / 休息循环计时与系统通知；待办事项增删、分组、时间定义、完成状态、Markdown 内容 |
| **局域网传输** | 本机开 HTTP 共享，4 位数字密码进频道（连续输错 5 次锁定 5 分钟，会话 2 小时过期）；也能加入他人的频道互传文件 |
| **Payload 管理器** | Java / PHP / Python payload 的存储、编译与运行，自定义解释器位置，SQLite 记录历史 |
| **MCP 服务** | 管理 CFergo MCP HTTP 服务：启动 / 停止 / 重启、状态检测、实时日志、活跃连接、调用轨迹与鉴权密钥池 |
| **快捷访问** | 自定义链接分组，图标 + 标题网格，自动抓取网站 favicon，点击用系统浏览器打开 |

> 另有一套**全局代理池**（设置页「Web 工具代理池」）：从免费代理源拉取并验证代理，
> 启用后 Web Fuzz / JSFinder / 主机探针 / 源码泄露 / 目录爆破等 Web 工具的请求统一经代理转发，
> 使用前会自动检测代理是否可用，池空时回退直连。**新增 Web 工具必须遵守此约定**：
> 所有需要发 HTTP 请求的 Web 工具，都必须经 `lib.proxy_pool.make_session()`（或 `apply_proxy()`）
> 创建会话；内置浏览器是唯一例外（它走自己的 QtWebEngine 网络栈）。

### 工具风险分级

MCP 契约（`mcp/cfergo_mcp/contract.py`）为每个 op 标注风险等级，GUI 管理页与
`cn_help` 统一展示：

| 等级 | 含义 | 本项目处理 |
| --- | --- | --- |
| `safe` | 纯计算 | 可直接调用 |
| `read` | 只读文件 | 可直接调用，只读取 |
| `write` | 写文件 | 会在 `meta.risk` 中标注，注意输出路径 |
| `network` | 发起网络请求 | 走全局代理池（可用时），注意目标授权 |
| `intrusive` | 主动探测 / 爆破 | 仅限已授权目标 |
| `long` | 可能长时间运行 | 支持停止 / 取消，注意超时 |

---

## 二、环境要求

| 项目 | 版本 / 路径 |
| --- | --- |
| 操作系统 | Windows 10 / 11（桌面 GUI）；Linux 容器（MCP + Web 管理后台） |
| Python | 3.12（容器镜像 `python:3.12-slim`） |
| GUI 依赖 | `PySide6`、`PySide6-Fluent-Widgets`、`Pillow`、`requests`、`beautifulsoup4`、`cryptography` |
| MCP / Web 依赖 | `mcp>=1.27,<2`、`uvicorn`、`Starlette`（随 mcp 依赖）、`PyYAML`、`mmh3` |
| 可选组件 | 本地大模型（OpenAI 兼容接口 / Ollama，见设置 `llm` 节）、Nuclei 模板与外部二进制、第三方插件（sqlmap / OneForAll / trufflehog 等） |
| 打包 | `PyInstaller`（`CFergo.spec`，单文件 `dist/CFergo.exe`） |
| 开发 / 测试 | `requirements-dev.txt`（pytest、ruff、coverage、pre-commit） |

---

## 三、安装与运行

### 1. 安装依赖

```bash
pip install PySide6 PySide6-Fluent-Widgets Pillow requests beautifulsoup4 cryptography
```

### 2. 运行桌面 GUI

```bash
python main.py
```

### 3. 打包（可选）

```bash
pyinstaller CFergo.spec --noconfirm
```

产物为单文件 `dist/CFergo.exe`，图标与内置字典随包分发。

### 4. Docker 部署（MCP + Web 管理后台）

仓库提供容器镜像，默认同时启动 MCP HTTP 服务（`8000`）和 Web 管理后台（`8080`）。
镜像已发布到 GitHub Container Registry：`ghcr.io/helloflllag/cfergo-mcp:latest`
（版本标签 `1.1.0`）。

```bash
# 方式一：直接拉取已发布镜像
docker pull ghcr.io/helloflllag/cfergo-mcp:latest
docker run -d --name cfergo-mcp -p 8000:8000 -p 8080:8080 \
  -v cfergo-data:/data --restart unless-stopped ghcr.io/helloflllag/cfergo-mcp:latest

# 方式二：从源码构建
docker compose up -d --build
docker logs cfergo-mcp   # 首次启动日志中包含 Web 管理后台初始密码与 MCP 初始密钥
```

- **MCP 接口**：`http://<主机>:8000/mcp`（streamable-http，Bearer 鉴权），默认注册
  17 个工具组 / 291 个 op，支持 `cn_help` 发现与健康检查。
- **Web 后台**：`http://<主机>:8080/`，用户名 `admin`，初始密码随机生成并打印在容器日志中。
- **账号设置**：登录后点击左下角（窄屏为右上角）头像，弹出居中的账号表单：
  可自定义头像（PNG / JPG / WebP / GIF，自动裁剪为 256×256），或校验当前密码后修改
  管理员密码（修改后全部会话失效）；密码仅保存 PBKDF2-SHA256 摘要与随机盐，不保存明文。
- **记住我**：登录页勾选「记住我 30 天」后签发 HS256 JWT Cookie（HttpOnly +
  SameSite=Lax，30 天有效），登出或修改密码后立即失效。
- **调用轨迹**：Web 后台「调用轨迹」页对接 MCP 的 `GET /__traces`（Bearer 鉴权），
  展示调用者汇总与每次工具调用的参数摘要、成败、耗时，支持按 session / 工具 / op / 结果筛选。
- **API 密钥**：在后台查看 / 自动生成 / 自定义 / 删除密钥池，至少保留一把；
  变更后 MCP 子进程自动重启，新密钥立即生效、被删密钥立即失效。
- **MCP 接口管理**：按工具组勾选启用或禁用（对应 `mcp_server.disabled_groups`），
  `cn_help` 恒启用；保存后自动重启 MCP 生效。
- **持久化**：配置与密钥保存在容器 `/data` 卷（`/data/CFergo/config.json`）。
- **HTTP 请求器**：桌面 UI 已移除；底层 `lib.http_requester` 与 MCP 的 `cn_requester` 保留。
- 截图见上方「Docker 容器与 Web 管理后台」；详细说明、构建参数与安全注意事项见
  [docker/README.md](docker/README.md)。

### 5. 命令行调度入口（CLI）

除桌面 GUI 外，还提供 `cli.py` 命令行入口，可把 Web 类工具以命令行方式拉起来跑、
返回结果，用于脚本化、批量处理与 CI 集成（无需安装 PySide6）：

```bash
python cli.py list                          # 列出全部工具（标注 CLI 可用 / 仅 GUI）
python cli.py webfuzz https://example.com   # Web Fuzz（加 --robots 等开关）
python cli.py dns example.com               # DNS 解析
python cli.py fingerprint https://x.com     # 指纹探测
python cli.py portscan 1.2.3.4 --ports 1-1024
python cli.py ... --json                    # 输出结构化 JSON（供脚本 / Agent 消费）
python cli.py ... --config <path>           # 指定 config.json（默认用户数据目录）
```

CLI 与 GUI 共用同一套 `lib` 纯函数与全局代理池配置（`config.json`），行为一致。
每个子命令名与 GUI 工具 id 一一对应，可用 `python cli.py <子命令> --help` 查看参数。
当前已接入的 Web 工具：`webfuzz` / `jsfinder` / `fingerprint` / `dns` / `subdomain` /
`hostsearch` / `httpscan` / `dirscan` / `leakscan` / `paramfuzz` / `portscan` /
`ssti` / `wechat` / `ping`。

### 6. 配置与数据存储

| 内容 | 路径 |
| --- | --- |
| 配置文件 | `%APPDATA%\CFergo\config.json`（Windows）；Linux 容器内为 `/data/CFergo/config.json` |
| 输出目录 | 默认应用根目录下 `output/`（可在设置中自定义；Web 工具按类型分目录归档） |
| 图标缓存 | 配置目录（与 `config.json` 同级） |
| 内置字典 | `dict/`（Contents / Ports / fingerprints / 分词字典 / `rockyou.txt` 等） |
| Payload 历史 | SQLite（由 Payload 管理器维护） |

`config.json` 的常用节：

| 节 | 用途 |
| --- | --- |
| `mcp_server` | MCP 监听地址 / 端口、`auth_tokens` 管理员密钥池、`guest_policy` 游客策略、`guest_keys` 临时密钥、`disabled_groups` 禁用工具组 |
| `webui` | Web 管理后台管理员密码摘要（PBKDF2）、`jwt_secret`、自定义头像 `avatar` |
| `proxy_pool` | Web 工具代理池：优先协议、验证超时、缓存代理、免费代理源 |
| `llm` | OpenAI 兼容大模型服务：`base_url`、`api_key`、对话 / 嵌入 / OCR / 多模态模型、超时、自定义请求头 |
| `cipher_fuzz` / `md5_crash` / `watermark` / `zip_crack` / `lan_share` | 各工具默认参数 |
| `leak_scan` / `port_scan` / `mysql_brute` / `ping_probe` / `wechat_check` / `ssti_finder` / `web_fuzz` / `dns_tool` / `subdomain_brute` / `param_fuzz` / `dir_scan` | Web 工具默认参数（线程 / 超时 / 字典 / Header 等） |
| `payload_compiler` / `quick_access` / `todo` / `notifications` / `donate` | Payload 解释器、快捷访问链接、待办、通知与打赏配置 |

> 首次启动自动生成 `config.json`；配置写入后即时生效并持久化。

---

## 四、目录结构

```
CFergo/
├─ main.py                 # 桌面 GUI 入口
├─ cli.py                  # 命令行调度入口（无需 PySide6）
├─ mcp_server.py           # MCP 服务入口（stdio / streamable-http）
├─ app/                    # 桌面 GUI：主窗口、注册表、页面
│  ├─ registry.py          #   工具注册表（ToolSpec / 分类 / 参数 / Fuzz 约定）
│  ├─ store.py             #   配置读写（config.json 默认值与深合并）
│  └─ pages/               #   各工具页面（密码学 / Web / Misc / MCP 管理 …）
├─ lib/                    # 纯 Python 工具内核（GUI / CLI / MCP 共用）
│  ├─ *_codec.py           #   编解码 / 哈希 / 国密 / 字符类算法
│  ├─ rsa_attack.py        #   RSA 攻击
│  ├─ web_fuzz.py / jsfinder.py / fingerprint.py / leak_scan.py / dir_scan.py / port_scan.py …  # Web 工具
│  ├─ proxy_pool.py        #   全局代理池（make_session / apply_proxy）
│  ├─ http_requester.py    #   HTTP 请求器底层
│  └─ lan_share.py         #   局域网传输
├─ mcp/                    # MCP 服务端与契约
│  ├─ cfergo_mcp/          #   FastMCP 应用：ops 工具组、auth、call_tracker、session_tracker、envelope …
│  ├─ CONTRACT.md          #   MCP 契约文档（工具组 / op / 参数 / 风险）
│  ├─ README.md            #   MCP 使用说明
│  ├─ tests/               #   MCP 侧单元测试
│  └─ plugins/             #   第三方插件（sqlmap / OneForAll / trufflehog 等）
├─ docker/                 # Docker 镜像与 Web 管理后台
│  ├─ Dockerfile
│  ├─ requirements.txt
│  ├─ webui/server.py      #   Web 管理后台（Starlette）
│  ├─ webui/static/        #   admin.css / admin.js
│  └─ README.md
├─ dict/                   # 内置字典与指纹规则
├─ docs/                   # 截图与文档（screenshots / 说明）
├─ scripts/                # 版本校验、IndexNow 提交等脚本
├─ site/                   # 项目宣传页（bots.lvlv.asia）
├─ static/                 # 图标与静态资源
├─ tests/                  # 主项目单元测试
├─ requirements*.txt / pyproject.toml / version.json / version_info.txt
└─ CFergo.spec             # PyInstaller 打包配置
```

---

## 五、MCP 服务与 Web 管理后台

### 1. MCP 工具组（17 组 / 291 op）

| 工具组 | 说明 | op 数 |
| --- | --- | --- |
| `cn_help` | 元工具：工具发现、契约查询、自检（`list` / `help` / `audit` / `version` / `export` / `health` / `traces`） | 8 |
| `cn_codec` | 编解码 / 进制 / 深奥语言 | 69 |
| `cn_data` | JSON、文件 ↔ 十六进制、文本对比去重 | 17 |
| `cn_crypto` | 哈希 / 国密 / RSA / JWT / 密码识别 | 64 |
| `cn_image` | 图片：Base64 / LSB 隐写 / 可见水印 | 14 |
| `cn_web` | Web Fuzz / JSFinder / 指纹 / 收录 / 网段 / DNS | 22 |
| `cn_requester` | HTTP 请求器（Burp 风格常量 / 循环模式） | 9 |
| `cn_scan` | 目录 / 端口 / 参数 / 源码泄露 / 多地 Ping | 13 |
| `cn_attack` | SSTI / MySQL / 微信凭证 / 压缩包 / 哈希爆破 | 24 |
| `cn_llm` | 大模型：对话 / 向量 / OCR（OpenAI 兼容接口） | 4 |
| `cn_misc` | 番茄钟 / 代理池 / 局域网共享客户端 | 22 |
| `cn_plugin` | 第三方插件发现 / 体检 / 受控直调 | 5 |
| `cn_sqlmap` | sqlmap 封装（SQL 注入检测与取数） | 7 |
| `cn_trufflehog` | TruffleHog 封装（密钥 / 凭证泄露扫描） | 4 |
| `cn_oneforall` | OneForAll 封装（子域名收集） | 4 |
| `cn_flaskcookie` | Flask Session Cookie 解码 / 签发 | 3 |
| `cn_filesensor` | FileSensor 封装（敏感文件探测） | 2 |

- **HTTP 端点**：`/mcp`（streamable-http，Bearer 鉴权）、`/__health`（健康信息）、
  `/__sessions`（活跃连接）、`/__traces`（调用轨迹只读端点，受 Bearer 鉴权保护）；
  游客自助端点 `GET /__guest/policy`、`POST /__guest/keys`、`GET /__guest/me`
  （无需预置 Bearer）；管理员临时密钥管理端点 `/__admin/guest/*`（仅管理员 Bearer）。
- **调用轨迹**：进程内 `call_tracker` 保留最近 2000 条调用（调用者 session / 客户端 / UA、
  工具、op、脱敏裁剪后的参数、成败与耗时），可通过 `cn_help(op="traces")`、
  `GET /__traces` 或 Web 后台「调用轨迹」页查询。
- **鉴权**：管理员固定密钥池在 `config.json` 的 `mcp_server.auth_tokens` 中维护（全量权限、
  不限额）；非回环监听且无管理员密钥时拒绝启动。
- **游客 / 临时密钥**：管理员策略在 `mcp_server.guest_policy`（是否允许游客自助生成、
  允许的工具组 / op 或 `*` 全部、TTL 区间、默认 / 最大调用次数、同时有效上限）；
  游客可在 `POST /__guest/keys` 或 Web 后台 `/guest` 页面申请临时密钥，范围只能落在策略子集内；
  临时密钥支持生效时间 `not_before`、过期时间 `expires_at`、细化工具范围 `allowed_tools`
  与调用次数 `max_calls`（每次工具调用原子扣减，越权调用不扣次数）。
- 桌面端「MCP 服务」页可启动 / 停止 / 重启服务、查看状态与日志、活跃连接、调用轨迹、
  管理员密钥池与「临时密钥」管理（策略、签发、撤销 / 恢复、重置次数、删除）。

### 2. Web 管理后台

| 页面 | 说明 |
| --- | --- |
| 登录 | 管理员密码登录；勾选「记住我 30 天」签发 HS256 JWT Cookie（HttpOnly + SameSite=Lax），登出或改密后失效；连续 5 次密码错误锁定该 IP 30 秒 |
| 概览 | MCP 运行状态、接口地址、健康信息、活跃连接、调用轨迹入口、重启 MCP 服务 |
| API 密钥 | 查看 / 自动生成 / 自定义 / 删除管理员密钥池；配置游客策略（允许范围 / TTL / 次数 / 上限）并管理临时密钥（签发 / 撤销 / 恢复 / 重置次数 / 删除）；游客可在公开页 `/guest` 自助申请 |
| MCP 接口 | 按工具组勾选启用 / 禁用（`mcp_server.disabled_groups`），`cn_help` 恒启用；保存后自动重启 MCP |
| 调用轨迹 | 对接 MCP `/__traces`：调用者汇总 + 调用明细（工具 / op / 参数 / 成败 / 耗时），支持筛选与 5 秒自动刷新 |
| 账号弹窗 | 点击头像弹出居中表单：自定义头像（PNG / JPG / WebP / GIF，自动裁剪 256×256）+ 修改管理员密码（PBKDF2-SHA256 摘要与随机盐，不保存明文） |

登录会话 Cookie 为 `HttpOnly` + `SameSite=Lax`，有效期 12 小时；「记住我」JWT 有效期 30 天。
`GET /api/status` 与 `GET /api/traces` 返回 JSON（需登录）。

---

## 六、密钥与配置说明

- **MCP 管理员密钥**：`mcp_server.auth_tokens` 为明文密钥池（建议至少保留一把），
  每个请求携带 `Authorization: Bearer <密钥>`；命中池中任意一把即拥有全量权限。
- **游客 / 临时密钥**：`mcp_server.guest_keys` 保存临时密钥记录（含范围、生效 / 过期时间、
  已用 / 最大次数、撤销状态），`mcp_server.guest_policy` 保存管理员约束策略；
  临时密钥的权限取「密钥范围 ∩ 策略范围」，策略收紧与密钥撤销立即生效。
- **Web 管理员密码**：仅保存 PBKDF2-SHA256 摘要 + 随机盐（600,000 次迭代），
  可通过 `CFERGO_UI_PASSWORD` 环境变量重置。
- **记住我 JWT**：签名密钥持久化在 `webui.jwt_secret`；令牌包含 `sub` / `iat` / `exp` /
  `jti` / `pwf`（密码指纹）与 `iss`，改密后自动失效；登出时吊销 `jti`。
- **自定义头像**：以 data URL 保存到 `webui.avatar`（PNG / JPG / WebP / GIF，≤512 KB）。
- **代理池**：`proxy_pool` 节；启用后 Web 工具统一经 `lib.proxy_pool.make_session()` 走代理。
- **大模型**：`llm` 节（OpenAI 兼容 `base_url` / `api_key` / 模型名 / 超时 / 自定义请求头），
  用于 OCR、识图、对话等；未配置时相关工具给出提示。

---

## 七、已知限制与安全说明

- 本工具面向 **CTF 竞赛、授权安全测试与教学研究**，请勿用于未授权的攻击行为；
- MD5 爆破、压缩包密码爆破、主机探针、隐写分析、端口 / 目录 / 参数爆破、弱口令审计、
  SQL 注入 Payload 等属于敏感能力，请在**合法授权**范围内使用；公网目标仅提供被动指纹，
  内网目标才允许爆破（MySQL / Redis / FTP / SSH 均按此合规边界）；
- 免费代理源不稳定、失效快属正常现象；池内可用数偏少时可在设置页「获取并检测代理」
  重新拉取，或填手动代理；
- 仅 OCR / Web / 大模型类工具需要网络，其余工具可完全离线使用；
- 第三方插件（`mcp/plugins/` 下的 sqlmap、OneForAll、trufflehog、FileSensor 等）为独立开源项目，
  风险等级标为 `intrusive` / `network` / `long`，**仅可用于已授权目标**；
  TruffleHog 扫描结果可能含真实密钥，注意外泄；
- 本软件按「现状」提供，不附带任何明示或暗示的担保；作者**不对任何非法使用本工具的行为
  承担任何责任**，因不当使用造成的直接或间接损失与法律责任均由使用者自行承担；
- 使用即表示你已阅读并同意本声明，以及根目录 `LICENSE` 文件中的全部条款。

---

## 八、开发、测试与发布

安装开发依赖（含 GUI、MCP 与测试工具）：

```bash
python -m pip install -r requirements-dev.txt
```

常用命令：

```bash
python -m pytest --cov --cov-report=term-missing   # 主项目 + MCP 测试与覆盖率
python -m ruff check app lib cli.py main.py mcp/cfergo_mcp tests mcp/tests
python -m compileall -q app lib cli.py main.py mcp/cfergo_mcp
python scripts/check_version.py                     # 校验各处版本号一致
```

CI 配置见 `.github/workflows/ci.yml`，在 Ubuntu / Windows 的 Python 3.12 上运行上述检查。
提交前也可启用 `pre-commit install`，自动执行 ruff 与换行 / 大文件检查。

### 更新源配置

自动更新使用 `version.json` 清单（模板见 `version.json.example`）。
默认指向仓库 `main` 分支的 `version.json`
（`https://raw.githubusercontent.com/HelloFlllag/CFergo/main/version.json`）。
可在「关于 → 版本更新」中修改清单地址，或通过环境变量
`CFERGO_UPDATE_MANIFEST_URL` 指定。

### 第三方插件与许可

`mcp/plugins/` 下的 sqlmap、OneForAll、trufflehog 等为独立开源项目，
许可证与分发注意事项见 `THIRD_PARTY_NOTICES.md` 和 `mcp/plugins/README.md`。

---

## 九、开源协议

本项目**代码**基于 **Apache License 2.0** 开源：可自由使用、修改、分发（含商业用途），
但需保留版权与许可证声明；专利授权与免责条款详见根目录 `LICENSE` 文件。

> **版权 / 署名标识**：本项目版权归属项目作者。二次创作 / 衍生作品须保留原项目版权与许可证声明，详情见根目录 `LICENSE` 文件。

---

## 十、贡献

欢迎参与本项目！无论是报告问题、提出建议还是提交代码，你的参与都很有价值。

- **报告 Bug / 提出建议**：请前往仓库的 [Issues](https://github.com/HelloFlllag/CFergo/issues) 页面，选择对应的模板
  （Bug 报告 / 功能请求 / 提问 / 安全漏洞），填写清楚问题描述、复现步骤、
  版本号与系统环境，方便快速定位与处理。
- **提交代码**：请先 [Fork 仓库](https://github.com/HelloFlllag/CFergo)，在独立分支上开发，并遵循根目录的
  `.github/pull_request_template.md` 说明（包含变更类型、关联 Issue、测试情况等）；
  提交前请运行 `python -m pytest`、`python -m ruff check ...` 与
  `python mcp/server.py --selftest` 确认无回归。
- **安全漏洞**：涉及安全问题的报告请使用「安全漏洞」模板，避免在公开 issue 中
  直接披露可被利用的细节。

> 更多约定请参考仓库中的 issue / PR 模板（`.github/` 目录）。
