$type='EDITION';
if([IO.File]::GetAttributes($root) -band 1024){throw 'Linked folder'};
$m=$root+'\FILES.sha256';
foreach($p in @($m,($m+'.sig'))) {
    $i=[IO.FileInfo]::new($p);
    if(!$i.Exists -or ($i.Attributes -band 1024) -or $i.Length -gt 1048576){throw 'Invalid inventory files'};
};
$expected=CheckList ([IO.File]::ReadAllBytes($m)) ([IO.File]::ReadAllBytes($m+'.sig')) $type;
$dirs=@{};
foreach($file in $expected.Keys) {
    $parent=[IO.Path]::GetDirectoryName($file);
    while($parent){$dirs[$parent]=1; $parent=[IO.Path]::GetDirectoryName($parent)};
};
$stack=[Collections.Generic.Stack[string]]::new();
$stack.Push($root);
while($stack.Count) {
    foreach($p in [IO.Directory]::GetFileSystemEntries($stack.Pop())) {
        $rel=$p.Substring($root.Length+1);
        $attr=[IO.File]::GetAttributes($p);
        if($attr -band 1024){throw ('Linked path: '+$rel)};
        if($attr -band 16) {
            if(!$dirs.ContainsKey($rel)){throw ('Unexpected folder: '+$rel)};
            $stack.Push($p);
        } elseif($rel -cnotin @('FILES.sha256','FILES.sha256.sig')) {
            if(!$expected.ContainsKey($rel) -or (HashFile $p) -ne $expected[$rel]){throw ('Unexpected or modified: '+$rel)};
            $expected.Remove($rel);
        };
    };
};
if($expected.Count){throw 'Missing package files'};
Write-Host ('[OK] Download Guardian VERSION '+$type+' signature and files verified.');
if($env:DG_MODE -eq 'verify'){exit 0};
