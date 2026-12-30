"""Package the UI with an unmodified PSF runtime, no custom executable."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from build_windows import ROOT, DIST, make_zip

NAME = "DownloadGuardian-App"
ZIP_NAME = NAME + "-win64.zip"
APP_FILES = (
    "steam_guard.pyw",
    "guardian.py",
    "display.py",
    "file_locks.py",
    "queue_session.py",
    "tray.py",
    "watcher.py",
    "guard.ico",
)
BASE_FILES = (
    "pythonw.exe",
    "python312.dll",
    "python3.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
)
EXTENSIONS = (
    "_ctypes.pyd",
    "_queue.pyd",
    "_tkinter.pyd",
    "_socket.pyd",
    "_bz2.pyd",
    "_lzma.pyd",
    "select.pyd",
    "unicodedata.pyd",
    "libffi-8.dll",
    "tcl86t.dll",
    "tk86t.dll",
    "zlib1.dll",
)
PKGS = {"collections", "ctypes", "encodings", "importlib", "json", "logging", "re", "tkinter", "urllib"}
TCL_DATA = {"", ".tcl", ".terms", ".msg", ".enc", ".gif", ".eps", ".png", ".xbm", ".ppm"}


def stdlib(lib, destination):
    """Only stock stdlib modules. Exclude site-packages, local customization and bytecode."""
    with zipfile.ZipFile(destination, "w") as archive:
        for path in sorted(lib.glob("*.py")):
            if path.stem in sys.stdlib_module_names:
                archive.writestr(
                    zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED
                )
        for name in sorted(PKGS):
            for path in sorted((lib / name).rglob("*.py")):
                rel = path.relative_to(lib)
                if not {"test", "tests", "__pycache__"}.intersection(rel.parts):
                    archive.writestr(
                        zipfile.ZipInfo(rel.as_posix()),
                        path.read_bytes(),
                        compress_type=zipfile.ZIP_DEFLATED,
                    )


def copy_runtime(base, target):
    dll = target / "DLLs"
    dll.mkdir(parents=True)
    for name in BASE_FILES:
        shutil.copyfile(base / name, target / name)
    for name in EXTENSIONS:
        shutil.copyfile(base / "DLLs" / name, dll / name)
    for piece in ("tcl8.6", "tk8.6"):
        for path in sorted((base / "tcl" / piece).rglob("*")):
            rel = path.relative_to(base)
            if (
                path.is_file()
                and path.suffix in TCL_DATA
                and "demos" not in rel.parts
                and not path.is_symlink()
            ):
                dest = target / rel
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
    stdlib(base / "Lib", target / "python312.zip")
    (target / "python312._pth").write_text("python312.zip\nDLLs\n../app\n", encoding="ascii")


def validate(folder):
    runtime = folder / "runtime"
    signed = (runtime / "pythonw.exe", runtime / "python312.dll", runtime / "DLLs/_tkinter.pyd")
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    probe = "foreach ($p in ($env:DG_CHECK_PATHS -split ';')) { if ((Get-AuthenticodeSignature -LiteralPath $p).Status -ne 'Valid') { throw 'Invalid runtime signature' } }"
    subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", probe],
        check=True,
        env={
            **{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
            "DG_CHECK_PATHS": ";".join(map(str, signed)),
        },
    )
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    needles = {
        s.encode(enc)
        for p in (ROOT, Path.home(), Path(sys.base_prefix))
        for s in (str(p), p.as_posix())
        for enc in ("utf8", "utf-16le")
    }

    def check(data):
        if any(n in data for n in needles):
            raise ValueError("Private local build path in portable release")

    with zipfile.ZipFile(runtime / "python312.zip") as z:
        for name in z.namelist():
            check(z.read(name))
    for path in files:
        if path.is_symlink() or path.suffix in {".vdf", ".acf", ".lnk", ".env", ".json", ".log", ".pyc"}:
            raise ValueError("Unexpected build file")
        check(path.read_bytes())
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "TCL_LIBRARY", "TK_LIBRARY"}
    }
    env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    subprocess.run(
        [str(runtime / "pythonw.exe"), "-B", str(folder / "app/steam_guard.pyw"), "--self-test"],
        cwd=folder.parent,
        check=True,
        timeout=30,
        env=env,
    )
    return files


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Build using CPython 3.12 on Windows x64")
    base = Path(sys.base_prefix)
    (ROOT / "build").mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
        folder = Path(temp) / NAME
        (folder / "app").mkdir(parents=True)
        for name in APP_FILES:
            shutil.copyfile(ROOT / name, folder / "app" / name)
        for name in ("Start.cmd", "README.md"):
            shutil.copyfile(ROOT / name, folder / name)
        copy_runtime(base, folder / "runtime")
        files = validate(folder)
        archive = Path(temp) / ZIP_NAME
        make_zip(folder, files, archive)
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        shutil.copytree(folder, DIST / NAME, dirs_exist_ok=True)
        archive.replace(DIST / ZIP_NAME)
        (DIST / (ZIP_NAME + ".sha256")).write_text(f"{sha}  {ZIP_NAME}\n", encoding="ascii")
        print("Portable UI smoke test passed:", ZIP_NAME, len(files), sha)


if __name__ == "__main__":
    main()
