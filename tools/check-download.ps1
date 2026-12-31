$items=CheckList ([Convert]::FromBase64String('SIGNED_CONTENT')) ([Convert]::FromBase64String('SIGNATURE')) 'RELEASE';
$paths=@();
if($env:DG_PICK -eq 'yes') {
    Add-Type -AssemblyName System.Windows.Forms;
    $dlg=[Windows.Forms.OpenFileDialog]::new();
    $dlg.InitialDirectory=$root;
    $dlg.Filter='Download Guardian ZIP|*.zip';
    $dlg.Multiselect=$true;
    if($dlg.ShowDialog() -ne 'OK'){exit 2};
    $paths=$dlg.FileNames;
} else {
    foreach($file in $items.Keys){if([IO.File]::Exists($root+'\'+$file)){$paths+=($root+'\'+$file)}};
};
if(!$paths.Count){throw 'No release archive selected'};
$checks=@();
foreach($path in $paths) {
    $hash=HashFile $path;
    $match=@($items.Keys | Where-Object {$items[$_] -eq $hash});
    if($match.Count -ne 1){throw ('Unverified ZIP: '+[IO.Path]::GetFileName($path))};
    $checks+=('[OK] Signed Download Guardian VERSION: '+$match[0]+' / SHA256 '+$hash);
};
foreach($message in $checks) {
    Write-Host $message -ForegroundColor Green;
};
exit 0;
