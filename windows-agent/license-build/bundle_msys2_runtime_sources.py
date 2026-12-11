from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys
import urllib.request


RUNTIME_PACKAGES = {
    "mingw-w64-x86_64-libgcc": (
        "mingw-w64-gcc",
        "libgcc",
        ("libgcc_s_seh-1.dll",),
    ),
    "mingw-w64-x86_64-libstdc++": (
        "mingw-w64-gcc",
        "libstdc++",
        ("libstdc++-6.dll",),
    ),
    "mingw-w64-x86_64-libiconv": ("mingw-w64-libiconv", "libiconv", ("libiconv-2.dll",)),
    "mingw-w64-x86_64-libwinpthread": (
        "mingw-w64-winpthreads",
        "libwinpthread",
        ("libwinpthread-1.dll",),
    ),
    "mingw-w64-x86_64-zlib": ("mingw-w64-zlib", "zlib", ("zlib1.dll", "libz-1.dll")),
}


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def package_version_for_runtime_dlls(
    mingw_prefix: pathlib.Path, dll_names: tuple[str, ...]
) -> tuple[str, str]:
    owners = set()
    for dll_name in dll_names:
        dll_path = pathlib.PurePosixPath("/", mingw_prefix.name, "bin", dll_name)
        result = subprocess.run(
            ["pacman", "-Qqo", str(dll_path)],
            check=True,
            text=True,
            capture_output=True,
        )
        owners.update(result.stdout.splitlines())
    if len(owners) != 1:
        raise RuntimeError(
            f"Expected one MSYS2 package for {dll_names}, found: {sorted(owners)!r}"
        )
    package = owners.pop()
    result = subprocess.run(
        ["pacman", "-Q", package], check=True, text=True, capture_output=True
    )
    name, version = result.stdout.strip().split(maxsplit=1)
    if name != package:
        raise RuntimeError(f"pacman returned unexpected package: {result.stdout!r}")
    return package, version


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(
            "usage: bundle_msys2_runtime_sources.py MINGW_PREFIX VENDOR_BIN OUTPUT_DIR"
        )
    mingw_prefix = pathlib.Path(sys.argv[1])
    vendor_bin = pathlib.Path(sys.argv[2])
    output = pathlib.Path(sys.argv[3])
    source_dir = output / "sources" / "msys2-runtime"
    notice_dir = output / "licenses" / "msys2-runtime"
    source_dir.mkdir(parents=True, exist_ok=True)
    notice_dir.mkdir(parents=True, exist_ok=True)

    manifest_lines = [
        "MSYS2 package sources and license texts for the MinGW runtime DLLs copied by the pinned pyav-ffmpeg Windows build.",
        "Source-only tarballs are from https://repo.msys2.org/mingw/sources/ and are named for the exact installed package versions.",
        "",
    ]
    for label, (source_base, license_dir, dll_names) in RUNTIME_PACKAGES.items():
        package, version = package_version_for_runtime_dlls(mingw_prefix, dll_names)
        filename = f"{source_base}-{version}.src.tar.zst"
        url = f"https://repo.msys2.org/mingw/sources/{filename}"
        archive = source_dir / filename
        urllib.request.urlretrieve(url, archive)
        license_path = mingw_prefix / "share" / "licenses" / license_dir
        if not license_path.is_dir():
            raise FileNotFoundError(f"MSYS2 license directory missing: {license_path}")
        copied_licenses = notice_dir / label
        copied_licenses.mkdir(parents=True, exist_ok=True)
        files = sorted(path for path in license_path.rglob("*") if path.is_file())
        if not files:
            raise RuntimeError(f"No license text files found in {license_path}")
        for path in files:
            destination = copied_licenses / path.relative_to(license_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(path.read_bytes())
        manifest_lines.append(f"{package} {version} (runtime group: {label})")
        for dll_name in dll_names:
            if not (vendor_bin / dll_name).is_file():
                raise FileNotFoundError(f"Expected bundled runtime DLL missing: {vendor_bin / dll_name}")
            manifest_lines.append(f"  runtime DLL: {dll_name}")
        manifest_lines.append(f"  source: {url}")
        manifest_lines.append(f"  source SHA-256: {sha256(archive)}")
        manifest_lines.append(
            f"  license texts: licenses/msys2-runtime/{package}/"
        )

    (output / "msys2-runtime-source-manifest.txt").write_text(
        "\n".join(manifest_lines) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
