# 更新日志

本项目遵循语义化版本号（主版本.次版本.补丁版本）。

## 未发布

### 新增

- MCP 游客 / 临时密钥：新增 `mcp/cfergo_mcp/guest.py` 与
  `mcp_server.guest_policy` / `mcp_server.guest_keys` 配置。管理员可约束
  允许的工具组 / op（或 `*` 全部）、TTL 区间与调用次数上限；游客可通过
  `POST /__guest/keys`、`GET /__guest/policy`、`GET /__guest/me` 或 Web 后台
  `/guest` 页面自助申请临时密钥，支持生效时间 / 过期时间、工具范围细化与
  调用次数配额（分发层跨进程加锁原子扣减，越权调用不扣次数）；新增管理员
  Bearer 接口 `/__admin/guest/keys` 与 `/__admin/guest/policy`，以及
  `cn_help(op="whoami")` 查询当前身份与配额。
- Web 管理后台「API 密钥」页新增游客策略表单与临时密钥管理（签发 / 撤销 /
  恢复 / 重置次数 / 删除），并新增公开的游客自助申请页 `/guest` 与
  `/api/guest/*` JSON 接口；桌面端 MCP 服务页新增「临时密钥」标签页。
- `app/store.py` 新增跨进程配置文件锁 `config_lock` 与原子只读-改-写
  `update_config`，避免 MCP 服务进程与 Web 后台 / 桌面端并发写 config.json
  时互相覆盖（如调用次数写回与管理员增删密钥并发）。
- MCP 调用轨迹：新增进程内 `call_tracker`（最近 2000 条，参数脱敏并裁剪），
  记录每次工具调用的调用者（session / 客户端 / UA）、工具、op、参数摘要、
  成败与耗时；新增只读端点 `GET /__traces`（受 Bearer 鉴权保护）与
  `cn_help(op="traces")` 查询 op，桌面端 MCP 服务页同步展示调用轨迹。
- Web 管理后台新增「调用轨迹」页（`/traces`）与 `GET /api/traces`，
  对接 MCP 的 `/__traces`：展示调用者汇总、调用明细与参数，可按
  session_id / 工具 / op / 结果筛选，支持 5 秒自动刷新。
- Web 管理后台登录页新增「记住我 30 天」：勾选后签发 HS256 JWT Cookie
  （`cfergo_ui_remember`，HttpOnly + SameSite=Lax，30 天有效，签名密钥持久化
  在 `webui.jwt_secret`），会话 Cookie 过期后仍可免登录；登出或修改密码后立即失效。
- Web 管理后台支持自定义头像：点击头像打开居中账号弹窗，选择图片后前端自动裁剪
  缩放为 256×256（PNG / JPG / WebP / GIF，≤512 KB）并以 data URL 保存到
  `webui.avatar`，未设置时回退为用户名首字母。

### 变更

- 站点新增 Live2D 看板娘（koharu 模型）：因 CSP `script-src 'self'` 限制，未直接引用 jsDelivr/unpkg，而是自托管 `live2d-widget@3.1.4`（`site/assets/live2d/L2Dwidget.min.js`，publicPath 补丁指向 `/assets/live2d/`，以及 `L2Dwidget.0.min.js`）与 `live2d-widget-model-koharu@1.0.5` 全套模型资源（`site/assets/live2d/koharu/`）；新增 `site/assets/live2d-init.js` 延迟加载并初始化（绝对路径 jsonPath、固定右下角、移动端与 `prefers-reduced-motion` 时隐藏），四个页面及构建脚本同步引入。
- 站点图片支持点击放大：新增 `site/assets/lightbox.js`，首页截图与详细文档内图片可点击 / 回车打开全屏预览（点击图片切换 1.8 倍缩放，Esc 或点击遮罩关闭，关闭后焦点回到原图），样式追加到 `styles.css`；四个页面与构建脚本同步引入脚本。
- 站点新增固定背景壁纸：将「丁达尔光-侧颜」原图（3840×2160）缩放为 1600×900 后做高斯模糊（radius 14）、对比度降至 0.72、亮度降至 0.55，压缩为 `site/assets/bg.jpg`（约 13 KB）并生成 900px 移动端版本 `bg-sm.jpg`；`body` 使用 `background-attachment: fixed` 使文字滚动时背景不动，浅色 / 深色主题变量改为半透明，卡片与页头启用毛玻璃效果；各页面专属 body 背景改为仅设置 `background-color: transparent` 以免覆盖壁纸。
- 站点图标改为 SVG：用豆包 AI MediaKit 抠出原图标主体（去除背景，`site/assets/icon-cutout.png`），再用 VTracer 矢量化生成 `site/assets/icon.svg`（viewBox 0 0 256 256），并生成多尺寸 PNG / `favicon.ico` / `apple-touch-icon.png` 作为回退；四个页面 head 接入 `<link rel="icon" type="image/svg+xml">`，品牌图与首页 Hero 图标改用 SVG。
- 项目主页（bots.lvlv.asia）参考 LinuxMirrors 重构视觉与信息架构：首页改为居中 Hero（logo + 一行 Docker 启动命令卡片 + 主 CTA + 65 / 17 / 291 数据概览），新增「工具箱」特性列表与「65 个工具，六大入口」能力矩阵表（含合计行与 CTA）；顶部新增主题切换按钮（跟随系统 / 浅色 / 深色，localStorage 持久化，首屏 `assets/theme.js` 防闪烁）与 GitHub 图标入口，页脚补充版权与部署信息；所有本地 CSS/JS 引用追加版本号以避免浏览器启发式缓存旧资源。
- 项目主页接入 Twikoo 评论系统：服务器部署 `imaegoo/twikoo:latest` 容器（`twikoo`，加入 nginx 网络，数据卷 `/opt/twikoo/data`），nginx 将 `/twikoo` 同源反代到容器并放宽 CSP（`img-src https:`、`style-src 'unsafe-inline'`、`connect-src 'self'`）；首页 / 详细文档 / 时间线 / 站点地图页面底部统一增加评论区，前端使用自托管 `assets/twikoo.min.js`（2.0.24）与 `assets/comments.js`（envId 为 `https://bots.lvlv.asia/twikoo`）。
- 项目主页新增「时间线」页（`/timeline/`，由 `scripts/build_timeline_page.py` 从 CHANGELOG.md 生成，版本卡片 + 垂直时间轴）与「站点地图」页（`/sitemap/`），首页 / 详细文档 / 时间线导航与页脚互通；`sitemap.xml` 增加 `/readme/`、`/timeline/`、`/sitemap/` 条目，IndexNow 默认提交列表同步扩展并完成提交。
- 项目主页（bots.lvlv.asia）新增「详细文档」页（`/readme/`）：由 `scripts/build_readme_page.py` 从 README.md 生成静态页（左侧文档目录 + 正文渲染），首页导航与页脚加入口、sitemap 增加条目，并补齐站点缺失的 4 张截图资源。
- 重构 README.md：参照 CipherForge 文档结构，改为「功能概览（入口表 + 截图）→ 工具清单（65 个工具按入口/分类统计）→ 密码学 / Web 安全 / Misc 工具明细 → 工具风险分级 → 环境要求 → 安装与运行（GUI / 打包 / Docker / CLI / 配置与数据存储）→ 目录结构 → MCP 服务与 Web 管理后台 → 密钥与配置说明 → 已知限制与安全说明 → 开发测试 → 开源协议 → 贡献」，补齐实际注册的 65 个工具与 17 个 MCP 工具组（291 op）信息。
- Web 管理后台移除侧边栏「修改密码」页面与导航入口：点击头像（窄屏为右上角头像）
  弹出居中的账号设置表单（自定义头像 + 修改管理员密码），旧 `/security` 路径
  重定向回首页；修改密码成功后仍注销全部会话并要求重新登录。
- 同步更新 `docker/README.md`、`README.md`、MCP 契约文档与 `CHANGELOG`。

- Web 管理后台按 Apple HIG 风格重新设计，支持跟随系统切换浅色 / 深色外观，
  窄屏下侧边栏转为底部标签栏；移除侧边栏 `brand-logo`。
- 桌面端移除：原神壁纸、智能翻译、键盘模拟、HTTP 请求器四项工具。
  HTTP 请求器的底层 `lib.http_requester` 与 MCP `cn_requester` 保留，
  仅移除桌面 UI 页面及其专属控件。
- MCP `cn_llm` 移除翻译相关 op（翻译 / 语言判断 / 目标语言），
  op 总数 293 → 290；桌面工具数量 69 → 65。
- 同步更新 README、AGENT_README、MCP 契约文档与新增工具指南。

## v1.1.0 — 2027-01-01 Docker 容器与 Web 管理后台

### 新增

- 新增 Docker 镜像与 `docker-compose.yml`：容器默认启动 MCP
  streamable-http 服务（`0.0.0.0:8000`，Bearer 鉴权）和 Web 管理后台
  （`0.0.0.0:8080`）。
- 新增 Web 管理后台：管理员密码登录、服务端会话（HttpOnly +
  SameSite=Lax）、连续失败锁定；支持查看 / 生成 / 自定义 / 删除 MCP
  API 密钥池、按工具组启用或禁用 MCP 接口、登录后修改密码。
- 首次启动生成随机管理员密码并输出到容器日志；密码仅保存
  PBKDF2-SHA256 摘要与随机盐；支持通过 `CFERGO_UI_PASSWORD` 重置；
  配置持久化到容器 `/data`（`/data/CFergo/config.json`）。
- 保存密钥或工具组后自动重启 MCP 子进程使配置生效；新增 `/healthz`
  健康检查与 `/api/status` 状态接口。
- 新增 `docker/Dockerfile`、`docker/requirements.txt`、`docker/webui/`、
  `docker/README.md` 与 `.dockerignore`。

### 修复

- MCP 健康信息中的 `tool_count` / `op_count` 改为反映实际注册的工具组，
  而非完整工具清单。
- Web 后台来源校验兼容反向代理改写 Host、`Origin: null` 与
  `Sec-Fetch-Site`，避免同源登录被误报为跨站请求；明确跨站请求仍拒绝。

### 变更

- 版本号升至 1.1.0，同步更新应用版本资源、Windows 应用清单与 MCP 契约文档。
- README 增加 Docker 部署说明入口。

## 项目更名（CFergo）

- 优化 Agent 面向接口与 MCP 管理：工具组增加 MCP 工具注解与 meta；
  错误信封增加 `retryable`；`cn_help` 增加 `health` op 与 `op_risks`；
  HTTP 模式增加 `/__health` 与 `cfergo://health` 资源；
  非回环监听且无 Bearer Token 时拒绝启动；GUI 增加启动预检、端口占用识别、
  服务版本/工具数显示、配置变更自动重启与默认宿主配置生成。
- 代码仓库指向 `https://github.com/HelloFlllag/CFergo`；关于页仓库入口、
  README 链接与默认更新清单地址（`main` 分支 `version.json`）同步更新。
- 项目由 `28zenro` 更名为 **CFergo**：应用名、窗口标题/界面文案、可执行文件名
  （`CFergo.exe` / `CFergoMcp.exe`）、PyInstaller spec、MCP 包名
  （`cfergo_mcp`）、资源 URI（`cfergo://`）与 MCP 服务器名称同步更新。
- 配置目录改为 `%APPDATA%/CFergo`；首次启动时自动从旧 `%APPDATA%/28zenro`
  复制已有配置，不覆盖新目录中已存在的配置。
- 启动时在控制台输出 **CFergo** ASCII 艺术字（GUI 与 CLI 均输出；CLI 的
  `--json` 模式保持纯 JSON 输出）。

## v1.0.1 — 2027-01-01 工程化迭代

### 新增

- 新增 GitHub Actions CI：Ubuntu / Windows + Python 3.12，执行 ruff、字节码编译、
  版本一致性校验与带覆盖率门槛的完整测试。
- 新增 `pyproject.toml`（ruff / pytest / coverage 配置）、`requirements-dev.txt`、
  `.pre-commit-config.yaml` 与 `scripts/check_version.py`。
- 关于页新增「版本更新」卡片：可保存 `version.json` 地址并在后台检查更新；
  支持环境变量 `CFERGO_UPDATE_MANIFEST_URL` 覆盖，未配置时给出明确提示。
- 新增更新检查器、代理池、RSA 攻击补充测试，测试总数提升至 176 项。
- 新增 `THIRD_PARTY_NOTICES.md`、`mcp/plugins/README.md` 与 `version.json.example`。
- 新增 `.gitattributes`，规范项目自有源码换行符。
- 打赏弹窗与关于页改用 `static/IMG_2470.JPG`（微信）与
  `static/IMG_2471.JPG`（支付宝）两张原图，等比展示。

### 修复

- 修复会话追踪裁剪边界在 Windows 粗粒度时钟下测试失败的问题。
- 修复 `requirements.txt` 中不存在的包名 `qfluentwidgets`，改为
  `PySide6-Fluent-Widgets`。
- 修复 4 个 PyInstaller spec 引用不存在的 `lib/img` 数据路径的问题。
- 打包产物统一嵌入 `static/favicon_256.ico`、`version_info.txt` 版本资源与
  `static/CFergo.manifest` 清单；GUI 与 MCP 两个 exe 均带图标和版本信息。
- 关于页与启动画面显示 `static/` 应用图标；`main.py` 图标查找优先使用现有 256 尺寸。
- 关于页、启动画面与侧边栏 header 的产品名旁均使用圆形应用图标。
- 统一 MCP 版本号与契约文档版本为 `1.0.1`，契约生成统一输出 LF。

### 变更

- `AGENT_READEME.md` 更名为 `AGENT_README.md`。
- README 工具数量更新为 69，并补充开发、测试、发布、更新源与第三方许可说明。
- 同步工作区中待办、SQL 格式化、品牌页、任务状态、MCP HTTP 鉴权与会话追踪等改动。
- 清理 OneForAll 历史扫描产物、Python 缓存与重复字典副本。

## v1.0.0 — 初始版本

- 46 个 CTF 编解码 / 密码学 / Web 信息收集 / Misc 工具首次发布。
