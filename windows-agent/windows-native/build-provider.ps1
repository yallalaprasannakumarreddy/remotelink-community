$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$build = Join-Path $PSScriptRoot 'build.sh'

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw 'WSL is required to run the provided MinGW build. Install/enable WSL, then run this script again.'
}

$drive = $repo.Substring(0,1).ToLower(); $rest = ($repo.Substring(2) -replace '\\','/'); $repoWsl = '/mnt/' + $drive + $rest
if (-not $repoWsl) { throw 'Could not convert repository path for WSL.' }

Write-Host 'Checking MinGW-w64 in WSL...'
$compiler = (& wsl.exe bash -lc 'command -v x86_64-w64-mingw32-g++' 2>$null).Trim()
if (-not $compiler) {
    Write-Host 'MinGW-w64 is not installed. Installing g++-mingw-w64-x86-64...'
    & wsl.exe bash -lc 'sudo apt-get update && sudo apt-get install -y g++-mingw-w64-x86-64'
    if ($LASTEXITCODE -ne 0) { throw 'MinGW-w64 installation failed.' }
}

Write-Host 'Building native RemoteLink components...'
& wsl.exe bash -lc ("cd '" + $repoWsl + "' && chmod +x ./windows-native/build.sh && ./windows-native/build.sh")
if ($LASTEXITCODE -ne 0) { throw 'Native build failed.' }

Write-Host 'Native build completed.'
