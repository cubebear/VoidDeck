# VoidDeck

**把 Linux 工作桌面放进本机浏览器。** 用 Docker 启动 XFCE 桌面，在 Chrome 或 Edge 中使用 Claude Desktop、Claude Code 和浏览器。关闭网页后，服务继续运行。下次从同一目录启动，沿用原来的配置和个人资料。

[快速启动](#快速启动) · [诊断修复](#一键诊断与修复) · [部署与使用](docs/usage.md) · [恢复与换机](docs/usage.md#从历史备份恢复与换机迁移) · [安全与隐私](SECURITY.md) · [参与贡献](CONTRIBUTING.md)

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

**首次安装用 Install，日常启动用 Start。** 下载并校验分发包，完整解压到可写目录，保留隐藏文件。请准备自己可用的 SOCKS5 或混合代理端口。已有桌面请留在原目录，更新用 [Upgrade](#检查更新与一键升级)，迁移请看[恢复与换机](docs/usage.md#从历史备份恢复与换机迁移)。

| 系统 | 首次安装或中断后继续 | 只检查环境 | 日常启动 |
| --- | --- | --- | --- |
| macOS | 双击 [Install.command](Install.command) | `bash voiddeck install --check` | [Start.command](Start.command) |
| Windows | 双击 [Install.bat](Install.bat) | `.\Install.bat -Check` | [Start.bat](Start.bat) |
| Linux | `bash voiddeck install` | `bash voiddeck install --check` | `bash voiddeck` |

1. 向导显示资源、已有引擎和缺失软件。核对安装来源及管理员权限提示，输入 `y` 才执行对应步骤。取消或重启后从原目录重新打开即可。
2. 确认部署后，核对本机检测到的 SOCKS5 端口，或填写实际地址。构建用 HTTP 端口可以单独填写。首次构建约 6 GB，预留 15 GB 磁盘，建议主机内存 16 GB、Docker 约 8 GB。
3. 自检通过后，用主机浏览器打开输出的地址，默认是 [127.0.0.1:3080](http://127.0.0.1:3080/)。在桌面里打开浏览器，等待扩展安装，再自行登录。

[向导支持范围与中断恢复](docs/usage.md#一键安装向导)涵盖 Docker Desktop、Colima、WSL 2 和 Linux 软件源。只检查环境不会安装软件或启动服务。已有桌面需要检查 TUN、代理和外网时，运行 `bash voiddeck doctor` 或 `.\Start.bat doctor`。遇到问题请看[网络排查](docs/usage.md#网络排查)。

> **请保留本机回环绑定。** 网页没有独立登录验证。容器内用户可以免密 sudo，部分启动器关闭了应用沙箱。只在可信环境使用，避免向公网或局域网开放桌面端口。备份含登录凭据，请加密保管。

## 一键诊断与修复

**[启动时自动诊断](docs/usage.md#启动时自动诊断)** 默认开启。先打开桌面，再限时检查 Docker、代理联网、容器和数据卷权限。发现异常时，`Y` 进入修复向导并逐项确认，回车跳过，`D` 关闭自动诊断。网络超时不会关闭桌面。

本次跳过用 `bash voiddeck start --no-diagnose` 或 `.\Start.bat start -NoDiagnose`。重新开启用 `bash voiddeck auto-diagnose on` 或 `.\Start.bat auto-diagnose -Mode on`。自动诊断和检查更新可以分别开关。

桌面打不开、代理不通或无法保存文件时，请在原项目目录双击 [Repair.command](Repair.command)（Mac）或 [Repair.bat](Repair.bat)（Windows）。Linux 运行 `bash voiddeck repair`。只检查时用 `bash voiddeck repair --check` 或 `.\Repair.bat -Check`。

向导会说明故障和处理建议。确认后可恢复原服务、修复独占工作卷的根目录权限，或从健康网关恢复损坏的代理文件。涉及重启桌面时会先做完整备份，请先保存工作。不会递归改权、清空卷或猜测新代理。详见[检查项目和保护范围](docs/usage.md#一键诊断与修复)。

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
