#requires -Version 5.1
# Each process owns its retry history. No Steam credentials or downloaded files are modified.
$script:dgSession = ''
$script:dgSeen = @{}
$script:dgAttempts = @{}
$script:dgSent = 0
$script:dgResumed = 0

function Get-GuardianClient {
    $root = 'HKCU:\Software\Valve\Steam'
    $active = Get-ItemProperty -LiteralPath "$root\ActiveProcess" -ErrorAction SilentlyContinue
    if (-not $active.pid -or -not $active.ActiveUser) { return }
    $config = Get-ItemProperty -LiteralPath $root
    $process = Get-Process -Id $active.pid -ErrorAction SilentlyContinue
    if (-not $process -or $process.ProcessName -ne 'steam' -or -not $process.Path) { return }
    if ($process.Path -ne ([string]$config.SteamExe).Replace('/','\')) { return }
    [pscustomobject]@{
        Exe=$process.Path; Started=$process.StartTime; Gaming=[bool]$config.RunningAppID
        Session="$($process.Id)-$($process.StartTime.Ticks)"
    }
}

function Get-GuardianGames([string]$Root) {
    $vdf = [IO.File]::ReadAllText((Join-Path $Root 'steamapps\libraryfolders.vdf'))
    $libraries = [regex]::Matches($vdf,'(?m)^\s*"(\d{1,5})"\s*\{\s*"path"\s*"([^"]+)"')
    if (-not $libraries.Count -or -not $vdf.TrimEnd().EndsWith('}')) { throw 'Incomplete library list' }
    $found = @{}
    foreach ($lib in $libraries) {
        $path = $lib.Groups[2].Value.Replace('\\','\')
        if ($path -notmatch '^[A-Za-z]:\\' -or [IO.DriveInfo]::new($path.Substring(0,3)).DriveType -ne 'Fixed') { continue }
        $dir = Join-Path $path steamapps
        if (-not [IO.Directory]::Exists($dir)) { continue }
        foreach ($file in [IO.Directory]::GetFiles($dir,'appmanifest_*.acf')) {
            $info = [IO.FileInfo]::new($file)
            if ($info.Length -gt 1048576 -or ($info.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
            $data = [IO.File]::ReadAllText($file)
            if (-not $data.TrimEnd().EndsWith('}')) { throw 'Manifest write in progress' }
            $keys = @{}
            foreach ($line in ($data -split '\r?\n')) {
                if ($keys.Count -and $line.Trim() -in @('{','}')) { break }
                if ($line -match '^\s*"(\w+)"\s*"([^"]*)"\s*$') { $keys[$Matches[1]]=$Matches[2] }
            }
            $id = [string]$keys.appid
            if ($id -notmatch '^[1-9]\d{0,9}$' -or [long]$id -gt 4294967295 -or $info.Name -ne "appmanifest_$id.acf") { continue }
            if ($found.ContainsKey($id)) { throw 'Duplicate manifest' }
            $found[$id] = [pscustomobject]@{
                Id=$id; Name=[string]$keys.name; Library=[int]$lib.Groups[1].Value
                Path=$file; Flags=[long]$keys.StateFlags; Result=[int]$keys.UpdateResult
                Done=[long]$keys.BytesDownloaded; Total=[long]$keys.BytesToDownload
                Scheduled=[long]$keys.ScheduledAutoUpdate; Stamp=$info.LastWriteTimeUtc.Ticks
            }
        }
    }
    return $found
}

function Get-GuardianHistory([string]$Root, [datetime]$Started) {
    $file = Join-Path $Root 'logs\content_log.txt'
    $stream = [IO.File]::Open($file,'Open','Read',([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    try {
        $offset = [Math]::Max([long]0, $stream.Length-524288)
        [void]$stream.Seek($offset,'Begin')
        $read = [IO.StreamReader]::new($stream,[Text.Encoding]::UTF8)
        if ($offset) { [void]$read.ReadLine() }
        $raw = $read.ReadToEnd()
    } finally { $stream.Dispose() }
    $latest = @{}
    $lines = $raw -split '\r?\n'
    for ($n=0; $n -lt $lines.Length-1; $n++) {
        if ($lines[$n] -notmatch '^\[([\d :-]{19})\] AppID (\d+) (.+)$') { continue }
        $id = $Matches[2]; $msg = $Matches[3].Trim()
        $at = [datetime]::ParseExact($Matches[1],'yyyy-MM-dd HH:mm:ss',[Globalization.CultureInfo]::InvariantCulture)
        if ($at -lt $Started.AddSeconds(-2)) { continue }
        $kind='other'; $reason=''
        if ($msg -match '^scheduler finished : (.+?) \(result ([^,]+), state 0x[0-9a-f]+\)') {
            $mode=$Matches[1]; $reason=$Matches[2]
            if ($reason -eq 'No Error' -and $mode -eq 'removed from schedule') { $kind='done' }
            elseif ($reason -in @('Suspended','Canceled','Cancelled','Paused','User canceled')) { $kind='pause' }
            elseif ($mode -eq 'removed from schedule' -and $reason -in @('No connection','Connection timeout','Network connection lost','Download timeout','Timeout','Content servers unreachable')) { $kind='network' }
            elseif ($reason -ne 'No Error') { $kind='error' }
        } elseif ($msg -match '^(App update changed|update started|state changed|update canceled|scheduler update|workshop update changed) :') {
            if ($msg -match 'update delayed for|update paused|suspended|^update canceled :') { $kind='pause' }
            elseif ($msg -match 'running update|update running|^update started :') { $kind='active' }
            elseif ($msg -match 'Fully Installed' -and $msg -notmatch 'Update (Required|Queued|Scheduled|Started|Delayed)' -and $latest[$id].Kind -eq 'done') { continue }
        } else { continue }
        # Conservative mode defers to Steam whenever it announced a delay or user pause.
        if ($kind -eq 'network' -and $latest[$id].Kind -eq 'pause') { $kind='error' }
        $latest[$id]=[pscustomobject]@{ Kind=$kind; At=$at; Reason=$reason }
    }
    return $latest
}

function Test-GuardianRetry($Game, $Event, [datetime]$Now) {
    if (-not $Event -or $Event.Kind -ne 'network') { return $false }
    $age=($Now-$Event.At).TotalSeconds
    $unix=([DateTimeOffset]$Now).ToUnixTimeSeconds()
    return ($age -ge 30 -and $age -le 3600 -and ($Game.Flags -band 0x402) -eq 0x402 -and
        ($Game.Flags -band 0xff0b00) -eq 0 -and $Game.Result -notin @(4,39) -and
        (($Game.Flags -band 8) -or $Game.Result -gt 0) -and $Game.Scheduled -le $unix -and
        $Game.Done -ge 0 -and $Game.Done -lt $Game.Total)
}

function Get-GuardianSnapshot {
    param([bool]$AllowResume=$false, $Permit=$null)
    $client = Get-GuardianClient
    $r = [pscustomobject]@{ State='等待 Steam'; Detail='请先启动并登录 Steam。'; Game=''; KeepAwake=$false
        Progress=''; Completed=''; Sent=$script:dgSent; Confirmed=$script:dgResumed; Problem=$false }
    if ($script:dgSession -ne $client.Session) {
        $script:dgSession=$client.Session; $script:dgSeen=@{}; $script:dgAttempts=@{}
    }
    if (-not $client) { return $r }
    $root=Split-Path $client.Exe -Parent
    $games=Get-GuardianGames $root
    $events=Get-GuardianHistory $root $client.Started
    $now=Get-Date
    $r.State='等待下载'; $r.Detail='在 Steam 开始下载即可。'
    $active=$null; $issue=$null
    foreach ($g in $games.Values) {
        $id=$g.Id; $e=$events[$id]; $last=$script:dgAttempts[$id]
        $running=(($g.Flags -band 0xff0900) -ne 0 -or ($e.Kind -eq 'active' -and ($g.Flags -ne 4 -or ($now-$e.At).TotalSeconds -lt 120)))
        if ($running) {
            $active=$g; $script:dgSeen[$id]=$now
            if ($last -and -not $last.Confirmed -and $g.Done -gt $last.Done) {
                $last.Confirmed=$true; $script:dgResumed++; $r.Confirmed=$script:dgResumed
            }
        } elseif ($e.Kind -eq 'done' -and $g.Flags -eq 4) {
            $seen=$script:dgSeen[$id]
            if ($seen -and ($now-$seen).TotalSeconds -le 120 -and $e.At -ge $seen.AddSeconds(-1) -and $e.At -le $now.AddSeconds(2)) {
                $r.Completed=$g.Name
            }
            $script:dgSeen.Remove($id); $script:dgAttempts.Remove($id)
        } elseif ($e.Kind -in @('pause','network','error') -and ($g.Flags -band 2)) {
            $script:dgSeen.Remove($id)
            if (-not $issue -or $events[$issue.Id].At -lt $e.At) { $issue=$g }
        }
    }
    $g=if ($active) { $active } else { $issue }
    if (-not $g) { return $r }
    $r.Game=$g.Name
    if ($g.Total -gt 0 -and $g.Done -ge 0 -and $g.Done -le $g.Total) {
        $r.Progress=('{0:0.0}%' -f ([Math]::Floor(1000.0*$g.Done/$g.Total)/10))
    }
    if ($active) {
        $r.State='正在下载或处理'; $r.Detail='Steam 正在下载、写盘或校验。'; $r.KeepAwake=$true
        return $r
    }
    $id=$g.Id; $e=$events[$id]
    if ($e.Kind -eq 'pause' -or ($g.Flags -band 0x200 -and $g.Result -ne 39)) {
        $r.State='已暂停或延迟'; $r.Detail='保留 Steam 当前设置。'; return $r
    }
    $r.State='请查看 Steam'; $r.Detail="Steam 报告 $($e.Reason)，请在下载页检查。"; $r.Problem=$true
    if (-not $AllowResume -or $client.Gaming -or -not (Test-GuardianRetry $g $e $now)) { return $r }
    $prev=$script:dgAttempts[$id]; $count=0
    if ($prev -and $g.Done -le $prev.Done+1048576) {
        $count=$prev.Count
        if ($count -ge 5) { $r.Detail='已尝试五次，未见明显进展，已暂停自动尝试。'; return $r }
        if (($now-$prev.At).TotalSeconds -lt [Math]::Min(600,30*[Math]::Pow(2,$count-1))) {
            $r.State='等待重试'; $r.Problem=$false; $r.KeepAwake=$true; return $r
        }
    }
    $current=Get-GuardianClient
    if ($current.Session -ne $client.Session -or $current.Gaming) { return $r }
    $fresh=Get-GuardianGames $root
    $newEvents=Get-GuardianHistory $root $client.Started
    if ($fresh[$id].Stamp -ne $g.Stamp -or $fresh[$id].Path -ne $g.Path -or $fresh[$id].Library -ne $g.Library -or
        $newEvents[$id].At -ne $e.At -or -not (Test-GuardianRetry $fresh[$id] $newEvents[$id] (Get-Date))) { return $r }
    foreach ($other in $fresh.Values) {
        if (($other.Flags -band 0xff0900) -or $newEvents[$other.Id].Kind -eq 'active') { return $r }
    }
    if ($null -ne $Permit -and -not $Permit.WaitOne(0)) { return $r }
    $legacy=$null
    try { $legacy=[Threading.EventWaitHandle]::OpenExisting('Local\SteamDownloadGuard_97BAA6C3_Show') }
    catch [Threading.WaitHandleCannotBeOpenedException] {}
    if ($legacy) { $legacy.Dispose(); return $r }
    Start-Process -FilePath $client.Exe -ArgumentList @('-silent','+app_install',$g.Id,[string]$g.Library) -WindowStyle Hidden -WorkingDirectory $root
    $script:dgAttempts[$id]=@{ At=$now; Done=$g.Done; Count=($count+1); Confirmed=$false }
    $script:dgSent++; $r.Sent=$script:dgSent; $r.Problem=$false; $r.KeepAwake=$true
    $r.State='已请求续传'; $r.Detail='正在等待 Steam 的下载进度增加。'
    return $r
}
