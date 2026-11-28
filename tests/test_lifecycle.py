import os
import platform
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from appdrop.backends import deb
from appdrop.services.manager import Manager


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        environment = patch.dict(os.environ, {
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_DATA_HOME": str(self.root / "data"),
        })
        architecture = patch.object(platform, "machine", return_value="x86_64")
        for mock in (environment, architecture):
            mock.start()
            self.addCleanup(mock.stop)
        self.manager = Manager()
        self.manager.registry.set("destination", str(self.root / 'install "with" % symbols'))
        self.source = self.root / "Demo App.AppImage"
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[8:11] = b"AI\x02"
        header[18] = 62
        header[20] = 1
        header[52] = 64
        self.source.write_bytes(header + b"sample")
        self.log = []

    def test_install_register_remove_and_record_history(self):
        preview, warnings = self.manager.inspect(self.source)
        self.assertFalse(warnings)
        self.manager.install(preview, self.log.append)
        [(app, state)] = self.manager.inventory()
        self.assertEqual(state, "Available")
        path = self.manager.launch_target(app)
        self.assertEqual(self.source.read_bytes(), path.read_bytes())
        self.assertTrue(os.access(path, os.X_OK))
        launcher = Path(app["launcher"])
        self.assertIn("%%", launcher.read_text())
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.manager.inspect(self.source)
        self.assertIn("User data", self.manager.removal_review(app))
        self.manager.remove(app, self.log.append)
        self.assertTrue(self.source.exists())
        self.assertFalse(path.exists())
        self.assertFalse(launcher.exists())
        self.assertEqual(list(self.manager.inventory()), [])
        self.manager.registry.begin("Install", "Interrupted sample")
        self.manager.registry.recover()
        self.assertEqual(
            [record["result"] for record in self.manager.registry.history()],
            ["Interrupted", "Verified", "Verified"],
        )

    def test_removal_refuses_replaced_copy(self):
        preview, _ = self.manager.inspect(self.source)
        self.manager.install(preview, self.log.append)
        [(app, _)] = self.manager.inventory()
        path = Path(app["path"])
        path.rename(path.with_suffix(".old"))
        path.write_text("replacement")
        with self.assertRaisesRegex(ValueError, "could not verify ownership"):
            self.manager.remove(app, self.log.append)
        self.assertEqual(path.read_text(), "replacement")
        self.assertTrue(Path(app["launcher"]).exists())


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
            with self.assertRaisesRegex(ValueError, "original package manager"):
                self.manager.removal_review(rows["Custom"])
            with patch.object(deb, "plan_remove") as plan:
                self.assertIn("WinClip", self.manager.removal_review(rows["WinClip"]))
                plan.assert_called_once_with("winclip", "1.0")
            with patch.object(deb, "desktop_owners", return_value={}):
                with self.assertRaisesRegex(ValueError, "owning package changed"):
                    self.manager.removal_review(rows["WinClip"])

    def test_dpkg_ownership_requires_an_installed_unambiguous_owner(self):
        desktop_files = (
            "winclip: /usr/share/applications/winclip.desktop\n"
            "winclip, another: /usr/share/applications/shared.desktop\n"
            "old: /usr/share/applications/old.desktop"
        )
        installed = "old\tconfig-files\t1.0\t6\t\t\nwinclip\tinstalled\t2.0\t4\t\t"
        with patch.object(deb.os, "access", return_value=True), \
                patch.object(deb, "command", side_effect=[installed, desktop_files]):
            self.assertEqual(deb.desktop_owners(), {
                "/usr/share/applications/winclip.desktop": ("winclip", "2.0", 4096, True),
            })


if __name__ == "__main__":
    unittest.main()
