# VoidDeck 部署与使用手册

[返回快速启动](../README.md) · [安装向导](#一键安装向导) · [首次使用](#首次使用) · [日常操作](#日常操作) · [启动诊断](#启动时自动诊断) · [诊断修复](#一键诊断与修复) · [备份、重建与回滚](#备份重建与回滚) · [恢复与换机](#从历史备份恢复与换机迁移) · [网络排查](#网络排查) · [共享文件](#共享文件) · [可选的-hostrun](#可选的-hostrun)

## 部署前准备

以下是单套桌面的经验值。先按工作量分配资源，给宿主机保留余量。资源提示不会阻止启动。

| 项目 | 建议与检查方法 |
| --- | --- |
| 主机 | Apple 芯片或 Intel Mac、使用 Linux 容器的 Windows、amd64 或 arm64 Linux。建议内存 16 GB 起。 |
| Docker | 单套建议约 8 GB 内存，模板中桌面容器上限为 6 GB。每多开一套可再预留 4–6 GB。CPU 按需分配，10 核只是高负载参考值。 |
| 磁盘 | 首次构建建议至少留 15 GB。镜像缓存、浏览器资料、项目和备份会继续占空间。Docker 虚拟磁盘与宿主机都要检查。 |
| 浏览器 | 主机建议用 Chrome 或 Edge。网页入口默认是 [127.0.0.1:3080](http://127.0.0.1:3080/)，实际地址看启动输出。 |
| 代理 | 准备 SOCKS5 端口。如果构建需要 HTTP 代理，使用混合端口或另指定 HTTP 端口。镜像拉取另由 Docker 引擎负责。 |

下载后用可信发布渠道提供的 SHA-256 值核对压缩包。Mac 可用 `shasum -a 256 VoidDeck.zip`，Linux 用 `sha256sum VoidDeck.zip`，Windows 用 `Get-FileHash .\VoidDeck.zip -Algorithm SHA256`。解压到可写目录，保留隐藏文件。macOS 若阻止双击，请先核对来源并检查脚本，确认可信后在项目目录运行 `bash voiddeck install`，无需递归移除目录的安全标记。

如需手动部署，先启动 Docker，在解压目录运行 `bash voiddeck doctor` 或 `.\Start.bat doctor`。首次会按需下载网关镜像，在临时容器中检查 TUN 设备并显示引擎的 CPU、内存和根文件系统剩余空间。这里的内存是引擎可见总量，磁盘是容器视角的估值。未配置时不会启动桌面。多引擎用户应先确认 Docker 上下文。

## 一键安装向导

首次使用分发包，在项目根目录操作。可先只检查，按提示补齐依赖后再安装。检查通过返回 0，缺少依赖、引擎不可用、冲突或中断时返回非零。只检查不安装软件、不启动 Docker、不拉镜像、不探测代理，也不写项目配置。如果还没有 Python，只能做基础检查。

| 主机 | 只检查 | 安装或继续 | 不自动打开浏览器 |
| --- | --- | --- | --- |
| Mac | `bash voiddeck install --check` | 双击 [Install.command](../Install.command) 或运行 `bash voiddeck install` | `bash voiddeck install --no-browser` |
| Windows | `.\Install.bat -Check` | 双击 [Install.bat](../Install.bat) | `.\Install.bat -NoBrowser` |
| Linux | `bash voiddeck install --check` | `bash voiddeck install` | `bash voiddeck install --no-browser` |

### 向导会安装什么

使用普通账号从可信目录启动。检查系统、处理器架构、内存、磁盘、Python 3.9+、curl、Docker 客户端、Linux 容器引擎、Compose v2 或更新版本、Buildx。缺少 Python 时先用系统脚本引导。按步骤列出待装软件、安装方式和权限，输入 `y` 或 `yes` 才执行。直接回车、取消或无交互输入时不会授权该步骤。系统可能额外要求确认许可、管理员密码或重启。包管理器会处理依赖，之前已完成的系统安装不会因取消而卸载。

- **Mac**　优先使用当前本机引擎。全新环境可选择 [Docker Desktop](https://formulae.brew.sh/cask/docker-desktop) 或 [Colima](https://colima.run/docs/installation/)。需要时另行确认下载并执行 [Homebrew 官方安装脚本](https://brew.sh/)。Colima 方案按需安装 Docker CLI、Compose、Buildx 和 jq，缺插件时可确认添加用户级链接，不覆盖同名文件。新建的 `voiddeck` 虚拟机使用最多 4 核和 8 GiB 内存，不调整现有虚拟机配额。多个引擎时先明确指定 `DOCKER_CONTEXT`。
- **Windows**　请使用支持硬件虚拟化的 Windows 和 Linux 容器。缺少 Python 时从 WinGet 安装 Python 3.13。新装 Docker Desktop 前检查 [WSL 2](https://docs.docker.com/desktop/features/wsl/)，按需确认[启用或更新 WSL](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)，不主动安装 Linux 发行版。按系统提示重启后再打开向导。确认后通过 WinGet 安装 Docker Desktop，首次许可和初始化在应用内完成。没有 WinGet 时请先从 Microsoft 安装或更新“应用安装程序”。现有 Docker Desktop 请先自行启动并完成设置，向导不会强制切换后端。
- **Linux**　自动安装面向 Ubuntu、Debian 的 APT 和 Fedora 的 DNF。使用已配置的软件源，按需安装 Docker Engine、Compose、Buildx、curl 等。APT 会单独询问是否刷新索引，并拒绝移除已有包。已有 Docker CE 客户端时沿用对应插件。仅有 Compose v1、缺少所需软件包或使用其他发行版时，请按 [Docker Engine 安装指南](https://docs.docker.com/engine/install/)补齐再继续。使用 systemd 时可确认启动 Docker 服务。若当前用户无权连接，请让管理员按[非 root 访问说明](https://docs.docker.com/engine/install/linux-postinstall/)配置权限，重新登录后再试。向导不会自动加入具有高权限的 docker 组或放宽套接字权限。

### 代理与首次启动

确认部署后，向导只在本机回环地址依次尝试 7890、7891、1080、10808、1089 的 SOCKS5 握手，显示首个候选端口供核对。也可以直接填写端口或 `主机:端口`。不要输入密码、订阅链接或协议前缀。构建用 HTTP 代理可回车共用混合端口，也可输入另一端口或 `direct`。不安装代理软件，不创建账号。

已有 `VOIDDECK_PROXY` 和 `VOIDDECK_BUILD_PROXY` 环境变量时，首次配置直接采用给定值。首次启动校验代理，按需拉取网关及构建桌面。随后 `doctor` 检查 TUN、桌面服务、应用与外网。安装向导已有独立自检，会跳过启动自动诊断和版本提示，保留日常设置。

### 取消、重启与原数据保护

- **安装中断**　从同一个目录重新打开向导。每次按实际环境重新检测，不保存上次授权。缺少依赖就继续补齐，已完成的安装会跳过。桌面构建由 Docker 复用可用缓存，并不保证从中断字节续传。
- **首次配置中断**　项目中的 `.setup.install` 只记录安装目录和引擎标识的摘要。它不保存密码或代理。保留该文件及 `.docker-context`，修正问题后重新打开向导。自检成功会移除进度文件。不要在不同电脑间复制进度文件。
- **已有实例**　运行中的默认实例只在确认后做自检。已停止的旧实例用 Start 启动。命名实例仍用原来的多实例入口。跨目录容器、无对应配置的数据卷、引擎变化、自定义覆盖文件或异常链接会使安装停止。请先确认原目录和 Docker 上下文，禁止为了通过检查而删除配置或卷。
- **升级或换电脑**　请使用[升级与验证](#升级与验证)或[恢复与迁移](#从历史备份恢复与换机迁移)。向导不会清理备份、替换已有登录数据或迁移工作文件。

### 配置速查

默认实例读取 `.env` 和 `proxy/sing-box.json`，模板见 [.env.example](../.env.example) 和 [sing-box.json.example](../proxy/sing-box.json.example)。命名实例用 `instances/<名称>/` 下的配置。命令行参数优先于首次设置的环境变量 `VOIDDECK_PROXY`、`VOIDDECK_BUILD_PROXY`、`VOIDDECK_PORT` 和 `VOIDDECK_SCALE`。设置 `NO_BROWSER=1` 可关闭自动打开浏览器。

Colima 向导需要 jq，通过 host-gateway 检测宿主机地址并为代理设置单条路由例外。上下文名以 colima 开头时默认通过命名卷提供网关配置。其他引擎可设置 `VOIDDECK_CONFIG_VOLUME=1` 启用，或设为 `0` 强制文件挂载。Mac 脚本优先使用显式的 `DOCKER_CONTEXT` 或 `DOCKER_HOST`，也可在本地 `.docker-context` 文件中填写上下文名。不要将这些本机配置上传。

## 首次使用

1. 已完成安装向导可直接进入下一步。手动部署时，在 Mac 双击 `Start.command`，Windows 双击 `Start.bat`，Linux 运行 `bash voiddeck`。输入实际代理端口。首次构建和安装应用可能需要十几分钟，等待启动窗口给出地址。
2. 用主机浏览器打开该地址。需要剪贴板时，允许该站点访问剪贴板。远程访问请用 [SSH 端口转发](../README.md#命令行部署)，保留本机回环地址。普通局域网 HTTP 地址可能触发 HTTPS 提示。
3. **在 Linux 桌面内** 打开 Chrome 或 Chromium，等待托管策略下载 Claude 扩展。在同一个浏览器中打开 `chrome://extensions` 确认已启用。可在 `chrome://policy` 检查 `ExtensionInstallForcelist`。首次打开前未检测到扩展文件很常见。
4. 分别打开 Claude Desktop 和 **Claude Code (Chrome)**，按各自提示登录。后者从 `/workspace/code` 启动。无需浏览器联动时，可在桌面终端进入工作目录运行 `claude`。本部署未配置嵌套虚拟化，涉及此能力的 Cowork 工作流可能不可用。
5. 回到主机终端再运行一次 `doctor`。确认本地网页、应用文件与联网结果。若刚装完扩展，刷新浏览器页面或重开应用。登录与服务授权需在应用里确认。

默认语言为 `en_US.UTF-8`，时区为 `America/Los_Angeles`。浏览器策略指定英文并限制偏好同步。输入中文可用主机输入法。Mac 上若 Cmd+W 或 Cmd+T 被主机截获，可从侧栏进入全屏（Ctrl+Shift+F），或在窗口模式下尝试 Ctrl+W。关闭网页前先保存工作。

## 升级与验证

### 启动时自动诊断

默认开启。用 `Start.command`、`Start.bat` 或 `bash voiddeck start` 启动或重新打开桌面时，**先打开桌面，再诊断**。结果显示在启动窗口。正常时无需按键，随后按原设置检查更新。Mac 选择“全部”时会先打开所有桌面，再按实例分别检查。

诊断会核对依赖、Docker 引擎、容器归属、代理与 DNS 配置、TUN、桌面页面、XFCE、身份文件、DMI 和数据卷访问权限。它从桌面经原网关访问 Google 的 204 测试页，不通过主机尝试其他代理。临时断网只能说明探测失败，请先确认网络，再按需运行完整的 [Repair](#一键诊断与修复)。

| 在异常提示中输入并回车 | 结果 |
| --- | --- |
| `Y`（提供修复选项时） | 进入修复向导，重新检查。看清修复范围，保存工作后，再逐项输入 `y` 确认。第一步选择不会授权改动 |
| 回车、`N` 或 15 秒不回答 | 本次不修复，下次启动仍检查 |
| `D` | 关闭当前项目目录所有实例的启动诊断，仍可手动诊断和检查更新 |

| 操作 | macOS / Linux | Windows PowerShell |
| --- | --- | --- |
| 本次跳过诊断 | `bash voiddeck start --no-diagnose` | `.\Start.bat start -NoDiagnose` |
| 查看设置 | `bash voiddeck auto-diagnose status` | `.\Start.bat auto-diagnose` |
| 关闭 | `bash voiddeck auto-diagnose off` | `.\Start.bat auto-diagnose -Mode off` |
| 重新开启 | `bash voiddeck auto-diagnose on` | `.\Start.bat auto-diagnose -Mode on` |

- 命名实例示例为 `bash voiddeck start work --no-diagnose`。也可在启动进程设置 `VOIDDECK_AUTO_DIAGNOSE=0`。如需同时跳过更新，追加 `--no-update-check` 或 `-NoUpdateCheck`。
- 每个实例的只读诊断限时 12 秒，外网探测每个地址最多 2 秒。没有 Python 3.9+、输入输出被重定向时跳过。超时或诊断异常不会改变启动成功的结果。用户主动进入的修复、备份和复查不受这个时限约束。
- 已配置的实例遇到启动错误时也会尽量提供诊断。真正的启动错误仍会报告失败，修复后请重新启动。已有桌面丢失代理文件时不会直接套用默认代理。仅在原网关副本可验证并且用户确认时才恢复。不要删除原容器或数据卷。
- 诊断本身不写代理、登录资料或工作文件。关闭状态只记录在项目目录的 `.auto-diagnose-disabled`，不随源码包分发。异常标记、硬链接或软链接不会被当作自有设置覆盖。此设置不影响检查更新、升级后清理或手动 Repair。

### 启动时自动检查

默认开启。双击 `Start.command`、`Start.bat` 或在终端执行 `start` 时，先打开桌面，再从主机查询 GitHub 最新正式版。重新打开运行中的桌面也会检查。仅在发现新版时，**启动终端**会显示当前版本、可用版本和要重启的实例。

| 输入后按回车 | 结果 |
| --- | --- |
| `Y` | 请先保存工作。确认后下载提示中的正式版，执行校验、自动备份、升级及失败回滚。完成后刷新桌面页面 |
| 直接回车或 `N` | 本次跳过，不下载、不停机，下次启动仍会提示 |
| `D` | 关闭这个项目目录内所有实例的启动检查。手动检查和升级仍然可用 |

即使没有新版，也可以在项目目录管理设置。

| 操作 | macOS / Linux | Windows |
| --- | --- | --- |
| 查看设置 | `bash voiddeck auto-check status` | `.\Start.bat auto-check` |
| 关闭自动检查 | `bash voiddeck auto-check off` | `.\Start.bat auto-check -Mode off` |
| 重新开启 | `bash voiddeck auto-check on` | `.\Start.bat auto-check -Mode on` |
| 仅本次不联网检查版本 | `bash voiddeck start --no-update-check` | `.\Start.bat start -NoUpdateCheck` |

- 关闭时在本机项目根目录记录 `.auto-check-disabled`。设置不写入代理配置，不打入分发包。也可设置环境变量 `VOIDDECK_AUTO_CHECK=0` 临时跳过检查。
- 自动检查需要主机 Python 3.9+ 和 curl。没有 Python、输入或输出重定向时跳过交互检查。检测请求最多等待约 4 秒，不重试。断网、GitHub 限流或返回异常时仍可使用已启动的桌面。首次构建或应用安装仍需要网络。
- 多实例启动只检查一次。Mac 选择“全部”会先打开所有桌面，再询问是否升级默认实例。其他实例按下方多实例说明逐个重建。

### 检查正式版

在主机项目目录运行。需要 Python 3.9+、curl 和能访问 GitHub 的主机网络。检查只比较根目录 `VERSION` 与 [GitHub 最新正式版](https://github.com/cubebear/VoidDeck/releases/latest)的标签，忽略草稿和预发布。它不需要 Docker，也不会启动维护或下载分发包。

| 操作 | macOS / Linux | Windows |
| --- | --- | --- |
| 只查版本 | `bash voiddeck check-update` | `.\Start.bat check-update` |
| 只查版本的另一种写法 | `bash voiddeck upgrade --check` | `.\Start.bat upgrade -Check` |
| 备份并执行升级 | `bash voiddeck upgrade` | `.\Start.bat upgrade` |

只检查时，Mac 双击 [check-update.command](../mac/check-update.command)，Windows 双击 [check-update.bat](../windows/check-update.bat)。直接升级时，在项目根目录双击 [Upgrade.command](../Upgrade.command) 或 [Upgrade.bat](../Upgrade.bat)。原有平台子目录里的升级入口仍可用。`upgrade` 自带检查，无需先运行 `check-update`。本地版本相同或更高时直接退出。`X.Y.Z-dev` 可以升级到同号正式版。

### 执行升级

1. **保存工作并保持桌面和网关运行**。停止向共享目录写文件。为所有挂载数据、备份和新镜像预留空间。升级会替换[发行清单](../tools/release-files.txt)管理的源码，包括你改过的脚本。请先另存自己的改动。Git 工作树会显示文件变化，升级器不会提交代码或移动分支。
2. **运行一次升级**。工具通过主机下载官方 `VoidDeck.zip` 和 `SHA256SUMS`，核对 GitHub 附件摘要、校验清单、包内版本和文件路径。沿用当前构建代理，用独立镜像标签构建。停机前，脚本在项目目录内准备好新版文件和回退副本。下载、校验、准备文件或构建失败时，原桌面继续运行。
3. **等待自动备份及切换**。脚本短暂停止目标桌面，备份原源码、实例配置、代理、登录资料、工作卷及已挂载的主机工作目录，校验后再切换。保留 `.env`、`.docker-context`、`compose.override.yaml`、代理 JSON、原网关和卷挂载。新版要求调整网关或挂载时会中止，按该版发布说明手动迁移。
4. **检查结果**。切换后核对源码、镜像、挂载、桌面网页、XFCE、身份和关键用户文件。成功后刷新原地址，运行 `bash voiddeck doctor` 或 `.\Start.bat doctor`，检查应用登录和工作文件。第三方会话仍可能到期。单独的外网诊断失败会提示排查代理，保留已通过本机自检的新桌面。

如已开启[升级成功后自动清理](#升级成功后自动清理)，请等待清理结果，核对保留下来的回滚版本。

**多实例**。例如 `bash voiddeck upgrade work` 只备份和切换 `work`。项目源码及版本号由同目录的实例共享。其他实例请逐个执行 `bash voiddeck rebuild 实例名` 以应用同版镜像，每次重建也会备份。共享同一镜像标签的实例下次创建容器会用新标签。不要同时运行多个维护或启动任务。

**失败怎么办**。备份阶段失败会尝试重启原桌面。源码切换、镜像切换或本机自检失败时，脚本会用事先准备的副本恢复旧源码，切回原镜像并检查旧桌面。看到“已恢复原镜像”表示自动回滚完成，升级命令仍返回失败。原数据卷和主机文件继续使用，避免覆盖更新期间产生的文件。需要还原资料时，按[恢复说明](#从历史备份恢复与换机迁移)选择升级前的备份。断电、强制结束进程或 Docker 中断可能阻止自动回退。先恢复 Docker，校验备份，将 `source.zip` 解压到临时目录，核对后将其中的旧源码复制回原目录。必要时用 `rollback --snapshot 备份目录名` 切回原镜像。单独使用 `rollback` 只切换镜像。

### 从 v1.0.3 升级

1. 保存工作，正常启动桌面。在终端看到 v1.0.4 或更新的正式版后输入 `Y` 并回车。也可双击 `Upgrade.command` 或 `Upgrade.bat`。无需清理 Docker 缓存、删除容器或修改代理。
2. 等待自动备份、切换和自检完成，再刷新原桌面页面。若上一次升级失败并已自动回滚，确认原桌面可用后即可重试。直接复制新版本源码的用户请执行 `rebuild` 应用镜像。
3. v1.0.4 在桌面服务上增加版本标签，让旧升级器也能识别服务变化。此后升级、重建、手动和自动回滚都通过 `--force-recreate --no-deps` 只重建 `desktop`。即使构建命中缓存，切换前后的桌面容器 ID 也应不同。相同内容的镜像 ID 可以相同，实际运行的镜像必须匹配目标镜像。
4. 若提示复用了旧容器、镜像不符或卷挂载不一致，先确认是否显示“已恢复原镜像”，再运行 `doctor` 和 `verify` 检查桌面及备份。保留原数据卷和历史镜像。日常启动、检查更新和维护预检不会强制替换容器。

### 旧版首次接入

v1.0.1 及更早的安装没有升级入口。先执行 `backup` 和 `verify`，有主机工作目录时给 `backup` 加 `--include-shares`（Windows 用 `-IncludeShares`）。从可信来源取得包含 `VERSION` 和 `tools/upgrade.py` 的新包，校验后解压到临时目录。把包内源码及隐藏文件复制到原项目目录，保留私有配置、`instances/` 和所有数据目录。然后运行 `bash voiddeck rebuild` 或 `.\Start.bat rebuild` 应用这一版镜像。之后即可使用一键升级。请勿删除原卷或运行 `docker compose down -v`。

### 验证工作卷和 DMI

在桌面终端以普通用户检查 `/workspace/code`、`/workspace/Desktop`、`/workspace/Downloads` 和 `/skills` 能否创建和删除临时文件。运行 `box-check` 查看 DMI 状态。“只读挂载 就绪”表示正常。“未单独挂载”表示当前引擎可能未提供该目录。“未标记为只读”请检查 DMI 覆盖配置并重建。详细输出可能包含设备标识，请勿公开。

**权限修复的范围**。空命名卷继承镜像预设的用户权限。每次启动时，初始化脚本只对能确认属于当前实例的可写工作卷进行检查，包括从历史备份恢复的新卷。仅处理原属 `root:root` 的卷根目录，保留权限位和内部文件的所有权，不跟随软链接。绑定的主机目录、自定义属主、只读挂载和不能确认来源的目录均不会被自动改权。若仍无法写入，请先检查共享来源、卷内文件权限和 Docker 文件共享设置。

## 一键诊断与修复

当桌面打不开、联网失败或保存工作文件被拒绝时，在**原项目目录**运行。先看诊断结果，再决定是否修复。无需重新安装。

| 系统 | 只检查 | 诊断后确认修复 |
| --- | --- | --- |
| macOS | `bash voiddeck repair --check` | 双击 [Repair.command](../Repair.command) |
| Windows | `.\Repair.bat -Check` | 双击 [Repair.bat](../Repair.bat) 或运行 `.\Start.bat repair` |
| Linux | `bash voiddeck repair --check` | `bash voiddeck repair` |

macOS 和 Linux 支持命名实例，例如先运行 `bash voiddeck repair work --check`，需要修复再运行 `bash voiddeck repair work`。Windows 入口管理默认实例。一次只处理一个实例，不接受 `all`。

### 如何看结果

- **只检查**会读取本机与 Docker 状态、核对桌面和网关，并从桌面请求外部 204 测试页。必要时会通过已配置的本机 SOCKS5 端口对照测试。不会安装软件、启动容器、拉镜像、写入配置或在工作卷中创建测试文件。完整检查需要 Python 3.9+。
- **交互修复**会列出异常、建议和拟执行的操作。需要变更时输入 `y` 或 `yes` 确认当前步骤。回车、取消或没有交互终端均不会授权该步骤。已完成的操作不会因取消下一项而撤销。先保存打开的工作。
- **复查**会重新检测修复结果，遇到其他可安全修复的问题会再次询问。检查全部通过返回 0。取消、未解决、服务仍在启动或环境不完整时返回非零。刚启动的桌面可等待一两分钟再复查。
- 日常 `doctor` 仍可单独运行，侧重启动条件、应用和网络。它可能按需启动引擎或拉取探测镜像。需要严格只读时使用 `repair --check`。

### 自动修复范围

| 发现的问题 | 确认后的处理 |
| --- | --- |
| Python、Docker、Compose、Buildx 等缺失或引擎未启动 | 复用安装向导的依赖检查。支持的安装步骤会分别确认。保留已配置的引擎，不替换虚拟机。没有可安全自动执行的方案时给出手动处理建议。 |
| 原网关或桌面停止、TUN 异常、网页或 XFCE 无响应 | 核对容器编号、项目目录与挂载。先停止桌面并生成校验过的备份，包含代理、登录卷、工作卷及实际挂载的共享目录。随后按需启动或重启原服务，验证桌面和外网。不会重建、删除容器或清空数据卷。 |
| 代理 JSON 缺失或损坏 | 仅当原实例使用独立网关卷、网关校验通过且桌面确实能联网时，可恢复卷内的原始文件。损坏文件先单独备份。保留 `.env` 和构建代理，不替换语法有效的自定义配置。 |
| 工作卷根目录无写权限 | 核对卷名、挂载点、所属实例、独占使用情况和当前属主。记录原权限后，仅处理本实例管理的本地可写卷根目录。需要时将 `root:root` 改为桌面用户，并仅补齐属主的读写执行权限。不会遍历子文件或跟随软链接。 |

### 哪些情况会停止

- 如果其他程序在确认期间修改配置、容器或挂载，向导停止该项修复。服务修复失败会尝试恢复此前运行状态。改权失败时会尝试撤销本轮已经完成的权限变更。请根据输出核对结果。
- 缺少原容器、跨目录实例、远程引擎、配置链接、异常挂载、只读卷、其他容器共用的卷、登录卷和主机共享路径都不会被强制接管或改权。请核对 Docker 上下文、共享源及备份，切勿为了通过诊断删除数据卷。
- 上游代理本身不可用时，请先启动自己的代理服务、核对端口和 Docker 网桥访问权限。需要换地址请使用 [日常操作](#日常操作) 中的代理入口。诊断不会自动试用或切换到陌生代理。单个外部测试站点不可达也可能由网络策略造成。
- 完整备份按原备份目录管理。单独保存的 `repair-*.bak` 可能包含代理凭据，`repair-*.json` 记录卷名、设备、目录编号及权限。两者位于同一备份根目录，独立于历史备份自动清理。请加密保管，不要随日志上传。

## 日常操作

以下命令在**主机的项目目录**执行。Mac 和 Linux 可在动作后加实例名，例如 `bash voiddeck doctor work`。Windows 入口管理默认实例。

| 操作 | macOS / Linux | Windows PowerShell |
| --- | --- | --- |
| 打开或恢复 | `bash voiddeck start` | `.\Start.bat start` |
| 查看容器状态 | `bash voiddeck status` | `.\Start.bat status` |
| 诊断并确认修复 | `bash voiddeck repair` | `.\Repair.bat` |
| 环境与联网诊断 | `bash voiddeck doctor` | `.\Start.bat doctor` |
| 查看最近日志 | `bash voiddeck logs` | `.\Start.bat logs` |
| 停止并保留数据 | `bash voiddeck stop` | `.\Start.bat stop` |
| 停止后更换代理 | `bash voiddeck proxy --proxy 7890` | `.\Start.bat proxy -Proxy 7890` |

- **更新应用**。在桌面双击 **Update Claude**，或在桌面终端运行 `box-update`。也可用主机的 `mac/update.command` 或 `windows\update.bat`。工具检查软件包、CLI 和扩展策略，更新后重新打开应用。扩展由浏览器下载。CLI 失败时先恢复网络，再重试更新。
- **更新镜像**。修改了 `desktop/` 下的文件时需重建，应用更新不会替换这些脚本。保存工作后，按 [一键维护说明](#备份重建与回滚) 操作，重建会自动备份。重建会替换容器，系统层临时安装的软件可能需要重装。
- **多开与缩放**。Mac 和 Linux 用 `bash voiddeck start work --proxy 7890 --scale 1` 新建实例。新实例有独立配置与登录数据，会继承默认实例显式共享的工作路径。高分屏可选 2，普通屏选 1。已有实例先停止，再改对应 `.env` 中的 `BOX_SCALE`，启动后刷新网页。
- **隐私自检**。双击 `mac/check.command` 或 `windows/check.bat` 可离线检查状态。新版镜像内的 `box-check` 默认隐藏标识，只有加 `--details` 才显示详细路径和设备信息。旧版镜像请先重建。不要公开原始输出。

## 备份、重建与回滚

**先保存窗口中的工作。** 双击下面的入口即可执行。备份时会短暂停止目标桌面，保留原网关。请等待窗口显示完成，随后刷新原来的桌面地址。只做校验不会停机。

| 任务 | Mac 双击 | Windows 双击 | Mac / Linux 命令 |
| --- | --- | --- | --- |
| 独立备份 | [backup.command](../mac/backup.command) | [backup.bat](../windows/backup.bat) | `bash voiddeck backup` |
| 校验备份 | [verify.command](../mac/verify.command) | [verify.bat](../windows/verify.bat) | `bash voiddeck verify` |
| 备份并重建 | [rebuild.command](../mac/rebuild.command) | [rebuild.bat](../windows/rebuild.bat) | `bash voiddeck rebuild` |
| 预览并确认清理 | [Cleanup.command](../Cleanup.command) | [Cleanup.bat](../Cleanup.bat) | `bash voiddeck cleanup` |
| 备份并切回旧镜像 | [rollback.command](../mac/rollback.command) | [rollback.bat](../windows/rollback.bat) | `bash voiddeck rollback` |

### 第一次维护

维护脚本需要主机 Python 3.9 或更新版本，只用标准库。Mac 和 Linux 用 `python3 --version` 检查，Windows 用 `py -3 --version` 或 `python --version`。普通启动和日常使用不依赖 Python。先从原项目目录正常启动一次，确认 Docker 上下文、代理和实例正确。Mac 双击时可选择实例。Windows 维护默认实例。

希望先了解影响范围时，可以在终端运行以下预检。预检会检查挂载、磁盘余量、代理和 DNS。重建预检还会用临时标签构建和验证镜像。回滚预检会显示选中的历史镜像。它们不停止桌面、不切换当前镜像，也不生成新备份。

```bash
bash voiddeck backup --check
bash voiddeck rebuild --check
bash voiddeck rollback --check
# 指定 Mac 或 Linux 的命名实例
bash voiddeck rebuild work --check
```

```powershell
.\Start.bat backup -Check
.\Start.bat rebuild -Check
.\Start.bat rollback -Check
```

去掉 `--check` 或 `-Check` 即正式执行。维护期间不要同时修改配置、启动或停止同一实例。脚本会锁定备份目录，避免多次双击并发执行。

### 各操作会做什么

1. **备份**。核对现有桌面和网关归属，记录当前配置和镜像，停止桌面。用断网的临时容器只读挂载数据，将归档写到主机，再与原文件逐项比较。成功后生成 SHA-256 清单。原来运行的桌面会重新启动，已停止的桌面保持停止。
2. **重建**。先在桌面仍可用时构建候选镜像，沿用当前构建代理和 Docker 缓存。构建成功后自动执行备份，再只替换 desktop 容器。无需提前单独执行备份。通过自检后保留旧镜像，系统层手动安装的软件可能需要重装。
3. **回滚**。先校验历史备份及对应的本机镜像，再备份当前状态，切回上一次成功切换前的不同镜像。保留当前数据卷和代理，不会把新文件、Cookie 或登录状态覆盖成旧版本。再次回滚可能切回刚才的版本，请先预检确认。重建与回滚要求原网关正在运行。
4. **检查**。启动后核对镜像、卷、桌面网页、缩放、XFCE、输入模块、实例身份及关键用户文件。如果本地启动或关键检查失败，会尝试自动切回原镜像。单纯上游断网或外站不可用只会提示，修复网络后可再运行 `doctor`。应用可能自行刷新用户文件，最终登录状态请在应用内确认。

各实例的备份目录和历史标签独立。使用相同 `DESKTOP_IMAGE` 的实例共用当前镜像标签，切换不会马上重启其他桌面，但其他实例下次重新创建容器时会使用更新后的标签。需要固定不同版本时请提前规划独立镜像名。

### 备份位置与校验

默认保存在 Mac / Linux 的 `~/voiddeck-backups/` 或 Windows 的 `%USERPROFILE%\voiddeck-backups\`。可以通过 `VOIDDECK_BACKUP_DIR` 指定其他持久目录，后续维护也要使用同一目录。请放在项目目录和 `DATA_DIR` 之外。建议预留至少一份未压缩数据的空间，另留镜像构建余量。默认保留全部历史备份。可以[手动清理](#清理历史备份和旧镜像)，也可以按实例开启[升级成功后自动清理](#升级成功后自动清理)。

| 文件 | 内容 |
| --- | --- |
| `source.zip` | 一键升级时额外保存的原项目源码及版本号 |
| `settings.tar.gz` | 对应实例的 .env、代理 JSON、DNS、Compose 文件及已有的本地 Docker 上下文文件 |
| `volumes.tar.gz` | `config/` 保存用户资料及 Claude Code，包括自定义 DATA_DIR。其余命名卷在 `volumes/<卷名>/`，按实际挂载包含网关、DMI 和工作卷 |
| `manifest.json` | 实例、引擎、挂载、配置摘要和镜像 ID、历史标签 |
| `profile.sha256`、`SHA256SUMS` | 关键用户文件摘要和备份完整性校验清单 |

**备份包含凭据，未另行加密，请勿分享。** 一键升级包含已挂载的工作目录。其他维护操作默认由用户另行保存宿主机目录，也可在备份时选用 `--include-shares`。宿主机 SSH 设置和 Docker 镜像本体需要另行保存。回滚依赖同一引擎内保留的 `voiddeck-history` 镜像标签。清理 Docker 镜像前先确认不再需要对应版本。

校验默认选择本实例最新的完成备份。要指定历史版本，把下例中的“备份目录名”替换为备份根目录下的文件夹名，不能填完整路径。指定目录校验可在 Docker 停止时执行。

```bash
bash voiddeck verify --snapshot "备份目录名"
bash voiddeck rollback --snapshot "备份目录名" --check
```

```powershell
.\Start.bat verify -Snapshot "备份目录名"
.\Start.bat rollback -Snapshot "备份目录名" -Check
```

### 升级成功后自动清理

**默认关闭，按实例设置。** 双击根目录的 [AutoCleanup.command](../AutoCleanup.command)（Mac）或 [AutoCleanup.bat](../AutoCleanup.bat)（Windows），也可在 Linux 运行 `bash voiddeck auto-cleanup setup`。先启动过目标实例并保持 Docker 可用。

1. 选择 `1` 开启或修改设置。输入 1–9999 的整数，首次直接回车采用 3。程序列出按现有备份计算的保留和待删清单。升级会产生新备份，实际删除范围届时重新计算。
2. 核实实例、备份目录和保留数量。例如 `AUTO default 3` 表示给默认实例设置保留数量 3。输入窗口给出的完整确认词才会保存。**设置时不会删除文件，之后每次升级成功会自动清理，不再逐次询问。删除无法撤销。**
3. 再次打开设置选 `2` 可关闭，回车取消操作。关闭不影响启动时检查更新，也不会影响手动清理。

| 操作 | macOS / Linux | Windows PowerShell |
| --- | --- | --- |
| 查看已保存设置 | `bash voiddeck auto-cleanup status` | `.\Start.bat auto-cleanup` |
| 预览并交互设置 | `bash voiddeck auto-cleanup setup` | `.\Start.bat auto-cleanup -Mode setup` |
| 直接开启或改为保留 5 份 | `bash voiddeck auto-cleanup on --keep 5` | `.\Start.bat auto-cleanup -Mode on -Keep 5` |
| 关闭 | `bash voiddeck auto-cleanup off` | `.\Start.bat auto-cleanup -Mode off` |

`on` 直接保存设置，不带数量时使用 3。Mac 和 Linux 可在操作名后指定实例，例如 `bash voiddeck auto-cleanup on work --keep 5`。只想跳过一次可用 `VOIDDECK_AUTO_CLEANUP=0 bash voiddeck upgrade`。Windows 可在临时 PowerShell 窗口先设置 `$env:VOIDDECK_AUTO_CLEANUP='0'`，再运行 `.\Start.bat upgrade`，完成后关闭该窗口。

**保留规则**与[手动清理](#清理历史备份和旧镜像)相同。分别计算最近 N 份有效备份、最近 N 个不同的回滚镜像，取两组的并集，额外保护共享目录和 `.keep` 锁定项。建议给关键备份加锁，并另外加密保存。手动清理的 `--keep` 只针对当次操作。

**触发条件和异常处理**

- 从启动提示确认升级或直接运行一键升级时，只有成功切换并通过本机自检才触发。普通启动、跳过、仅检查、已是最新版、单独备份、重建、恢复、升级失败或回滚均不会触发。单独的外网诊断警告不改变升级结果。首次从没有此功能的旧版升级时不会自动清理。
- 设置保存在安装目录的 `.auto-cleanup-实例名`，不写入代理配置、源码备份或分发包。开启时绑定安装位置、备份目录、实例、Docker 引擎和配置卷。迁移、恢复换卷或更换引擎后，旧设置不再匹配，此时会跳过自动清理。确认环境后重新开启即可。
- 清理前重新核对新桌面、网关、挂载和本次升级备份。只有本次备份是最新的有效记录且对应旧镜像仍可核验时才继续。逐项复查保留记录、标签和文件变化。如果其他临时容器在扫描期间退出，会重新读取容器清单，最多尝试 3 次。清单持续变化或目标桌面消失时停止删除。**清理异常会停止后续删除，已成功的升级保持生效。** 之前完成的删除无法恢复，可用 `bash voiddeck cleanup --check --keep 5` 或 `.\Start.bat cleanup -Check -Keep 5` 核对剩余项，数量改成自己的设置。

### 清理历史备份和旧镜像

在原安装目录中双击 **[Cleanup.command](../Cleanup.command)**（Mac）或 **[Cleanup.bat](../Cleanup.bat)**（Windows）。先启动 Docker，保留原来的实例容器和备份目录。清理无需停止桌面，也不会创建新备份。Mac 可选择一个实例，Windows 使用默认实例。

1. 输入保留数量（1–9999），直接回车采用 3。每次独立选择。
2. 核对实例名和备份目录，查看每份备份的大小、镜像 ID 前缀、保留或跳过原因，以及预计可清理的文件大小。校验要读取备份内容，大目录会花些时间。
3. **删除不可撤销。** 仅在确认清单正确后，输入窗口显示的完整确认词。例如 `CLEAN default 2` 表示删除默认实例的 **2 份** 备份和配套历史标签。此处数字是待删数量。手动清理时，回车、输入不匹配或非交互环境均不删除。确认后会重新核对清单。

只看空间和清单用 `--check` 或 `-Check`。去掉检查参数才会询问是否执行。

```bash
bash voiddeck cleanup --check
bash voiddeck cleanup work --keep 5 --check
bash voiddeck cleanup --keep 3
```

```powershell
.\Start.bat cleanup -Keep 5 -Check
.\Start.bat cleanup -Keep 3
```

**为什么保留的份数可能更多？** 脚本分别保留最近 N 份通过核验的备份和最近 N 个不同于当前镜像的回滚版本，取两组的并集。连续备份同一镜像只占一个版本名额。优先选择成功切换前的镜像，不足时补充可用 `rollback --snapshot` 指定的版本。每个曾备份的共享目录（如 `shared/code`）还会保留最近一份包含它的有效备份。例如最近 3 份备份只包含两个历史版本时，通常还会多留一份以保住第 3 个版本。

**长期保留某份备份**，在该备份子目录中创建名为 `.keep` 的空文件，重新预览确认显示“已锁定”。移走此标记后它才重新参与筛选。锁定的备份不占保留名额。下面的命令使用默认备份位置，请先替换目录名。

```bash
touch "$HOME/voiddeck-backups/备份目录名/.keep"
```

```powershell
New-Item -ItemType File -Path "$HOME\voiddeck-backups\备份目录名\.keep"
```

**保护范围**

- 仅处理当前 Docker 引擎、实例和配置卷对应的标准备份。会核对 SHA-256、备份清单、镜像 ID 和同名历史标签。不会在预览中启动历史镜像。重要版本可另用 `rollback --snapshot "备份目录名" --check` 做运行预检。
- 旧式手工备份、未完成目录、无备份记录的镜像均不处理。链接、额外文件、校验失败、标签丢失或指向改变的备份会跳过。请手动核实异常项。保持备份目录可信，操作期间不要手动移动文件或更改镜像标签。
- 只移除待删备份对应的 `voiddeck-history` 标签，不强制删除镜像，不清理容器、数据卷、构建缓存或其他项目。容器引用的旧镜像会保留。当前镜像如有独立桌面标签，可以移除多余的历史标签。Docker 共享层和其他引用可能仍占空间，预估值只统计待删备份文件。
- 按从旧到新的顺序逐份处理。遇到错误即停止，已完成的删除无法撤销。如果中断后发现 `.deleting-` 字样的隐藏目录，请先核对残留文件与镜像标签。后续清理会忽略这些目录。

### 维护故障与数据恢复

- **Claude Code 绝对软链接**。校验容器将用户资料挂到原来的 `/config`，使 `.local/bin/claude` 能定位到版本目录。归档保留软链接，不会把链接展开成第二份二进制文件。查看解压内容时，绝对链接需要在对应的 Linux 挂载环境中才可执行。
- **备份中断或磁盘不足**。以 `.partial` 结尾的目录不会列为可回滚备份。检查空间和权限后重试。日志中的 `socket ignored` 表示略过临时套接字。若电脑突然关机，先用 `status` 核对运行状态，再从原目录启动。
- **找不到历史镜像**。确认当前引擎、实例、备份目录和镜像标签。脚本不会从未知来源下载替代镜像。兼容早期手工生成且包含 `SHA256SUMS`、`net-id` 和 `old-image` 的默认实例备份，回滚时须匹配原网关和旧标签。
## 从历史备份恢复与换机迁移

**恢复会切换选中的数据。镜像回滚只切换程序版本。** 恢复前先保存桌面工作，只使用自己制作、可信保存的备份。用户目录里可能有登录令牌、SSH 私钥、自动启动程序和可执行脚本。校验值可以发现损坏，无法证明来源可信。

### 一键恢复

1. 在目标机器用最新版项目正常启动要恢复到的实例，先验证网页桌面可以打开。准备 Python 3.9+，把完整备份文件夹放到主目录的 `voiddeck-backups` 下，也可设置 `VOIDDECK_BACKUP_DIR` 指向包含各备份子目录的父目录。
2. Mac 双击 [restore.command](../mac/restore.command)，Windows 双击 [restore.bat](../windows/restore.bat)，Linux 运行 `bash voiddeck restore`。多实例时先选择**目标实例**，再从列表选**来源备份**编号。列表可包含其他引擎和机器的历史备份。
3. 选择全部、资料和工作文件、仅资料、仅工作文件或仅代理。核对来源文件夹、目标项目、网页端口和将要切换的目录。默认实例需输入 `RESTORE default`，命名实例例如 `RESTORE work`。空白或输错都会取消。确认时不要关闭窗口。
4. 完成后刷新桌面，检查浏览器、项目文件及 `doctor` 的联网结果。应用可能因设备变化、账号策略或凭据过期而要求重新登录。若想撤销本次恢复，重新运行恢复入口，选择上次输出的“恢复前安全备份”。

| 范围 | 会切换的内容 | 保留的内容 |
| --- | --- | --- |
| `profile` | 整个 `/config`，含浏览器资料、登录文件、钥匙环、桌面个人设置、实例身份和已有 SSH 资料 | 目标机的端口、镜像和宿主机配置。原数据卷或 DATA_DIR 文件夹留在原处 |
| `work` | 备份实际包含的 `/workspace/Desktop`、`/workspace/Downloads`、`/workspace/code` 和 `/skills` | 缺失的目录继续用现有挂载。已恢复的目录改用新卷，原宿主机共享文件夹不被写入 |
| `proxy` | SOCKS 上游地址、端口、已有认证字段和构建代理地址，网关会重新创建 | 目标机的路由与 DNS 策略、端口、Docker 上下文、其他环境配置。已识别的本机代理会按目标引擎重算地址和对应路由例外 |
| `all` | 以上可用项目 | 不导入来源机器的整个 .env、Compose 文件或镜像 |

恢复走**整卷切换**，不会把新旧目录合并。选择 `profile` 也会带回个人主目录内的文件。若原实例使用了 hostrun，请在迁移前核对旧机 SSH 授权。恢复后应检查主机地址、共享挂载和授权范围，再决定是否继续启用。

### 从旧版迁移到 VoidDeck

1. 在旧版正常运行时制作完整备份并校验，记住原有代理端口。保存工作后停止旧实例，保留原目录和旧卷。
2. 将新版解压到独立的 `VoidDeck` 目录。用原代理启动新实例，确认本机地址。默认使用独立的 `voiddeck_config` 数据卷，浏览器标题为 VoidDeck。可在本机配置里自定义 `UI_TITLE`。
3. 将原备份子目录完整复制到 `~/voiddeck-backups/`，保留原有清单和校验值。早期手工备份需包含 `mounts` 挂载清单。先运行 `bash voiddeck restore --list`，再运行 `bash voiddeck restore --snapshot "备份目录名" --check`。旧版备份可用来恢复数据，镜像回滚仍需要与当前实例匹配的本机镜像及记录。
4. 按恢复向导选择项目。检查工作文件和登录状态后再决定是否清理旧卷。自动化脚本请改用 `voiddeck` 及 `VOIDDECK_*` 环境变量。

### 换电脑

1. 旧机用 `bash voiddeck backup` 或 `.\Start.bat backup` 制作新备份。默认包含用户数据与命名工作卷。若要同时复制主机共享文件夹，请明确运行 `bash voiddeck backup --include-shares` 或 `.\Start.bat backup -IncludeShares`。这会读取已挂载的四类工作目录，包括其中的隐藏文件。先暂停宿主机对这些目录的写入，确认范围和磁盘空间。
2. 通过可信、加密的方式复制**完整备份子目录**，保留内部归档和校验文件。不要解压后重新打包。迁移例子为 `~/voiddeck-backups/voiddeck-20260101-120000-abcdef/volumes.tar.gz`，同级应包含 `settings.tar.gz`、`SHA256SUMS` 等文件。不要把备份放进项目或提交到 GitHub。
3. 新机安装 Docker 和 Python，解压当前分发包，先用新机代理启动目标实例。这一步会构建适配当前 CPU 的镜像并确认 Docker 目录权限。按上面的流程恢复，一般选 **2 资料和工作文件**，保留已验证的目标机代理。只有旧机的代理服务和端口仍可用时才选恢复代理。
4. 若跨 arm64 / amd64，脚本会检查新卷里的 Claude Code 原生程序，架构不匹配时留给启动脚本重装。其他项目依赖、原生扩展可能需要重装。宿主机 SSH 服务、代理软件本体和历史镜像标签需要在新机另行准备。确认内容齐全后再处理旧机，不要让两台机器继续共用迁移过来的 SSH 授权。

### 脚本和预检

```bash
bash voiddeck restore --list
bash voiddeck restore --snapshot "备份目录名" --parts profile,work --check
bash voiddeck restore work --snapshot "备份目录名" --parts work
```

```powershell
.\Start.bat restore -List
.\Start.bat restore -Snapshot "备份目录名" -Parts "profile,work" -Check
.\Start.bat restore -Snapshot "备份目录名" -Parts "work"
```

`--check` 只校验、预览，不停止服务或创建恢复卷。未指定范围时预检全部。正式恢复仍需输入确认词。备份目录名只填单层文件夹名。老版本手工备份按原卷名识别。旧备份中从未包含的宿主机文件要另行迁移。

### 防误覆盖与异常处理

- 先校验 SHA-256、归档路径、可用空间和目标实例。脚本在断网临时容器中将文件写入独立空卷，保留目录、属主和软链接，不在主机上直接展开数据归档。
- 新卷准备好后，停止目标桌面，自动备份当前实例，再切换挂载。只改目标配置中必要的几项。恢复代理时还会验证 sing-box 配置，再重建网关。若桌面或挂载检查失败，会尝试恢复原配置和原卷。主机共享目录原件一直保留。
- 原卷仍会占用 Docker 空间。Compose 可能提示旧卷未使用，请先核实数据，避免清理或执行 `down -v`。宿主机共享目录若要重新接入，先另存恢复出来的文件，再配置主机路径。若机器断电或 Docker 中断，请保留原卷和安全备份，检查 `status`、`logs` 及实例配置后再操作。

## 网络排查

按发生故障的阶段排查。宿主机代理测试与桌面内联网测试走的路径不同。

| 出现问题的位置 | 优先检查 |
| --- | --- |
| 下载网关或桌面基础镜像 | 检查 Docker 引擎访问 ghcr.io、lscr.io 的能力。Docker Desktop 可在设置中搜索 Proxies，按实际网络配置引擎代理，应用后重试。重启引擎会影响其他容器。 |
| 构建时 apt 或安装包下载超时 | 看 `.env` 中的 `PROXY_URL`。SOCKS5 与 HTTP 端口分开时，指定 `--build-proxy 7891` 或 `-BuildProxy 7891`。仅构建阶段可直连时用 `direct`。 |
| 网页打不开 | 用 `status` 确认 net 和 desktop 两项，核对端口及 `logs`。首次等待 CLI 安装。只有网关运行时，检查桌面容器的退出原因及可用内存。 |
| 网页正常、应用离线 | 确认上游 SOCKS5 在运行并可从容器访问。检查 `doctor` 显示的 tun0、域名解析或 HTTP 响应。网关 healthy 只说明接口存在。刚切换 Wi-Fi 或网线时可等 1–2 分钟，恢复后先确认上次操作结果，避免重复提交。 |
| 仅 Claude Code 或扩展缺失 | 运行 `doctor`，查看 `logs` 中的安装结果。CLI 可用 **Update Claude** 补装。扩展请检查桌面内浏览器的策略、扩展页及下载网络。 |

运行中 `doctor` 会从桌面访问 www.gstatic.com 的 HTTPS 检测地址，失败时再试 www.google.com。任一返回 HTTP 204 才通过。两站都不可用时请结合具体应用复核。成功只代表探测时可访问测试站点。应用或扩展缺失会给出提示，单独出现时不会让网络检测失败。未启动时只检查环境和配置。

## 共享文件

默认登录资料保存在 `/config` 对应的数据卷里。**默认不共享宿主机桌面、下载或代码目录。** 下面四个路径各有独立的 Docker 占位卷，其中的文件不会自动出现在主机文件夹中。

| 实例配置项 | 桌面内路径 |
| --- | --- |
| `CODE_DIR` | `/workspace/code` |
| `DESKTOP_DIR` | `/workspace/Desktop` |
| `DOWNLOADS_DIR` | `/workspace/Downloads` |
| `SKILLS_DIR` | `/skills` |

1. 在主机准备专用工作目录并放入一个可辨认的测试文件。先备份桌面对应目录里需要的内容。新挂载会遮住占位卷里的旧文件。
2. 停止目标实例，在它的 `.env` 里取消所需行的注释并填写已有绝对路径，例如 `CODE_DIR=/Users/alex/Projects/demo` 或 `CODE_DIR=D:/Projects/demo`。Docker Desktop 或 Colima 必须能访问该路径。不要共享整个主目录。
3. 启动原实例，在桌面终端运行 `ls -la /workspace/code` 核对测试文件。若目录意外为空，先检查虚拟机的文件共享设置和实例配置，确认路径正确后再写入。对共享文件的修改和删除会同步影响主机。
4. 取消共享时停止实例并注释相应配置，再次启动即可。避免使用 `docker compose down -v`，它可能删除占位卷里的工作文件。

`mac/config.command` 和 `windows\config.bat` 设置的是 `DATA_DIR`。切换它会改变登录资料的存储位置，不会自动迁移旧数据。备份应覆盖实际数据目录或卷、工作文件及实例配置，并妥善保管其中的登录凭据。

## 可选的 hostrun

只共享文件无需开启 SSH。确实要在 Mac 上执行编译等命令时再配置。**授权后，能操作桌面的程序可用所授权的 Mac 账号执行命令，权限不限于共享目录。** 建议使用专用低权限账号。桌面本身没有独立网页密码，只适合可信任务。

1. 先按上一节配置并确认共享目录。Mac 终端用 `whoami` 查看登录名，在系统设置 → 通用 → 共享 → 远程登录中只允许需要的账号。
2. 以下命令在**桌面内终端**运行，将例子中的用户名、路径替换成实际值。若默认主机地址无法连通，可用 `--host-ip` 指定容器可达的 Mac 地址。首次连接前确认地址可信，脚本自动接受首次见到的主机密钥。

   ```bash
   box-hostrun-setup --host-user alex --map /workspace/code=/Users/alex/Projects/demo --keychain off --no-claude-md
   ```

3. 首次身份验证被拒绝时，核对账号和公钥，在 Mac 上将该**公钥**追加到目标账号的 `~/.ssh/authorized_keys`，再在桌面内重跑同一条命令。不要复制私钥。连接超时、主机指纹变化时先核对主机和网络。
4. 在桌面终端运行 `cd /workspace/code && hostrun pwd`，应返回 Mac 上的项目路径。用 `hostrun --ls` 查看宿主机任务。停用时先结束任务和连接，从目标账号的 `authorized_keys` 移除本实例对应的那一行公钥，按需关闭远程登录。

`--map` 只做路径换算，可重复传入，不会创建共享目录。显式传入时仅使用列出的映射。安装脚本会在 Mac 配置命令环境，可能通过已有 Homebrew 安装 tmux。示例关闭钥匙串集成并跳过写入容器内的 Claude 全局说明和技能。新版默认只把工具路径同步到宿主机 `~/.zshenv`，并跳过容器内的全局说明和技能。若确需生成说明，先审阅镜像内模板再加 `--write-claude-md`。使用 `hostrun --manifest` 核对命令和技能后，按需运行 `hostrun --sync`。从旧版升级时请检查以前生成的说明、授权和环境变量，更新源码不会撤销旧授权。详情见 [容器设置脚本](../desktop/root/usr/local/bin/box-hostrun-setup) 和 [Mac 端脚本](../desktop/root/opt/claude-vm-hostrun/scripts/setup-host.sh)。
