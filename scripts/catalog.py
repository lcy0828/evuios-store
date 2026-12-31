#!/usr/bin/env python3
"""Review app listings and assemble a signed, app-only EvuiOS release."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPO = "lcy0828/evuios-store"
LABEL = r"[a-z][a-z0-9-]{0,30}[a-z0-9]"
APP = re.compile(rf"{LABEL}\.{LABEL}")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
DIGEST = re.compile("[0-9a-f]{64}")
COMMIT_SHA = re.compile("[0-9a-f]{40}")
SOURCE_REPO = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+")
FIELDS = ("app_id", "version", "name", "summary", "category", "permissions")
AUDIT_REQUIRED_CAPS = frozenset({"root"})
ELF_MAGIC = b"\x7fELF"


def require(condition, why):
    if not condition:
        raise ValueError(why)


def read(path):
    require(path.is_file() and not path.is_symlink(), f"缺少普通文件 {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def listing(manifest):
    # Only reviewed fields from the public manifest. No paths, build settings or keys.
    result = {k: manifest.get(k) or "" for k in FIELDS}
    perms = manifest.get("permissions", {})
    result["permissions"] = {
        kind: sorted(p["cap"] for p in perms.get(kind, [])) for kind in ("required", "optional")
    }
    return result


def sync_official(platform, extra_manifests=()):
    sources = list(sorted((platform / "packages").glob("evui.*/evpkg.json")))
    for extra in extra_manifests:
        p = Path(extra)
        if p.is_dir():
            p = p / "evpkg.json"
        require(p.is_file() and not p.is_symlink(), f"缺少官方应用清单 {p}")
        sources.append(p)
    for path in sources:
        item = listing(read(path))
        name = item["app_id"]
        require(APP.fullmatch(name) and name.startswith("evui."), f"官方应用标识有误：{name}")
        if path.parent.parent.name == "packages":
            require(path.parent.name == name, "官方应用标识和目录不一致")
        folder = ROOT / "apps" / name
        out = folder / "manifest.json"
        require(not folder.is_symlink() and not out.is_symlink(), f"{name} 不允许链接")
        folder.mkdir(exist_ok=True)
        out.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate(item, name):
    require(APP.fullmatch(name) and "--" not in name and item["app_id"] == name, f"{name} 应用标识有误")
    fields = set(FIELDS)
    optional_fields = set()
    if not name.startswith("evui."):
        fields.update(("release", "sha256"))
        optional_fields.update(("source", "commit"))
        require(re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/releases/tag/[\w.-]+", item["release"]),
                f"{name} 请指定 GitHub Release 的固定版本页")
        require(DIGEST.fullmatch(item["sha256"]), f"{name} 请填写包的 SHA-256")
        has_source = "source" in item or "commit" in item
        if has_source:
            require("source" in item and "commit" in item, f"{name} source 与 commit 必须成对填写")
            require(isinstance(item["source"], str) and SOURCE_REPO.fullmatch(item["source"]),
                    f"{name} source 请填写公开的 GitHub 仓库地址（https://github.com/owner/repo）")
            require(isinstance(item["commit"], str) and COMMIT_SHA.fullmatch(item["commit"]),
                    f"{name} commit 请填写 40 位小写 Git 提交 SHA")
    actual_fields = set(item)
    require(fields <= actual_fields <= (fields | optional_fields), f"{name} 字段不完整或含额外字段")
    require(VERSION.fullmatch(item["version"]), f"{name} 需要稳定版号 x.y.z")
    for k in ("name", "summary", "category"):
        require(isinstance(item[k], str) and item[k].strip() and item[k].isprintable(), f"{name} 的 {k} 无效")
    require(set(item["permissions"]) == {"required", "optional"}, f"{name} 权限字段不完整")
    caps = []
    for values in item["permissions"].values():
        require(isinstance(values, list) and all(re.fullmatch(r"[a-z][a-z0-9_.-]*", c) for c in values),
                f"{name} 权限名有误")
        caps.extend(values)
    require(len(set(caps)) == len(caps), f"{name} 权限重复")
    if not name.startswith("evui.") and (set(caps) & AUDIT_REQUIRED_CAPS):
        require("source" in item and "commit" in item,
                f"{name} 申请了最高权限（root），上架官方商店需填写公开源码仓库 source 与 40 位 commit 以便审计和复现构建")


def catalog(root=ROOT):
    items = {}
    for folder in sorted((root / "apps").iterdir()):
        require(folder.is_dir() and not folder.is_symlink(), "apps 下只接受应用目录")
        item = read(folder / "manifest.json")
        validate(item, folder.name)
        items[folder.name] = item
    withdrawn = read(root / "withdrawn.json")
    require(isinstance(withdrawn, list), "下架记录应为数组")
    for w in withdrawn:
        name, versions = w["app_id"], w.get("versions", [])
        require(APP.fullmatch(name) and "--" not in name and set(w) <= {"app_id", "versions", "reason"}, "下架记录字段有误")
        require(isinstance(versions, list) and all(VERSION.fullmatch(v) for v in versions), f"{name} 下架版本有误")
        require(0 < len(w["reason"].strip()) <= 200 and w["reason"].isprintable(), f"{name} 请说明下架原因")
        require(name not in items or (versions and items[name]["version"] not in versions), f"{name} 待上架版本已撤下")
        if not versions:
            w.pop("versions", None)
    require(items or withdrawn, "目录为空")
    return items, withdrawn


def pubkey(path):
    require(path.is_file() and not path.is_symlink(), f"请准备 {path.parent.name}/publisher.pub")
    key = path.read_text().strip().lower()
    require(DIGEST.fullmatch(key), "发布公钥格式错误")
    return key


def verify(index, items, base, official):
    require(index["schema"] == "evuios-repo/v2" and index["repo_id"] == "evui.store", "目录格式错误")
    require(not ({"platform", "car_table"} & set(index)), "商店不能分发系统更新或车辆对照表")
    seen = set()
    for entry in index["packages"]:
        actual = listing(entry["manifest"])
        name = actual["app_id"]
        require(name not in seen and name in items, f"{name} 重复或未经审核")
        seen.add(name)
        require(actual == {k: items[name][k] for k in FIELDS}, f"{name} 的版本、资料或权限与审核清单不一致")
        expected = f"{base}/{name}-{actual['version']}.evpkg"
        require(entry["download_url"] == expected, f"{name} 文件名不符")
        sig = entry["signature"]
        if name.startswith("evui."):
            require(sig["publisher_pubkey_hex"].lower() == official, f"{name} 缺少官方应用签名")
        else:
            require(sig["sha256_hex"].lower() == items[name]["sha256"], f"{name} 包内容与审核版本不一致")
    require(seen == set(items), "签名索引缺少已审核的应用")


def inspect_bundle(package, item):
    # Read the validated archive in place. Never extract or run submitted files.
    found = False
    is_official = item["app_id"].startswith("evui.")
    has_source_audit = bool(item.get("source") and item.get("commit"))
    with tarfile.open(package, "r|gz") as archive:
        for entry in archive:
            if not entry.isfile():
                continue
            name = Path(entry.name).name
            require(not name.endswith((".secret", ".key", ".p12", ".pfx", ".env"))
                    and name not in {".env", "id_ed25519", "id_rsa"}, f"{package.name} 含本地配置或密钥文件")
            data = archive.extractfile(entry)
            if entry.name == "evpkg.json":
                require(entry.size <= 2**20, "清单过大")
                raw_manifest = json.load(data)
                require(listing(raw_manifest) == {k: item[k] for k in FIELDS},
                        f"{package.name} 与审核清单不一致")
                if not is_official and not has_source_audit:
                    require("module" not in raw_manifest,
                            f"{package.name} 携带系统覆写模块（module）或自定义车辆对照表，上架官方商店需在 manifest.json 填写公开 source 与 commit 以便审计")
                    require("native" not in raw_manifest,
                            f"{package.name} 携带原生程序（native），上架官方商店需在 manifest.json 填写公开 source 与 commit 以便审计和复现构建")
                found = True
                continue
            if is_official and (
                (item["app_id"] == "evui.files" and entry.name == "native/files")
                or (item["app_id"] == "evui.connect" and entry.name == "bin/evui-tesla-daemon")
            ):
                blob = data.read()
                if blob.startswith(ELF_MAGIC):
                    if item["app_id"] == "evui.files":
                        # GUARDED_ROOTS in evui.files packs adjacent non-NUL Rust &str literals "/home" + "/root".
                        blob = blob.replace(b"/home/root/opt/games", b"", 1)
                    else:
                        # Public open-source Android Auto AAP head-unit handshake key in evui-android-auto/src/tls.rs.
                        blob = re.sub(
                            rb"-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAz3XWY2dR/H5Ym3G6TT[\s\S]{1500,1750}?-----END RSA PRIVATE KEY-----\n",
                            b"",
                            blob,
                            count=1,
                        )
                require(not re.search(rb"/Users/|/home/[a-z]|-----BEGIN [ A-Z0-9]*PRIVATE KEY-----", blob),
                        f"{package.name} 含本机路径或私钥标记")
                continue
            tail = b""
            first = True
            while block := data.read(2**20):
                if first and not is_official and not has_source_audit:
                    require(not block.startswith(ELF_MAGIC),
                            f"{package.name} 含原生 ELF 二进制文件（{entry.name}），上架官方商店需在 manifest.json 填写公开 source 与 commit 以便审计")
                first = False
                chunk = tail + block
                require(not re.search(rb"/Users/|/home/[a-z]|-----BEGIN [ A-Z0-9]*PRIVATE KEY-----", chunk),
                        f"{package.name} 含本机路径或私钥标记")
                tail = chunk[-96:]
    require(found, f"{package.name} 缺少应用清单")


def stage(args, work):
    items, withdrawn = catalog()
    official = pubkey(args.keys / "official/publisher.pub")
    store = pubkey(args.keys / "store/publisher.pub")
    require(official != store, "必须使用独立的商店签名密钥")
    base = f"https://dl.evui.cn/store/releases/{args.tag}"
    assets = []
    for name, item in items.items():
        file = f"{name}-{item['version']}.evpkg"
        package = work / file
        for part in (file, file + ".sig.json"):
            src = args.packages / part
            require(src.is_file() and not src.is_symlink(), f"缺少 {part}")
            shutil.copyfile(src, work / part)
        # evpkg checks the detached developer signature and scans the package, without running it.
        sig = read(work / (file + ".sig.json"))
        if name.startswith("evui."):
            require(sig["publisher_pubkey_hex"].lower() == official, f"{name} 发布者错误")
        else:
            require(sig["sha256_hex"].lower() == item["sha256"], f"{name} 的摘要不符")
        subprocess.run([args.evpkg, "review", package], check=True)
        inspect_bundle(package, item)
        assets.append(file)
    (work / "withdrawn.json").write_text(json.dumps(withdrawn, ensure_ascii=False))
    subprocess.run([args.evpkg, "repo", work, "--key", args.keys / "store/publisher.secret",
                    "--name", "EvuiOS 应用商店", "--id", "evui.store", "--base-url", base], check=True)
    sig = read(work / "repo.json.sig.json")
    require(sig["publisher_pubkey_hex"] == store, "商店公私钥不匹配")
    index = read(work / "repo.json")
    verify(index, items, base, official)
    require(index.get("withdrawn", []) == withdrawn, "下架记录不一致")
    return ["repo.json", "repo.json.sig.json", *assets]


def publish(args):
    require(re.fullmatch(r"store-[0-9]{8}\.[0-9]+", args.tag), "标签示例 store-20261228.1")
    out = ROOT / "dist" / args.tag
    out.parent.mkdir(exist_ok=True)
    require(not out.exists(), f"{out.name} 已存在，请用新标签")
    if args.publish:
        def git(*cmd):
            return subprocess.check_output(["git", "-C", ROOT, *cmd], text=True).strip()
        require(not git("status", "--porcelain"), "发布前请提交目录改动")
        head = git("rev-parse", "HEAD")
        require(head == git("ls-remote", f"https://github.com/{REPO}.git", "refs/heads/main").split()[0],
                "请从商店仓库最新的 main 发布")
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        work = Path(temp)
        assets = stage(args, work)
        release = work / "release"
        release.mkdir()
        for file in assets:
            (work / file).rename(release / file)
        release.rename(out)
    if args.publish:
        subprocess.run(["gh", "release", "create", args.tag, "--repo", REPO, "--target", head,
                        "--title", args.tag, "--notes", "EvuiOS 应用目录及经签名的应用包", "--latest",
                        *[out / f for f in assets]], check=True)
    else:
        print(f"仅在本机生成 {out}，未上传")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    commands.add_parser("check").set_defaults(action="check")
    sync = commands.add_parser("sync")
    sync.add_argument("platform", type=Path)
    sync.add_argument("--extra", action="append", default=[], type=Path,
                      help="额外同步的官方应用 evpkg.json 或所在目录（如 ../evui-connect/tesla-native/evpkg）")
    sync.set_defaults(action="sync")
    build = commands.add_parser("build")
    build.set_defaults(action="build")
    build.add_argument("tag")
    build.add_argument("--packages", required=True, type=Path)
    build.add_argument("--evpkg", default="evpkg")
    build.add_argument("--keys", type=Path, default=Path(os.environ.get("EVUIOS_SIGNING_KEY_DIR", "~/.config/evuios/keys")).expanduser())
    build.add_argument("--publish", action="store_true", help="发布到 GitHub Releases，默认只在本机生成")
    args = parser.parse_args()
    if args.action == "sync":
        sync_official(args.platform, args.extra)
    if args.action == "build":
        publish(args)
    else:
        items, withdrawn = catalog()
        print(f"共 {len(items)} 个应用，{len(withdrawn)} 条下架记录")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, TypeError, tarfile.TarError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"目录检查失败：{error}")
