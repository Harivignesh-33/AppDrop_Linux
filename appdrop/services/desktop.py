"""Desktop integration for AppDrop-owned AppImages."""

import os
import re
import stat
from pathlib import Path


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def register(app_id, label, executable):
    # Desktop Entry Exec applies desktop-string escaping before argument parsing.
    path = str(executable)
    if not path.startswith("/") or any(ord(character) < 32 for character in path):
        raise ValueError("Choose a source and installation directory without control characters.")
    exec_argument = re.sub(r'([\\"$`])', r'\\\1', path).replace("%", "%%")
    exec_argument = exec_argument.replace("\\", "\\\\")
    name = label.replace("\\", "\\\\").replace("\n", " ").replace("\r", " ").replace("\t", " ")
    launchers = data_home() / "applications"
    launchers.mkdir(parents=True, exist_ok=True)
    entry = launchers / f"{app_id}.desktop"
    with entry.open("x", encoding="utf-8") as stream:
        stream.write(f'[Desktop Entry]\nType=Application\nName={name}\nExec="{exec_argument}"\n'
                     "Icon=application-x-executable\nTerminal=false\nCategories=Utility;\n")
        identity = os.fstat(stream.fileno())
    return entry, identity


def owned_file(path, device, inode):
    info = Path(path).lstat()
    if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (device, inode):
        raise ValueError(f"AppDrop could not verify ownership of {path}.")
    return info
