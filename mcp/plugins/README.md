# MCP 第三方插件说明

本目录下的插件均为独立的上游开源项目，通过 `mcp/28zenro_mcp/pluginkit/`
做适配接入，**不是** 28zenro 自身代码，许可证见各自目录。

| 插件 | 许可证 | 运行依赖 |
| --- | --- | --- |
| sqlmap | GPLv2+ | 纯标准库 |
| OneForAll | GPLv3 | fire、tldextract、loguru、requests、bs4、exrex |
| trufflehog | AGPLv3 | 自带 `trufflehog.exe`（大文件不入库，需按需下载） |
| flask-session-cookie-manager | MIT | flask、itsdangerous |
| FileSensor | 上游未声明 | scrapy |

## 分发注意

对外发布安装包时，请先阅读根目录 `THIRD_PARTY_NOTICES.md`：
GPL/AGPL 插件建议不随安装包分发，改为用户按需下载，
以免与主项目的 Apache-2.0 许可证产生冲突。

## 缺失时行为

插件目录或依赖缺失时，对应 MCP 工具组会跳过注册或返回明确的错误，
不影响其余工具组。
