$exe=$PSHOME+'\powershell.exe';
$paths=@(($env:ProgramFiles+'\PowerShell\7'))+($env:PATH -split ';');
foreach($dir in $paths) {
    if($dir -notmatch '^[a-z]:\\' -or ![IO.File]::Exists($dir+'\pwsh.exe')){continue};
    $candidate=[IO.Path]::GetFullPath($dir+'\pwsh.exe');
    $publisher=Get-AuthenticodeSignature -LiteralPath $candidate;
    if($publisher.Status -eq 'Valid' -and $publisher.SignerCertificate.Subject -match '^CN=Microsoft Corporation,'){$exe=$candidate; break};
};
$entry=$root+'\Guardian.ps1';
$env:PSModulePath=$null;
$env:PATH=$env:SystemRoot+'\System32';
$arg='-NoLogo -NoProfile -STA -WindowStyle Hidden -File '+[char]34+$entry+[char]34;
if($env:DG_MODE -eq 'background'){$arg+=' -Background'};
if($env:DG_MODE -eq 'test'){$arg+=' -SelfTest'};
