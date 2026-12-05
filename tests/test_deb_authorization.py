import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from appdrop.backends import deb
from fixtures import PNG, build_deb, requires


class DebAuthorizationTest(unittest.TestCase):
    def run_authorized(self, lines, code):
        process = MagicMock()
        process.stdout.readline.side_effect = [*lines, ""]
        process.wait.return_value = code
        output = []
        with patch.object(deb.subprocess, "Popen") as launch:
            launch.return_value.__enter__.return_value = process
            deb.authorized(("/usr/bin/dpkg", "--remove", "--", "winclip"), output.append)
        return launch, output

    def test_native_command_runs_through_graphical_sudo(self):
        launch, output = self.run_authorized(["Preparing package\n", "\n"], 0)
        args, kwargs = launch.call_args
        self.assertEqual(args[0], (
            "/usr/bin/sudo", "--askpass", "--", "/usr/bin/dpkg", "--remove", "--", "winclip",
        ))
        self.assertEqual(kwargs["env"]["SUDO_ASKPASS"], "/usr/lib/openssh/gnome-ssh-askpass")
        self.assertEqual(kwargs["stdin"], deb.subprocess.DEVNULL)
        self.assertEqual(output, ["Preparing package"])

    def test_failures_are_explained(self):
        cases = [
            (["E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 42\n"], 100,
             "Another package manager is running"),
            (["sudo: no askpass program specified\n"], 1, "Authorization was cancelled"),
            ([], 1, "Authorization was cancelled"),
            (["The following packages have unmet dependencies:\n"], 100, "dependencies are not available"),
            (["dpkg: dependency problems prevent removal of winclip:\n"], 1, "Other installed packages depend"),
            (["something odd\n"], 2, "exit status 2"),
        ]
        for lines, code, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.run_authorized(lines, code)


class DebPlanTest(unittest.TestCase):
    def test_parse_change(self):
        self.assertEqual(deb.parse_change("Inst winclip (1.0 local-deb [amd64])"), ("winclip", "1.0"))
        self.assertEqual(deb.parse_change("Inst libfoo [1.0] (1.1 Ubuntu:24.04 [amd64])"), ("libfoo", "1.1"))
        self.assertIsNone(deb.parse_change("Conf winclip (1.0 local-deb [amd64])"))

    def inspect(self, fields, plan, installed=None):
        path = Path(tempfile.mkdtemp()) / "pkg.deb"
        path.write_bytes(b"!<arch>\n")
        self.addCleanup(path.unlink)

        def command(*args):
            if args[0] == "/usr/bin/dpkg-deb":
                return fields
            if args[1] == "--print-architecture":
                return "amd64"
            if args[1] == "--print-foreign-architectures":
                return ""
            return plan

        with patch.object(deb, "available", return_value=True), \
                patch.object(deb, "command", side_effect=command), \
                patch.object(deb, "installed_version", return_value=installed):
            return deb.inspect(path)

    FIELDS = ("Package: notes\nVersion: 2.0\nArchitecture: amd64\nInstalled-Size: 100\n"
              "Maintainer: A <a@b.c>\nHomepage: javascript:alert(1)\nDescription: Notes\n more")

    def test_reads_fields_and_rejects_unsafe_homepages(self):
        preview = self.inspect(self.FIELDS, "Inst notes (2.0 local-deb [amd64])")
        self.assertEqual((preview.package, preview.installed_size, preview.summary), ("notes:amd64", 102400, "Notes"))
        self.assertEqual(preview.maintainer, "A <a@b.c>")
        self.assertIsNone(preview.homepage)

    def test_rejects_upgrades_of_other_packages(self):
        with self.assertRaisesRegex(ValueError, "changing an existing package"):
            self.inspect(self.FIELDS, "Inst libc6 [2.39] (2.40 x [amd64])\nInst notes (2.0 local-deb [amd64])")

    def test_rejects_already_installed_and_foreign_packages(self):
        with self.assertRaisesRegex(ValueError, "already installed"):
            self.inspect(self.FIELDS, "", installed="2.0")
        with self.assertRaisesRegex(ValueError, "targets arm64"):
            self.inspect(self.FIELDS.replace("amd64", "arm64"), "")
        with self.assertRaisesRegex(ValueError, "invalid package metadata"):
            self.inspect(self.FIELDS.replace("Package: notes", "Package: ../evil"), "")


@requires("dpkg-deb")
class DebIdentityTest(unittest.TestCase):
    def test_reads_desktop_name_and_icon_from_the_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            identity = deb.read_identity(build_deb(folder), "demo-notes")
        self.assertEqual((identity.name, identity.comment), ("Demo Notes", "Take notes"))
        self.assertEqual((identity.icon, identity.icon_type), (PNG, "png"))

    def test_corrupt_package_yields_empty_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.deb"
            path.write_bytes(b"not a deb")
            self.assertEqual(deb.read_identity(path), deb.Identity())


if __name__ == "__main__":
    unittest.main()
