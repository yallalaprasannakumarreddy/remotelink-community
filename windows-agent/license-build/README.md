# Experimental LGPL PyAV build

The manual **LGPL PyAV Windows prototype** workflow builds a separate PyAV 19.0.2 wheel on an isolated Windows x64 GitHub runner. It does not modify the agent dependency locks, create a release, upload a binary artifact, or publish a download. It reports hashes and test details in the Actions job summary; generated binaries and source archives remain on the temporary runner and are discarded when the job ends.

The workflow checks out PyAV commit `a4ad0133b13eb84067dc6e8105eb1fc8f8b93c4f` and pyav-ffmpeg commit `bac889417e26be29615cb6a3f38318151fed55cd`. The patch in this directory limits FFmpeg’s external codec dependency to shared libvpx, disables GPL and nonfree features, and preserves the upstream source pins. The runner creates matching FFmpeg/libvpx sources, configuration and notices, plus source-only MSYS2 runtime packages and license texts for validation. These files are not uploaded.

The workflow must pass its `config.h` checks, install the repaired wheel without the FFmpeg build directory on `PATH`, import PyAV, confirm x264/x265 encoders are absent, and encode then decode a VP8 frame before it reports success.

This experiment does not yet make the package release ready. The upstream Windows build bundles MinGW runtime DLLs. The workflow bundles source-only packages and license texts for GCC runtime, libiconv, winpthreads, and zlib, then records an exact wheel DLL audit. Review that audit against those packages and add any dependency it reports that is outside this inventory. Also review the LGPL source/patch/config bundle and every dependency notice before public distribution. The workflow has not been run on GitHub yet, so the custom FFmpeg build and wheel remain unverified until that run succeeds.
