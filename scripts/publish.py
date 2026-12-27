#!/usr/bin/env python3
"""Verify a local release, then atomically activate it on the download host."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import tempfile
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from catalog import ROOT, VERSION, catalog, pubkey, require, verify

ARCHIVE = "evuios-linux-amd64.tar.gz"
ORIGIN = "https://dl.evui.cn"


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"缺少普通文件 {path.name}")
    return path.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def signed(data, sig, key):
    require(sig["publisher_pubkey_hex"] == key and sig["sha256_hex"] == digest(data), "签名公钥或摘要不符")
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(sig["signature_hex"]), hashlib.sha256(data).digest())


def check_system(files, index, tag, base, keys):
    require(index["repo_id"] == "evui.online" and not index["packages"], "系统目录有误")
    platform = index["platform"]
    require("v" + platform["version"] == tag and platform["download_url"] == f"{base}/{ARCHIVE}",
            "整机版本或地址不符")
    require(platform["sha256_hex"] == digest(files[ARCHIVE]) and
            platform["size_bytes"] == len(files[ARCHIVE]), "整机包不匹配")
    key = regular(keys / "release/id_ed25519.pub").split()
    require(key[0] == b"ssh-ed25519", "安装签名公钥无效")
    public = b" ".join(key[:2])
    require(re.search(rb'^CHECK_SHA256="[a-f0-9]{64}"$', files["evuios.sh"], re.M),
            "需要带有兼容性检查程序的车机 Shell")
    with tempfile.TemporaryDirectory() as tmp:
        signers, sig = Path(tmp) / "signers", Path(tmp) / "sig"
        signers.write_bytes(b"evuios-release " + public + b"\n")
        sig.write_bytes(files["SHA256SUMS.sig"])
        subprocess.run(["ssh-keygen", "-Y", "verify", "-f", signers, "-I", "evuios-release",
                        "-n", "evuios-release", "-s", sig], input=files["SHA256SUMS"], check=True)
    require(files["SHA256SUMS"].decode().splitlines() ==
            [f"{digest(files[name])}  {name}" for name in (ARCHIVE, "evuios.sh")], "安装文件校验失败")


def collect(channel, tag, folder, keys):
    system = channel == "system"
    require((tag.startswith("v") and VERSION.fullmatch(tag[1:])) if system
            else re.fullmatch(r"store-[0-9]{8}\.[0-9]+", tag), "版本标签有误")
    base = f"{ORIGIN}/{channel}/releases/{tag}"
    files = {name: regular(folder / name) for name in ("repo.json", "repo.json.sig.json")}
    official = pubkey(keys / "official/publisher.pub")
    store = pubkey(keys / "store/publisher.pub")
    require(store != official, "商店必须使用独立签名")
    signed(files["repo.json"], json.loads(files["repo.json.sig.json"]), official if system else store)
    index = json.loads(files["repo.json"])
    require(index["schema"] == "evuios-repo/v2" and int(index["serial"]) > 0, "索引无效")
    if system:
        for name in (ARCHIVE, "evuios.sh", "SHA256SUMS", "SHA256SUMS.sig"):
            files[name] = regular(folder / name)
        check_system(files, index, tag, base, keys)
        bootstrap = regular(ROOT / "site/install.sh").decode()
        files["install.sh"] = bootstrap.replace("@VERSION@", tag).replace("@DIGEST@", digest(files["evuios.sh"])).encode()
        page = regular(ROOT / "site/index.html").decode()
        files["index.html"] = page.replace("@VERSION@", tag).replace(
            "@SIZE@", f"{len(files[ARCHIVE]) / 2**20:.1f} MiB").encode()
        files["download.js"] = regular(ROOT / "site/download.js")
    else:
        items, withdrawn = catalog()
        verify(index, items, base, official)
        require(index.get("withdrawn", []) == withdrawn, "下架记录不一致")
        for entry in index["packages"]:
            name = entry["download_url"].split("/")[-1]
            data = regular(folder / name)
            require(len(data) == entry["size_bytes"], f"{name} 长度不符")
            signed(data, entry["signature"], entry["signature"]["publisher_pubkey_hex"])
            files[name] = data
    return files


# Receive only the verified allowlist, outside the web root. A failed transfer
# leaves the old version live. Serialize promotions and refuse index rollback.
PROMOTE = r"""
set -euo pipefail
cd "$1"
channel=$2
tag=$3
umask 022
tmp=$(mktemp -d .incoming.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/release"
tar -xf - --no-same-owner -C "$tmp/release"
(
  cd "$tmp/release"
  sha256sum --check SHA256.upload
  rm SHA256.upload
)
exec 9>".publish.lock"
flock 9
root="public/$channel"
mkdir -p "$root/releases"
if [ -L "$root/current" ]; then
  python3 -c 'import json,sys
def serial(path):
    with open(path) as src:
        return int(json.load(src)["serial"])
if serial(sys.argv[1]) >= serial(sys.argv[2]):
    raise SystemExit("Index serial must increase")' "$root/current/repo.json" "$tmp/release/repo.json"
fi
test ! -e "$root/releases/$tag" || { echo "Version already exists" >&2; exit 1; }
mv -T "$tmp/release" "$root/releases/$tag"
ln -s "releases/$tag" "$tmp/current"
mv -Tf "$tmp/current" "$root/current"
"""


def deploy(files, host, destination, channel, tag):
    require(destination.startswith("/") and destination != "/", "请指定站点的独立目录")
    checksum = "".join(f"{digest(data)}  {name}\n" for name, data in files.items()).encode()
    remote = shlex.join(["bash", "-c", PROMOTE, "publish", destination, channel, tag])
    with tempfile.TemporaryFile() as stream:
        with tarfile.open(fileobj=stream, mode="w") as tar:
            for name, data in {**files, "SHA256.upload": checksum}.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o644
                info.mtime = int(time.time())
                tar.addfile(info, io.BytesIO(data))
        stream.seek(0)
        subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                        "-oConnectTimeout=10", "--", host, remote], stdin=stream, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["store", "system"])
    parser.add_argument("tag")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--deploy", action="store_true", help="上传并切换版本，默认仅校验")
    args = parser.parse_args()
    keys = Path(os.environ.get("EVUIOS_SIGNING_KEY_DIR", "~/.config/evuios/keys")).expanduser()
    files = collect(args.channel, args.tag, args.folder, keys)
    print(f"{args.tag} 本地校验通过，{len(files)} 个文件", flush=True)
    if args.deploy:
        deploy(files, os.environ["EVUIOS_DOWNLOAD_HOST"], os.environ["EVUIOS_DOWNLOAD_DIR"],
               args.channel, args.tag)
        print(f"已切换至 {args.tag}，请检查 {ORIGIN}/{args.channel}/repo.json")


if __name__ == "__main__":
    try:
        main()
    except InvalidSignature:
        raise SystemExit("Ed25519 签名无效")
    except (OSError, KeyError, ValueError, TypeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"发布失败：{error}")
