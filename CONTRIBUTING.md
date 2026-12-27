# 提交应用

应用源码可以留在自己的仓库。提交前请确认有权分发应用、图标和所用资源，说明需要联网的功能、发送的数据、权限和运行条件。请勿在 PR 或日志中放入账号、密钥、车架号、坐标或车主截图。

## 提交新版本

1. 按 [EvuiOS 开发指南](https://github.com/lcy0828/evuios/blob/main/docs/DEVELOPER_GUIDE.md) 生成应用包，用自己的发布者密钥签名。更新沿用原密钥。将 `应用标识-版本.evpkg` 和同名的 `.evpkg.sig.json` 发布到你自己的 GitHub Release。
2. 在 `apps/应用标识/manifest.json` 填写审核资料。使用稳定版号，权限按名称排序，信息须和包里的 `evpkg.json` 一致。`evui.` 前缀保留给官方应用。社区应用增加固定的发布页和包的 SHA-256。可以用 `shasum -a 256 文件.evpkg` 计算。
3. 运行 `python3 scripts/catalog.py check`，提交 PR。只提交清单，安装包留在 Release。PR 讨论和合并记录是审核记录。

下面是格式示例，提交时请替换示例链接和摘要。

```json
{
  "app_id": "community.clock",
  "version": "1.0.0",
  "name": "时钟",
  "summary": "显示当地时间",
  "category": "工具",
  "permissions": { "required": [], "optional": [] },
  "release": "https://github.com/example/clock/releases/tag/v1.0.0",
  "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
}
```

## 审核与下架

- 维护者从固定发布页取得包和签名，核对 SHA-256、发布者及版本。运行 `evpkg review 文件.evpkg`，有旧版时附加 `--old 旧文件.evpkg`。检查新增权限、网络访问、原生程序和车辆操作。含最高权限的应用需明确说明用途及影响。
- 审核通过的包保留原作者签名。合并清单后由维护者本地发布，变更过的包需重新审核。领取更新的车机继续核对应用发布者。
- 撤下版本时在 `withdrawn.json` 中追加记录，并将清单升级到安全版本。撤下全部版本时移除该清单，省略记录中的 `versions`。重新发布目录后，用户从此源安装的受影响版本会收到提示，是否停用由用户决定。请保留历史下架记录。

```json
[
  {
    "app_id": "community.clock",
    "versions": ["1.0.0"],
    "reason": "此版本在切换时区后显示错误，请升级到 1.0.1"
  }
]
```
