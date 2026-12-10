(() => {
const token = new URLSearchParams(location.search).get('t') || '';
const $ = id => document.getElementById(id);
const canvas = $('screen'), ctx = canvas.getContext('2d');
let ws, nextId = 1, online = false, viewing = false, decoding = false, lastWheel = 0;
const pending = new Map();

function toast(msg, err) { const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (err ? ' err' : ''); clearTimeout(toast.h); toast.h = setTimeout(() => t.className = 'toast', 2600); }
function call(t, data = {}, timeout = 20000) {
  return new Promise((resolve, reject) => {
    if (!ws || ws.readyState !== 1) return reject(new Error('not connected'));
    const id = nextId++, to = setTimeout(() => { pending.delete(id); reject(new Error('timeout')); }, timeout);
    pending.set(id, { resolve, reject, to });
    ws.send(JSON.stringify({ t, id, ...data }));
  });
}
async function act(t, data, okMsg) { try { const r = await call(t, data); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); } }

function connect() {
  ws = new WebSocket(`ws://${location.host}/ws?t=${encodeURIComponent(token)}`); ws.binaryType = 'arraybuffer';
  ws.onmessage = ev => typeof ev.data === 'string' ? onJson(JSON.parse(ev.data)) : onFrame(ev.data);
  ws.onclose = () => { setOnline(false); setTimeout(connect, 1500); };
}
function onJson(m) {
  if (m.t === 'res') { const p = pending.get(m.id); if (!p) return; clearTimeout(p.to); pending.delete(m.id); return m.ok ? p.resolve(m.data) : p.reject(new Error(m.msg || m.err || 'failed')); }
  if (m.t === 'ui.state') return setOnline(m.phone_online, m);
  if (m.t === 'ph.status') return showStatus(m);
  if (m.t === 'ph.notif.posted') return addNotif(m);
  if (m.t === 'ph.notif.removed') { const e = document.querySelector(`[data-key="${CSS.escape(m.key)}"]`); if (e) e.remove(); return count(); }
  if (m.t === 'ph.screen.state' && !m.on) { viewing = false; $('btnView').textContent = 'Start view'; }
}
function setOnline(on, m) {
  const was = online; online = on; const p = $('pill');
  p.textContent = on ? 'PHONE ONLINE' : 'PHONE OFFLINE'; p.className = 'pill ' + (on ? 'on' : 'off');
  if (m && m.allowed === false) toast('Phone control is turned off in the laptop settings', true);
  if (on && !was) { refreshInfo(); refreshNotifs(); }
  if (!on) { viewing = false; $('btnView').textContent = 'Start view'; }
}
function showStatus(s) { $('meta').textContent = [s.model, s.battery != null ? `🔋${s.battery}%${s.charging ? '⚡' : ''}` : '', s.screen_on === false ? 'screen off' : '', s.locked ? 'locked' : '', s.network || ''].filter(Boolean).join(' · '); }

async function refreshInfo() { const r = await act('ph.info'); if (!r) return; showStatus(r); $('info').textContent = Object.entries({ Model: r.model, Android: r.android, Screen: `${r.width}×${r.height}`, Accessibility: r.perms?.accessibility ? 'on' : 'OFF', 'Notification access': r.perms?.notifications ? 'on' : 'OFF', 'Screen capture': r.perms?.projection ? 'on' : 'not granted (using slower accessibility screenshots)' }).map(([k, v]) => `${k}: ${v}`).join('\n'); if (r.volume != null) $('vol').value = r.volume; if (r.brightness != null) $('bri').value = r.brightness; }

// ---- screen ----
async function toggleView() {
  if (viewing) { await act('ph.screen.stop'); viewing = false; $('btnView').textContent = 'Start view'; return; }
  const r = await act('ph.screen.start', { fps: +$('selFps').value, quality: +$('selQ').value });
  if (r) { viewing = true; $('btnView').textContent = 'Stop view'; $('hint').textContent = r.source === 'projection' ? '' : 'Waiting for the first frame…'; }
}
function onFrame(buf) {
  const dv = new DataView(buf); if (dv.getUint8(0) !== 0x30 || decoding) return;
  const w = dv.getUint16(5), h = dv.getUint16(7); decoding = true;
  createImageBitmap(new Blob([buf.slice(9)], { type: 'image/jpeg' })).then(bmp => {
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    canvas.style.display = 'block'; $('hint').style.display = 'none'; ctx.drawImage(bmp, 0, 0); bmp.close();
  }).catch(() => {}).finally(() => decoding = false);
}

// ---- pointer -> touch gestures (normalised coordinates; the phone maps them to its real pixels) ----
let drag = null;
const norm = e => { const r = canvas.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; };
canvas.addEventListener('pointerdown', e => { canvas.setPointerCapture(e.pointerId); const [x, y] = norm(e); drag = { t0: performance.now(), pts: [[x, y, 0]], last: 0 }; });
canvas.addEventListener('pointermove', e => { if (!drag) return; const t = Math.round(performance.now() - drag.t0); if (t - drag.last < 25) return; const [x, y] = norm(e); drag.pts.push([x, y, t]); drag.last = t; });
canvas.addEventListener('pointerup', e => {
  if (!drag) return; const [x, y] = norm(e), dur = Math.round(performance.now() - drag.t0); drag.pts.push([x, y, dur]);
  const p0 = drag.pts[0], moved = Math.hypot(x - p0[0], y - p0[1]); const pts = drag.pts; drag = null;
  let stroke;
  if (moved < 0.012) stroke = { pts: [[p0[0], p0[1], 0]], dur: dur >= 450 ? Math.max(dur, 650) : 60 };
  else { const step = Math.max(1, Math.floor(pts.length / 40)); const s = pts.filter((_, i) => i % step === 0); s.push(pts[pts.length - 1]); stroke = { pts: s, dur: Math.min(3000, Math.max(80, dur)) }; }
  act('ph.gesture', { strokes: [stroke] });
});
canvas.addEventListener('pointercancel', () => drag = null);
canvas.addEventListener('wheel', e => {
  e.preventDefault(); const now = performance.now(); if (now - lastWheel < 260) return; lastWheel = now;
  const [x, y] = norm(e), d = Math.sign(e.deltaY) * 0.18; // wheel down -> finger swipes up
  act('ph.gesture', { strokes: [{ pts: [[x, Math.min(.95, Math.max(.05, y + d / 2)), 0], [x, Math.min(.95, Math.max(.05, y - d / 2)), 220]], dur: 220 }] });
}, { passive: false });

// ---- controls ----
document.querySelectorAll('[data-g]').forEach(b => b.onclick = () => act('ph.global', { action: b.dataset.g }));
document.querySelectorAll('[data-m]').forEach(b => b.onclick = () => act('ph.media', { action: b.dataset.m }));
$('btnView').onclick = toggleView;
$('btnWake').onclick = () => act('ph.wake_screen', {}, 'Screen woken');
$('btnShot').onclick = async () => { const r = await act('ph.screenshot'); if (!r) return; const a = document.createElement('a'); a.href = `data:${r.mime};base64,${r.image}`; a.download = `phone-${Date.now()}.${r.mime.endsWith('png') ? 'png' : 'jpg'}`; a.click(); toast('Screenshot saved to Downloads'); };
const send = op => async () => { const v = $('txt').value; const r = await act('ph.text', { op, s: op === 'insert' ? v : '' }); if (r && op === 'insert') $('txt').value = ''; };
$('btnSend').onclick = send('insert'); $('btnEnter').onclick = send('enter'); $('btnBack').onclick = send('backspace');
$('txt').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); send('insert')(); } });
$('vol').onchange = e => act('ph.volume', { level: +e.target.value }); $('bri').onchange = e => act('ph.brightness', { level: +e.target.value });

// ---- notifications / apps ----
function count() { const n = $('notifs').children.length; $('nCount').textContent = n ? `(${n})` : ''; }
function addNotif(n) {
  const old = document.querySelector(`[data-key="${CSS.escape(n.key)}"]`); if (old) old.remove();
  const d = document.createElement('div'); d.className = 'item'; d.dataset.key = n.key;
  d.innerHTML = `<b></b><small></small><div class="row"><button data-o>Open</button><button data-d>Dismiss</button></div>`;
  d.querySelector('b').textContent = `${n.app || n.pkg}: ${n.title || ''}`; d.querySelector('small').textContent = n.text || '';
  d.querySelector('[data-o]').onclick = () => act('ph.notif.open', { key: n.key }); d.querySelector('[data-d]').onclick = () => act('ph.notif.dismiss', { key: n.key });
  $('notifs').prepend(d); count();
}
async function refreshNotifs() { const r = await act('ph.notif.list'); if (!r) return; $('notifs').innerHTML = ''; (r.items || []).reverse().forEach(addNotif); }
let apps = [];
$('appsBox').addEventListener('toggle', async e => { if (e.target.open && !apps.length) { const r = await act('ph.app.list'); apps = r?.apps || []; renderApps(); } });
function renderApps() { const q = $('appq').value.toLowerCase(), box = $('apps'); box.innerHTML = ''; apps.filter(a => a.label.toLowerCase().includes(q)).slice(0, 80).forEach(a => { const b = document.createElement('button'); b.textContent = a.label; b.onclick = () => act('ph.app.launch', { pkg: a.pkg }, `Opening ${a.label}`); box.appendChild(b); }); }
$('appq').oninput = renderApps;

connect();
})();
