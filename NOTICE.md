# VoidDeck 来源与许可

Required Notice: Copyright 2026 jidouqie (https://github.com/jidouqie)

VoidDeck 是基于 [GoldCage 的固定版本](https://github.com/jidouqie/goldcage/tree/8afb9f0be5236e43caec82423930ef809fff234c) 修改的独立项目。原作者为 jidouqie。本项目不代表原作者或第三方软件厂商。

修改包括本地部署入口、Colima 卷和网络适配、桌面展示调整、状态诊断、备份恢复及迁移。保留 [PolyForm Noncommercial 1.0.0 许可全文](LICENSE) 和原始版权声明。请在非商业许可范围内使用和再分发，并随副本保留许可及必要声明。

本源码包不包含原项目的宣传图片或第三方应用安装包。构建时下载的软件、镜像和在线服务分别适用各自条款。

## 发布范围

本项目的修改随同上游代码按同一份非商业许可提供。VoidDeck 也调整了输入调试功能、诊断输出、可选宿主机集成和发布检查。文档中的中文输入测试数据来自上游。项目未获上游或第三方厂商背书。

仓库包含构建脚本和配置。构建、首次启动或使用时可能取得下列独立软件，相关权利仍归各权利人所有。

| 组件 | 用途 |
| --- | --- |
| [LinuxServer Webtop](https://github.com/linuxserver/docker-webtop)、Debian、XFCE、Selkies | 基础桌面及网页串流 |
| [sing-box](https://github.com/SagerNet/sing-box) | 网络网关 |
| [Claude](https://claude.ai/) 的桌面应用、CLI 及浏览器扩展 | 可登录的第三方应用与服务 |
| [Chrome](https://www.google.com/chrome/) 或 Chromium | 桌面浏览器 |

源码许可不替代上述软件的许可、商标政策和账号服务条款。发布包不包含这些组件的安装文件、容器镜像或账户数据。
