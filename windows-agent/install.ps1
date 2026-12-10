<#
  RemoteLink installer (Windows 10/11). SAFE TO RUN AGAIN AND AGAIN: every step checks what is already there.

  Run from this folder:   powershell -ExecutionPolicy Bypass -File .\install.ps1
  What it sets up
    * code + private Python venv in  %ProgramFiles%\RemoteLink   (administrator-writable only, because a LocalSystem
      service runs it - it must never execute files a standard user could change)
    * the "RemoteLink" Windows SERVICE (starts at boot, before anyone signs in): public port, tunnel, DuckDNS, locked/
      sleeping state, unlock broker.   -> native wrapper  native-bin\RemoteLinkSvc.exe
    * the RemoteLink Credential Provider (lets Windows itself unlock when the phone asks)  native-bin\RemoteLinkCredProv.dll
    * the user-session agent (tray, settings, screen capture, input) as a sign-in task
    * firewall rules, free Cloudflare quick-tunnel binary (reused if present, updated safely if running)
  Options
    -NoService     old standalone mode: no service, no credential provider (no unlock, no pre-login reachability)
    -NoTunnel      do not download/keep cloudflared (internet access then needs DuckDNS + router port-forward)
    -UpdateCloudflared   re-download cloudflared even if a working copy exists
    -NoStartup  -NoFirewall  -Python <path>
#>
param([switch]$NoService, [switch]$NoTunnel, [switch]$UpdateCloudflared, [switch]$NoStartup, [switch]$NoFirewall,
      [string]$Python = "", [string]$ForUser = "", [switch]$WithTunnel)
$ErrorActionPreference = "Stop"
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $src
. (Join-Path $src "install-helpers.ps1")

# ---- elevate (remember WHO is installing: that user owns the account/identity being migrated and gets write access to the config)
if (-not $ForUser) { $ForUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name }
if (-not (Test-IsAdmin)) {
  Write-Host "Restarting as administrator (needed for the service, firewall and credential provider)..."
  $a = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-ForUser", "`"$ForUser`"")
  foreach ($k in "NoService", "NoTunnel", "UpdateCloudflared", "NoStartup", "NoFirewall") { if ($PSBoundParameters.ContainsKey($k)) { $a += "-$k" } }
  if ($Python) { $a += @("-Python", "`"$Python`"") }
  Start-Process powershell -Verb RunAs -ArgumentList $a
  exit
}
if ($WithTunnel) { Write-Host "(-WithTunnel is the default now and can be omitted)" }

$pf = if ($env:ProgramFiles) { $env:ProgramFiles } else { "C:\Program Files" }
$pd = if ($env:ProgramData) { $env:ProgramData } else { "C:\ProgramData" }
$installDir = Join-Path $pf "RemoteLink"
$appDir = Join-Path $installDir "app"; $venv = Join-Path $installDir "venv"; $binDir = Join-Path $installDir "bin"; $nativeDir = Join-Path $installDir "native"
$dataDir = Join-Path $pd "RemoteLink"
$vpy = Join-Path $venv "Scripts\python.exe"; $vpyw = Join-Path $venv "Scripts\pythonw.exe"
$svcName = "RemoteLinkService"; $svcExe = Join-Path $nativeDir "RemoteLinkSvc.exe"
$clsid = "{A1F2E3D4-5B6C-47D8-9A1B-2C3D4E5F6071}"
$steps = 11; $n = 0
function Step($t) { $script:n++; Write-Host "`n[$script:n/$steps] $t" }

# ---------------------------------------------------------------------------------------------------------------- 1 python
Step "Looking for Python..."
function Find-Python {
  if ($Python) { return $Python }
  foreach ($v in "3.12") {
    try { $p = & py "-$v" -c "import sys;print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {}
  }
  $c = Get-Command python -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  throw "Python 3.12 was not found. Install Python 3.12 FOR ALL USERS from https://www.python.org/downloads/ (tick 'Install for all users'), then run this script again."
}
$py = Find-Python
Write-Host "      using $py"
& $py -c "import platform,struct,sys; assert sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8 and platform.machine().lower() in ('amd64','x86_64'), '64-bit x64 Python 3.12 is required by the tested Windows dependency lock'"
if ($LASTEXITCODE -ne 0) { throw "Unsupported Python. Install 64-bit x64 Python 3.12 and run again with -Python <path>." }
if (-not $NoService) {
  $base = (& $py -c "import sys;print(sys.base_prefix)").Trim()
  if (-not (Test-AdminOnlyWritable -Path $base)) {
    throw ("This Python ($base) can be modified by standard users. The RemoteLink service runs as LocalSystem and would execute it, " +
           "which would let any local program become SYSTEM. Install Python 3.12 'for all users' (C:\Program Files\Python312) and run again, " +
           "or use -NoService for the limited standalone mode.")
  }
}

# ---------------------------------------------------------------------------------------------------------------- 2 stop
Step "Stopping RemoteLink (if it is running) so files can be updated..."
if (-not $NoService) { if (Stop-ServiceIfRunning -Name $svcName) { Write-Host "      service stopped" } }
Get-ScheduledTask -TaskName "RemoteLink Agent" -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
Stop-ProcessesUnder -Roots @($venv, $binDir, (Join-Path $src ".venv"))
Start-Sleep -Milliseconds 600

# ---------------------------------------------------------------------------------------------------------------- 3 files
Step "Copying the program to $installDir (administrator-writable only)..."
New-Item -ItemType Directory -Force -Path $installDir, $appDir, $binDir, $nativeDir | Out-Null
$null = & robocopy $src $appDir /MIR /XD ".venv" "__pycache__" ".pytest_cache" "native-bin" /XF "*.pyc" /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "Copying the program files failed (robocopy exit code $LASTEXITCODE)." }
$global:LASTEXITCODE = 0
if (-not $NoService) {
  foreach ($f in "RemoteLinkSvc.exe", "RemoteLinkCredProv.dll") {
    $s = Join-Path $src "native-bin\$f"
    if (-not (Test-Path $s)) { throw "native-bin\$f is missing from this folder. Rebuild with windows-native\build-provider.ps1 (or use -NoService)." }
  }
  Copy-Item (Join-Path $src "native-bin\RemoteLinkSvc.exe") (Join-Path $nativeDir "RemoteLinkSvc.new") -Force
  Install-FileReplacing -Source (Join-Path $nativeDir "RemoteLinkSvc.new") -Target $svcExe | Out-Null
}
# inherit ONLY administrator/SYSTEM write access inside the install dir (belt and braces: Program Files already does this)
& icacls $installDir /inheritance:r /grant:r "NT AUTHORITY\SYSTEM:(OI)(CI)F" "BUILTIN\Administrators:(OI)(CI)F" "BUILTIN\Users:(OI)(CI)RX" | Out-Null

# ---------------------------------------------------------------------------------------------------------------- 4 venv
Step "Creating the private Python environment and installing packages (first time takes a few minutes)..."
if (-not (Test-Path $vpy)) { & $py -m venv $venv }
& $vpy -m pip install --require-hashes -r (Join-Path $appDir "requirements-lock.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed. See docs/TROUBLESHOOTING.md (usually: unsupported Python version or no internet)." }
$postinstall = Join-Path $venv "Scripts\pywin32_postinstall.py"
if (Test-Path $postinstall) { & $vpy $postinstall -install 2>&1 | Out-Null }

# ---------------------------------------------------------------------------------------------------------------- 5 state
Step "Preparing machine-wide settings in $dataDir (shared by the service and your sign-in session)..."
New-Item -ItemType Directory -Force -Path $dataDir, (Join-Path $dataDir "logs") | Out-Null
if (-not $NoService) {
  # runs as the installing user: only that user's DPAPI key can open the old per-user secrets
  $env:REMOTELINK_FOR_USER = $ForUser
  Push-Location $appDir
  try { & $vpy -m remotelink_agent --migrate-to-machine-scope } finally { Pop-Location }
  if ($LASTEXITCODE -ne 0) { throw "Migrating settings failed." }
  & icacls $dataDir /inheritance:r /grant:r "NT AUTHORITY\SYSTEM:(OI)(CI)F" "BUILTIN\Administrators:(OI)(CI)F" "${ForUser}:(OI)(CI)M" | Out-Null
  & icacls (Join-Path $dataDir "logs") /inheritance:r /grant:r "NT AUTHORITY\SYSTEM:(OI)(CI)F" "BUILTIN\Administrators:(OI)(CI)F" "${ForUser}:(OI)(CI)RX" | Out-Null
} else { Write-Host "      standalone mode: per-user settings are kept in %APPDATA%\RemoteLink" }

# ---------------------------------------------------------------------------------------------------------------- 6 cloudflared
Step "Free Cloudflare quick tunnel (cloudflared)..."
$cfTarget = if ($NoService) { Join-Path $env:APPDATA "RemoteLink\bin\cloudflared.exe" } else { Join-Path $binDir "cloudflared.exe" }
if ($NoTunnel) {
  Write-Host "      skipped (-NoTunnel)"
} else {
  $action = Get-CloudflaredAction -Path $cfTarget -Update:$UpdateCloudflared
  if ($action -eq "reuse") {
    Write-Host "      existing cloudflared works - reusing it ($cfTarget). Use -UpdateCloudflared to refresh it."
  } else {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("cloudflared-" + [guid]::NewGuid().ToString("N") + ".exe")
    try {
      [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
      $ok = $false
      foreach ($attempt in 1..3) {
        try { Invoke-WebRequest "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $tmp -UseBasicParsing; $ok = $true; break }
        catch { Write-Host "      download attempt $attempt failed: $($_.Exception.Message)"; Start-Sleep -Seconds (2 * $attempt) }
      }
      if (-not $ok) { throw "download failed" }
      $sig = Get-AuthenticodeSignature -FilePath $tmp
      if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Cloudflare") {
        throw "the downloaded file is not validly signed by Cloudflare (status: $($sig.Status)) - not installing it"
      }
      if (-not (Test-ExecutableRuns -Path $tmp)) { throw "the downloaded cloudflared does not start" }
      $r = Install-FileReplacing -Source $tmp -Target $cfTarget
      Write-Host "      cloudflared $r ($cfTarget)"
    } catch {
      if (Test-Path $cfTarget) { Write-Host "      could not update cloudflared ($($_.Exception.Message)); keeping the existing copy." }
      else { Write-Warning "cloudflared could not be installed ($($_.Exception.Message)). Internet access will need DuckDNS + a router port-forward. Run install.ps1 again later." }
    } finally { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
  }
}

# ---------------------------------------------------------------------------------------------------------------- 7 firewall
if (-not $NoService) { $env:REMOTELINK_SHARED = $dataDir }
Push-Location $appDir
try { $port = [int](& $vpy -c "from remotelink_agent.config import ConfigStore; print(ConfigStore().get().port)") } finally { Pop-Location }
Remove-Item Env:\REMOTELINK_SHARED -ErrorAction SilentlyContinue
if (-not $NoFirewall) {
  Step "Windows Firewall rules (TCP $port, and WebRTC UDP for the agent)..."
  Get-NetFirewallRule -DisplayName "RemoteLink*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  New-NetFirewallRule -DisplayName "RemoteLink (TCP $port)" -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow -Profile Any | Out-Null
  foreach ($exe in $vpy, $vpyw) {
    New-NetFirewallRule -DisplayName "RemoteLink agent UDP ($(Split-Path $exe -Leaf))" -Direction Inbound -Program $exe -Protocol UDP -Action Allow -Profile Any | Out-Null
  }
} else { Step "Skipping firewall rules" }

# ---------------------------------------------------------------------------------------------------------------- 8 service
if (-not $NoService) {
  Step "Installing the RemoteLink Windows service (starts at boot, before anyone signs in)..."
  $reg = "HKLM:\SOFTWARE\RemoteLink"
  New-Item -Path $reg -Force | Out-Null
  Set-ItemProperty -Path $reg -Name PythonExe -Value $vpy
  Set-ItemProperty -Path $reg -Name WorkDir -Value $appDir
  Set-ItemProperty -Path $reg -Name Args -Value "-m remotelink_agent.service.run"
  Set-ItemProperty -Path $reg -Name ServicePath -Value $svcExe
  $bin = "`"$svcExe`""
  if (Get-Service -Name $svcName -ErrorAction SilentlyContinue) {
    & sc.exe config $svcName binPath= $bin start= auto obj= LocalSystem DisplayName= "RemoteLink" | Out-Null
  } else {
    & sc.exe create $svcName binPath= $bin start= auto obj= LocalSystem DisplayName= "RemoteLink" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "sc.exe create failed (exit code $LASTEXITCODE)." }
  }
  & sc.exe description $svcName "RemoteLink: secure phone connection, lock/sleep state, remote unlock broker (https://github.com - private project)" | Out-Null
  & sc.exe failure $svcName reset= 86400 actions= restart/5000/restart/5000/restart/30000 | Out-Null
  & sc.exe sidtype $svcName unrestricted | Out-Null
  Start-Service -Name $svcName
  Start-Sleep -Seconds 2
  $svc = Get-Service -Name $svcName
  if ($svc.Status -ne "Running") { Write-Warning "The service did not stay running. See $dataDir\logs\service.log and docs/TROUBLESHOOTING.md." }
  else { Write-Host "      service is running" }
} else { Step "Skipping the service (-NoService)" }

# ---------------------------------------------------------------------------------------------------------------- 9 credential provider
if (-not $NoService) {
  Step "Registering the RemoteLink credential provider (Windows performs the unlock)..."
  $dllSrc = Join-Path $src "native-bin\RemoteLinkCredProv.dll"
  $tag = Get-FileSha256Short -Path $dllSrc
  $dllDst = Join-Path $nativeDir "RemoteLinkCredProv-$tag.dll"
  if (-not (Test-Path $dllDst)) { Copy-Item $dllSrc $dllDst -Force }
  $k = "HKLM:\SOFTWARE\Classes\CLSID\$clsid"
  New-Item -Path "$k\InprocServer32" -Force | Out-Null
  Set-ItemProperty -Path $k -Name "(default)" -Value "RemoteLink Credential Provider"
  Set-ItemProperty -Path "$k\InprocServer32" -Name "(default)" -Value $dllDst
  Set-ItemProperty -Path "$k\InprocServer32" -Name "ThreadingModel" -Value "Apartment"
  $cp = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\$clsid"
  New-Item -Path $cp -Force | Out-Null
  Set-ItemProperty -Path $cp -Name "(default)" -Value "RemoteLink"
  Get-ChildItem $nativeDir -Filter "RemoteLinkCredProv-*.dll" | Where-Object { $_.FullName -ne $dllDst } | ForEach-Object { Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue }
  Write-Host "      registered. It only offers a tile on the LOCK screen and does nothing until your phone asks."
} else { Step "Skipping the credential provider (-NoService)" }

# ---------------------------------------------------------------------------------------------------------------- 10 agent startup
if (-not $NoStartup) {
  Step "Registering 'start the RemoteLink agent when I sign in' (Task Scheduler)..."
  Push-Location $appDir
  try { & $vpy -m remotelink_agent --install-startup } finally { Pop-Location }
} else { Step "Skipping the sign-in task" }

# ---------------------------------------------------------------------------------------------------------------- 11 self test
Step "Self-test..."
Push-Location $appDir
try { & $vpy -m remotelink_agent --selftest } finally { Pop-Location }
if (-not $NoService) {
  Start-Sleep -Seconds 1
  & $vpy -m remotelink_agent --service-status
}
if (-not $NoStartup) { & schtasks.exe /Run /TN "RemoteLink Agent" | Out-Null }
else { Start-Process $vpyw -ArgumentList "-m", "remotelink_agent" -WorkingDirectory $appDir }

Write-Host "`nDone. The RemoteLink window opens: create your account (Account tab), then set up remote unlock (Unlock tab)."
Write-Host "Next: docs/NETWORKING.md (optional DuckDNS), then docs/SETUP_ANDROID.md.  Re-run this script any time - it is idempotent."
if (-not $env:RL_NONINTERACTIVE) { Read-Host "Press Enter to close" }
