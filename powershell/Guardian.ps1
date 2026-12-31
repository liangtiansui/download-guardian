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
function Read-LiteSettings([string]$Path) {
    $options=@{Retry=$false;Awake=$true;Paused=$false;Notify=$true;English=$false}
    if ($Path -and (Test-Path -LiteralPath $Path)) {
        try {
            $saved=Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($k in @($options.Keys)) {
                if ($saved.$k -is [bool]) { $options[$k]=$saved.$k }
            }
        } catch {}
    }
    return $options
}
function Write-LiteSettings([string]$Path,[hashtable]$Options) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllText("$Path.tmp",($Options | ConvertTo-Json))
    Move-Item -LiteralPath "$Path.tmp" -Destination $Path -Force
}
$opts=if ($SelfTest) { Read-LiteSettings '' } else { Read-LiteSettings $file }

# Engine state names stay unchanged. Translate only the labels and descriptions
# presented by this UI, leaving game names, Steam error codes and counters intact.
$englishText=@{
    '正在读取 Steam'='Reading Steam'
    '等待首次检查。'='Waiting for the first check.'
    '已暂停监测'='Monitoring paused'
    '继续监测'='Resume monitoring'
    '暂停监测'='Pause monitoring'
    '监测状态'='Download status'
    '立即检查'='Check now'
    '接通电源时自动防休眠'='Keep PC awake on AC power'
    '尝试自动续传（实验性）'='Retry interrupted downloads (experimental)'
    '系统通知'='Notifications'
    '登录时启动'='Start at sign-in'
    '打开 Steam 下载页'='Open Steam downloads'
    '退出'='Exit'
    '监测已暂停，Steam 自身的下载不受影响。'='Monitoring is paused. Steam downloads are unaffected.'
    '防休眠请求不可用'='Sleep protection is unavailable.'
    '正在防止空闲睡眠'='Keeping this PC awake during downloads.'
    '沿用系统休眠设置'='Using Windows sleep settings.'
    '旧助手正在运行，本版不重复续传'='The original helper is running. Retries here are disabled.'
    '已暂停'='Monitoring paused.'
    '尝试自动续传'='Automatic retries are on.'
    '仅监测和提醒'='Monitoring and alerts only.'
    'Download Guardian · 轻量版'='Download Guardian · Lite'
    '此功能会在特定网络故障后请求 Steam 重试，可能受 Steam 订户协议第 4 节及版本变化影响。确定开启吗？'='This asks Steam to retry certain network failures. Section 4 of the Steam Subscriber Agreement and client updates may restrict this feature. Enable automatic retries?'
    '实验性续传'='Experimental retries'
    '无法保存设置'='Could not save settings'
    '请检查本机用户数据目录。'='Check access to your local app data folder.'
    '无法更改自启'='Could not change startup settings'
    '请检查旧副本是否仍在使用该启动项。'='Check whether an older installation still uses this startup entry.'
    '无法打开 Steam'='Could not open Steam'
    '请确认客户端已安装。'='Check that the Steam client is installed.'
    'Steam 已确认下载完成'='Steam confirmed the download is complete'
    '下载出现新进度'='Download resumed'
    'Steam 的下载量已增加。'='Steam has downloaded more data.'
    '轻量版已在运行'='Download Guardian Lite is already running'
    '双击托盘图标查看状态。切换到面板版前，请从托盘退出。'='Double-click the tray icon for details. Exit Lite from the tray before opening the dashboard.'
    '检查失败'='Check failed'
    '暂时无法读取 Steam，30 秒后自动重试。'='Could not read Steam data. The next check will run in 30 seconds.'
    '每 30 秒检查一次。双击托盘图标查看状态，右键打开设置。'='Checking every 30 seconds. Double-click the tray icon for status or right-click for settings.'
    '等待 Steam'='Waiting for Steam'
    '请先启动并登录 Steam。'='Open Steam and sign in.'
    '等待下载'='Waiting for downloads'
    '在 Steam 开始下载即可。'='Start a download in Steam.'
    '正在下载或处理'='Downloading or processing'
    'Steam 正在下载、写盘或校验。'='Steam is downloading, writing to disk or verifying files.'
    '已暂停或延迟'='Paused or delayed'
    '保留 Steam 当前设置。'='The current pause or delay in Steam will stay in effect.'
    '请查看 Steam'='Check Steam'
    '已尝试五次，未见明显进展，已暂停自动尝试。'='Automatic retries stopped after five attempts without significant progress.'
    '等待重试'='Waiting to retry'
    '已请求续传'='Retry requested'
    '正在等待 Steam 的下载进度增加。'='Waiting for Steam to report more downloaded data.'
}
function Get-LiteText([string]$Text) {
    if (-not $opts.English) { return $Text }
    if ($englishText.ContainsKey($Text)) { return $englishText[$Text] }
    if ($Text -match '^Steam 报告 (.*)，请在下载页检查。$') {
        return "Steam reported $($Matches[1]). Check the Downloads page in Steam."
    }
    return $Text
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

$s=@{ Label='正在读取 Steam'; Message='等待首次检查。'; Report=$null; Legacy=$false; On=$false; Failed=$false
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
        $tray.ShowBalloonTip(6500,(Get-LiteText $Title),$Body,[Windows.Forms.ToolTipIcon]::Info)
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
    foreach ($item in $menu.Items) {
        if ($item.Tag) { $item.Text=Get-LiteText $item.Tag }
    }
    $languageItem.Text=if ($opts.English) { '简体中文' } else { 'English' }
    $label=if ($opts.Paused) { Get-LiteText '已暂停监测' } else { Get-LiteText $s.Label }
    $tray.Text="Download Guardian · $label"
    $statusItem.Text=$label
    $pauseItem.Text=if ($opts.Paused) { Get-LiteText '继续监测' } else { Get-LiteText '暂停监测' }
    $checkItem.Enabled=-not $opts.Paused
    $retryItem.Checked=$opts.Retry
    $powerItem.Checked=$opts.Awake
    $powerItem.Enabled=$powerApi
    $notifyItem.Checked=$opts.Notify
    $startupItem.Checked=(-not $SelfTest -and (Get-LiteStartup) -eq $runCmd)
}
function Get-LiteStatus {
    $body=if ($opts.Paused) {
        Get-LiteText '监测已暂停，Steam 自身的下载不受影响。'
    } elseif ($s.Report) {
        $report=$s.Report
        $counts=if ($opts.English) {
            "This session · Confirmed recoveries $($report.Confirmed) / Retry requests $($report.Sent)"
        } else {
            "本次已恢复 $($report.Confirmed) 项，发送 $($report.Sent) 次尝试。"
        }
        @("$(Get-LiteText $report.State)  $($report.Game)  $($report.Progress)",
            (Get-LiteText $report.Detail),$counts) -join [Environment]::NewLine
    } else {
        Get-LiteText $s.Message
    }
    $power=if ($s.Failed -or -not $powerApi) { '防休眠请求不可用' }
        elseif ($s.On) { '正在防止空闲睡眠' } else { '沿用系统休眠设置' }
    $mode=if ($s.Legacy) { '旧助手正在运行，本版不重复续传' }
        elseif ($opts.Paused) { '已暂停' } elseif ($opts.Retry) { '尝试自动续传' } else { '仅监测和提醒' }
    return @($body,'',(Get-LiteText $power),(Get-LiteText $mode)) -join [Environment]::NewLine
}
function Show-LiteStatus {
    [void][Windows.Forms.MessageBox]::Show((Get-LiteStatus),(Get-LiteText 'Download Guardian · 轻量版'))
}
function Switch-LiteOption([string]$Key) {
    if ($SelfTest -and $Key -ne 'English') { return }
    if ($Key -eq 'Retry' -and -not $opts.Retry) {
        $question=Get-LiteText '此功能会在特定网络故障后请求 Steam 重试，可能受 Steam 订户协议第 4 节及版本变化影响。确定开启吗？'
        $answer=[Windows.Forms.MessageBox]::Show($question,(Get-LiteText '实验性续传'),'YesNo','Warning','Button2')
        if ($answer -ne 'Yes') { return }
    }
    $opts[$Key]=-not $opts[$Key]
    try {
        if (-not $SelfTest) { Write-LiteSettings $file $opts }
    } catch {
        $opts[$Key]=-not $opts[$Key]
        Send-LiteAlert '无法保存设置' (Get-LiteText '请检查本机用户数据目录。') $true
        return
    }
    # Switching languages must not invalidate a pending observation or send another retry.
    if ($Key -eq 'English') { Update-LiteTray; return }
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
    } catch { Send-LiteAlert '无法更改自启' (Get-LiteText '请检查旧副本是否仍在使用该启动项。') $true }
    Update-LiteTray
}
function Add-LiteItem([string]$Label,[scriptblock]$Handler) {
    $item=[Windows.Forms.ToolStripMenuItem]::new($Label)
    $item.Tag=$Label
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
$languageItem=Add-LiteItem 'English' { Switch-LiteOption 'English' }
[void]$menu.Items.Add([Windows.Forms.ToolStripSeparator]::new())
[void](Add-LiteItem '打开 Steam 下载页' {
    try { [void][Diagnostics.Process]::Start([Diagnostics.ProcessStartInfo]@{FileName='steam://open/downloads';UseShellExecute=$true}) }
    catch { Send-LiteAlert '无法打开 Steam' (Get-LiteText '请确认客户端已安装。') $true }
})
[void](Add-LiteItem '退出' { [void]$permit.Reset(); $ui.ExitThread() })
$tray.Add_DoubleClick({ Show-LiteStatus })

function Receive-LiteReport($Report) {
    $s.Label=$Report.State
    $s.Report=$Report
    $now=$clock.Elapsed.TotalSeconds
    $s.Until=if ($Report.KeepAwake -and $opts.Awake) { $now+120 } else { 0 }
    if ($Report.Completed) { Send-LiteAlert 'Steam 已确认下载完成' $Report.Completed }
    if ($Report.Confirmed -gt $s.Recovered) { Send-LiteAlert '下载出现新进度' (Get-LiteText 'Steam 的下载量已增加。') }
    $s.Recovered=$Report.Confirmed
    $key=$Report.Game+$Report.State
    if ($Report.Problem -and ($s.Issue -ne $key -or $now-$s.LastAlert -ge 600)) {
        Send-LiteAlert $Report.State "$($Report.Game) $(Get-LiteText $Report.Detail)"
        $s.Issue=$key; $s.LastAlert=$now
    }
    Update-LiteTray
}
function Invoke-LiteTick {
    if ($stop.WaitOne(0)) { [void]$permit.Reset(); $ui.ExitThread(); return }
    if ($show.WaitOne(0)) { Send-LiteAlert '轻量版已在运行' (Get-LiteText '双击托盘图标查看状态。切换到面板版前，请从托盘退出。') $true }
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
        if ($opts.English -or $languageItem.Text -ne 'English') { throw 'Expected Chinese defaults' }
        $languageItem.PerformClick()
        if (-not $opts.English -or $languageItem.Text -ne '简体中文' -or $statusItem.Text -ne 'Waiting for Steam' -or
            $checkItem.Text -ne 'Check now' -or (Get-LiteStatus) -notmatch 'Open Steam and sign in') {
            throw 'English tray update failed'
        }
        $testProblem=[pscustomobject]@{ State='请查看 Steam'; Detail='Steam 报告 File locked，请在下载页检查。'
            Game='Sample'; Progress='42%'; Confirmed=1; Sent=3; Problem=$true; KeepAwake=$false }
        Receive-LiteReport $testProblem
        if ((Get-LiteStatus) -notmatch 'Steam reported File locked' -or $tray.Text.Length -gt 63) {
            throw 'English diagnostic update failed'
        }
        $languageItem.PerformClick()
        if ($opts.English -or $statusItem.Text -ne '请查看 Steam' -or (Get-LiteStatus) -notmatch 'Steam 报告 File locked' -or
            $s.Generation -ne 0 -or $permit.WaitOne(0)) { throw 'Chinese tray update failed' }
        Write-Output "Lite self-test passed (Chinese and English). Power API available: $powerApi"
        return
    }
    $timer.Add_Tick({
        try { Invoke-LiteTick }
        catch {
            $s.Label='检查失败'; $s.Report=$null; $s.Message='暂时无法读取 Steam，30 秒后自动重试。'
            $s.Next=$clock.Elapsed.TotalSeconds+30
            if ($clock.Elapsed.TotalSeconds -ge $s.Until) { Set-LitePower $false }
            Update-LiteTray
        }
    })
    $tray.Visible=$true
    if (-not $Background) { Send-LiteAlert 'Download Guardian · 轻量版' (Get-LiteText '每 30 秒检查一次。双击托盘图标查看状态，右键打开设置。') $true }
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
