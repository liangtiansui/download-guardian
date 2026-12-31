#requires -Version 5.1
<#
.SYNOPSIS
  对发布文件或解压目录执行 Microsoft Defender 自定义扫描。沿用电脑现有云防护和样本提交设置。
.DESCRIPTION
  使用 -DisableRemediation，扫描压缩包，要求 Defender 不自动处置检测结果。
  仅接受退出码 0、明确的未发现威胁报告、完成提示及文件内容不变。
  退出码 0 表示本次未发现威胁，1 表示未能确认，2 表示报告了威胁。
  不替代发布签名验证。被动模式的按需扫描不代表已开启实时保护。
.EXAMPLE
  pwsh -NoProfile -File .\tools\scan_release.ps1 -Path .\dist\DownloadGuardian-App-win64.zip
#>
[CmdletBinding(DefaultParameterSetName='Scan')]
param(
    [Parameter(Mandatory, Position=0, ParameterSetName='Scan')]
    [ValidateNotNullOrEmpty()][string]$Path,
    [Parameter(ParameterSetName='Scan')][ValidateRange(10,3600)][int]$TimeoutSeconds=300,
    [Parameter(Mandatory, ParameterSetName='Test')][switch]$SelfTest
)
$ErrorActionPreference='Stop'

function Get-ScanVerdict([int]$Code, [string]$OutputText, [string]$ErrorText, [string]$Target) {
    # Do not accept an exit code alone. A nonzero code can also be a scan failure.
    $lines=@($OutputText -split '[\r\n]+' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($lines -match '^(?:Threat\s*:\s*\S|Threats?\s+(?:detected|found)\b|威胁名称\s*[:：]\s*\S|威脅名稱\s*[:：]\s*\S)') { return 2 }
    if ($Code -ne 0 -or -not [string]::IsNullOrWhiteSpace($ErrorText) -or $lines.Count -ne 3) { return 1 }
    $quoted=[regex]::Escape($Target)
    if ($lines[0] -match '^Scan starting[.]*$' -and $lines[1] -match '^Scan finished[.]*$' -and
        $lines[2] -match ("^Scanning {0} found no threats[.]?$" -f $quoted)) { return 0 }
    if ($lines[0] -match '^(?:扫描开始|开始扫描|開始掃描)[.。…]*$' -and
        $lines[1] -match '^(?:扫描完成|扫描结束|掃描完成|掃描結束)[.。…]*$' -and
        $lines[2] -match ("^(?:扫描|掃描)\s*{0}\s*(?:未发现威胁|未找到威胁|未偵測到威脅|找不到威脅)[.。]?$" -f $quoted)) { return 0 }
    return 1
}

function Get-ScanInventory([string]$Location) {
    $pending=[Collections.Generic.Stack[string]]::new()
    $pending.Push($Location)
    $inventory=@{}
    while ($pending.Count -gt 0) {
        $item=$pending.Pop()
        $attributes=[IO.File]::GetAttributes($item)
        if ($attributes -band [IO.FileAttributes]::ReparsePoint) { throw '目标包含链接或重解析点。' }
        if ($attributes -band [IO.FileAttributes]::Directory) {
            foreach ($child in [IO.Directory]::EnumerateFileSystemEntries($item)) { $pending.Push($child) }
        } else {
            if ($inventory.ContainsKey($item)) { throw '目录中存在文件名冲突。' }
            $inventory[$item]=(Get-FileHash -LiteralPath $item -Algorithm SHA256).Hash
        }
    }
    if ($inventory.Count -eq 0) { throw '空目录没有可扫描的文件。' }
    return $inventory
}

function Find-DefenderScanner($Version) {
    $platform=Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'Microsoft\Windows Defender\Platform'
    $fallback=Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'Windows Defender\MpCmdRun.exe'
    $candidates=@((Join-Path $platform 'CurrentVersion\MpCmdRun.exe'))
    if ($Version -match '^\d+\.\d+\.\d+\.\d+$') { $candidates+=Join-Path $platform "$Version-0\MpCmdRun.exe" }
    $candidates+=$fallback
    foreach ($candidate in $candidates) {
        if (-not [IO.File]::Exists($candidate)) { continue }
        $signature=Get-AuthenticodeSignature -LiteralPath $candidate
        $versionInfo=[Diagnostics.FileVersionInfo]::GetVersionInfo($candidate)
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '(?:^|,\s*)O=Microsoft Corporation(?:,|$)' -or
            $versionInfo.OriginalFilename -ne 'MpCmdRun.exe') { throw '无法确认 Defender 扫描程序的 Microsoft 签名或文件身份。' }
        return $candidate
    }
    throw '找不到 Microsoft Defender 扫描程序。'
}

if ($SelfTest) {
    $testPath='C:\模拟目录\a[b].zip'
    $summary="Scan starting...`nScan finished.`nScanning $testPath found no threats."
    $examples=@(
        @{Rc=0; Text=$summary; Err=''; Want=0},
        @{Rc=2; Text=$summary; Err=''; Want=1},
        @{Rc=0; Text=$summary; Err='unreadable'; Want=1},
        @{Rc=0; Text="Scanning $testPath found no threats."; Err=''; Want=1},
        @{Rc=0; Text=$summary.Replace('a[b]','other'); Err=''; Want=1},
        @{Rc=0; Text="Scan starting...`nScan finished."; Err=''; Want=1},
        @{Rc=0; Text="$summary`nAccess denied."; Err=''; Want=1},
        @{Rc=2; Text='Threat : Sample'; Err=''; Want=2},
        @{Rc=0; Text="扫描开始...`n扫描完成。`n扫描 $testPath 未发现威胁。"; Err=''; Want=0}
    )
    foreach ($example in $examples) {
        if ((Get-ScanVerdict $example.Rc $example.Text $example.Err $testPath) -ne $example.Want) {
            throw '模拟报告判定结果异常。'
        }
    }
    Write-Output "已通过 $($examples.Count) 项判定测试，未扫描真实文件。"
    exit 0
}

try {
    $target=(Get-Item -LiteralPath $Path -Force).FullName
    if ($target -notmatch '^[A-Za-z]:\\.' -or $target.Substring(2) -match '[:\r\n"]' -or
        [IO.DriveInfo]::new($target.Substring(0,3)).DriveType -ne 'Fixed') {
        throw '请指定本机固定磁盘中的发布文件或子目录。'
    }
    for ($parent=[IO.Directory]::GetParent($target); $parent; $parent=$parent.Parent) {
        if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '上级目录包含重解析点。' }
    }
    $status=Get-CimInstance -Namespace 'root\Microsoft\Windows\Defender' -ClassName MSFT_MpComputerStatus
    if (-not $status.AMServiceEnabled -or -not $status.AntivirusEnabled -or
        -not $status.AntivirusSignatureVersion -or $status.DefenderSignaturesOutOfDate -ne $false) {
        throw '无法确认 Defender 病毒库有效且服务可用。'
    }
    $scanner=Find-DefenderScanner $status.AMProductVersion
    $before=Get-ScanInventory $target
    Write-Output "Defender $($status.AMRunningMode) · 病毒库 $($status.AntivirusSignatureVersion) · $($before.Count) 个文件"
    Write-Output '沿用本机现有云防护与样本提交设置。此次按需扫描不执行自动处置。'
    $proc=[Diagnostics.Process]::new()
    try {
        $proc.StartInfo.FileName=$scanner
        $proc.StartInfo.WorkingDirectory=[IO.Path]::GetDirectoryName($scanner)
        $proc.StartInfo.Arguments='-Scan -ScanType 3 -File "{0}" -DisableRemediation' -f $target
        $proc.StartInfo.UseShellExecute=$false
        $proc.StartInfo.CreateNoWindow=$true
        $proc.StartInfo.RedirectStandardOutput=$true
        $proc.StartInfo.RedirectStandardError=$true
        if (-not $proc.Start()) { throw '扫描进程未启动。' }
        $stdout=$proc.StandardOutput.ReadToEndAsync()
        $stderr=$proc.StandardError.ReadToEndAsync()
        if (-not $proc.WaitForExit($TimeoutSeconds*1000)) {
            throw '等待扫描超时，后台任务可能仍在运行。'
        }
        if (-not $stdout.Wait(5000) -or -not $stderr.Wait(5000)) { throw '扫描报告读取超时。' }
        $result=Get-ScanVerdict $proc.ExitCode $stdout.Result $stderr.Result $target
        if ($result -eq 2) { Write-Output 'Defender 报告了威胁，停止发布。'; exit 2 }
        if ($result -ne 0) { throw "Defender 返回 $($proc.ExitCode)，未能确认完整、无威胁的扫描结果。" }
    } finally { $proc.Dispose() }
    $after=Get-ScanInventory $target
    if ($before.Count -ne $after.Count) { throw '扫描期间文件清单发生变化。' }
    foreach ($name in $before.Keys) {
        if ($before[$name] -ne $after[$name]) { throw '扫描期间文件内容发生变化。' }
    }
    Write-Output "本次未发现威胁 · $([IO.Path]::GetFileName($target)) · 扫描前后文件哈希一致"
    if ([IO.File]::Exists($target)) { Write-Output "SHA256 $($after[$target])" }
    exit 0
} catch {
    Write-Output "扫描未确认，停止发布。$($_.Exception.Message)"
    exit 1
}
