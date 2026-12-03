import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from minipbx import github_update
from minipbx.api import create_app
from minipbx.store import Configuration, Store
from tests.test_minipbx import ADMIN, HEADER, FakeAsterisk


class GithubUpdateTests(unittest.TestCase):
    def test_only_newer_verified_release_is_eligible(self):
        release = {"tag_name": "v0.1.10", "draft": False, "prerelease": False, "assets": [{
            "name": github_update.ASSET, "state": "uploaded", "size": 500,
            "browser_download_url": f"https://github.com/{github_update.REPOSITORY}/releases/download/v0.1.10/{github_update.ASSET}",
            "digest": "sha256:" + 64 * "a",
        }]}
        self.assertEqual(github_update.release_asset(release, "v0.1.9")["sha256"], 64 * "a")
        self.assertIsNone(github_update.release_asset(release, "v0.1.10"))
        self.assertIsNone(github_update.release_asset({**release, "prerelease": True}, "v0.1.9"))
        release["assets"][0]["digest"] = None
        with self.assertRaises(ValueError):
            github_update.release_asset(release, "v0.1.9")

    def test_extracts_regular_version_file_and_checks_archive_root(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            archive = path / "test.tar.gz"
            for name in ("MiniPBX-LXC/VERSION", "other/VERSION"):
                with tarfile.open(archive, "w:gz") as writer:
                    member = tarfile.TarInfo(name)
                    member.size = 7
                    writer.addfile(member, io.BytesIO(b"v0.1.1\n"))
                if name.startswith("MiniPBX-LXC/"):
                    self.assertEqual((github_update.unpack(archive, path) / "VERSION").read_text(), "v0.1.1\n")
                else:
                    with self.assertRaises(ValueError):
                        github_update.unpack(archive, path)

    def test_update_requires_admin_and_rejects_downgrade(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            store = Store(root / "test.sqlite")
            store.set_admin(ADMIN)
            app = create_app(Configuration(store, FakeAsterisk(root / "runtime")), root)
            with (TestClient(app) as client,
                  patch.object(github_update, "installed", return_value="v0.1.1"),
                  patch.object(github_update, "request_update", return_value=True) as request):
                self.assertEqual(client.post("/api/updates", json={"version": "v0.1.2"}, headers=HEADER).status_code, 401)
                client.post("/api/login", json={"password": ADMIN}, headers=HEADER).raise_for_status()
                self.assertEqual(client.post("/api/updates", json={"version": "v0.1.0"}, headers=HEADER).status_code, 409)
                self.assertEqual(client.post("/api/updates", json={"version": "v0.1.2"}).status_code, 403)
                self.assertEqual(client.post("/api/updates", json={"version": "v0.1.2"}, headers=HEADER).status_code, 202)
                request.assert_called_once_with("v0.1.2")
