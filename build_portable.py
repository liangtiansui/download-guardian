"""Package the UI with an unmodified PSF runtime, no custom executable."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

from build_windows import ROOT, DIST, make_zip
from package_scripts import DOC_FILES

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

# Exact CPython 3.12.10 x64 tree from the verified v0.1.0 release, including
# the stdlib archive and Tcl/Tk scripts. Review upstream changes before repinning.
RUNTIME_SHA256 = "a5dc9d27d8baf601804502c631ad05f8d73bfccb2f037f7bc3b1b8136dff9412"
APP_SOURCES = {
    **{f"app/{n}": n for n in APP_FILES},
    "Start.cmd": "Start.cmd",
    **{n: n for n in DOC_FILES},
}
PE_NAMES = {n for n in BASE_FILES if n.endswith((".dll", ".exe"))} | {f"DLLs/{n}" for n in EXTENSIONS}


def _checked(path, *, directory=False):
    """Reject indirection, including Windows junctions and hard-linked inputs."""
    info = path.lstat()
    expected = (
        stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if (
        not expected
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or path.resolve(strict=True) != path.absolute()
    ):
        raise ValueError(f"Unsafe build input: {path.name}")
    return path


def _walk(folder, excluded=()):
    """Check every directory before recursing, and propagate enumeration errors."""
    _checked(folder, directory=True)
    for path in sorted(folder.iterdir()):
        if path.name in excluded:
            continue
        if stat.S_ISDIR(path.lstat().st_mode):
            yield from _walk(path, excluded)
        else:
            yield _checked(path)


def _check_runtime(files):
    digest = hashlib.sha256()
    for name, path in sorted(files.items()):
        digest.update(name.encode("utf8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    if digest.hexdigest() != RUNTIME_SHA256:
        raise ValueError("Unrecognized Python runtime contents; review the original distribution")


def _check_signatures(files):
    """Require valid Windows trust and the expected organization for every native file."""
    native = {n for n in files if n.lower().endswith((".exe", ".pyd", ".dll"))}
    if native != PE_NAMES:
        raise ValueError("Unexpected or missing native runtime files")
    paths = {name: str(files[name]) for name in sorted(native)}
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    probe = r"""
    $ErrorActionPreference = 'Stop'
    Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1"
    $paths = ConvertFrom-Json -InputObject $env:DG_CHECK_PATHS
    foreach ($p in $paths.PSObject.Properties) {
        $sig = Microsoft.PowerShell.Security\Get-AuthenticodeSignature -LiteralPath $p.Value
        $org = if ($p.Name -in 'vcruntime140.dll','vcruntime140_1.dll') {
            'Microsoft Corporation'
        } else { 'Python Software Foundation' }
        if ($sig.Status -ne 'Valid' -or -not $sig.SignerCertificate -or
            ($sig.SignerCertificate.Subject -split ',\s*') -notcontains "O=$org") {
            throw "Invalid or unexpected runtime publisher: $($p.Name)"
        }
        $p.Name
    }
    """
    result = subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", probe],
        cwd=ps.parent,
        check=True,
        timeout=120,
        stdout=subprocess.PIPE,
        env={
            **{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
            "DG_CHECK_PATHS": json.dumps(paths),
        },
    )
    if result.stdout.decode("ascii").splitlines() != list(paths):
        raise ValueError("Incomplete Authenticode verification")


def _verify_tree(folder):
    files = sorted(_walk(folder))
    app = {}
    runtime = {}
    for path in files:
        relative = path.relative_to(folder).as_posix()
        if relative.startswith("runtime/"):
            runtime[relative.removeprefix("runtime/")] = path
        else:
            app[relative] = path
    if app.keys() != APP_SOURCES.keys():
        raise ValueError("Unexpected or missing application files")
    for name, source in APP_SOURCES.items():
        if name == "Start.cmd":
            continue  # release.py generates the trusted launcher for this version.
        if app[name].read_bytes() != _checked(ROOT / source).read_bytes():
            raise ValueError(f"Application file changed in staging: {name}")
    _check_runtime(runtime)
    return files, runtime


def stdlib(lib, destination):
    """Only stock stdlib modules. Exclude site-packages, local customization and bytecode."""
    _checked(lib, directory=True)
    with zipfile.ZipFile(destination, "x") as archive:
        for path in sorted(lib.glob("*.py")):
            if path.stem in sys.stdlib_module_names:
                archive.writestr(
                    zipfile.ZipInfo(path.name),
                    _checked(path).read_bytes(),
                    compress_type=zipfile.ZIP_DEFLATED,
                )
        for name in sorted(PKGS):
            for path in sorted(_walk(lib / name, {"test", "tests", "__pycache__"})):
                rel = path.relative_to(lib)
                if path.suffix == ".py":
                    archive.writestr(
                        zipfile.ZipInfo(rel.as_posix()),
                        path.read_bytes(),
                        compress_type=zipfile.ZIP_DEFLATED,
                    )


def copy_runtime(base, target):
    _checked(base, directory=True)
    _checked(target.parent, directory=True)
    target.mkdir(exist_ok=False)
    dll = target / "DLLs"
    dll.mkdir()
    for name in BASE_FILES:
        shutil.copyfile(_checked(base / name), target / name)
    for name in EXTENSIONS:
        shutil.copyfile(_checked(base / "DLLs" / name), dll / name)
    for piece in ("tcl8.6", "tk8.6"):
        for path in _walk(base / "tcl" / piece, {"demos"}):
            rel = path.relative_to(base)
            if path.suffix in TCL_DATA:
                dest = target / rel
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, dest)
    stdlib(base / "Lib", target / "python312.zip")
    (target / "python312._pth").write_text("python312.zip\nDLLs\n../app\n", encoding="ascii")


def validate(folder):
    runtime = folder / "runtime"
    files, payload = _verify_tree(folder)
    _check_signatures(payload)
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
    # Detect changes made while the smoke test ran, before packaging.
    return _verify_tree(folder)[0]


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
        for name in ("Start.cmd", *DOC_FILES):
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
