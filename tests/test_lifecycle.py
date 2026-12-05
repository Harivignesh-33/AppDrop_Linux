import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from appdrop.backends import deb
from appdrop.services.manager import ERROR, Manager, Review
from fixtures import IsolatedTestCase, PNG, requires, squashfs, write_appimage


class LifecycleTest(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.manager = Manager()
        self.manager.registry.set("destination", str(self.root / 'install "with" % symbols'))
        self.source = write_appimage(self.root / "Demo App.AppImage")
        self.log = []

    def test_install_register_remove_and_record_history(self):
        review = self.manager.inspect(self.source)
        self.assertIsInstance(review, Review)
        self.assertFalse(review.blocked)
        self.assertEqual(review.name, "Demo App")
        self.manager.install(review, self.log.append)
        [(app, state)] = self.manager.inventory()
        self.assertEqual(state, "Available")
        self.assertTrue(app["managed"])
        path = self.manager.launch_target(app)
        self.assertEqual(self.source.read_bytes(), path.read_bytes())
        self.assertTrue(os.access(path, os.X_OK))
        launcher = Path(app["launcher"])
        self.assertIn("%%", launcher.read_text())

        again = self.manager.inspect(self.source)
        self.assertTrue(again.blocked)
        self.assertIn("already installed", again.checks[0].title)
        self.assertTrue(any("already in the install folder" in check.title for check in again.checks))

        plan = self.manager.removal_review(app)
        self.assertIn("User data", plan.summary)
        self.assertEqual(plan.reclaimable, self.source.stat().st_size)
        result = self.manager.remove(app, self.log.append)
        self.assertIn("Removed Demo App", result["message"])
        self.assertTrue(self.source.exists())
        self.assertFalse(path.exists())
        self.assertFalse(launcher.exists())
        self.assertEqual(list(self.manager.inventory()), [])
        self.manager.registry.begin("Install", "Interrupted sample")
        self.assertEqual(self.manager.recover()["interrupted"], 1)
        self.assertEqual(
            [record["result"] for record in self.manager.registry.history()],
            ["Interrupted", "Verified", "Verified"],
        )

    def test_failed_install_is_recorded_and_leaves_nothing_behind(self):
        review = self.manager.inspect(self.source)
        with patch("appdrop.services.desktop.register", side_effect=ValueError("launcher failed")):
            with self.assertRaisesRegex(ValueError, "launcher failed"):
                self.manager.install(review, self.log.append)
        self.assertEqual(list(self.manager.destination().iterdir()), [])
        self.assertEqual(self.manager.registry.list_apps(), [])
        [event] = self.manager.registry.history()
        self.assertEqual(event["result"], "Failed")
        self.assertIn("launcher failed", event["log"])

    def test_removal_refuses_replaced_copy(self):
        self.manager.install(self.manager.inspect(self.source), self.log.append)
        [(app, _)] = self.manager.inventory()
        path = Path(app["path"])
        path.rename(path.with_suffix(".old"))
        path.write_text("replacement")
        with self.assertRaisesRegex(ValueError, "could not verify ownership"):
            self.manager.remove(app, self.log.append)
        self.assertEqual(path.read_text(), "replacement")
        self.assertTrue(Path(app["launcher"]).exists())

    def test_externally_deleted_app_needs_attention(self):
        self.manager.install(self.manager.inspect(self.source), self.log.append)
        [(app, _)] = self.manager.inventory()
        Path(app["path"]).unlink()
        [(_, state)] = self.manager.inventory()
        self.assertEqual(state, "Changed or removed externally")

    @requires("mksquashfs", "unsquashfs")
    def test_embedded_name_icon_and_version_reach_the_launcher(self):
        payload = squashfs(
            {"usr/share/applications/notes.desktop":
                 b"[Desktop Entry]\nName=Field Notes\nComment=Write it down\nX-AppImage-Version=2.4.1\nIcon=notes\n",
             "notes.png": PNG},
            {"notes.desktop": "usr/share/applications/notes.desktop", ".DirIcon": "notes.png"},
        )
        source = write_appimage(self.root / "notes-x86_64.AppImage", payload)
        review = self.manager.inspect(source)
        self.assertEqual((review.name, review.version, review.comment), ("Field Notes", "2.4.1", "Write it down"))
        self.assertEqual(review.icon_type, "png")
        self.manager.install(review, self.log.append)
        [(app, _)] = self.manager.inventory()
        self.assertEqual(app["name"], "Field Notes")
        self.assertEqual(Path(app["icon"]).read_bytes(), PNG)
        entry = Path(app["launcher"]).read_text()
        self.assertIn(f"Icon={app['icon']}", entry)
        self.assertIn("Comment=Write it down", entry)
        self.manager.remove(app, self.log.append)
        self.assertFalse(Path(app["icon"]).exists())

    def test_discovery_distinguishes_deb_ownership_from_other_launchers(self):
        system = "/usr/share/applications/winclip.desktop"
        other = str(self.root / "custom.desktop")
        with patch.object(deb, "desktop_owners", return_value={system: ("winclip", "1.0", 4096, True)}), \
                patch.object(deb, "available", return_value=True):
            rows = dict((app["name"], app) for app, _ in self.manager.inventory([
                (system, "WinClip"),
                (other, "Custom"),
            ]))
            self.assertEqual(rows["WinClip"]["id"], "winclip")
            self.assertTrue(rows["WinClip"]["removable"])
            self.assertFalse(rows["Custom"]["removable"])
            with self.assertRaisesRegex(ValueError, "tool you used to install it"):
                self.manager.removal_review(rows["Custom"])
            with patch.object(deb, "plan_remove") as plan:
                review = self.manager.removal_review(rows["WinClip"])
                self.assertEqual(review.name, "WinClip")
                self.assertTrue(review.system)
                plan.assert_called_once_with("winclip", "1.0")
            with patch.object(deb, "desktop_owners", return_value={}):
                with self.assertRaisesRegex(ValueError, "owning package changed"):
                    self.manager.removal_review(rows["WinClip"])

    def test_managed_deb_reuses_its_system_launcher(self):
        self.manager.registry.save({"id": "notes", "format": "DEB", "name": "Notes", "version": "1.0",
                                    "source": "/tmp/notes.deb", "size": 2048})
        launcher = "/usr/share/applications/notes.desktop"
        with patch.object(deb, "desktop_owners", return_value={launcher: ("notes", "1.0", 2048, True)}), \
                patch.object(deb, "available", return_value=True), \
                patch.object(deb, "installed_version", return_value="1.0"):
            [(app, state)] = self.manager.inventory([(launcher, "Notes")])
        self.assertEqual(state, "Available")
        self.assertTrue(app["managed"])
        self.assertEqual(app["icon_desktop"], launcher)
        self.assertEqual(self.manager.launch_target(app), Path(launcher))

    def test_dpkg_ownership_requires_an_installed_unambiguous_owner(self):
        desktop_files = (
            "winclip: /usr/share/applications/winclip.desktop\n"
            "winclip, another: /usr/share/applications/shared.desktop\n"
            "old: /usr/share/applications/old.desktop"
        )
        installed = "old\tconfig-files\t1.0\t6\t\t\nwinclip\tinstalled\t2.0\t4\t\t"
        with patch.object(deb.os, "access", return_value=True), \
                patch.object(deb, "_status_key", return_value=None), \
                patch.object(deb, "command", side_effect=[installed, desktop_files]):
            self.assertEqual(deb.desktop_owners(), {
                "/usr/share/applications/winclip.desktop": ("winclip", "2.0", 4096, True),
            })


    def test_dpkg_ownership_is_cached_until_the_status_file_changes(self):
        status = self.root / "status"
        status.write_text("one")
        reads = [{"/a.desktop": ("a", "1", 1, True)}, {"/b.desktop": ("b", "1", 1, True)}]
        with patch.object(deb, "_DPKG_STATUS", str(status)), \
                patch.object(deb, "_owners_cache", {"key": None, "value": {}}), \
                patch.object(deb, "_read_desktop_owners", side_effect=reads) as read:
            self.assertIn("/a.desktop", deb.desktop_owners())
            deb.desktop_owners()["/a.desktop"] = "callers cannot corrupt the cache"
            self.assertEqual(deb.desktop_owners()["/a.desktop"][0], "a")
            self.assertEqual(read.call_count, 1)
            status.write_text("two, after an install")
            self.assertIn("/b.desktop", deb.desktop_owners())
            self.assertEqual(read.call_count, 2)


class PreflightTest(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.manager = Manager()
        self.manager.registry.set("destination", str(self.root / "apps"))

    def errors(self, review):
        return [check.title for check in review.checks if check.state == ERROR]

    def test_wrong_architecture_blocks_install(self):
        source = write_appimage(self.root / "arm.AppImage", machine=183)
        review = self.manager.inspect(source)
        self.assertEqual(self.errors(review), ["Built for a different processor"])
        with self.assertRaisesRegex(ValueError, "targets aarch64"):
            self.manager.install(review, lambda _message: None)

    def test_insufficient_space_blocks_install(self):
        source = write_appimage(self.root / "big.AppImage")
        usage = shutil._ntuple_diskusage(10**9, 10**9 - 10, 10)
        with patch("appdrop.backends.appimage.shutil.disk_usage", return_value=usage):
            review = self.manager.inspect(source)
        self.assertIn("Not enough free space", self.errors(review))

    @unittest.skipIf(os.geteuid() == 0, "root can write anywhere")
    def test_unwritable_destination_blocks_install(self):
        locked = self.root / "locked"
        locked.mkdir(mode=0o500)
        self.addCleanup(locked.chmod, 0o700)
        self.manager.registry.set("destination", str(locked / "apps"))
        review = self.manager.inspect(write_appimage(self.root / "tool.AppImage"))
        self.assertIn("The install folder is not writable", self.errors(review))

    def test_legacy_runtime_warns_without_fuse2(self):
        source = write_appimage(self.root / "old.AppImage", legacy_fuse=True)
        with patch("appdrop.backends.appimage.fuse2_installed", return_value=False):
            review = self.manager.inspect(source)
        self.assertFalse(review.blocked)
        self.assertIn("Needs FUSE 2 to start", review.warnings)

    def test_not_a_package_is_explained(self):
        text = self.root / "notes.txt"
        text.write_text("hello")
        with self.assertRaisesRegex(ValueError, "isn't an AppImage or a DEB package"):
            self.manager.inspect(text)


class RecoveryTest(IsolatedTestCase):
    def test_recover_removes_only_staging_files(self):
        manager = Manager()
        folder = self.root / "apps"
        folder.mkdir()
        manager.registry.set("destination", str(folder))
        (folder / ".appdrop-abc123").write_bytes(b"partial")
        (folder / "Keep.AppImage").write_bytes(b"app")
        (folder / ".appdrop-link").symlink_to(folder / "Keep.AppImage")
        report = manager.recover()
        self.assertEqual(report, {"interrupted": 0, "staging_removed": 1})
        self.assertEqual(sorted(entry.name for entry in folder.iterdir()), [".appdrop-link", "Keep.AppImage"])

    def test_destination_validation(self):
        manager = Manager()
        with self.assertRaisesRegex(ValueError, "absolute"):
            manager.set_destination("relative/path")
        blocker = self.root / "file"
        blocker.write_text("x")
        with self.assertRaisesRegex(ValueError, "is a file"):
            manager.set_destination(blocker / "apps")
        chosen = manager.set_destination(self.root / "new" / "place")
        self.assertEqual(manager.destination(), chosen)
        manager.set_destination(Manager.default_destination())
        self.assertIsNone(manager.registry.get("destination", None))


class LaunchTest(IsolatedTestCase):
    def script(self, body):
        path = self.root / "app.sh"
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return path

    def test_running_app_is_reported_as_started(self):
        Manager.start_appimage(self.script("sleep 0.5"), wait=0.2)

    def test_early_crash_is_reported(self):
        with self.assertRaisesRegex(ValueError, "closed right after starting \\(segfault here\\)"):
            Manager.start_appimage(self.script("echo 'segfault here' >&2; exit 3"), wait=1)

    def test_missing_fuse_is_explained(self):
        with self.assertRaisesRegex(ValueError, "libfuse2t64"):
            Manager.start_appimage(self.script("echo 'dlopen(): error loading libfuse.so.2' >&2; exit 127"), wait=1)


if __name__ == "__main__":
    unittest.main()
