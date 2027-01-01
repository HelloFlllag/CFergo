# 第三方组件与许可声明

本项目自身代码以 **Apache License 2.0** 发布（见根目录 `LICENSE`）。
以下组件随仓库或安装包分发，其许可与主项目不同，分发时请遵守各自条款。

## 一、随仓库分发的 MCP 插件（`mcp/plugins/`）

| 插件 | 目录 | 许可证 | 说明 |
| --- | --- | --- | --- |
| sqlmap | `mcp/plugins/sqlmap-master/` | GPLv2 或更高版本 | 详见该目录 `LICENSE` |
| OneForAll | `mcp/plugins/OneForAll/` | GPLv3 | 详见该目录 `LICENSE` |
| trufflehog | `mcp/plugins/trufflehog/` | AGPLv3 | 详见该目录 `LICENSE` |
| flask-session-cookie-manager | `mcp/plugins/flask-session-cookie-manager-master/` | MIT | 详见该目录 `LICENSE` |
| FileSensor | `mcp/plugins/FileSensor/` | 上游未声明 | 分发前需向上游确认许可证 |

### 合规提示

- GPL/AGPL 插件与 Apache-2.0 主程序属于不同许可证的独立作品。
  若将它们打包进同一安装包对外分发，需要同时提供对应源码或书面源码获取方式，
  保留完整许可证文本，且不得对 GPL/AGPL 部分附加额外限制。
- **推荐做法**：发布安装包时不要把 `mcp/plugins/` 下的 GPL/AGPL 插件打进去，
  改为首次使用时由用户自行下载/安装，或在「关于」页明确告知其许可证。
- 仅个人本地使用或内部授权测试时，上述义务的触发条件请咨询法务。

## 二、参考/移植的开源项目

| 项目 | 地址 | 用途 |
| --- | --- | --- |
| JSFinder | https://github.com/Threezh1/JSFinder | JS 信息收集 |
| GitHack | https://github.com/lijiejie/GitHack | `.git` 源码泄露还原 |
| SvnHack | https://github.com/shengqi158/svnhack | SVN 源码泄露还原 |
| Python-dsstore | https://github.com/gehaxelt/Python-dsstore | `.DS_Store` 解析 |
| observer_ward | https://github.com/emo-crab/observer_ward | 指纹规则格式参考 |
| FingerprintHub | https://github.com/0x727/FingerprintHub | 指纹规则库 |

## 三、Python 依赖

运行依赖见 `requirements.txt` 与 `mcp/requirements.txt`，各自遵循其上游许可证
（如 PySide6 为 LGPLv3、requests 为 Apache-2.0 等）。
