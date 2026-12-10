#!/usr/bin/env bash
# Builds the two native Windows components with the free MinGW-w64 cross compiler (Linux, WSL or MSYS2):
#   sudo apt install g++-mingw-w64-x86-64        (Debian/Ubuntu/WSL)
# and copies them to windows-agent/native-bin, where install.ps1 picks them up.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
CXX="${CXX:-x86_64-w64-mingw32-g++}"
out="$here/../native-bin"
mkdir -p "$out"
$CXX -std=c++17 -O2 -municode -static -static-libgcc -static-libstdc++ -Wall -Wextra \
  -o "$out/RemoteLinkSvc.exe" "$here/service-wrapper/RemoteLinkSvc.cpp" -lwtsapi32 -ladvapi32
$CXX -std=c++17 -O2 -municode -shared -static -static-libgcc -static-libstdc++ -Wall -Wextra \
  -o "$out/RemoteLinkCredProv.dll" "$here/credential-provider/src/RemoteLinkCredProv.cpp" \
  -ladvapi32 -lole32 -luuid -lshlwapi -lcredui -lsecur32
echo "built:"; ls -l "$out"
