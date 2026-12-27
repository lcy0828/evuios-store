import copy
import json
from pathlib import Path
import tempfile
import unittest

import catalog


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
