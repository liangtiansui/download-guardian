#requires -Version 5.1
[CmdletBinding()]
param([switch]$SelfTest,[switch]$Once,[switch]$Background,[switch]$Quit)
$ErrorActionPreference='Stop'
$engine=Join-Path $PSScriptRoot 'Engine.ps1'
if ($Once) { . $engine; Get-GuardianSnapshot -AllowResume:$false; return }
$stopName='Local\DownloadGuardian_F7C6925B_LiteQuit'
if ($Quit) {
    try {
        $event=[Threading.EventWaitHandle]::OpenExisting($stopName)
        [void]$event.Set()
        $event.Dispose()
    } catch [Threading.WaitHandleCannotBeOpenedException] {}
    return
}
if (-not $SelfTest) {
    $created=$false
    $show=[Threading.EventWaitHandle]::new($false,'AutoReset','Local\DownloadGuardian_F7C6925B_Show',[ref]$created)
    if (-not $created) {
        if (-not $Background) { [void]$show.Set() }
        $show.Dispose()
        return
    }
    $stop=[Threading.EventWaitHandle]::new($false,'AutoReset',$stopName)
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$powerApi=$true
try {
    if (-not ('GuardianIdle' -as [type])) {
        Add-Type -TypeDefinition 'using System.Runtime.InteropServices;
        public static class GuardianIdle {
            [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint flags);
            public static bool Request(bool active) {return SetThreadExecutionState(active?0x80000001u:0x80000000u)!=0;}
        }'
    }
} catch { $powerApi=$false }

function Test-OriginalHelper {
    try {
        $h=[Threading.EventWaitHandle]::OpenExisting('Local\SteamDownloadGuard_97BAA6C3_Show')
        $h.Dispose()
        return $true
    } catch [Threading.WaitHandleCannotBeOpenedException] { return $false }
    catch { return $true }
}

$folder=Join-Path $env:LOCALAPPDATA 'DownloadGuardian'
$file=Join-Path $folder 'lite.json'
$opts=@{Retry=$false;Awake=$true;Paused=$false;Notify=$true}
if (-not $SelfTest -and (Test-Path -LiteralPath $file)) {
    try {
        $saved=Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($k in @($opts.Keys)) { if ($saved.$k -is [bool]) { $opts[$k]=$saved.$k } }
    } catch {}
}
$runKey='HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$exe=if ($PSVersionTable.PSVersion.Major -ge 7) { Join-Path $PSHOME 'pwsh.exe' } else { Join-Path $PSHOME 'powershell.exe' }
$runCmd='"{0}" -NoLogo -NoProfile -STA -WindowStyle Hidden -File "{1}" -Background' -f $exe,$PSCommandPath
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'FILES.sha256')) {
    $runCmd='"{0}" /d /s /c ""{1}" --background"' -f (Join-Path $env:SystemRoot 'System32\cmd.exe'),(Join-Path $PSScriptRoot 'Start.cmd')
}
function Get-LiteStartup {
    (Get-ItemProperty -LiteralPath $runKey -Name DownloadGuardianLite -ErrorAction SilentlyContinue).DownloadGuardianLite
}

$s=@{ Label='正在读取 Steam'; Message='等待首次检查。'; Legacy=$false; On=$false; Failed=$false
    Next=0; Until=0; Job=$null; Generation=0; Checking=0; Issue=''; LastAlert=-600; Recovered=0 }
$clock=[Diagnostics.Stopwatch]::StartNew()
$permit=[Threading.ManualResetEvent]::new($false)
$tray=[Windows.Forms.NotifyIcon]::new()
$iconPath=Join-Path $PSScriptRoot 'guard.ico'
if (-not (Test-Path -LiteralPath $iconPath)) { $iconPath=Join-Path (Split-Path $PSScriptRoot -Parent) 'guard.ico' }
$icon=[Drawing.Icon]::new($iconPath)
$tray.Icon=$icon
$menu=[Windows.Forms.ContextMenuStrip]::new()
$tray.ContextMenuStrip=$menu
$ui=[Windows.Forms.ApplicationContext]::new()
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=500
$worker=[PowerShell]::Create()

function Send-LiteAlert([string]$Title,[string]$Body,[bool]$Always=$false) {
    if (-not $SelfTest -and ($Always -or $opts.Notify)) {
        $tray.ShowBalloonTip(6500,$Title,$Body,[Windows.Forms.ToolTipIcon]::Info)
    }
}
function Set-LitePower([bool]$Wanted) {
    if ($SelfTest -or -not $powerApi -or ($s.On -eq $Wanted -and -not $s.Failed)) { return }
    try {
        $s.Failed=-not [GuardianIdle]::Request($Wanted)
        if (-not $s.Failed) { $s.On=$Wanted }
    } catch { $s.Failed=$true }
}
function Sync-LiteOptions {
    $s.Legacy=Test-OriginalHelper
    if ($opts.Retry -and -not $s.Legacy -and -not $opts.Paused) { [void]$permit.Set() }
    else { [void]$permit.Reset() }
    if ($opts.Paused -or -not $opts.Awake) { $s.Until=0; Set-LitePower $false }
}
function Update-LiteTray {
    $label=if ($opts.Paused) { '已暂停监测' } else { $s.Label }
    $tray.Text="Download Guardian · $label"
    $statusItem.Text=$label
    $pauseItem.Text=if ($opts.Paused) { '继续监测' } else { '暂停监测' }
    $checkItem.Enabled=-not $opts.Paused
    $retryItem.Checked=$opts.Retry
    $powerItem.Checked=$opts.Awake
    $powerItem.Enabled=$powerApi
    $notifyItem.Checked=$opts.Notify
    $startupItem.Checked=(-not $SelfTest -and (Get-LiteStartup) -eq $runCmd)
}
function Show-LiteStatus {
    $body=if ($opts.Paused) { '监测已暂停，Steam 自身的下载不受影响。' } else { $s.Message }
    $power=if ($s.Failed -or -not $powerApi) { '防休眠请求不可用' }
        elseif ($s.On) { '正在防止空闲睡眠' } else { '沿用系统休眠设置' }
    $mode=if ($s.Legacy) { '旧助手正在运行，本版不重复续传' }
        elseif ($opts.Paused) { '已暂停' } elseif ($opts.Retry) { '尝试自动续传' } else { '仅监测和提醒' }
    [void][Windows.Forms.MessageBox]::Show((@($body,'',$power,$mode) -join [Environment]::NewLine),'Download Guardian · 轻量版')
}
function Switch-LiteOption([string]$Key) {
    if ($SelfTest) { return }
    if ($Key -eq 'Retry' -and -not $opts.Retry) {
        $answer=[Windows.Forms.MessageBox]::Show('此功能会在特定网络故障后请求 Steam 重试，可能受 Steam 订户协议第 4 节及版本变化影响。确定开启吗？','实验性续传','YesNo','Warning','Button2')
        if ($answer -ne 'Yes') { return }
    }
    $opts[$Key]=-not $opts[$Key]
    try {
        [void][IO.Directory]::CreateDirectory($folder)
        [IO.File]::WriteAllText("$file.tmp",($opts | ConvertTo-Json))
        Move-Item -LiteralPath "$file.tmp" -Destination $file -Force
    } catch {
        $opts[$Key]=-not $opts[$Key]
        Send-LiteAlert '无法保存设置' '请检查本机用户数据目录。' $true
        return
    }
    $s.Generation++
    $s.Next=0
    Sync-LiteOptions
    Update-LiteTray
}
function Switch-LiteStartup {
    if ($SelfTest) { return }
    try {
        $before=Get-LiteStartup
        if ($before -eq $runCmd) { Remove-ItemProperty -LiteralPath $runKey -Name DownloadGuardianLite }
        elseif ($null -eq $before) {
            if (-not (Test-Path -LiteralPath $runKey)) { [void](New-Item -Path $runKey) }
            [void](New-ItemProperty -LiteralPath $runKey -PropertyType String -Name DownloadGuardianLite -Value $runCmd)
        } else { throw 'Another installation owns the startup entry' }
    } catch { Send-LiteAlert '无法更改自启' '请检查旧副本是否仍在使用该启动项。' $true }
    Update-LiteTray
}
function Add-LiteItem([string]$Label,[scriptblock]$Handler) {
    $item=[Windows.Forms.ToolStripMenuItem]::new($Label)
    $item.Add_Click($Handler)
    [void]$menu.Items.Add($item)
    return $item
}
$statusItem=Add-LiteItem '监测状态' { Show-LiteStatus }
$checkItem=Add-LiteItem '立即检查' { $s.Next=0 }
$pauseItem=Add-LiteItem '暂停监测' { Switch-LiteOption 'Paused' }
[void]$menu.Items.Add([Windows.Forms.ToolStripSeparator]::new())
$powerItem=Add-LiteItem '接通电源时自动防休眠' { Switch-LiteOption 'Awake' }
$retryItem=Add-LiteItem '尝试自动续传（实验性）' { Switch-LiteOption 'Retry' }
$notifyItem=Add-LiteItem '系统通知' { Switch-LiteOption 'Notify' }
$startupItem=Add-LiteItem '登录时启动' { Switch-LiteStartup }
[void]$menu.Items.Add([Windows.Forms.ToolStripSeparator]::new())
[void](Add-LiteItem '打开 Steam 下载页' {
    try { [void][Diagnostics.Process]::Start([Diagnostics.ProcessStartInfo]@{FileName='steam://open/downloads';UseShellExecute=$true}) }
    catch { Send-LiteAlert '无法打开 Steam' '请确认客户端已安装。' $true }
})
[void](Add-LiteItem '退出' { [void]$permit.Reset(); $ui.ExitThread() })
$tray.Add_DoubleClick({ Show-LiteStatus })

function Receive-LiteReport($Report) {
    $s.Label=$Report.State
    $s.Message=@("$($Report.State)  $($Report.Game)  $($Report.Progress)",$Report.Detail,
        "本次已恢复 $($Report.Confirmed) 项，发送 $($Report.Sent) 次尝试。") -join [Environment]::NewLine
    $now=$clock.Elapsed.TotalSeconds
    $s.Until=if ($Report.KeepAwake -and $opts.Awake) { $now+120 } else { 0 }
    if ($Report.Completed) { Send-LiteAlert 'Steam 已确认下载完成' $Report.Completed }
    if ($Report.Confirmed -gt $s.Recovered) { Send-LiteAlert '下载出现新进度' 'Steam 的下载量已增加。' }
    $s.Recovered=$Report.Confirmed
    $key=$Report.Game+$Report.State
    if ($Report.Problem -and ($s.Issue -ne $key -or $now-$s.LastAlert -ge 600)) {
        Send-LiteAlert $Report.State "$($Report.Game) $($Report.Detail)"
        $s.Issue=$key; $s.LastAlert=$now
    }
    Update-LiteTray
}
function Invoke-LiteTick {
    if ($stop.WaitOne(0)) { [void]$permit.Reset(); $ui.ExitThread(); return }
    if ($show.WaitOne(0)) { Send-LiteAlert '轻量版已在运行' '双击托盘图标查看状态。切换到面板版前，请从托盘退出。' $true }
    $now=$clock.Elapsed.TotalSeconds
    if ($s.Job -and $s.Job.IsCompleted) {
        try {
            $reports=$worker.EndInvoke($s.Job)
            if ($worker.HadErrors -or $reports.Count -ne 1) { throw 'Steam read failed' }
            if (-not $opts.Paused -and $s.Checking -eq $s.Generation) { Receive-LiteReport $reports[0] }
        } finally { $s.Job=$null }
    }
    $ac=[Windows.Forms.SystemInformation]::PowerStatus.PowerLineStatus -eq 'Online'
    Set-LitePower ($opts.Awake -and -not $opts.Paused -and $ac -and ($now -lt $s.Until))
    if (-not $opts.Paused -and -not $s.Job -and $now -ge $s.Next) {
        Sync-LiteOptions
        $s.Next=$now+30
        $s.Checking=$s.Generation
        $worker.Commands.Clear()
        $worker.Streams.Error.Clear()
        [void]$worker.AddCommand('Get-GuardianSnapshot').AddParameter('AllowResume',$permit.WaitOne(0)).AddParameter('Permit',$permit)
        $s.Job=$worker.BeginInvoke()
    }
}
try {
    [void]$worker.AddScript('$ErrorActionPreference="Stop"; . $args[0]', $false).AddArgument($engine)
    [void]$worker.Invoke()
    if ($worker.HadErrors) { throw 'Engine initialization failed' }
    Sync-LiteOptions
    Update-LiteTray
    if ($SelfTest) {
        if ($tray.Text.Length -gt 63 -or $menu.Items.Count -lt 9 -or $permit.WaitOne(0)) { throw 'Tray check' }
        $worker.Commands.Clear()
        [void]$worker.AddScript('function Get-GuardianClient { return }; Get-GuardianSnapshot -AllowResume:$false')
        $testJob=$worker.BeginInvoke()
        if (-not $testJob.AsyncWaitHandle.WaitOne(8000)) { throw 'Worker timeout' }
        $testReports=$worker.EndInvoke($testJob)
        if ($worker.HadErrors -or $testReports.Count -ne 1 -or $testReports[0].KeepAwake) { throw 'Worker missing' }
        Receive-LiteReport $testReports[0]
        if ($s.Label -ne '等待 Steam') { throw 'Tray update failed' }
        Write-Output "Lite self-test passed. Power API available: $powerApi"
        return
    }
    $timer.Add_Tick({
        try { Invoke-LiteTick }
        catch {
            $s.Label='检查失败'; $s.Message='暂时无法读取 Steam，30 秒后自动重试。'
            $s.Next=$clock.Elapsed.TotalSeconds+30
            if ($clock.Elapsed.TotalSeconds -ge $s.Until) { Set-LitePower $false }
            Update-LiteTray
        }
    })
    $tray.Visible=$true
    if (-not $Background) { Send-LiteAlert 'Download Guardian · 轻量版' '每 30 秒检查一次。双击托盘图标查看状态，右键打开设置。' $true }
    $timer.Start()
    [Windows.Forms.Application]::Run($ui)
} finally {
    $timer.Stop()
    [void]$permit.Reset()
    Set-LitePower $false
    $tray.Visible=$false
    $worker.Dispose(); $permit.Dispose(); $timer.Dispose(); $tray.Dispose()
    $menu.Dispose(); $icon.Dispose(); $ui.Dispose()
    if (-not $SelfTest) { $stop.Dispose(); $show.Dispose() }
}
