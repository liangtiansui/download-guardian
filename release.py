"""Build both official ZIPs. Run only from a reviewed checkout on the publisher's PC."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import build_portable as portable
from build_windows import ROOT, DIST, make_zip
from guardian import VERSION
from package_scripts import DOC_FILES, POWERSHELL, SOURCES, check_privacy

TAG = "v" + VERSION
TOOLS = ROOT / "tools"
PUBLISHER = (TOOLS / "publisher.pub").read_text("ascii").strip()
FINGERPRINT = "ffc38d7d2da002466e895fac210fe829d0d6abced2a0c402d5db1f3a3ce86110"
OUTPUT = DIST / TAG
PACKAGES = {"APP": (portable.NAME, portable.ZIP_NAME), "LITE": (POWERSHELL, POWERSHELL + ".zip")}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def powershell():
    host = shutil.which("pwsh.exe")
    if not host:
        raise RuntimeError("Use a publisher environment with PowerShell 7")
    return host


def command(parts, **tokens):
    lines = []
    for part in ["check-common"] + parts:
        src = (TOOLS / (part + ".ps1")).read_text("utf-8-sig")
        lines.extend(s.strip() for s in src.splitlines() if s.strip() and not s.strip().startswith("#"))
    code = " ".join(lines)
    for key, val in dict(PUBLIC_KEY=PUBLISHER, VERSION=TAG, **tokens).items():
        if key not in code:
            raise ValueError(key)
        code = code.replace(key, val)
    if any(char in code for char in '"%\r\n') or len(code) > 7200 or not code.isascii():
        raise ValueError("Unsafe or oversized CMD literal")
    return code


def launcher(path, edition, record=None):
    # The only dynamic inputs are fixed build-time tokens and paths passed as environment
    # variables. Never run code read from a downloaded manifest or a package script before verification.
    if edition == "RELEASE":
        code = command(
            ["check-download"], SIGNED_CONTENT=encoded(record), SIGNATURE=encoded(signature(record))
        )
        mode = r'''set "DG_PICK=yes"
if /i "%~1"=="--verify" set "DG_PICK=no"'''
    else:
        code = command(["check-tree", "launch-" + edition.lower(), "launch-end"], EDITION=edition)
        mode = r'''set "DG_MODE=start"
if /i "%~1"=="--verify" set "DG_MODE=verify"
if /i "%~1"=="--background" set "DG_MODE=background"
if /i "%~1"=="--self-test" set "DG_MODE=test"'''
    script = (
        r"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "DG_ROOT=%~dp0"
set "PSModulePath=%SystemRoot%\System32\WindowsPowerShell\v1.0\Modules"
cd /d "%SystemRoot%\System32" || exit /b 10
"""
        + mode
        + r'''
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -STA -Command "'''
        + code
        + r""""
if not "%ERRORLEVEL%"=="0" (
  echo [STOP] Check failed or cancelled. Do not run files from an unverified package.
  echo Use an official ZIP and a fresh folder. Follow your device security settings.
  if "%~1"=="" pause
  exit /b 1
)
"""
    )
    if edition == "RELEASE":
        script += 'if "%~1"=="" pause\n'
    path.write_text(script + "exit /b 0\n", encoding="ascii", newline="\r\n")


def encoded(file):
    return base64.b64encode(file.read_bytes()).decode("ascii")


def signature(path):
    return path.with_name(path.name + ".sig")


def sign(manifest, kind, files):
    lines = [f"DownloadGuardian {TAG} {kind}"]
    for p in sorted(files):
        name = p.relative_to(manifest.parent).as_posix()
        if (
            not name.isascii()
            or any(c in name for c in "\r\n:")
            or p.is_symlink()
            or p.stat().st_nlink != 1
        ):
            raise ValueError("Unsafe inventory item")
        lines.append(f"{digest(p)}  {name}")
    manifest.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
    subprocess.run(
        [
            powershell(),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(TOOLS / "sign.ps1"),
            "-Manifest",
            str(manifest),
        ],
        check=True,
        timeout=35,
    )
    if signature(manifest).stat().st_size != 64:
        raise RuntimeError("Missing signature")


def verify_cmd(path, mode="--verify", accept=True):
    cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
    test = subprocess.run(
        [str(cmd), "/d", "/c", path.name, mode],
        cwd=path.parent,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )
    marked = b"[OK]" in test.stdout
    if accept:
        if test.returncode or not marked:
            raise RuntimeError((test.stdout + test.stderr).decode("utf8", "replace")[:1800])
    elif not test.returncode or marked or b"[STOP]" not in test.stdout:
        raise RuntimeError("Tamper test did not fail closed")


def sources(folder, edition):
    if edition == "APP":
        inputs = [(f, "app/" + f) for f in portable.APP_FILES] + [(name, name) for name in DOC_FILES]
    else:
        inputs = [(src, Path(src).name) for src in SOURCES[POWERSHELL] if not src.endswith(".cmd")]
    for src, name in inputs:
        path = ROOT / src
        if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
            raise ValueError("Unexpected source path")
        check_privacy(ROOT, src, path.read_bytes())
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    launcher(folder / "Start.cmd", edition)
    if edition == "APP":
        portable.copy_runtime(Path(sys.base_prefix), folder / "runtime")
        return portable.validate(folder)
    return sorted(p for p in folder.rglob("*") if p.is_file())


def scan(target):
    subprocess.run(
        [
            powershell(),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(TOOLS / "scan_release.ps1"),
            "-Path",
            str(target),
        ],
        check=True,
        timeout=330,
    )


def build(stage):
    if hashlib.sha256(base64.b64decode(PUBLISHER, validate=True)).hexdigest() != FINGERPRINT:
        raise ValueError("Wrong public key")
    zips = []
    for kind, (name, filename) in PACKAGES.items():
        folder = stage / name
        folder.mkdir()
        files = sources(folder, kind)
        record = folder / "FILES.sha256"
        sign(record, kind, files)
        scan(folder)
        verify_cmd(folder / "Start.cmd", "--self-test")
        archive = stage / filename
        make_zip(folder, sorted(files + [record, signature(record)]), archive)
        with zipfile.ZipFile(archive) as z:
            if any(z.read(n) != (stage / n).read_bytes() for n in z.namelist()):
                raise RuntimeError("Archive mismatch")
        archive.with_suffix(".zip.sha256").write_bytes(
            f"{digest(archive)}  {archive.name}\n".encode("ascii")
        )
        scan(archive)
        zips.append(archive)
        print(archive.name, len(files), "signed items", digest(archive), flush=True)
    record = stage / "RELEASE.sha256"
    sign(record, "RELEASE", zips)
    launcher(stage / "Verify-Download.cmd", "RELEASE", record)
    verify_cmd(stage / "Verify-Download.cmd")
    scan(stage / "Verify-Download.cmd")


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Use CPython 3.12 x64 on Windows")
    if OUTPUT.exists():
        raise SystemExit(f"{TAG} output exists. Use a new version or move the local staging copy first.")
    (ROOT / "build").mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="secure-") as tmp:
        stage = Path(tmp) / TAG
        stage.mkdir()
        build(stage)
        stage.rename(OUTPUT)
    print("Verified signed packages in", OUTPUT)


if __name__ == "__main__":
    main()
