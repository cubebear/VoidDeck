# VoidDeck

**把 Linux 工作桌面放进本机浏览器。** 用 Docker 启动 XFCE 桌面，在 Chrome 或 Edge 中使用 Claude Desktop、Claude Code 和浏览器。关闭网页后，服务继续运行。下次从同一目录启动，沿用原来的配置和个人资料。

[快速启动](#快速启动) · [部署与使用](docs/usage.md) · [恢复与换机](docs/usage.md#从历史备份恢复与换机迁移) · [安全与隐私](SECURITY.md) · [参与贡献](CONTRIBUTING.md)

> **适用范围**　个人可信设备，非商业用途。项目基于 [GoldCage](NOTICE.md) 修改，按 [PolyForm Noncommercial 1.0.0](LICENSE) 公开源码。VoidDeck 与 Anthropic、Google 及上游项目没有官方隶属关系。请自备合法可用的网络、账号和服务权限。

## 能做什么

- **在浏览器里工作**。Selkies 串流 Linux 桌面，支持普通屏和高分屏，内置针对中文输入丢字的 GTK 3 修复。桌面浏览器优先使用 Chrome，也可回退到 Chromium。
- **分开保存不同环境**。macOS 和 Linux 可创建多个实例，分别管理代理、端口、浏览器资料和工作卷。Windows 向导管理默认实例。
- **备份后再升级**。支持重建、镜像回滚和选择性恢复。换机时可以只迁移个人资料和工作文件，继续使用新机的代理。

## 检查更新与一键升级

**[升级成功后自动清理](docs/usage.md#升级成功后自动清理)** 默认关闭。双击 [AutoCleanup.command](AutoCleanup.command)（Mac）或 [AutoCleanup.bat](AutoCleanup.bat)（Windows）可预览、开启、修改保留数量或关闭。Linux 可运行 `bash voiddeck auto-cleanup setup`。开启后，每次升级成功会按设置自动移除过期备份和对应的历史镜像标签，无需再次确认。升级失败或回滚时不会清理。

**v1.0.4 修复了升级时复用旧容器的问题。** 升级、重建和镜像回滚时，VoidDeck 会重新创建桌面容器，核对容器 ID、目标镜像和挂载。网关和原数据卷继续使用。日常启动和检查更新不会强制重建。v1.0.3 用户可直接在启动提示中确认升级，详见[升级说明](docs/usage.md#从-v103-升级)。

**启动时自动检查**。桌面打开后，启动窗口会查询 GitHub 正式版。发现新版时，输入 `Y` 备份并升级，按回车或 `N` 跳过本次，输入 `D` 关闭当前目录的自动检查。网络异常时继续使用现有桌面。可随时[重新开启或关闭检查](docs/usage.md#启动时自动检查)。

保存工作后，双击项目根目录的 **[Upgrade.command](Upgrade.command)**（Mac）或 **[Upgrade.bat](Upgrade.bat)**（Windows）。它会先检查 GitHub，有更新才会备份并切换。只想查看版本时，使用下表的检查入口。

| 主机 | 只检查正式版 | 自动备份并升级 |
| --- | --- | --- |
| macOS 双击 | [check-update.command](mac/check-update.command) | [Upgrade.command](Upgrade.command) |
| Windows 双击 | [check-update.bat](windows/check-update.bat) | [Upgrade.bat](Upgrade.bat) |
| macOS / Linux 终端 | `bash voiddeck check-update` | `bash voiddeck upgrade` |
| Windows 终端 | `.\Start.bat check-update` | `.\Start.bat upgrade` |

升级时请保持目标桌面运行。主机需要 Python 3.9+ 和 curl。脚本会核验 [GitHub 最新正式版](https://github.com/cubebear/VoidDeck/releases/latest)的下载包，在本机构建新镜像。切换前备份源码、代理、登录资料和工作文件，沿用原数据挂载。切换失败自动恢复旧源码和镜像。

首次从 v1.0.1 或更早版本接入、使用多实例或自己改过源码，请先看[升级与验证](docs/usage.md#升级与验证)。桌面里的 `Update Claude` 单独更新应用。

## 快速启动

准备支持 Linux 容器的 Docker 和 Compose 插件，以及可从容器访问的 SOCKS5 代理。常用的 HTTP / SOCKS5 混合端口可同时用于构建和运行。建议主机有 16 GB 内存，给 Docker 约 8 GB，预留至少 15 GB 磁盘空间。还需要 TUN 设备和网关的 `NET_ADMIN` 权限。

1. 克隆仓库或解压源码包，保留隐藏文件。启动 Docker，进入包含 `compose.yaml` 的目录。已有旧版数据请先看[迁移步骤](docs/usage.md#从旧版迁移到-voiddeck)。
2. 按下表检查环境并启动。首次输入代理端口，例如 `7890`。下载镜像、构建和安装应用可能需要十几分钟。
3. 用主机 Chrome 或 Edge 打开终端显示的地址，默认是 [127.0.0.1:3080](http://127.0.0.1:3080/)。进入桌面后打开里面的浏览器，等待 Claude 扩展安装，再按需登录各应用。

| 系统 | 环境检查 | 启动 |
| --- | --- | --- |
| macOS · Docker Desktop 或 Colima | `bash voiddeck doctor` | 双击 [Start.command](Start.command) 或运行 `bash voiddeck` |
| Windows · Docker Desktop，Linux 容器模式 | `.\Start.bat doctor` | 双击 [Start.bat](Start.bat) |
| Linux · Docker Engine | `bash voiddeck doctor` | `bash voiddeck` |

支持 amd64 和 arm64 的 Linux 容器。Mac 和 Linux 需要 Bash、curl，Colima 另需 jq。维护命令需要 Python 3.9+。启动后再运行一次 `doctor`，确认桌面、应用和网络状态。遇到镜像拉取、代理、TUN 或端口问题，请看[网络排查](docs/usage.md#网络排查)。

> **请保留本机回环绑定。** 网页没有独立登录验证。容器内用户可以免密 sudo，部分启动器关闭了应用沙箱。只在可信环境使用，避免向公网或局域网开放桌面端口。备份含登录凭据，请加密保管。

## 命令行部署

以下示例假设首次安装使用混合代理端口 7890。把端口换成实际值。启动后使用原配置，切换代理前先保存工作并停止实例。

```bash
# macOS / Linux
bash voiddeck start --proxy 7890 --port 3080 --scale 1 --no-browser
bash voiddeck doctor
bash voiddeck status
bash voiddeck stop
```

```powershell
# Windows PowerShell
.\Start.bat start -Proxy 7890 -DesktopPort 3080 -Scale 1 -NoBrowser
.\Start.bat doctor
.\Start.bat status
.\Start.bat stop
```

- **端口分开时**，指定 HTTP 构建代理 `--build-proxy 7891` 或 `-BuildProxy 7891`。仅构建阶段可直连时填 `direct`。运行时仍需 SOCKS5。向导只接受端口或无认证的主机和端口，请勿传入密码。
- **远程 Linux**，在服务器启动桌面后，在自己的电脑上运行 `ssh -N -L 127.0.0.1:13080:127.0.0.1:3080 用户名@服务器`，再打开 [本机转发地址](http://127.0.0.1:13080/)。按需修改服务端口。
- **第二套桌面**，在 Mac 或 Linux 运行 `bash voiddeck start work --proxy 7890`。新实例会继承显式配置的共享目录。需要完全分开时，请先核对[共享文件](docs/usage.md#共享文件)。

## 维护与迁移

**[清理历史备份和旧镜像](docs/usage.md#清理历史备份和旧镜像)**。双击 [Cleanup.command](Cleanup.command)（Mac）或 [Cleanup.bat](Cleanup.bat)（Windows），输入保留数量，查看空间估算和逐项清单。默认保留最近 3 份有效备份和 3 个不同的历史镜像版本。回车取消删除。重要备份可用 `.keep` 锁定。清理期间桌面可继续使用。

| 要做的事 | macOS / Linux | Windows PowerShell |
| --- | --- | --- |
| 查看升级后自动清理设置 | `bash voiddeck auto-cleanup status` | `.\Start.bat auto-cleanup` |
| 只预览清理 | `bash voiddeck cleanup --keep 3 --check` | `.\Start.bat cleanup -Keep 3 -Check` |
| 查看历史备份 | `bash voiddeck restore --list` | `.\Start.bat restore -List` |
| 创建备份 | `bash voiddeck backup` | `.\Start.bat backup` |
| 校验备份 | `bash voiddeck verify` | `.\Start.bat verify` |
| 选择备份和恢复范围 | `bash voiddeck restore` | `.\Start.bat restore` |
| 备份并重建 | `bash voiddeck rebuild` | `.\Start.bat rebuild` |
| 备份并回滚镜像 | `bash voiddeck rollback` | `.\Start.bat rollback` |

备份会短暂停止桌面，请先保存工作。回滚切换镜像，恢复才会切换数据卷。默认备份位于主目录下的 `voiddeck-backups`。一键升级会包含已挂载的主机工作目录，单独备份时可用 `--include-shares` 纳入。换机时把可信的完整备份目录复制到新机，选择目标实例和恢复范围，核对后再确认。

[日常操作](docs/usage.md#日常操作) · [备份与回滚](docs/usage.md#备份重建与回滚) · [恢复与迁移](docs/usage.md#从历史备份恢复与换机迁移) · [架构与限制](docs/architecture.md) · [中文输入](docs/input-drop.md)

## 许可与发布

原作者及必需声明见 [NOTICE.md](NOTICE.md)。源代码的修改、使用与分发受[非商业许可证](LICENSE)约束。第三方软件、扩展、商标及在线服务适用各自条款。此项目仅发布源码，不提供账号、代理、预装应用的镜像或登录资料。

提交问题前请按[安全说明](SECURITY.md)脱敏。维护者请使用[发布检查清单](docs/releasing.md)制作分发包，避免直接压缩运行目录。
