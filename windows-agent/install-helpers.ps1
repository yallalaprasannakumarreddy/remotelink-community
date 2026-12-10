# Helper functions for install.ps1 / uninstall.ps1. Kept in their own file so the logic that has to be idempotent can be
# tested without running a full install (see tests/test_installer.ps1).

function Test-IsAdmin {
  ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# True when nobody except SYSTEM / Administrators / TrustedInstaller / CREATOR OWNER can create or modify files in $Path.
# The RemoteLink service runs as LocalSystem, so everything it executes (python, the code, cloudflared) must satisfy this.
function Test-AdminOnlyWritable {
  param([Parameter(Mandatory)][string]$Path)
  if (-not (Test-Path -LiteralPath $Path)) { return $false }
  $allowed = @("NT AUTHORITY\SYSTEM", "BUILTIN\Administrators", "NT SERVICE\TrustedInstaller", "CREATOR OWNER")
  $write = [System.Security.AccessControl.FileSystemRights]::WriteData -bor [System.Security.AccessControl.FileSystemRights]::CreateFiles `
    -bor [System.Security.AccessControl.FileSystemRights]::AppendData -bor [System.Security.AccessControl.FileSystemRights]::CreateDirectories `
    -bor [System.Security.AccessControl.FileSystemRights]::Delete -bor [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles `
    -bor [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor [System.Security.AccessControl.FileSystemRights]::TakeOwnership
  foreach ($ace in (Get-Acl -LiteralPath $Path).Access) {
    if ($ace.AccessControlType -ne "Allow") { continue }
    $who = $ace.IdentityReference.Value
    if ($allowed -contains $who) { continue }
    if (($ace.FileSystemRights -band $write) -ne 0) { return $false }
  }
  return $true
}

# Replace $Target with $Source even if $Target is a running executable. Windows lets you RENAME a file that is in use but
# not overwrite or delete it, so the old file is moved aside first. Returns "replaced", "replaced (old copy left, in use)".
function Install-FileReplacing {
  param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Target, [scriptblock]$Move = { param($s, $t) Move-Item -LiteralPath $s -Destination $t -Force })
  $dir = Split-Path -Parent $Target
  if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
  if (-not (Test-Path -LiteralPath $Target)) { & $Move $Source $Target; return "replaced" }
  try {
    & $Move $Source $Target
    return "replaced"
  } catch {
    $old = "$Target.old"
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue }
    Rename-Item -LiteralPath $Target -NewName (Split-Path -Leaf $old) -Force
    & $Move $Source $Target
    Remove-Item -LiteralPath $old -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $old) { return "replaced (old copy left, in use)" }
    return "replaced"
  }
}

# Does this executable start and report a version? (used to decide whether an existing cloudflared can simply be reused)
function Test-ExecutableRuns {
  param([Parameter(Mandatory)][string]$Path, [string[]]$Arguments = @("--version"))
  if (-not (Test-Path -LiteralPath $Path)) { return $false }
  try {
    $p = Start-Process -FilePath $Path -ArgumentList $Arguments -NoNewWindow -Wait -PassThru -RedirectStandardOutput ([IO.Path]::GetTempFileName()) -ErrorAction Stop
    return ($p.ExitCode -eq 0)
  } catch { return $false }
}

# Decide what to do about cloudflared: "reuse" (exists and runs, no update requested), "download".
function Get-CloudflaredAction {
  param([Parameter(Mandatory)][string]$Path, [switch]$Update, [scriptblock]$Runs = { param($p) Test-ExecutableRuns -Path $p })
  if ((Test-Path -LiteralPath $Path) -and -not $Update -and (& $Runs $Path)) { return "reuse" }
  return "download"
}

function Get-FileSha256Short {
  param([Parameter(Mandatory)][string]$Path)
  return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.Substring(0, 8).ToLower()
}

# Stop a service if it exists and is running; returns $true when it was running.
function Stop-ServiceIfRunning {
  param([Parameter(Mandatory)][string]$Name, [int]$TimeoutSeconds = 25)
  $s = Get-Service -Name $Name -ErrorAction SilentlyContinue
  if (-not $s -or $s.Status -eq "Stopped") { return $false }
  Stop-Service -Name $Name -Force -ErrorAction SilentlyContinue
  try { $s.WaitForStatus("Stopped", [TimeSpan]::FromSeconds($TimeoutSeconds)) } catch {}
  return $true
}

# Stop processes whose image lives under $Root (our venv python, our cloudflared) - never anything else.
function Stop-ProcessesUnder {
  param([Parameter(Mandatory)][string[]]$Roots)
  foreach ($p in (Get-Process -ErrorAction SilentlyContinue)) {
    try {
      $path = $p.Path
      if (-not $path) { continue }
      foreach ($r in $Roots) { if ($path.StartsWith($r, [StringComparison]::OrdinalIgnoreCase)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; break } }
    } catch {}
  }
}
