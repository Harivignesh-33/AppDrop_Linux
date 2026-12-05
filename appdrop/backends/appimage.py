"""Read the AppImage container without running its contents."""

import ctypes.util
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


_ARCHITECTURES = {
    (1, 3): "i386",
    (1, 40): "arm",
    (2, 62): "x86_64",
    (2, 183): "aarch64",
    (2, 243): "riscv64",
}


_UNSQUASHFS = "/usr/bin/unsquashfs"
_MAX_DESKTOP = 64 * 1024
_MAX_ICON = 2 * 1024 * 1024
_MAX_RUNTIME = 8 * 1024 * 1024
_ARCH_ALIASES = r"x86[_-]64|x64|amd64|aarch64|arm64|armhf|armv7l|i[3-6]86|riscv64"
_VERSION_IN_NAME = re.compile(
    rf"^(?P<name>.+?)[-_ .]v?(?P<version>\d+(?:\.\d+)+(?:[-+~](?!(?:{_ARCH_ALIASES})$)[0-9A-Za-z.]+)?)"
    rf"(?:[-_ .](?:{_ARCH_ALIASES}))?$",
    re.IGNORECASE,
)
_ARCH_SUFFIX = re.compile(rf"[-_ .](?:{_ARCH_ALIASES})$", re.IGNORECASE)


@dataclass(frozen=True)
class Metadata:
    """Facts read from the embedded desktop entry. Every field may be missing."""

    name: str | None = None
    version: str | None = None
    comment: str | None = None
    icon: bytes | None = None
    icon_type: str | None = None
    legacy_fuse: bool = False


@dataclass(frozen=True)
class Preview:
    path: Path
    architecture: str
    image_type: int
    size: int
    source_identity: tuple[int, int, int, int, int]
    destination: Path
    capacity: int
    free: int
    payload_offset: int | None = None
    metadata: Metadata = field(default_factory=Metadata)


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect(path: Path, destination: Path) -> Preview:
    # Read from the opened file so the header and size describe the same object.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise ValueError("Choose a regular AppImage file, not a folder or device.")
    with os.fdopen(fd, "rb") as source:
        header = source.read(64)

    if len(header) < 52 or header[:4] != b"\x7fELF" or header[8:10] != b"AI":
        raise ValueError("This isn't an AppImage or a DEB package. AppDrop installs .AppImage and .deb files.")

    elf_class, encoding = header[4:6]
    image_type = header[10]
    if elf_class not in (1, 2) or encoding not in (1, 2) or image_type not in (1, 2):
        raise ValueError("This AppImage has an unsupported header.")

    header_size = 52 if elf_class == 1 else 64
    size_offset = 40 if elf_class == 1 else 52
    byte_order = "little" if encoding == 1 else "big"
    if (
        info.st_size <= header_size
        or header[6] != 1
        or int.from_bytes(header[20:24], byte_order) != 1
        or int.from_bytes(header[size_offset:size_offset + 2], byte_order) != header_size
    ):
        raise ValueError("This AppImage has a truncated or invalid ELF header.")

    machine = int.from_bytes(header[18:20], byte_order)
    architecture = _ARCHITECTURES.get((elf_class, machine), f"Unknown (ELF machine {machine})")

    volume_path = destination
    while not volume_path.exists() and volume_path != volume_path.parent:
        volume_path = volume_path.parent
    if not volume_path.is_dir():
        raise ValueError(f"The installation location is blocked by a file at {volume_path}.")
    usage = shutil.disk_usage(volume_path)
    offset = payload_offset(header) if image_type == 2 else None
    if offset is not None and not 0 < offset < info.st_size:
        offset = None
    return Preview(path, architecture, image_type, info.st_size, _identity(info), destination,
                   usage.total, usage.free, offset)


def payload_offset(header: bytes):
    """Return where a type 2 AppImage's squashfs starts: the end of the ELF section headers."""
    if len(header) < (52 if header[4] == 1 else 64):
        return None
    byte_order = "little" if header[5] == 1 else "big"
    if header[4] == 1:
        start, entry, count = int.from_bytes(header[32:36], byte_order), header[46:48], header[48:50]
    else:
        start, entry, count = int.from_bytes(header[40:48], byte_order), header[58:60], header[60:62]
    return start + int.from_bytes(entry, byte_order) * int.from_bytes(count, byte_order)


def metadata_available():
    return os.access(_UNSQUASHFS, os.X_OK)


def fuse2_installed():
    return ctypes.util.find_library("fuse") is not None


def names_from_filename(path: Path):
    """Split "Tool_1.2.3_x86_64.AppImage" into a readable name and a version."""
    stem = path.name[:-len(".appimage")] if path.name.lower().endswith(".appimage") else path.stem
    version = None
    match = _VERSION_IN_NAME.match(stem)
    if match:
        stem, version = match["name"], match["version"]
    else:
        stem = _ARCH_SUFFIX.sub("", stem)
    name = re.sub(r"[_]+", " ", stem).strip(" -.") or path.name
    return name, version


def parse_desktop_entry(text: str):
    """Read untranslated keys from the [Desktop Entry] group."""
    values, group = {}, None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            continue
        if group == "Desktop Entry" and "=" in line:
            key, _, value = line.partition("=")
            values.setdefault(key.strip(), value.strip())
    return values


def _clean(value, limit=120):
    if not value:
        return None
    value = "".join(character for character in value if character.isprintable()).strip()
    return value[:limit] or None


def _squashfs(preview: Preview, option: str, member=None, *, limit: int):
    process = subprocess.run(
        (_UNSQUASHFS, "-o", str(preview.payload_offset), "-no-wildcards", option,
         str(preview.path), *([member] if member else [])),
        capture_output=True, timeout=15, stdin=subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C"},
    )
    if process.returncode or len(process.stdout) > limit:
        return None
    return process.stdout


def _icon_kind(data: bytes):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    head = data[:2048].lstrip()
    if head.startswith(b"<?xml") or head.startswith(b"<svg"):
        if b"<svg" in head:
            return "svg"
    return None


def read_metadata(preview: Preview) -> Metadata:
    """Read the embedded desktop entry and icon through unsquashfs without extracting to disk."""
    legacy_fuse = False
    if preview.payload_offset is not None and preview.payload_offset <= _MAX_RUNTIME:
        with preview.path.open("rb") as source:
            legacy_fuse = b"libfuse.so.2" in source.read(preview.payload_offset)
    if preview.payload_offset is None or not metadata_available():
        return Metadata(legacy_fuse=legacy_fuse)
    try:
        listing = _squashfs(preview, "-ls", limit=16 * 1024 * 1024)
        if listing is None:
            return Metadata(legacy_fuse=legacy_fuse)
        roots = [line[len("squashfs-root/"):] for line in listing.decode("utf-8", "replace").splitlines()
                 if line.startswith("squashfs-root/") and "/" not in line[len("squashfs-root/"):]]
        entries = sorted(name for name in roots if name.endswith(".desktop"))
        values = {}
        if entries:
            raw = _squashfs(preview, "-cat", entries[0], limit=_MAX_DESKTOP)
            if raw:
                values = parse_desktop_entry(raw.decode("utf-8", "replace"))
        icon = icon_type = None
        candidates = [".DirIcon"] if ".DirIcon" in roots else []
        icon_name = values.get("Icon", "")
        candidates += [name for name in roots if name in (f"{icon_name}.png", f"{icon_name}.svg")]
        for candidate in candidates:
            data = _squashfs(preview, "-cat", candidate, limit=_MAX_ICON)
            kind = _icon_kind(data) if data else None
            if kind:
                icon, icon_type = data, kind
                break
        return Metadata(
            name=_clean(values.get("Name")),
            version=_clean(values.get("X-AppImage-Version"), 64),
            comment=_clean(values.get("Comment"), 240),
            icon=icon, icon_type=icon_type, legacy_fuse=legacy_fuse,
        )
    except (OSError, subprocess.SubprocessError):
        return Metadata(legacy_fuse=legacy_fuse)


def install(preview: Preview, emit=None) -> Path:
    """Publish a private copy atomically without replacing an existing app."""
    current = inspect(preview.path, preview.destination)
    if (
        current.source_identity != preview.source_identity
        or current.architecture != preview.architecture
        or current.image_type != preview.image_type
    ):
        raise ValueError("The source changed. Open it again before installing.")
    if current.architecture != platform.machine():
        raise ValueError(f"This AppImage targets {current.architecture}; this computer reports {platform.machine()}.")
    if current.free < current.size:
        raise ValueError("There is insufficient space for the AppImage copy.")

    destination = current.destination
    destination.mkdir(parents=True, exist_ok=True)
    installed = destination / current.path.name
    staging = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination, prefix=".appdrop-", delete=False) as staged:
            staging = Path(staged.name)
            fd = os.open(current.path, os.O_RDONLY | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as source:
                before = os.fstat(source.fileno())
                if not stat.S_ISREG(before.st_mode) or _identity(before) != current.source_identity:
                    raise ValueError("The source changed. Open it again before installing.")
                remaining = current.size
                while remaining:
                    block = source.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise ValueError("The source changed during installation.")
                    staged.write(block)
                    remaining -= len(block)
                    if emit is not None:
                        emit(current.size - remaining, current.size)
                after = os.fstat(source.fileno())
                if _identity(before) != _identity(after):
                    raise ValueError("The source changed during installation.")
            os.fchmod(staged.fileno(), 0o700)
            staged.flush()
            os.fsync(staged.fileno())
        verified = inspect(staging, destination)
        if (verified.architecture, verified.image_type) != (current.architecture, current.image_type):
            raise ValueError("The copied AppImage does not match the preview.")
        os.link(staging, installed)
    except FileExistsError as error:
        raise ValueError(f"An AppImage named {installed.name} is already installed.") from error
    finally:
        if staging is not None:
            staging.unlink()

    return installed
