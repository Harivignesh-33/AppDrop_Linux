"""Build small, real package files for tests."""

import os
import platform
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RUNTIME_SIZE = 4096


def elf_header(machine=62, elf_class=2, encoding=1, image_type=2, payload_offset=RUNTIME_SIZE):
    """An ELF header carrying the AppImage magic, sized so the payload starts at payload_offset."""
    order = "little" if encoding == 1 else "big"
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4], header[5], header[6] = elf_class, encoding, 1
    header[8:11] = b"AI" + bytes([image_type])
    header[18:20] = machine.to_bytes(2, order)
    header[20:24] = (1).to_bytes(4, order)
    if elf_class == 2:
        header[40:48] = payload_offset.to_bytes(8, order)  # e_shoff
        header[52:54] = (64).to_bytes(2, order)            # e_ehsize
        header[58:60] = (0).to_bytes(2, order)             # e_shentsize
        header[60:62] = (0).to_bytes(2, order)             # e_shnum
    else:
        header[32:36] = payload_offset.to_bytes(4, order)
        header[40:42] = (52).to_bytes(2, order)
    return bytes(header)


def write_appimage(path, payload=b"payload", legacy_fuse=False, **header):
    runtime = bytearray(elf_header(**header).ljust(RUNTIME_SIZE, b"\0"))
    if legacy_fuse:
        runtime[200:212] = b"libfuse.so.2"
    Path(path).write_bytes(bytes(runtime) + payload)
    return Path(path)


def squashfs(files, symlinks=None):
    """Return squashfs bytes containing files {name: bytes} and symlinks {name: target}."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "root"
        root.mkdir()
        for name, data in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        for name, target in (symlinks or {}).items():
            (root / name).symlink_to(target)
        image = Path(folder) / "image.sqfs"
        subprocess.run(["mksquashfs", str(root), str(image), "-quiet", "-noappend", "-all-root"],
                       check=True, stdout=subprocess.DEVNULL)
        return image.read_bytes()


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5f4b0e50000000049454e44ae426082"
)


def build_deb(folder, name="demo-notes", version="1.0", depends=None, desktop_name="Demo Notes",
              architecture="all"):
    root = Path(folder) / f"{name}-root"
    (root / "DEBIAN").mkdir(parents=True)
    control = [f"Package: {name}", f"Version: {version}", f"Architecture: {architecture}",
               "Maintainer: R&D <team@example.invalid>", "Installed-Size: 12",
               "Homepage: https://example.invalid", "Section: utils",
               "Description: Demo package", " Longer text."]
    if depends:
        control.insert(3, f"Depends: {depends}")
    (root / "DEBIAN" / "control").write_text("\n".join(control) + "\n")
    applications = root / "usr/share/applications"
    applications.mkdir(parents=True)
    (applications / f"{name}.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName={desktop_name}\nComment=Take notes\n"
        f"Exec=true\nIcon={name}\n")
    icons = root / "usr/share/icons/hicolor/48x48/apps"
    icons.mkdir(parents=True)
    (icons / f"{name}.png").write_bytes(PNG)
    path = Path(folder) / f"{name}_{version}_{architecture}.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(root), str(path)],
                   check=True, stdout=subprocess.DEVNULL)
    return path


def requires(*tools):
    missing = [tool for tool in tools if shutil.which(tool) is None]
    return unittest.skipIf(missing, f"requires {', '.join(missing)}")


class IsolatedTestCase(unittest.TestCase):
    """Point XDG state and data at a temporary directory and pretend to be x86_64."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for mock in (
            patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state"),
                                    "XDG_DATA_HOME": str(self.root / "data")}),
            patch.object(platform, "machine", return_value="x86_64"),
        ):
            mock.start()
            self.addCleanup(mock.stop)
