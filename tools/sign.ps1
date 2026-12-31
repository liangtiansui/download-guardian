#requires -Version 5.1
# Offline publisher utility. Never ship this tool or key material in a binary release.
[CmdletBinding(DefaultParameterSetName='Sign')]
param(
    [Parameter(Mandatory, ParameterSetName='Enroll')][switch]$Initialize,
    [Parameter(Mandatory, ParameterSetName='Sign')][string]$Manifest
)
$ErrorActionPreference='Stop'
$name='DownloadGuardian.ReleaseSigning.v1'
$provider=[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider
$publicPath=Join-Path $PSScriptRoot 'publisher.pub'
if (-not [Security.Cryptography.CngKey]::Exists($name,$provider)) {
    if (-not $Initialize -or (Test-Path -LiteralPath $publicPath)) { throw 'Publisher key unavailable. Do not silently rotate the pinned key.' }
    $options=[Security.Cryptography.CngKeyCreationParameters]::new()
    $options.Provider=$provider
    $options.ExportPolicy=[Security.Cryptography.CngExportPolicies]::None
    $options.KeyUsage=[Security.Cryptography.CngKeyUsages]::Signing
    $key=[Security.Cryptography.CngKey]::Create([Security.Cryptography.CngAlgorithm]::ECDsaP256,$name,$options)
} else {
    $key=[Security.Cryptography.CngKey]::Open($name,$provider)
}
try {
    if ($key.IsMachineKey -or $key.ExportPolicy -ne 'None' -or $key.KeySize -ne 256 -or
        $key.AlgorithmGroup -ne [Security.Cryptography.CngAlgorithmGroup]::ECDsa -or
        $key.KeyUsage -ne [Security.Cryptography.CngKeyUsages]::Signing) { throw 'Unexpected publisher key policy' }
    $pub=$key.Export([Security.Cryptography.CngKeyBlobFormat]::EccPublicBlob)
    $encoded=[Convert]::ToBase64String($pub)
    if ($Initialize -and -not (Test-Path -LiteralPath $publicPath)) {
        [IO.File]::WriteAllText($publicPath,$encoded+[char]10,[Text.Encoding]::ASCII)
    }
    if ($encoded -cne [IO.File]::ReadAllText($publicPath).Trim()) { throw 'Publisher key mismatch' }
    if ($Initialize) {
        $hash=[Security.Cryptography.SHA256]::Create()
        try { Write-Output ('Pinned ECDSA P-256 public key SHA256 '+[BitConverter]::ToString($hash.ComputeHash($pub)).Replace('-','')) }
        finally { $hash.Dispose() }
        return
    }
    $path=(Get-Item -LiteralPath $Manifest -ErrorAction Stop).FullName
    $staging=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\build'))+'\'
    if (-not $path.StartsWith($staging,[StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetFileName($path) -cnotin @('FILES.sha256','RELEASE.sha256')) { throw 'Unexpected manifest path' }
    $data=[IO.File]::ReadAllBytes($path)
    if ([Text.Encoding]::ASCII.GetString($data) -cnotmatch '\ADownloadGuardian v[0-9]+\.[0-9]+\.[0-9]+ (APP|LITE|RELEASE)\n') { throw 'Missing release context' }
    $signer=[Security.Cryptography.ECDsaCng]::new($key)
    try {
        $signer.HashAlgorithm=[Security.Cryptography.CngAlgorithm]::Sha256
        $signature=$signer.SignData($data)
        if (-not $signer.VerifyData($data,$signature)) { throw 'Signing self-check failed' }
        [IO.File]::WriteAllBytes($path+'.sig',$signature)
    } finally { $signer.Dispose() }
} finally { $key.Dispose() }
