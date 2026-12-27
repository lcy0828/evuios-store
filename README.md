# EvuiOS 应用商店

这里维护 [EvuiOS](https://github.com/lcy0828/evuios) 的应用上架清单、审核和下架记录。商店客户端与系统自带应用的源码在 [EvuiOS 主仓库](https://github.com/lcy0828/evuios/tree/main/packages)，车机投屏客户端源码在 [evui-connect 仓库](https://github.com/lcy0828/evui-connect)。更新一个应用时，可以独立发布商店目录，车主无需重装系统。

> **开放与安全原则**：EvuiOS 向社区开放包括 `root`、系统覆写模块（`module`）和原生程序（`native`）在内的全部能力，均可上架官方商店。纯网页 / WASM 沙箱应用开源闭源均可；申请 `root` 或携带 `module` / `native` / ELF 二进制的社区应用，只需在清单中提供公开源码仓库 `source` 与精确 `commit` 供审计和复现构建（闭源高权限应用仍可通过自建第三方软件源分发）。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

[提交应用](CONTRIBUTING.md) · [下载 EvuiOS](https://dl.evui.cn/) · [报告问题](https://github.com/lcy0828/evuios-store/issues)

## 车主使用

在车机「商店 → 更新」里检查应用更新，系统升级仍在「设置 → 高级」。正式安装包带有商店公钥，首次运行会自动添加商店源。车主移除后不会自动加回。

也可以在「商店 → 软件源」手动添加下面的地址。旧版手动添加时，请先核对发布者。

```text
https://dl.evui.cn/store/repo.json
```

## 官方应用

| 应用 | 用途 | 入口 |
| --- | --- | --- |
| [EVUI 投屏](apps/evui.connect/manifest.json) | 车机原生 EVUI / 无线 CarPlay / CarLife 投屏（源码见 [evui-connect](https://github.com/lcy0828/evui-connect)） | 首页 |
| [哨兵记录仪](apps/evui.sentry-viewer/manifest.json) | 实时画面、事件回放、导出与推送 | 首页 |
| [远程](apps/evui.remote/manifest.json) | 远程访问、屏幕视频与 SSH | 设置 |
| [车机热点](apps/evui.hotspot/manifest.json) | 5 GHz 车机热点与车机蜂窝流量共享，可供投屏复用 | 设置 |
| [自动化](apps/evui.automation/manifest.json) | 按时间与车辆状态执行规则 | 设置 |
| [行程记录](apps/evui.trips/manifest.json) | 行驶和停车耗电统计 | 设置 |
| [文件和终端](apps/evui.files/manifest.json) | 管理文件、执行命令，需要最高权限 | 商店选装 |
| [商店](apps/evui.store/manifest.json) | 安装应用、管理软件源、检查更新 | 首页 |

表格列出已收录的应用。车上能下载的版本由最新签名索引决定。EVUI 投屏既随系统安装包内置，也可通过商店独立更新。

## 维护者发布

需要 Python 3.10+。在本地虚拟环境中安装 `cryptography`，并准备支持签名校验的 OpenSSH。以下示例假定两个仓库分别位于同级的 `EvuiOS` 和 `evuios-store` 目录。编译环境与主仓库相同。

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
# 如需同步发布 EVUI 投屏，先构建 evui-connect 并用官方私钥打包至 $INBOX：
# (cd ../evui-connect && ./tesla-native/scripts/build_evpkg.sh)
# ../EvuiOS/target/release/evpkg pack ../evui-connect/tesla-native/dist/evui.connect --out "$INBOX" --key "${EVUIOS_SIGNING_KEY_DIR:-$HOME/.config/evuios/keys}/official/publisher.secret"
python3 scripts/catalog.py sync ../EvuiOS --extra ../evui-connect/tesla-native/evpkg
git diff -- apps/
```

2. 按[审核流程](CONTRIBUTING.md)准备社区包，把所有已收录版本的包及同名签名文件放入同一个 `$INBOX`。检查并合并清单变动。每次都发布完整目录，避免旧应用从更新列表消失。

3. 在本机预览。使用 `store-年月日.序号` 格式的新标签。脚本先运行 `evpkg review`，再使用 `evpkg repo` 核验每个包的签名、生成并签署索引。实际权限、名称、版本或签名不符时停止。应用图标、介绍和更新说明从包中读取。

```bash
python3 scripts/catalog.py build store-20261228.1 \
  --packages "$INBOX" --evpkg ../EvuiOS/target/release/evpkg
```

4. 在与审核清单一致的提交上校验，确认版本后再加上 `--deploy`。分别用环境变量 `EVUIOS_DOWNLOAD_HOST` 和 `EVUIOS_DOWNLOAD_DIR` 指定 SSH 登录目标和下载站专用目录。先核对并保存主机指纹。服务端需要 bash、Python 3、GNU tar、coreutils 和 flock。

```bash
python3 scripts/publish.py store store-20261228.1 dist/store-20261228.1
python3 scripts/publish.py store store-20261228.1 dist/store-20261228.1 --deploy
```

### 发布系统

在主仓库的干净发布提交上运行 `./scripts/release.sh`。回到商店仓库，传入与系统版本相符的标签。发布时会用安装包大小和版本生成下载页。

```bash
python3 scripts/publish.py system v0.2.2 ../EvuiOS/dist/release
python3 scripts/publish.py system v0.2.2 ../EvuiOS/dist/release --deploy
```

### 站点约定

- 下载站只读，HTTPS 根目录对应专用目录下的 `public`。首页取自 `system/current/index.html`，`/install.sh` 指向 `system/current/install.sh`，里面固定了本版车机脚本的 SHA-256。两个频道的 `repo.json` 和 `repo.json.sig.json` 分别指向各自的 `current` 目录。系统频道还提供 `evuios.sh`、`evuios-linux-amd64.tar.gz`、`SHA256SUMS` 和 `SHA256SUMS.sig` 的最新版。以上入口每次请求均需重新验证缓存。
- 固定版本在 `/<频道>/releases/<标签>/` 下，可长期缓存。下载页脚本 `download.js` 跟随系统版本。禁用目录列表，仅允许访问发布文件。临时上传目录在站点根目录外。
- 发布工具只上传指定文件，传输后检查 SHA-256，拒绝同名版本和不递增的索引序列号，再原子切换对应频道的 `current` 软链接。保留旧版本。发布后请核对线上索引和下载文件。要撤回版本，请使用更高序列号重新签发目录。
- 应用签名包含在商店索引内。系统 OTA 和车辆对照表使用独立的[系统索引](https://dl.evui.cn/system/repo.json)。商店签名不授予系统更新权限。
- 签名私钥始终留在本地。PR 检查无需接触私钥，也不会自动发布。构建脚本的 `--publish` 仅用于另发 GitHub 镜像，默认分发不需要这个选项。
