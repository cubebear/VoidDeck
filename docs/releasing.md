# GitHub 发布检查清单

## 发布范围

- 只发布经过核对的 VoidDeck 源码及源码压缩包。保留 [LICENSE](../LICENSE)、[NOTICE.md](../NOTICE.md) 和 [desktop/LICENSE](../desktop/LICENSE)。项目描述建议使用「基于 Docker 的本地 Linux 工作桌面，支持备份与迁移，源码公开，限非商业用途」。
- 项目沿用 [GoldCage 固定版本的许可证](https://github.com/jidouqie/goldcage/blob/8afb9f0be5236e43caec82423930ef809fff234c/LICENSE)。非商业限制与 [OSI 开源定义第 6 条](https://opensource.org/osd) 不相容。不要改挂宽松许可证或声明可任意商用。发布预装镜像、二进制文件或第三方商标素材前需另行核对授权。
- 从维护副本生成源码包。首次建库时，在运行目录以外的空目录解压 tar.gz，进入解压后的项目根目录初始化 Git。已有仓库应更新原工作树并审查历史。避免直接导入运行目录或历史备份。

## 生成与校验

正式发布前把根目录 `VERSION` 改为 `X.Y.Z`，与 GitHub 标签 `vX.Y.Z` 对应。同时更新 `compose.yaml` 中桌面服务的 `io.voiddeck.release` 标签，使旧版升级器能够识别变化。标签只填数字版本号，由 `tests/check.py` 核对。开发期间使用下一版的 `X.Y.Z-dev`。正式包请保留 `tools/upgrade.py`、版本文件和发行清单。上传全部附件并确认摘要可用后再设为最新正式版。用已有安装的 `check-update` 核对版本，在隔离实例实测 `upgrade`。

先执行[贡献指南](../CONTRIBUTING.md)中的测试，再运行以下命令。

```bash
python3 tools/release_check.py
python3 tools/package.py
(cd dist && shasum -a 256 -c SHA256SUMS)
```

Linux 可改用 `sha256sum -c SHA256SUMS`。脚本按清单读取 UTF-8 文本，拒绝链接、可疑凭据、异常模板和缺失的声明。ZIP 和 tar.gz 均与源文件逐项比对。不要使用失败构建遗留的旧文件。

## 首次提交前

1. 确认发布目录内只有清单文件。新仓库可用 `git init -b main` 初始化一次。核对本地 Git 作者名称和邮箱，必要时选择 GitHub 提供的隐私邮箱。首次提交会公开作者信息。
2. 暂存并核对下列检查结果。工具比较 Git 索引与审查过的文件内容，处理 Windows 换行。检查仅覆盖当前文件和索引，无法识别任意格式的秘密或清除早先的 Git 历史。
3. 查看完整暂存差异，确认不含真实地址、个人资料、日志或第三方受限素材。对已有仓库另行检查所有分支、标签和历史。确认当前远程仓库、目标分支和许可说明后再提交和发布。

```bash
git add --pathspec-from-file=tools/release-files.txt
git diff --cached --stat
git diff --cached --check
python3 tools/release_check.py --index
git diff --cached
```

## GitHub 配置与发布附件

- 创建仓库时沿用项目现有许可证。启用可用的 [Secret scanning](https://docs.github.com/en/code-security/concepts/secret-security/secret-scanning)、推送保护和私密漏洞报告。不要向 Actions 注入本机代理、SSH 私钥或账号。
- [自动检查](../.github/workflows/check.yml)使用只读权限，不上传制品或自动发布。核实流水线成功后，从准备打标签的干净提交重新打包。
- GitHub Release 只附加 `VoidDeck.zip`、`VoidDeck.tar.gz` 和 `SHA256SUMS`，说明实测平台和已知限制。GitHub 自动生成的归档与本地打包脚本的压缩格式可能不同，校验值仅适用于对应附件。
