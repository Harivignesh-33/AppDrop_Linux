import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from appdrop.services import desktop
from appdrop.services.registry import HISTORY_LIMIT, Registry
from appdrop.services.units import format_size, parse_utc, relative_time
from fixtures import PNG, IsolatedTestCase


class DesktopEntryTest(IsolatedTestCase):
    def test_exec_and_name_are_escaped(self):
        executable = Path('/opt/My "App" $HOME `x` 100% \\ok')
        entry, _ = desktop.register("appdrop-1", "Name\nInjected=1", executable, comment="Line\none")
        text = entry.read_text()
        self.assertIn('Exec="/opt/My \\\\"App\\\\" \\\\$HOME \\\\`x\\\\` 100%% \\\\\\\\ok"', text)
        self.assertIn("Name=Name Injected=1\n", text)
        self.assertNotIn("\nInjected=1", text)
        self.assertIn("Comment=Line one", text)
        self.assertIn("Icon=application-x-executable", text)

    def test_rejects_relative_and_control_character_paths(self):
        for path in ("relative/app", "/opt/app\nExec=evil"):
            with self.subTest(path), self.assertRaises(ValueError):
                desktop.register("appdrop-2", "App", path)

    def test_never_overwrites_an_existing_launcher(self):
        desktop.register("appdrop-3", "App", "/opt/app")
        with self.assertRaises(FileExistsError):
            desktop.register("appdrop-3", "Other", "/opt/other")

    def test_icon_lifecycle(self):
        icon = desktop.save_icon("appdrop-4", PNG, "png")
        self.assertEqual(icon.read_bytes(), PNG)
        entry, _ = desktop.register("appdrop-4", "App", "/opt/app", icon)
        self.assertIn(f"Icon={icon}", entry.read_text())
        self.assertIsNone(desktop.save_icon("appdrop-5", b"data", "exe"))
        desktop.remove_icon("appdrop-4")
        self.assertFalse(icon.exists())


class RegistryTest(IsolatedTestCase):
    def test_migrates_a_0_1_database(self):
        folder = self.root / "old"
        folder.mkdir()
        with sqlite3.connect(folder / "registry.sqlite3") as db:
            db.execute("CREATE TABLE apps (id TEXT PRIMARY KEY, format TEXT NOT NULL, name TEXT NOT NULL, "
                       "version TEXT NOT NULL, source TEXT NOT NULL, size INTEGER, path TEXT, device INTEGER, "
                       "inode INTEGER, launcher TEXT)")
            db.execute("INSERT INTO apps VALUES ('a', 'AppImage', 'Old', '', '/src', 1, '/p', 1, 2, '/l')")
        registry = Registry(folder)
        [app] = registry.list_apps()
        self.assertEqual(app["name"], "Old")
        self.assertIsNone(app["icon"])
        self.assertIsNone(app["launcher_inode"])

    def test_save_accepts_mappings_and_rejects_unknown_columns(self):
        registry = Registry(self.root / "r")
        registry.save({"id": "x", "format": "DEB", "name": "X", "version": "1", "source": "/x.deb"})
        self.assertEqual(registry.list_apps()[0]["format"], "DEB")
        with self.assertRaisesRegex(ValueError, "Unknown registry columns: bogus"):
            registry.save({"id": "y", "format": "DEB", "name": "Y", "version": "1", "source": "/", "bogus": 1})

    def test_history_is_bounded_and_clearing_keeps_running_work(self):
        registry = Registry(self.root / "h")
        for number in range(HISTORY_LIMIT + 5):
            registry.finish(registry.begin("Install", f"App {number}"), "Verified", "x" * 40000)
        history = registry.history()
        self.assertEqual(len(history), HISTORY_LIMIT)
        self.assertEqual(history[0]["name"], f"App {HISTORY_LIMIT + 4}")
        self.assertEqual(len(history[0]["log"]), 32000)
        registry.begin("Remove", "Still running")
        registry.clear_history()
        self.assertEqual([event["name"] for event in registry.history()], ["Still running"])

    def test_settings(self):
        registry = Registry(self.root / "s")
        self.assertEqual(registry.get("theme", "system"), "system")
        registry.set("theme", "dark")
        registry.set("theme", "light")
        self.assertEqual(registry.get("theme", "system"), "light")
        registry.unset("theme")
        self.assertEqual(registry.get("theme", "system"), "system")


class UnitsTest(unittest.TestCase):
    def test_format_size(self):
        self.assertEqual(format_size(None), "Unknown")
        self.assertEqual(format_size(1), "1 byte")
        self.assertEqual(format_size(999), "999 bytes")
        self.assertEqual(format_size(82_800_000), "82.8 MB")
        self.assertEqual(format_size(207_900_000_000), "207.9 GB")
        self.assertEqual(format_size(-1500), "-1.5 kB")

    def test_relative_time(self):
        now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(relative_time(now - timedelta(seconds=10), now), "Just now")
        self.assertEqual(relative_time(now - timedelta(minutes=1), now), "1 minute ago")
        self.assertEqual(relative_time(now - timedelta(minutes=25), now), "25 minutes ago")
        self.assertTrue(relative_time(now - timedelta(days=30), now).endswith("Nov"))
        self.assertTrue(relative_time(now - timedelta(days=400), now).endswith("2025"))
        self.assertEqual(relative_time(None, now), "Unknown time")

    def test_parse_utc(self):
        self.assertEqual(parse_utc("2026-12-05 09:30:00"), datetime(2026, 12, 5, 9, 30, tzinfo=timezone.utc))
        self.assertIsNone(parse_utc("garbage"))


if __name__ == "__main__":
    unittest.main()
