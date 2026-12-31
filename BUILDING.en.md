[简体中文](./BUILDING.md)　·　**English**　·　[Project overview](./README.en.md)

# Release verification and builds

## Verify a download

Use a trusted copy of `Verify-Download.cmd` for the exact release you downloaded. It contains the project public key, the signed ZIP inventory and the signature. Before running a new copy of the verifier, compare its SHA-256 with a record obtained through an independent trusted channel.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Verify-Download.cmd
```

Double-click the verifier and select one or more ZIPs. The tool reads their bytes without extracting or running anything in them. A green `[OK]` confirms the selected files match the signed release. To check official ZIP filenames in the verifier's directory, run `.\Verify-Download.cmd --verify`. It fails if it cannot find a matching file.

Extract the package into a new, empty directory. Run `.\Start.cmd --verify` to check the extracted files without launching the app, or double-click `Start.cmd` to check and launch. Windows PowerShell verifies the inventory signature, checks the files and rejects unexpected entries, missing files and reparse points. Both editions also use this launcher for startup at sign-in. Running the internal interpreter or scripts directly skips those checks.

## Test and build

Official builds use Windows x64, CPython 3.12.10 x64 with Tcl/Tk, PowerShell 7 and Microsoft Defender. Running a published package requires no signing key. The build uses the machine's existing cloud protection and sample submission settings without changing policy.

Run these local checks after reviewing the source, pinned runtime and public key fingerprint.

```powershell
python -B -m unittest discover
python -B steam_guard.pyw --self-test
.\powershell\Test-Engine.ps1
.\powershell\Test-Language.ps1
.\tools\scan_release.ps1 -SelfTest
```

Only the maintainer with the project's Windows signing key can produce an official release.

```powershell
python -B -u release.py
python -B -m unittest discover
```

The output directory is `dist\v<version>\`. The publisher refuses to overwrite a version. Tests for a signed distribution skip when the output is absent. Run them again after building and confirm none are skipped. The tests use harmless fixtures to simulate altered DLLs, forged manifests, hidden files, invalid signatures, swapped inventories and appended ZIP data.

Before publishing, review both ZIPs, their individual SHA-256 files, `Verify-Download.cmd`, `RELEASE.sha256` and `RELEASE.sha256.sig`. Compare every uploaded asset's digest with the local build.

- `build_portable.py` checks the complete Python/Tcl/Tk runtime against the pinned baseline and verifies each native file's publisher. Independently review upstream binaries and file changes before updating the baseline.
- `tools/scan_release.ps1` scans each extracted directory, both ZIPs and the verifier without automatic remediation. Threats, errors, incomplete reports or a change in contents stop publication. An on-demand scan in passive mode does not provide real-time protection.
- Standalone outputs of `build_windows.py`, `build_portable.py` and `package_scripts.py` are development builds. They do not go through the complete release signing process.

## Signing and trust

Manifests are UTF-8 without a byte order mark, with LF line endings. The first line binds the project, version and edition (APP, LITE or RELEASE). Signatures use ECDSA P-256 with SHA-256 and a 64-byte IEEE P1363 representation. Inside each archive, `FILES.sha256` and `FILES.sha256.sig` cover the launcher and payload. The separate `RELEASE.sha256` and `RELEASE.sha256.sig` cover both ZIPs. The verifier embeds these records and ignores any untrusted checksum files alongside the download.

`tools/publisher.pub` contains only the Base64-encoded Windows ECC public key. The SHA-256 fingerprint of its decoded bytes is `FFC38D7D2DA002466E895FAC210FE829D0D6ABCED2A0C402D5DB1F3A3CE86110`.

The initial publisher setup uses `tools/sign.ps1 -Initialize` to create a non-exportable Windows CNG signing key scoped to the current user. If the public key exists and the corresponding private key is missing, the build stops. The private key stays out of the repository and release files. Protect the signing computer and user account. Code running as that user may still be able to request signatures. After moving to another computer, reinstalling Windows or suspecting compromise, distribute and verify a new fingerprint through a trusted, independent channel.

These are project signatures. They do not install a trusted root certificate or confer commercial Windows Authenticode publisher status. A signature identifies post-signing changes. It cannot rule out harmful content that was already present when the release was signed.
