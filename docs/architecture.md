# VoidDeck 架构与限制

本次基线为 [jidouqie/goldcage @ 8afb9f0](https://github.com/jidouqie/goldcage/tree/8afb9f0be5236e43caec82423930ef809fff234c)。VoidDeck 复用其桌面和代理实现，修改启动、展示、配置分发与测试。保留的源代码和文档仍受 [原许可证](../LICENSE) 约束。构建时将同一份许可证放入镜像的 `/usr/local/share/licenses/voiddeck/LICENSE`。

## 运行路径

```text
macOS / Linux / Windows 启动脚本
  ├─ .env → Compose 项目、端口、镜像、缩放、外部数据卷
  └─ sing-box.json → net 网关（NET_ADMIN、/dev/net/tun）

浏览器 → 127.0.0.1:3080 → 共享网络命名空间 :3000
                             ├─ desktop → Selkies ↔ X11 / XFCE ↔ 应用
                             │                            └─ /config 持久卷
                             └─ net → tun0 → SOCKS5 代理 → 外网及远程 DoH
```

[Compose](../compose.yaml) 将端口发布在网关上，桌面通过 `network_mode: service:net` 共用网络。网关创建 tun0 后，Compose 再启动桌面。健康检查确认接口存在，无法证明上游可联网。只读的 DNS 文件配合 [sing-box 规则](../proxy/sing-box.json.example) 接管解析。配置只有一个 SOCKS5 出站，保留回环与部分私网路由例外。网关进程退出、TUN 消失和上游代理拒绝连接是不同故障，当前测试只覆盖最后一种。不要将此设计当作覆盖所有情况的防火墙。

[镜像](../desktop/Dockerfile) 基于 Debian XFCE Webtop，分阶段编译 GTK 3 的 [keysync](../desktop/keysync/im-keysync.c)。该模块针对远程 Unicode 键码映射延迟进行处理。[初始化目录](../desktop/root/custom-cont-init.d) 依次处理语言、实例身份、应用启动器和屏幕缩放。持久卷包含浏览器资料、Claude Code、钥匙环、实例身份及可能的 SSH 密钥。

## 容器与数据边界

- 普通引擎以只读文件提供 DNS 与代理配置。Colima 环境可选用[独立配置卷](../compose.volume.yaml)，避免虚拟机未共享项目目录时把配置文件挂成目录。网关读取代理配置和 DNS，桌面只挂载 DNS。
- TUN 默认使用 `198.18.0.1/30`。若与现有网络重叠，需调整代理配置的 `inbounds[0].address`。向导测试主机代理，桌面通路由启动后的 `doctor` 单独检查。
- 部分引擎不允许初始化脚本直接写入系统 DMI 目录。[DMI 模板](../compose.dmi.yaml)将实例卷挂载到可写的初始化目录及只读的 DMI 视图。容器 root 仍可访问写入位置。此功能取决于引擎及宿主环境，不提供设备认证或匿名性保证。
- 挂载工作目录会授予容器写访问权。恢复默认写入新卷并保留旧数据。详见[恢复与换机](usage.md#从历史备份恢复与换机迁移)。

## 工作卷与 DMI 检查

[镜像](../desktop/Dockerfile)将四个工作挂载点预设为桌面运行账号的 UID/GID 1000。Compose 向[初始化脚本](../desktop/root/custom-cont-init.d/25-work-volumes)传递项目名和使用绑定挂载的工作区名称，不传宿主机路径。初始化检查 Linux 挂载点、读写标志和当前项目的卷名，再以非递归方式调整默认根目录属主。挂载布局不匹配时保留原状。

[自检](../desktop/root/usr/local/bin/box-check)与[维护检查](../tools/maintenance.py)读取 `/proc/self/mountinfo` 的第 5 列和第 6 列，分别精确匹配 DMI 视图路径和逗号分隔的 `ro` 标志。底层文件系统以及初始化目录可以可写，不能用它们判断只读视图。

## 测试范围

在 Apple 芯片 Mac 的 Colima 环境实测了构建、桌面访问、代理连接、持久卷和恢复。Windows 启动逻辑有 PowerShell 解析与模拟测试。平台支持以实际引擎、硬件及软件源可用性为准。

[独立容器测试](../tests/smoke.sh)检查页面、XFCE 会话、输入模块、启动器、代理不可达时的外网请求和重启后的实例标识。中文压力数据来自[上游测试记录](input-drop.md)。更多检查见[贡献指南](../CONTRIBUTING.md)。
