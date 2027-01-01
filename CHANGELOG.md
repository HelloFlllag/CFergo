# 更新日志

本项目遵循语义化版本号（主版本.次版本.补丁版本）。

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
