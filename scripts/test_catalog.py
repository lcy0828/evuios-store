import copy
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

import catalog


def make_evpkg(path, manifest, extra_files=None):
    with tarfile.open(path, "w:gz") as archive:
        raw = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        info = tarfile.TarInfo("evpkg.json")
        info.size = len(raw)
        archive.addfile(info, io.BytesIO(raw))
        for rel, content in (extra_files or {}).items():
            finfo = tarfile.TarInfo(rel)
            finfo.size = len(content)
            archive.addfile(finfo, io.BytesIO(content))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.item = dict(app_id="evui.demo", name="示例", version="1.0.0", category="工具",
                         summary="测试应用", permissions={"required": ["apps"], "optional": []})
        self.folder = self.root / "apps" / self.item["app_id"]
        self.folder.mkdir(parents=True)
        (self.folder / "manifest.json").write_text(json.dumps(self.item))
        (self.root / "withdrawn.json").write_text("[]")
        self.items, _ = catalog.catalog(self.root)
        manifest = {**self.item, "permissions": {"required": [{"cap": "apps"}]}}
        self.index = dict(schema="evuios-repo/v2", repo_id="evui.store", packages=[
            dict(manifest=manifest, download_url="https://test.invalid/evui.demo-1.0.0.evpkg",
                 signature=dict(publisher_pubkey_hex="official"))])

    def verify(self, index):
        catalog.verify(index, self.items, "https://test.invalid", "official")

    def test_only_the_reviewed_version_and_permissions(self):
        self.verify(self.index)
        for change in (dict(version="1.1.0"), dict(permissions={"required": [{"cap": "root"}]})):
            bad = copy.deepcopy(self.index)
            bad["packages"][0]["manifest"].update(change)
            with self.assertRaises(ValueError):
                self.verify(bad)

    def test_cannot_impersonate_official_or_add_an_ota(self):
        for field in ("platform", "car_table"):
            with self.assertRaises(ValueError):
                self.verify({**self.index, field: {}})
        self.index["packages"][0]["signature"]["publisher_pubkey_hex"] = "community"
        with self.assertRaises(ValueError):
            self.verify(self.index)

    def test_community_requires_exact_digest_and_fixed_release(self):
        app = "community.demo"
        item = {**self.item, "app_id": app, "sha256": "a" * 64, "release": "https://github.com/example/demo/releases/tag/v1"}
        catalog.validate(item, app)
        with self.assertRaises(ValueError):
            catalog.validate({**item, "release": "https://github.com/example/demo/releases/latest"}, app)
        self.items = {app: item}
        entry = self.index["packages"][0]
        entry["manifest"]["app_id"] = app
        entry["download_url"] = entry["download_url"].replace("evui.demo", app)
        entry["signature"] = {"publisher_pubkey_hex": "community", "sha256_hex": "a" * 64}
        self.verify(self.index)
        entry["signature"]["sha256_hex"] = "b" * 64
        with self.assertRaises(ValueError):
            self.verify(self.index)

    def test_incomplete_or_duplicate_catalog(self):
        for entries in ([], self.index["packages"] * 2):
            with self.assertRaises(ValueError):
                self.verify({**self.index, "packages": entries})

    def test_withdrawal_cannot_relist_same_version(self):
        file = self.root / "withdrawn.json"
        for versions in ([], ["1.0.0"], ["oops"]):
            file.write_text(json.dumps([dict(app_id="evui.demo", versions=versions, reason="暂停分发")]))
            with self.assertRaises(ValueError):
                catalog.catalog(self.root)
        file.write_text(json.dumps([dict(app_id="evui.demo", versions=["0.9.0"], reason="暂停分发")]))
        catalog.catalog(self.root)

    def test_community_root_requires_open_source_anchor(self):
        app = "community.roottool"
        base = {**self.item, "app_id": app, "sha256": "a" * 64,
                "release": "https://github.com/example/roottool/releases/tag/v1.0.0"}
        # Without source + commit, root community apps are rejected.
        for perms in ({"required": ["root"], "optional": []}, {"required": [], "optional": ["root"]}):
            with self.assertRaises(ValueError):
                catalog.validate({**base, "permissions": perms}, app)
        # With public source + 40-char commit SHA, community root apps ARE welcome!
        audited = {
            **base,
            "permissions": {"required": ["root"], "optional": []},
            "source": "https://github.com/example/roottool",
            "commit": "0123456789abcdef0123456789abcdef01234567",
        }
        catalog.validate(audited, app)
        # Malformed source/commit is rejected.
        with self.assertRaises(ValueError):
            catalog.validate({**audited, "commit": "main"}, app)
        with self.assertRaises(ValueError):
            catalog.validate({k: v for k, v in audited.items() if k != "commit"}, app)
        # Official evui.* apps built from official repos may declare root directly.
        official = {**self.item, "app_id": "evui.roottool", "permissions": {"required": ["root"], "optional": []}}
        catalog.validate(official, "evui.roottool")

    def test_community_bundle_allows_open_source_native_module_and_elf(self):
        app = "community.openpower"
        base_item = {**self.item, "app_id": app, "sha256": "a" * 64,
                     "release": "https://github.com/example/openpower/releases/tag/v1.0.0"}
        audited_item = {
            **base_item,
            "source": "https://github.com/example/openpower",
            "commit": "abcdef0123456789abcdef0123456789abcdef01",
        }
        base_manifest = {
            **base_item,
            "permissions": {"required": [{"cap": "apps"}], "optional": []},
        }
        # Pure web + WASM sandboxed community bundle passes even without source/commit.
        ok_pkg = self.root / f"{app}-1.0.0.evpkg"
        make_evpkg(ok_pkg, base_manifest, {
            "http/index.html": b"<html>ok</html>",
            "plugin.wasm": b"\x00asm\x01\x00\x00\x00",
        })
        catalog.inspect_bundle(ok_pkg, base_item)

        # Closed-source (no source/commit) native / module / ELF community bundles require source anchor.
        native_pkg = self.root / f"{app}-native.evpkg"
        make_evpkg(native_pkg, {**base_manifest, "native": {"service": "bin/run"}}, {"bin/run": b"\x7fELF\x02\x01\x01\x00"})
        with self.assertRaises(ValueError):
            catalog.inspect_bundle(native_pkg, base_item)
        # With source + commit declared, community native + ELF bundle IS allowed!
        catalog.inspect_bundle(native_pkg, audited_item)

        mod_pkg = self.root / f"{app}-module.evpkg"
        make_evpkg(mod_pkg, {**base_manifest, "module": {"files": "overlay"}}, {"overlay/a": b"x"})
        with self.assertRaises(ValueError):
            catalog.inspect_bundle(mod_pkg, base_item)
        # With source + commit declared, community module overlay IS allowed!
        catalog.inspect_bundle(mod_pkg, audited_item)

        # Smuggled ELF without source/commit is rejected, but passes when source + commit is provided.
        elf_pkg = self.root / f"{app}-elf.evpkg"
        make_evpkg(elf_pkg, base_manifest, {"assets/helper": b"\x7fELF\x02\x01\x01\x00"})
        with self.assertRaises(ValueError):
            catalog.inspect_bundle(elf_pkg, base_item)
        catalog.inspect_bundle(elf_pkg, audited_item)

        # Official evui.* bundle with root + native + ELF passes directly.
        off_item = {**self.item, "app_id": "evui.nativeapp", "permissions": {"required": ["root"], "optional": []}}
        off_manifest = {
            **off_item,
            "permissions": {"required": [{"cap": "root"}], "optional": []},
            "native": {"service": "bin/run", "root": True},
        }
        off_pkg = self.root / "evui.nativeapp-1.0.0.evpkg"
        make_evpkg(off_pkg, off_manifest, {"bin/run": b"\x7fELF\x02\x01\x01\x00"})
        catalog.inspect_bundle(off_pkg, off_item)
