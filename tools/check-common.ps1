# The publisher compiles these ASCII lines into a fixed -Command in the launcher.
# No script from the extracted runtime is imported during verification.
$ErrorActionPreference='Stop';
$pub=[Convert]::FromBase64String('PUBLIC_KEY');
$k=[Security.Cryptography.CngKey]::Import($pub,[Security.Cryptography.CngKeyBlobFormat]::EccPublicBlob);
$ec=[Security.Cryptography.ECDsaCng]::new($k);
$ec.HashAlgorithm=[Security.Cryptography.CngAlgorithm]::Sha256;
$sha=[Security.Cryptography.SHA256]::Create();
function CheckList([byte[]]$data,[byte[]]$sig,[string]$edition) {
    if($sig.Length -ne 64 -or !$ec.VerifyData($data,$sig)){throw 'Invalid signature'};
    $lines=[Text.Encoding]::UTF8.GetString($data).TrimEnd([char]10).Split([char]10);
    if($lines[0] -cne ('DownloadGuardian VERSION '+$edition)){throw 'Wrong package or version'};
    $files=@{};
    foreach($line in $lines[1..($lines.Count-1)]) {
        if($line -cnotmatch '^([a-f0-9]{64})  (.+)$'){throw 'Invalid inventory'};
        $files.Add($Matches[2].Replace('/','\'),$Matches[1]);
    };
    return $files;
};
function HashFile($path) {
    if([IO.File]::GetAttributes($path) -band 1024){throw 'Linked file'};
    $f=[IO.File]::OpenRead($path);
    try {return [BitConverter]::ToString($sha.ComputeHash($f)).Replace('-','')} finally {$f.Dispose()};
};
$root=[IO.Path]::GetFullPath($env:DG_ROOT).TrimEnd('\');
