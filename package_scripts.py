"""Build deterministic source archives, without scanning the working directory."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent
PYTHON = "DownloadGuardian-Python"
POWERSHELL = "DownloadGuardian-PowerShell"
DOC_FILES = ("README.md", "README.en.md", "BUILDING.md", "BUILDING.en.md")
SOURCES = {
    PYTHON: (
        "steam_guard.pyw",
        "guardian.py",
        "watcher.py",
        "queue_session.py",
        "file_locks.py",
        "display.py",
        "tray.py",
        "guard.ico",
        "Start.cmd",
        *DOC_FILES,
    ),
    POWERSHELL: (
        "powershell/Engine.ps1",
        "powershell/Guardian.ps1",
        "powershell/Start.cmd",
        "guard.ico",
        *DOC_FILES,
    ),
}


def check_privacy(root: Path, name: str, data: bytes) -> None:
    """Reject paths, escaped paths and local account names without printing them."""
    paths = {str(root), str(Path.home()), os.environ.get("USERPROFILE", "")} - {""}
    users = {os.environ.get("USERNAME", ""), Path.home().name} - {""}
    # Check text and embedded binary strings, including unaligned UTF-16LE.
    for encoding, raw in (("utf-8", data), ("utf-16-le", data), ("utf-16-le", data[1:])):
        text = raw.decode(encoding, "replace").replace("\\", "/").replace("//", "/").casefold()
        if any(path.replace("\\", "/").casefold() in text for path in paths):
            raise ValueError(f"Local path found in {name}")
        if any(
            re.search(r"(?<![a-z0-9_])" + re.escape(user.casefold()) + r"(?![a-z0-9_])", text)
            for user in users
        ):
            raise ValueError(f"Local account name found in {name}")


def package(root: Path = ROOT, *, powershell_only: bool = False) -> list[Path]:
    root = root.resolve(strict=True)
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    if dist.resolve(strict=True) != dist:
        raise ValueError("Refusing to package through a redirected output directory")
    selected = (POWERSHELL,) if powershell_only else (PYTHON, POWERSHELL)
    outputs = []
    with tempfile.TemporaryDirectory(prefix="stage-", dir=dist) as tmp:
        for edition in selected:
            payload = {}
            for relative in SOURCES[edition]:
                path = root / relative
                if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
                    raise ValueError(f"Expected a regular, unlinked file for {relative}")
                data = path.read_bytes()
                if not data:
                    raise ValueError(f"Empty source file: {relative}")
                check_privacy(root, relative, data)
                name = f"{edition}/{path.name}"
                if name in payload:
                    raise ValueError(f"Duplicate archive entry: {name}")
                payload[name] = data

            archive = Path(tmp) / (edition + ".zip")
            with zipfile.ZipFile(archive, "w") as target:
                for name in sorted(payload):
                    # Fixed timestamps and permissions, independent of the checkout.
                    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = 0o100644 << 16
                    target.writestr(info, payload[name], compress_type=zipfile.ZIP_DEFLATED)
            with zipfile.ZipFile(archive) as result:
                if result.namelist() != sorted(payload) or result.testzip() is not None:
                    raise ValueError(f"Invalid ZIP structure for {edition}")
                for name, expected in payload.items():
                    if result.read(name) != expected:
                        raise ValueError(f"ZIP entry mismatch for {name}")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            checksum = archive.with_suffix(".zip.sha256")
            checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
            outputs.extend([archive, checksum])

        # No final output changes until every requested archive has passed validation.
        return [path.replace(dist / path.name) for path in outputs]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--powershell-only", action="store_true", help="Skip the Python source archive")
    args = parser.parse_args()
    for output in package(powershell_only=args.powershell_only):
        print(output.name)


if __name__ == "__main__":
    main()
