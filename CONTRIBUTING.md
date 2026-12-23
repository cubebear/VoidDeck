# 参与 VoidDeck

请先阅读 [许可证](LICENSE)、[来源说明](NOTICE.md) 和[安全说明](SECURITY.md)。贡献须有权按本仓库的非商业许可提交。请保留上游版权声明，说明第三方代码来源与许可。安全问题请走私下报告渠道。

## 开发与测试

在独立的工作副本中开发。修改启动行为时，说明受影响的平台、首次安装和已有实例的差异。使用虚构账号、示例网络和临时卷测试，避免提交真实配置、录屏和日志。

```bash
python3 tests/check.py
python3 tests/deployment.py
python3 tests/install.py
python3 tests/repair.py
python3 tests/restore_archive.py
python3 tests/upgrade.py
python3 tests/startup_update.py
python3 tests/startup_diagnose.py
python3 tests/cleanup.py
python3 tests/auto_cleanup.py
python3 tests/release.py
python3 tools/release_check.py
```

检查需要 Python 3.9+、Git、Bash 和 Docker Compose 插件。安装 jq 和 PowerShell 可覆盖 Colima 配置及 Windows 启动分支。模拟测试无法代替对应平台的实机测试。

如果已在隔离引擎构建桌面镜像，可依次运行下列测试。脚本会创建并清理临时容器和卷，默认使用 13080 和 13082 端口。请先核对 Docker 上下文和可用空间。

```bash
bash tests/smoke.sh
bash tests/maintenance.sh
bash tests/cleanup.sh
bash tests/restore.sh
bash tests/upgrade.sh
bash tests/repair.sh
```

## 提交变更

Git 和 Docker 构建上下文只接收清单中的路径。新增文件时，先按字典序更新 [release-files.txt](tools/release-files.txt)，运行 `python3 tools/release_check.py --filters` 刷新两个忽略文件，核对差异再暂存。请勿用强制添加绕过检查。提交前运行 `python3 tools/release_check.py --index`。

提交说明应包含修改目的、复现步骤、已执行的测试和未验证的平台。若改变默认配置或数据格式，请同步更新 [使用手册](docs/usage.md)，说明升级和回退方法。

`tests/repair.sh` 在独立实例注入不可达的代理、停止的容器及错误权限。可选的 `TEST_SOCKS_PORT` 指定已授权的本机测试代理端口，在 Colima 上进一步验证损坏或丢失的代理文件恢复。不要提交测试配置和日志。
