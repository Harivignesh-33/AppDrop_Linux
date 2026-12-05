import unittest
from pathlib import Path

from appdrop.backends import appimage
from fixtures import PNG, IsolatedTestCase, elf_header, requires, squashfs, write_appimage


class HeaderTest(IsolatedTestCase):
    def inspect(self, path):
        return appimage.inspect(path, self.root / "apps")

    def test_reads_architecture_type_and_payload_offset(self):
        preview = self.inspect(write_appimage(self.root / "a.AppImage"))
        self.assertEqual((preview.architecture, preview.image_type, preview.payload_offset), ("x86_64", 2, 4096))

    def test_big_endian_32_bit_header(self):
        path = write_appimage(self.root / "b.AppImage", machine=40, elf_class=1, encoding=2)
        preview = self.inspect(path)
        self.assertEqual((preview.architecture, preview.payload_offset), ("arm", 4096))

    def test_rejects_non_appimages(self):
        cases = {
            "text": b"just text" * 10,
            "plain-elf": b"\x7fELF\x02\x01\x01" + bytes(100),
            "truncated": elf_header()[:40],
        }
        for name, data in cases.items():
            with self.subTest(name):
                path = self.root / name
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    self.inspect(path)

    def test_rejects_bad_header_fields(self):
        header = bytearray(elf_header())
        header[10] = 9
        path = self.root / "bad-type"
        path.write_bytes(bytes(header) + bytes(100))
        with self.assertRaisesRegex(ValueError, "unsupported header"):
            self.inspect(path)

    def test_rejects_directories(self):
        folder = self.root / "folder.AppImage"
        folder.mkdir()
        with self.assertRaisesRegex(ValueError, "regular"):
            self.inspect(folder)

    def test_install_refuses_changed_source(self):
        path = write_appimage(self.root / "c.AppImage")
        preview = self.inspect(path)
        path.write_bytes(path.read_bytes() + b"more")
        with self.assertRaisesRegex(ValueError, "source changed"):
            appimage.install(preview)
        self.assertFalse((self.root / "apps" / "c.AppImage").exists())

    def test_install_reports_progress_and_never_overwrites(self):
        path = write_appimage(self.root / "d.AppImage", payload=bytes(3 * 1024 * 1024))
        progress = []
        installed = appimage.install(self.inspect(path), lambda done, total: progress.append(done / total))
        self.assertEqual(progress[-1], 1)
        self.assertEqual(installed.read_bytes(), path.read_bytes())
        preview = appimage.inspect(path, self.root / "apps")
        with self.assertRaisesRegex(ValueError, "already installed"):
            appimage.install(preview)
        self.assertEqual([entry.name for entry in (self.root / "apps").iterdir()], ["d.AppImage"])


class NamesTest(unittest.TestCase):
    def test_names_from_filename(self):
        cases = {
            "TimeVault_0.1.5_amd64.AppImage": ("TimeVault", "0.1.5"),
            "Obsidian-1.5.3.AppImage": ("Obsidian", "1.5.3"),
            "krita-5.2.2-x86_64.appimage": ("krita", "5.2.2"),
            "Cool_App-v2.0.1-beta1-aarch64.AppImage": ("Cool App", "2.0.1-beta1"),
            "balenaEtcher-1.18.11-x64.AppImage": ("balenaEtcher", "1.18.11"),
            "MyApp.AppImage": ("MyApp", None),
            "Tool-x86_64.AppImage": ("Tool", None),
            "noextension": ("noextension", None),
        }
        for filename, expected in cases.items():
            with self.subTest(filename):
                self.assertEqual(appimage.names_from_filename(Path(filename)), expected)

    def test_desktop_entry_parser_uses_only_the_main_group(self):
        values = appimage.parse_desktop_entry(
            "# comment\n[Desktop Entry]\nName=Real\nName[fr]=Vrai\nIcon = icon\n"
            "[Desktop Action New]\nName=Action\n")
        self.assertEqual(values, {"Name": "Real", "Name[fr]": "Vrai", "Icon": "icon"})


@requires("mksquashfs", "unsquashfs")
class MetadataTest(IsolatedTestCase):
    def build(self, files, symlinks=None, **options):
        return appimage.inspect(write_appimage(self.root / "x.AppImage", squashfs(files, symlinks), **options),
                                self.root / "apps")

    def test_reads_symlinked_desktop_entry_and_icon(self):
        preview = self.build(
            {"usr/share/applications/x.desktop": b"[Desktop Entry]\nName=Example\nIcon=x\n", "x.png": PNG},
            {"x.desktop": "usr/share/applications/x.desktop", ".DirIcon": "x.png"},
        )
        metadata = appimage.read_metadata(preview)
        self.assertEqual((metadata.name, metadata.icon, metadata.icon_type), ("Example", PNG, "png"))
        self.assertFalse(metadata.legacy_fuse)

    def test_falls_back_to_named_svg_icon(self):
        svg = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>'
        preview = self.build({"x.desktop": b"[Desktop Entry]\nName=Vector\nIcon=vec\n", "vec.svg": svg})
        metadata = appimage.read_metadata(preview)
        self.assertEqual((metadata.name, metadata.icon_type), ("Vector", "svg"))

    def test_ignores_icons_that_are_not_images(self):
        preview = self.build({"x.desktop": b"[Desktop Entry]\nName=Odd\nIcon=x\n", "x.png": b"#!/bin/sh\n"})
        metadata = appimage.read_metadata(preview)
        self.assertEqual(metadata.name, "Odd")
        self.assertIsNone(metadata.icon)

    def test_strips_control_characters_from_names(self):
        preview = self.build({"x.desktop": "[Desktop Entry]\nName=Bad‮Name\x07\n".encode()})
        self.assertEqual(appimage.read_metadata(preview).name, "BadName")

    def test_detects_legacy_fuse_runtime(self):
        preview = self.build({"x.desktop": b"[Desktop Entry]\nName=Old\n"}, legacy_fuse=True)
        self.assertTrue(appimage.read_metadata(preview).legacy_fuse)

    def test_garbage_payload_yields_empty_metadata(self):
        preview = appimage.inspect(write_appimage(self.root / "y.AppImage", b"not squashfs" * 100),
                                   self.root / "apps")
        metadata = appimage.read_metadata(preview)
        self.assertIsNone(metadata.name)
        self.assertIsNone(metadata.icon)


if __name__ == "__main__":
    unittest.main()
