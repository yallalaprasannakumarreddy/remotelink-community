"""Regenerates interop.json: records signed by the REAL Python agent code, which LogicTests.kt verifies in Kotlin.
Run from windows-agent/:   PYTHONPATH=. python ../android-app/jvm-tests/gen_interop.py"""
import base64, json, pathlib, tempfile, time
from remotelink_agent.network import rendezvous as rv
from remotelink_agent.security.identity import Identity
from remotelink_agent.security.secure_store import SecureStore

d = pathlib.Path(tempfile.mkdtemp())
a = Identity.load_or_create(SecureStore(d / "a.bin", machine=False))
(d / "b").mkdir()
b = Identity.load_or_create(SecureStore(d / "b" / "b.bin", machine=False))
now = int(time.time())
out = {
    "now": now,
    "spki": base64.b64encode(a.spki_der).decode(),
    "otherSpki": base64.b64encode(b.spki_der).decode(),
    "good": rv.sign_endpoint(a, "https://Abc-Def-123.trycloudflare.com", 600, issued=now),
    "newer": rv.sign_endpoint(a, "new-one-999.trycloudflare.com", 600, issued=now + 30),
    "older": rv.sign_endpoint(a, "old-one-111.trycloudflare.com", 600, issued=now - 200),
    "expired": rv.sign_endpoint(a, "stale-222.trycloudflare.com", 600, issued=now - 3000),
    "forged": rv.sign_endpoint(b, "evil-333.trycloudflare.com", 600, issued=now + 60),
    "topic": rv.ntfy_topic(a.spki_der),
}
(pathlib.Path(__file__).parent / "interop.json").write_text(json.dumps(out, indent=1))
print("wrote interop.json")
