"""The credential provider (C++) and the broker (Python) must speak byte-identical KV frames. Compiles the provider's own
codec (windows-native/credential-provider/src/kv.h) with the host g++ and round-trips frames through it."""
import base64
import shutil
import subprocess
from pathlib import Path

import pytest

from remotelink_agent.service import ipc

HARNESS = Path(__file__).resolve().parents[1] / "windows-native" / "credential-provider" / "tests" / "kv_interop_main.cpp"


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not available")
def test_cpp_codec_matches_python_codec(tmp_path):
    exe = tmp_path / "kv_interop"
    subprocess.run(["g++", "-std=c++17", "-o", str(exe), str(HARNESS)], check=True)
    fields = {"user": "test-user", "domain": "", "password": "pä$$ wörd=\n==", "ticket": "abc_DEF-123"}
    out = subprocess.run([str(exe)], input=ipc.kv_encode("CRED", fields), capture_output=True, check=True).stdout.decode()
    head, _, tail = out.replace("\r\n", "\n").partition("---\n")
    lines = dict(l.split("=", 1) for l in head.strip().splitlines())
    assert lines.pop("VERB") == "CRED"
    assert {k: base64.b64decode(v).decode() for k, v in lines.items()} == fields  # C++ decoded what Python encoded
    verb, back = ipc.kv_decode(tail.encode())  # Python decodes what C++ encoded
    assert verb == "RESULT" and back["status"] == "C000006D" and back["substatus"] == "C000006A"
    assert back["unicode"] == "pä" + "ss=\n=="
