Windows runtime package graph
Resolved and locked for Windows x64 / Python 3.12; test environment used this lock.
License fields below come from installed wheel metadata. They are not a complete binary notice review.

| Package | Version | Wheel metadata license |
| --- | --- | --- |
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aioice | 0.15.1 | BSD-3-Clause |
| aiortc | 1.17.2 | BSD-3-Clause |
| aiosignal | 1.4.0 | Apache 2.0 |
| attrs | 26.1.0 | MIT |
| av | 19.0.2 | BSD-3-Clause |
| bcrypt | 5.1.0 | Apache-2.0 |
| cffi | 2.1.1 | MIT-0 |
| comtypes | 1.5.0 | MIT |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| dnspython | 2.8.0 | ISC |
| frozenlist | 1.8.0 | Apache-2.0 |
| google-crc32c | 1.9.1 | Apache-2.0 |
| idna | 3.21 | BSD-3-Clause |
| ifaddr | 0.2.0 | MIT |
| mss | 10.2.0 | MIT License
        Copyright (c) 2013-2026, Mickaël 'Tiger-222' Schoentgen
        
        Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
        
        The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
        
        THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE. |
| multidict | 7.1.0 | Apache-2.0 |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pillow | 13.0.0 | MIT-CMU |
| propcache | 0.5.4 | Apache-2.0 |
| psutil | 7.2.2 | BSD-3-Clause |
| pycaw | 20260927 | MIT |
| pycparser | 3.11 | BSD-3-Clause |
| pyee | 13.0.1 | MIT |
| pyjwt | 2.15.1 | MIT |
| pylibsrtp | 1.0.0 | BSD-3-Clause |
| pyopenssl | 26.5.1 | Apache-2.0 |
| pystray | 0.19.5 | LGPLv3 |
| pywin32 | 312 | PSF |
| six | 1.17.0 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| yarl | 1.25.1 | Apache-2.0 |

Manual review required: pywin32 contains files under different licenses; its package metadata is not a substitute for per-file notices. NumPy Windows wheels include separately licensed binary libraries. The locked `av` 19.0.2 wheel bundles FFmpeg libraries; the upstream FFmpeg build project lists x264 and x265, and a PyAV upstream issue reports GPL-enabled wheel builds. The exact wheel configuration, corresponding source/notices, and any resulting distribution obligations must be resolved before redistributing the Windows build. See https://github.com/PyAV-Org/pyav-ffmpeg and https://github.com/PyAV-Org/PyAV/issues/2270.
