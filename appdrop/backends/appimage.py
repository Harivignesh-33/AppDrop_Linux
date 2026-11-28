"""Read the AppImage container header without running its contents."""

import os
import platform
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


_ARCHITECTURES = {
    (1, 3): "i386",
    (1, 40): "arm",
    (2, 62): "x86_64",
    (2, 183): "aarch64",
    (2, 243): "riscv64",
}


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


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inspect(path: Path, destination: Path) -> Preview:
    # Read from the opened file so the header and size describe the same object.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Choose a regular AppImage file.")
        header = source.read(64)

    if len(header) < 52 or header[:4] != b"\x7fELF" or header[8:10] != b"AI":
        raise ValueError("This file does not have an AppImage header.")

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
    return Preview(path, architecture, image_type, info.st_size, _identity(info), destination, usage.total, usage.free)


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
