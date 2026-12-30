#requires -Version 5.1
# Offline tests. Synthetic game manifests and logs only.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Engine.ps1')
$fake=Join-Path ([IO.Path]::GetTempPath()) ('guardian-'+[guid]::NewGuid())
$apps=Join-Path $fake 'steamapps'
$logs=Join-Path $fake 'logs'
$script:called=0
function Get-GuardianClient {
    [pscustomobject]@{ Exe=(Join-Path $fake 'steam.exe'); Started=(Get-Date).AddHours(-1); Session='sample'; Gaming=$false }
}
function Start-Process { $script:called++; throw 'No real Steam commands are permitted during tests' }
function Assert-Case($Condition,[string]$Case) {
    if (-not $Condition) { throw "Failed: $Case" }
    Write-Output "PASS $Case"
}
function Set-Sample([int]$Flags,[int]$Result,[int]$Bytes,[string]$Msg,[int]$Age=0) {
    $acf=@"
"AppState"
{
    "appid" "101"
    "name" "Sample"
    "StateFlags" "$Flags"
    "UpdateResult" "$Result"
    "BytesDownloaded" "$Bytes"
    "BytesToDownload" "200"
}
"@
    [IO.File]::WriteAllText((Join-Path $apps 'appmanifest_101.acf'),$acf)
    $stamp=(Get-Date).AddSeconds(-$Age).ToString('yyyy-MM-dd HH:mm:ss')
    [IO.File]::AppendAllText((Join-Path $logs 'content_log.txt'),"[$stamp] AppID 101 $Msg"+[Environment]::NewLine)
}
try {
    [void][IO.Directory]::CreateDirectory($apps)
    [void][IO.Directory]::CreateDirectory($logs)
    $vdf='"libraryfolders"'+[Environment]::NewLine+'{'+[Environment]::NewLine+'"0" { "path" "'+$fake.Replace('\','\\')+'" }'+[Environment]::NewLine+'}'
    [IO.File]::WriteAllText((Join-Path $apps 'libraryfolders.vdf'),$vdf)
    Set-Sample 1026 0 100 'App update changed : Running Update,Downloading,Staging,'
    $r=Get-GuardianSnapshot
    Assert-Case ($r.KeepAwake -and $r.Progress -match '^50[.,]0%$') 'active and progress'
    Set-Sample 4 0 200 'scheduler finished : removed from schedule (result No Error, state 0xc)'
    $r=Get-GuardianSnapshot
    Assert-Case (-not $r.KeepAwake -and $r.Completed -eq 'Sample') 'success releases power'
    Assert-Case (-not (Get-GuardianSnapshot).Completed) 'no repeated completion'
    Set-Sample 1554 4 100 'scheduler finished : staying in schedule (result Suspended, state 0x61a)'
    Assert-Case (-not (Get-GuardianSnapshot -AllowResume:$true).KeepAwake) 'manual pause'
    Set-Sample 1026 0 100 'update started : data'
    Set-Sample 1050 3 100 'scheduler finished : removed from schedule (result No connection, state 0x41a)' 100
    $g=(Get-GuardianGames $fake)['101']
    $e=(Get-GuardianHistory $fake (Get-Date).AddHours(-1))['101']
    Assert-Case (Test-GuardianRetry $g $e (Get-Date)) 'eligible network failure'
    Assert-Case ((Get-GuardianSnapshot).Problem) 'default never retries'
    $deny=[Threading.ManualResetEvent]::new($false)
    $r=Get-GuardianSnapshot -AllowResume:$true -Permit $deny
    $deny.Dispose()
    Assert-Case ($r.Sent -eq 0 -and $script:called -eq 0) 'late cancellation'
    $g.Scheduled=([DateTimeOffset]::Now).ToUnixTimeSeconds()+600
    Assert-Case (-not (Test-GuardianRetry $g $e (Get-Date))) 'future update'
    $g.Scheduled=0
    $g.Flags=0x612
    Assert-Case (-not (Test-GuardianRetry $g $e (Get-Date))) 'pause overrides network error'
    Set-Sample 1554 39 100 'scheduler finished : removed from schedule (result File locked, state 0x612)'
    Assert-Case ((Get-GuardianSnapshot -AllowResume:$true).Problem -and $script:called -eq 0) 'file lock needs review'
} finally {
    $resolved=[IO.Path]::GetFullPath($fake)
    if ([IO.Path]::GetDirectoryName($resolved) -eq [IO.Path]::GetTempPath().TrimEnd('\') -and
        [IO.Path]::GetFileName($resolved) -match '^guardian-[a-f0-9-]{36}$' -and [IO.Directory]::Exists($resolved)) {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
