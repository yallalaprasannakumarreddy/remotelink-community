<# Removes the RemoteLink service, credential provider, sign-in task, firewall rules and installed files.
   -RemoveData also deletes the account, keys, settings and logs (%ProgramData%\RemoteLink and %APPDATA%\RemoteLink).
   Safe to run repeatedly. #>
param([switch]$RemoveData)
$ErrorActionPreference = "Continue"
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $src "install-helpers.ps1")
if (-not (Test-IsAdmin)) {
  $a = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`""); if ($RemoveData) { $a += "-RemoveData" }
  Start-Process powershell -Verb RunAs -ArgumentList $a; exit
}
$pf = if ($env:ProgramFiles) { $env:ProgramFiles } else { "C:\Program Files" }
$pd = if ($env:ProgramData) { $env:ProgramData } else { "C:\ProgramData" }
$installDir = Join-Path $pf "RemoteLink"; $vpy = Join-Path $installDir "venv\Scripts\python.exe"; $appDir = Join-Path $installDir "app"
$clsid = "{A1F2E3D4-5B6C-47D8-9A1B-2C3D4E5F6071}"

# forget the stored Windows password first (it lives in the Windows protected secret store, not in a file we can just delete)
if ((Test-Path $vpy) -and (Test-Path $appDir)) { Push-Location $appDir; & $vpy -m remotelink_agent --clear-unlock; Pop-Location }
Get-ScheduledTask -TaskName "RemoteLink Agent" -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
Get-ScheduledTask -TaskName "RemoteLink Agent" -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction SilentlyContinue
if (Get-Service -Name RemoteLinkService -ErrorAction SilentlyContinue) {
  Stop-ServiceIfRunning -Name RemoteLinkService | Out-Null
  & sc.exe delete RemoteLinkService | Out-Null
}
Stop-ProcessesUnder -Roots @($installDir, (Join-Path $src ".venv"))
Remove-Item -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\$clsid" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path "HKLM:\SOFTWARE\Classes\CLSID\$clsid" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Path "HKLM:\SOFTWARE\RemoteLink" -Recurse -Force -ErrorAction SilentlyContinue
Get-NetFirewallRule -DisplayName "RemoteLink*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
# the credential provider DLL may still be loaded by LogonUI until the next lock/sign-in; it is deregistered so Windows stops loading it
Remove-Item -Recurse -Force $installDir -ErrorAction SilentlyContinue
if (Test-Path $installDir) { Write-Host "Some files in $installDir are still in use and will remain until after a restart (harmless)." }
if ($RemoveData) {
  Remove-Item -Recurse -Force (Join-Path $pd "RemoteLink") -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force (Join-Path $env:APPDATA "RemoteLink") -ErrorAction SilentlyContinue
}
Write-Host "RemoteLink removed. You can delete this folder."
