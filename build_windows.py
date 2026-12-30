"""Build a private, portable Windows release. Run with Python 3.12 x64."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
DIST = ROOT / "dist"
APP = "DownloadGuardian"
ZIP_NAME = APP + "-windows-x64.zip"
REQUIRED = {
    APP + ".exe",
    "_internal/guard.ico",
    "_internal/base_library.zip",
    "_internal/python312.dll",
    "_internal/_tkinter.pyd",
    "_internal/tcl86t.dll",
    "_internal/tk86t.dll",
    "_internal/_tcl_data/init.tcl",
    "_internal/_tk_data/tk.tcl",
}


def check_files(folder: Path) -> list[Path]:
    """Validate only the freshly built tree. Never package an existing dist/."""
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    names = {p.relative_to(folder).as_posix() for p in files}
    missing = REQUIRED - names
    if missing:
        raise RuntimeError(f"Missing runtime components: {sorted(missing)}")
    if (folder / "_internal/guard.ico").read_bytes() != (ROOT / "guard.ico").read_bytes():
        raise RuntimeError("Bundled icon does not match source")
    for p in files:
        if (
            p.is_symlink()
            or p.suffix.lower()
            in {
                ".log",
                ".lnk",
                ".flag",
                ".acf",
                ".vdf",
                ".env",
                ".py",
                ".pyw",
            }
            or p.name.lower() in {"history.json", "settings.json"}
        ):
            raise RuntimeError(f"Unexpected distribution file: {p.name}")
    return files


def check_bundle(folder: Path) -> list[Path]:
    from PyInstaller.archive.readers import CArchiveReader, pkg_archive_contents

    files = check_files(folder)
    exe = folder / (APP + ".exe")
    modules = set(pkg_archive_contents(str(exe)))
    for module in (
        "steam_guard",
        "watcher",
        "queue_session",
        "tray",
        "tkinter",
        "file_locks",
        "guardian",
        "display",
    ):
        if module not in modules:
            raise RuntimeError(f"Missing bundled module: {module}")
    if any(name.startswith("test_") for name in modules):
        raise RuntimeError("Tests should not be bundled")

    # Check the Python archive too: searching the compressed EXE alone misses paths.
    needles = {
        s.encode(enc)
        for path in (ROOT, Path.home(), Path(sys.base_prefix))
        for s in (str(path), path.as_posix())
        for enc in ("utf-8", "utf-16le")
    }

    def inspect(name: str, data: bytes | None) -> None:
        if data and any(needle in data for needle in needles):
            raise RuntimeError(f"Local build path in release component: {name}")

    for path in files:
        inspect(path.name, path.read_bytes())
    pkg = CArchiveReader(str(exe))
    for name, entry in pkg.toc.items():
        if entry[-1] == "z":
            pyz = pkg.open_embedded_archive(name)
            for module in pyz.toc:
                inspect(module, pyz.extract(module, raw=True))
        else:
            inspect(name, pkg.extract(name))
    return files


def make_zip(folder: Path, files: list[Path], archive: Path) -> None:
    # Stable ordering and metadata, independent of the developer's file timestamps.
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(folder.parent).as_posix())
            z.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(archive) as z:
        if len(z.namelist()) != len(files) or z.testzip() is not None:
            raise RuntimeError("ZIP integrity check failed")


def package() -> None:
    if Path(sys.prefix).resolve() != VENV.resolve():
        raise RuntimeError("Packaging requires the project venv")
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    # Avoid exposing unrelated repository files or cached runtime data in the ZIP.
    with tempfile.TemporaryDirectory(prefix="portable-", dir=work) as td:
        stage = Path(td)
        env = dict(os.environ, PYTHONHASHSEED="0", PYINSTALLER_CONFIG_DIR=str(work / "cache"))
        env.setdefault("SOURCE_DATE_EPOCH", "1735689600")
        subprocess.run(
            [
                str(PYTHON),
                "-m",
                "PyInstaller",
                "--onedir",
                "--windowed",
                "--noupx",
                "--log-level",
                "WARN",
                "--name",
                APP,
                "--icon",
                str(ROOT / "guard.ico"),
                "--add-data",
                str(ROOT / "guard.ico") + ":.",
                "--specpath",
                str(stage),
                "--distpath",
                str(stage / "out"),
                "--workpath",
                str(stage / "work"),
                str(ROOT / "steam_guard.pyw"),
            ],
            cwd=ROOT,
            check=True,
            env=env,
        )
        folder = stage / "out" / APP
        shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "LICENSE-Python.txt")
        files = check_bundle(folder)
        archive = stage / ZIP_NAME
        make_zip(folder, files, archive)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        # Copy only after validating. A release is always created from a clean build.
        shutil.copytree(folder, DIST / APP, dirs_exist_ok=True)
        archive.replace(DIST / ZIP_NAME)
        (DIST / (ZIP_NAME + ".sha256")).write_text(f"{digest}  {ZIP_NAME}\n", encoding="ascii")
        print(f"Validated {len(files)} files. SHA256 {digest}")
        print(DIST / ZIP_NAME)


def main() -> None:
    if (
        sys.platform != "win32"
        or sys.version_info[:2] != (3, 12)
        or sys.maxsize < 2**32
        or platform.machine().lower() not in {"amd64", "x86_64"}
    ):
        raise SystemExit("Use Windows x64 and CPython 3.12 x64 with Tcl/Tk.")
    if sys.argv[1:] == ["--package"]:
        package()
        return
    if sys.argv[1:]:
        raise SystemExit("Usage: python build_windows.py")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run(
        [
            str(PYTHON),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            str(ROOT / "requirements-build.txt"),
        ],
        check=True,
    )
    subprocess.run([str(PYTHON), str(Path(__file__).resolve()), "--package"], check=True)


if __name__ == "__main__":
    main()
