import unittest
from unittest.mock import MagicMock, patch

from appdrop.backends import deb


class DebAuthorizationTest(unittest.TestCase):
    def test_native_command_runs_through_graphical_sudo(self):
        process = MagicMock()
        process.stdout.readline.side_effect = ["Preparing package\n", ""]
        process.wait.return_value = 0
        output = []
        with patch.object(deb.subprocess, "Popen") as launch:
            launch.return_value.__enter__.return_value = process
            deb.authorized(("/usr/bin/dpkg", "--remove", "--", "winclip"), output.append)

        args, kwargs = launch.call_args
        self.assertEqual(args[0], (
            "/usr/bin/sudo", "--askpass", "--", "/usr/bin/dpkg", "--remove", "--", "winclip",
        ))
        self.assertEqual(kwargs["env"]["SUDO_ASKPASS"], "/usr/lib/openssh/gnome-ssh-askpass")
        self.assertEqual(kwargs["stdin"], deb.subprocess.DEVNULL)
        self.assertEqual(output, ["Preparing package"])
