// Off-device checks of the pure-Kotlin logic. Run with:  ./run.sh   (needs kotlinc + a JDK; no Android SDK)
import com.remotelink.remote.Viewport
import com.remotelink.remote.ViewportMath
import com.remotelink.session.*
import java.io.File
import java.util.Base64
import kotlin.math.abs

var failures = 0
fun check(name: String, ok: Boolean) { println((if (ok) "[ok]   " else "[FAIL] ") + name); if (!ok) failures++ }
fun near(a: Float, b: Float, e: Float = 1e-4f) = abs(a - b) < e
inline fun <reified T : Throwable> throws(block: () -> Unit): Boolean = try { block(); false } catch (e: Throwable) { e is T }

fun field(json: String, key: String) = Regex("\"$key\":\\s*\"([^\"]*)\"").find(json)!!.groupValues[1]
fun f(
    connected: Boolean = false, connecting: Boolean = false, ever: Boolean = true, failed: Int = 0, internet: Boolean = true,
    phase: HostPhase? = null, announced: String? = null, wakeAt: Long? = null, now: Long = 1_000_000L, canWake: Boolean = true,
) = HostUiLogic.derive(LinkFacts(connected, connecting, ever, failed, internet, phase, announced, wakeAt, now, canWake))

fun main() {
    // ------------------------------------------------------------------ endpoint records (signed by the Python agent)
    val j = File("interop.json").readText()
    val now = Regex("\"now\":\\s*(\\d+)").find(j)!!.groupValues[1].toLong()
    val spki = Base64.getDecoder().decode(field(j, "spki"))
    val other = Base64.getDecoder().decode(field(j, "otherSpki"))
    val good = field(j, "good")
    val ep = EndpointRecord.verify(good, spki, now)
    check("Kotlin verifies a record signed by the Python agent", ep.host == "abc-def-123.trycloudflare.com" && ep.ttl == 600L && ep.url() == "https://abc-def-123.trycloudflare.com")
    check("record signed by a different key is rejected", throws<RecordException> { EndpointRecord.verify(field(j, "forged"), spki, now) })
    check("wrong pinned key rejects a genuine record", throws<RecordException> { EndpointRecord.verify(good, other, now) })
    check("expired record is rejected (old tunnel URLs expire)", throws<RecordException> { EndpointRecord.verify(field(j, "expired"), spki, now) })
    check("record within the clock-skew allowance is accepted", EndpointRecord.verify(good, spki, now + 600 + 899).host.isNotEmpty())
    check("record far in the future is rejected", throws<RecordException> { EndpointRecord.verify(good, spki, now - 2000) })
    check("rollback to an older record is rejected", throws<RecordException> { EndpointRecord.verify(good, spki, now, newestSeen = now + 5) })
    check("garbage is rejected", listOf("", "hello", "rl1.a.b", "rl1.!!!.???", "rl2.x.y").all { throws<RecordException> { EndpointRecord.verify(it, spki, now) } })
    check("unverified parse works before the first pairing", EndpointRecord.parseUnverified(good).host == "abc-def-123.trycloudflare.com")
    val all = listOf(field(j, "older"), good, field(j, "forged"), field(j, "newer"), field(j, "expired"), "junk")
    check("pickNewest chooses the newest VALID record", EndpointRecord.pickNewest(all, spki, now)?.host == "new-one-999.trycloudflare.com")
    check("pickNewest with nothing valid is null", EndpointRecord.pickNewest(listOf(field(j, "forged"), field(j, "expired")), spki, now) == null)
    val doh = """{"Status":0,"Answer":[{"name":"x.duckdns.org","type":16,"TTL":60,"data":"\"$good\""}]}"""
    check("record is found inside a DoH TXT answer", EndpointRecord.extract(doh) == listOf(good))
    val ntfy = "{\"id\":\"a\",\"event\":\"open\"}\n{\"id\":\"b\",\"event\":\"message\",\"message\":\"${field(j, "newer")}\"}\n"
    check("record is found inside an ntfy poll response", EndpointRecord.extract(ntfy) == listOf(field(j, "newer")))
    check("ntfy topic matches the Python agent's", EndpointRecord.ntfyTopic(spki) == field(j, "topic"))

    // ------------------------------------------------------------------ host UI states
    check("ready + controllable = ONLINE", f(connected = true, phase = HostPhase()).let { it.ui == HostUi.ONLINE && it.controllable })
    check("legacy laptop (no phase) = ONLINE", f(connected = true).ui == HostUi.ONLINE)
    check("locked is NEVER online and offers unlock", f(connected = true, phase = HostPhase("locked", canControl = false, canUnlock = true)).let { it.ui == HostUi.LOCKED && !it.controllable && it.canUnlock })
    check("locked without setup explains where to set it up", f(connected = true, phase = HostPhase("locked", canControl = false, unlockConfigured = false)).let { !it.canUnlock && "Unlock tab" in it.detail })
    check("sign-in screen counts as locked", f(connected = true, phase = HostPhase("signed_out", canControl = false, canUnlock = true)).ui == HostUi.LOCKED)
    check("unlocking", f(connected = true, phase = HostPhase("unlocking", canControl = false)).ui == HostUi.UNLOCKING)
    check("unlock failed carries Windows' reason", f(connected = true, phase = HostPhase("unlock_failed", detail = "wrong password", canControl = false)).let { it.ui == HostUi.UNLOCK_FAILED && it.detail == "wrong password" })
    check("desktop unlocked but agent starting is not ONLINE", f(connected = true, phase = HostPhase("starting", canControl = false)).let { it.ui == HostUi.RECONNECTING && !it.controllable })
    check("announced sleep while connected", f(connected = true, phase = HostPhase("sleeping", canControl = false)).let { it.ui == HostUi.SLEEPING && it.canWake })
    check("announced shutdown while connected is powered off", f(connected = true, phase = HostPhase("shutting_down", canControl = false)).ui == HostUi.POWERED_OFF)
    check("link dropped after sleep announcement = SLEEPING with wake", f(announced = "sleeping").let { it.ui == HostUi.SLEEPING && it.canWake })
    check("no wake button without a known MAC", !f(announced = "sleeping", canWake = false).canWake)
    check("wake just sent = WAKING", f(announced = "sleeping", wakeAt = 990_000L).ui == HostUi.WAKING)
    check("wake window over and still unreachable = honest 'did not wake'", f(announced = "sleeping", wakeAt = 1_000_000L - 200_000L, now = 1_000_000L, failed = 5).let { it.ui == HostUi.POWERED_OFF && "Wake-on-LAN" in it.detail })
    check("announced shutdown = POWERED_OFF", f(announced = "shutting_down").ui == HostUi.POWERED_OFF)
    check("restart in progress = RECONNECTING", f(announced = "restarting", failed = 1).ui == HostUi.RECONNECTING)
    check("restart that never returns is reported", f(announced = "restarting", failed = 9).ui == HostUi.POWERED_OFF)
    check("phone without internet = OFFLINE (not blamed on the laptop)", f(internet = false, announced = "sleeping").ui == HostUi.OFFLINE)
    check("first attempt = CONNECTING", f(connecting = true, ever = false).ui == HostUi.CONNECTING)
    check("retry after having been connected = RECONNECTING", f(connecting = true).ui == HostUi.RECONNECTING)
    check("repeated failures with no cause = OFFLINE + manual wake", f(failed = 4).let { it.ui == HostUi.OFFLINE && it.canWake })
    check("wake that never worked and no answer = POWERED_OFF", f(failed = 4, wakeAt = 1_000_000L - 300_000L).ui == HostUi.POWERED_OFF)

    // ------------------------------------------------------------------ viewport geometry
    val whole = Viewport()
    val z = ViewportMath.zoomPan(whole, 2f, 0.5f, 0.5f, 0f, 0f)
    check("zoom 2x about the centre shows the middle quarter", near(z.x, 0.25f) && near(z.y, 0.25f) && near(z.w, 0.5f) && near(z.h, 0.5f))
    val corner = ViewportMath.zoomPan(whole, 4f, 0f, 0f, 0f, 0f)
    check("zooming about a corner keeps that corner fixed", near(corner.x, 0f) && near(corner.y, 0f) && near(corner.w, 0.25f))
    val anchor = ViewportMath.zoomPan(Viewport(0.2f, 0.3f, 0.5f, 0.5f), 1.6f, 0.8f, 0.3f, 0f, 0f)
    val (mx0, my0) = ViewportMath.pictureToMonitor(Viewport(0.2f, 0.3f, 0.5f, 0.5f), 0.8f, 0.3f)
    val (mx1, my1) = ViewportMath.pictureToMonitor(anchor, 0.8f, 0.3f)
    check("the point under the fingers does not move while pinching", near(mx0, mx1) && near(my0, my1))
    check("cannot zoom out past the whole screen", ViewportMath.zoomPan(z, 0.1f, 0.5f, 0.5f, 0f, 0f).let { near(it.w, 1f) && near(it.x, 0f) && near(it.y, 0f) })
    check("cannot zoom in past 12.5x", near(ViewportMath.zoomPan(whole, 1000f, 0.5f, 0.5f, 0f, 0f).w, ViewportMath.MIN_FRACTION))
    // every edge reachable: drag far in each direction at 4x
    var v = ViewportMath.zoomPan(whole, 4f, 0.5f, 0.5f, 0f, 0f)
    repeat(40) { v = ViewportMath.zoomPan(v, 1f, 0.5f, 0.5f, 0.3f, 0.3f) }  // finger moves right/down -> view moves left/up
    check("left edge reachable", near(v.x, 0f) && near(v.y, 0f))
    repeat(80) { v = ViewportMath.zoomPan(v, 1f, 0.5f, 0.5f, -0.3f, -0.3f) }
    check("right and bottom edges reachable", near(v.x + v.w, 1f) && near(v.y + v.h, 1f))
    val (u, w) = ViewportMath.monitorToPicture(Viewport(0.25f, 0.25f, 0.5f, 0.5f), 0.5f, 0.5f)
    check("monitor centre maps to the picture centre", near(u, 0.5f) && near(w, 0.5f))
    val pv = ViewportMath.preview(whole, z)  // frame still shows everything, user wants the middle quarter
    check("preview scales the old frame up 2x and shifts it", near(pv[0], 2f) && near(pv[1], 2f) && near(pv[2], -0.5f) && near(pv[3], -0.5f))
    val id = ViewportMath.preview(z, z)
    check("no preview once the new frame has arrived", near(id[0], 1f) && near(id[2], 0f))
    for ((ww, hh, ar) in listOf(Triple(1080f, 2000f, 16f / 9f), Triple(2000f, 1080f, 16f / 9f), Triple(1080f, 2000f, 3f / 2f), Triple(2000f, 1080f, 21f / 9f), Triple(800f, 800f, 16f / 10f))) {
        val r = ViewportMath.fit(ww, hh, ar)
        check("fit ${ww.toInt()}x${hh.toInt()} for aspect ${"%.2f".format(ar)}: inside, aspect kept, one axis filled",
            r[0] >= -0.01f && r[1] >= -0.01f && r[0] + r[2] <= ww + 0.01f && r[1] + r[3] <= hh + 0.01f && near(r[2] / r[3], ar, 1e-3f) && (near(r[2], ww, 0.01f) || near(r[3], hh, 0.01f)))
    }
    check("double-tap toggles between whole screen and 2.5x", ViewportMath.toggleZoom(whole, 0.3f, 0.7f).w < 0.5f && ViewportMath.toggleZoom(z, 0.3f, 0.7f).w >= 0.999f)

    println(if (failures == 0) "ALL PASSED" else "$failures FAILED")
    if (failures > 0) System.exit(1)
}
