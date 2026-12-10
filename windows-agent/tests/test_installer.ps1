# Tests for the idempotency-critical installer helpers. Run:  pwsh -File tests/test_installer.ps1   (also works on Windows PowerShell)
$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path -Parent $PSScriptRoot) "install-helpers.ps1")
$fail = 0
function Check($name, $cond) { if ($cond) { Write-Host "[ok]   $name" } else { Write-Host "[FAIL] $name"; $script:fail++ } }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("rl-inst-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $tmp | Out-Null

# --- Install-FileReplacing: fresh install, normal upgrade, upgrade while the old file is in use, repeated runs ---
$src1 = Join-Path $tmp "new1.exe"; Set-Content $src1 "v1"
$tgt = Join-Path $tmp "bin\cloudflared.exe"
Check "fresh install creates directory and file" ((Install-FileReplacing -Source $src1 -Target $tgt) -eq "replaced" -and (Get-Content $tgt) -eq "v1")

$src2 = Join-Path $tmp "new2.exe"; Set-Content $src2 "v2"
Check "normal upgrade overwrites" ((Install-FileReplacing -Source $src2 -Target $tgt) -eq "replaced" -and (Get-Content $tgt) -eq "v2")

# simulate "file is being used by another process": the first Move onto the target throws
$src3 = Join-Path $tmp "new3.exe"; Set-Content $src3 "v3"
$calls = @{ n = 0 }
$lockedMove = { param($s, $t) $calls.n++; if ($calls.n -eq 1) { throw [System.IO.IOException]::new("The process cannot access the file because it is being used by another process.") }; Move-Item -LiteralPath $s -Destination $t -Force }
$r = Install-FileReplacing -Source $src3 -Target $tgt -Move $lockedMove
Check "in-use target is renamed aside and replaced (no failure)" ($r -like "replaced*" -and (Get-Content $tgt) -eq "v3")
Check "no stray .old file left behind when it could be deleted" (-not (Test-Path "$tgt.old"))

$src4 = Join-Path $tmp "new4.exe"; Set-Content $src4 "v3"
Check "running the same install again is harmless" ((Install-FileReplacing -Source $src4 -Target $tgt) -eq "replaced" -and (Get-Content $tgt) -eq "v3")

# --- Get-CloudflaredAction ---
Check "existing working cloudflared is reused" ((Get-CloudflaredAction -Path $tgt -Runs { $true }) -eq "reuse")
Check "-Update forces a download" ((Get-CloudflaredAction -Path $tgt -Update -Runs { $true }) -eq "download")
Check "broken cloudflared is re-downloaded" ((Get-CloudflaredAction -Path $tgt -Runs { $false }) -eq "download")
Check "missing cloudflared is downloaded" ((Get-CloudflaredAction -Path (Join-Path $tmp "nope.exe") -Runs { $true }) -eq "download")

Check "missing path is not 'admin-only writable'" (-not (Test-AdminOnlyWritable -Path (Join-Path $tmp "does-not-exist")))
Remove-Item -Recurse -Force $tmp
if ($fail -gt 0) { Write-Host "$fail check(s) failed"; exit 1 }
Write-Host "All installer helper checks passed."
