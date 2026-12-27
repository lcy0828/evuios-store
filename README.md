# EvuiOS 应用商店

这里维护 [EvuiOS](https://github.com/lcy0828/evuios) 的应用上架清单、审核和下架记录。商店客户端和自带应用的源码在[主仓库](https://github.com/lcy0828/evuios/tree/main/packages)。更新一个应用时，可以独立发布商店目录，车主无需重装系统。

[提交应用](CONTRIBUTING.md) · [查看已发布版本](https://github.com/lcy0828/evuios-store/releases) · [报告问题](https://github.com/lcy0828/evuios-store/issues)

## 车主使用

在车机「商店 → 更新」里检查应用更新，系统升级仍在「设置 → 高级」。正式安装包带有商店公钥，首次运行会自动添加商店源。车主移除后不会自动加回。

首次发布完成后，也可以在「商店 → 软件源」手动添加下面的地址。发布前该链接会返回 404。旧版手动添加时，请先核对发布者。

```text
https://github.com/lcy0828/evuios-store/releases/latest/download/repo.json
```

## 官方应用

| 应用 | 用途 | 入口 |
| --- | --- | --- |
| [哨兵记录仪](apps/evui.sentry-viewer/manifest.json) | 实时画面、事件回放、导出与推送 | 首页 |
| [远程](apps/evui.remote/manifest.json) | 远程访问、屏幕视频与 SSH | 设置 |
| [车机热点](apps/evui.hotspot/manifest.json) | 5 GHz 车机热点与车机蜂窝流量共享，可供投屏复用 | 设置 |
| [自动化](apps/evui.automation/manifest.json) | 按时间与车辆状态执行规则 | 设置 |
| [行程记录](apps/evui.trips/manifest.json) | 行驶和停车耗电统计 | 设置 |
| [文件和终端](apps/evui.files/manifest.json) | 管理文件、执行命令，需要最高权限 | 商店选装 |
| [商店](apps/evui.store/manifest.json) | 安装应用、管理软件源、检查更新 | 首页 |

表格列出已收录的应用。车上能下载的版本由最新签名索引决定。EVUI 投屏随系统安装包提供。

## 维护者发布

需要 Python 3.10+，发布到 GitHub 时需要已登录的 GitHub CLI。以下示例假定两个仓库分别位于同级的 `EvuiOS` 和 `evuios-store` 目录。编译环境与主仓库相同。

### 首次准备

应用沿用原发布者签名。另用一对密钥签署商店目录，私钥只在本机使用。已有密钥时跳过生成步骤。默认密钥目录可通过 `EVUIOS_SIGNING_KEY_DIR` 指定。

```bash
cd ../EvuiOS
cargo build --release --locked -p evpkg-cli
KEYS="${EVUIOS_SIGNING_KEY_DIR:-$HOME/.config/evuios/keys}"
target/release/evpkg keygen "$KEYS/store"
cd ../evuios-store
```

备份商店密钥。主仓库构建系统包只需读取 `store/publisher.pub`。商店发布使用 `store/publisher.secret` 和两份公钥，官方应用签名私钥只由主仓库打包步骤使用。

### 发布应用

1. 在主仓库调整应用版本并提交。运行以下命令构建公开应用，同步本仓库的上架资料。只发布社区应用时可以复用已有的官方签名包。

```bash
INBOX="$(mktemp -d)"
(cd ../EvuiOS && ./scripts/pack_apps.sh "$INBOX")
python3 scripts/catalog.py sync ../EvuiOS
git diff -- apps/
```

2. 按[审核流程](CONTRIBUTING.md)准备社区包，把所有已收录版本的包及同名签名文件放入同一个 `$INBOX`。检查并合并清单变动。每次都发布完整目录，避免旧应用从更新列表消失。

3. 在本机预览。使用 `store-年月日.序号` 格式的新标签。脚本先运行 `evpkg review`，再使用 `evpkg repo` 核验每个包的签名、生成并签署索引。实际权限、名称、版本或签名不符时停止。应用图标、介绍和更新说明从包中读取。

```bash
python3 scripts/catalog.py build store-20261228.1 \
  --packages "$INBOX" --evpkg ../EvuiOS/target/release/evpkg
```

4. 确认审核结果后，在商店仓库最新的干净 main 上，用新的标签运行相同命令并加上 `--publish`。发布任务只上传清单里的应用包、`repo.json` 和 `repo.json.sig.json`。包的原签名包含在索引内。下载链接固定到发布标签，发布后保留旧版本。

系统 OTA 和车辆对照表由主仓库单独发布。商店签名不授予系统更新权限。PR 检查无需接触私钥，也不会自动发布。
