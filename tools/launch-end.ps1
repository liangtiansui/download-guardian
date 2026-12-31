$proc=[Diagnostics.ProcessStartInfo]::new($exe,$arg);
$proc.UseShellExecute=$false;
$proc.WorkingDirectory=$root;
$proc.CreateNoWindow=$true;
$child=[Diagnostics.Process]::Start($proc);
if(!$child){throw 'Launch failed'};
if($env:DG_MODE -eq 'test'){$child.WaitForExit()}else{[void]$child.WaitForExit(1200)};
if($child.HasExited -and $child.ExitCode -ne 0){throw 'Application or local script policy error'};
exit 0;
