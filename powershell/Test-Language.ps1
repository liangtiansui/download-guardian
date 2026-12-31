#requires -Version 5.1
# SelfTest exercises the actual tray menu with a fake Steam client, no startup changes
# and no Windows power requests. These extra tests touch only a temporary JSON file.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Guardian.ps1') -SelfTest

$sample=Join-Path ([IO.Path]::GetTempPath()) ('dg-language-'+[guid]::NewGuid().ToString('N')+'.json')
try {
    $defaults=Read-LiteSettings $sample
    if ($defaults.English -or $defaults.Retry -or $defaults.Paused -or -not $defaults.Awake -or
        -not $defaults.Notify) { throw 'Unexpected preference defaults' }
    [IO.File]::WriteAllText($sample,'{"Paused":true,"Awake":false,"Notify":false,"Retry":false}')
    $savedOptions=Read-LiteSettings $sample
    if ($savedOptions.English) { throw 'An old profile should open in Chinese' }
    foreach ($choice in @($true,$false)) {
        $savedOptions.English=$choice
        Write-LiteSettings $sample $savedOptions
        $readBack=Read-LiteSettings $sample
        if ($readBack.English -ne $choice -or -not $readBack.Paused -or $readBack.Awake -or
            $readBack.Notify -or $readBack.Retry) { throw 'Language switch altered monitoring preferences' }
    }
    [IO.File]::WriteAllText($sample,'{"English":"true","Retry":"false"}')
    $invalid=Read-LiteSettings $sample
    if ($invalid.English -or $invalid.Retry) { throw 'Invalid setting types must be ignored' }
    Write-Output 'PASS defaults, old profiles, language persistence and option isolation'
} finally {
    foreach ($item in @($sample,"$sample.tmp")) {
        if (Test-Path -LiteralPath $item -PathType Leaf) { Remove-Item -LiteralPath $item }
    }
}
