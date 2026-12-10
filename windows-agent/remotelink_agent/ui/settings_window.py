"""Status / settings window. Closing it only hides it - the agent keeps running in the background."""
from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .. import log as rllog
from .. import paths, startup
from ..config import CODECS, PRESETS, TUNNEL_MODES
from ..control import wake

log = logging.getLogger(__name__)
WAN_TEXT = {"public": "public address (port forwarding can work)",
            "cgnat": "CARRIER-GRADE NAT: port forwarding cannot work - the automatic Cloudflare tunnel is used instead",
            "private": "PRIVATE address: the router is behind another NAT - the automatic Cloudflare tunnel is used instead",
            "unknown": "unknown"}
FLAGS = [("allow_input", "Allow mouse and keyboard control"), ("allow_screen", "Allow screen viewing"),
         ("allow_system", "Allow volume / media / brightness / screenshot / lock"),
         ("allow_power", "Allow sleep / restart / shutdown / sign-out"),
         ("allow_apps", "Allow listing, launching and closing applications"),
         ("allow_run_command", "Allow the 'Run...' command box"),
         ("allow_phone_control", "Allow controlling the phone from this laptop"),
         ("allow_unlock", "Allow the phone to unlock this PC (needs the Unlock tab set up)")]


def fmt_uptime(s: int) -> str:
    return f"{s // 3600}h {s % 3600 // 60}m"


class SettingsWindow:
    def __init__(self, rt, on_quit) -> None:
        self.rt, self._on_quit = rt, on_quit
        self.tray = None
        self._q: queue.Queue = queue.Queue()
        self.root = tk.Tk()
        self.root.title("RemoteLink")
        self.root.geometry("660x640")
        self.root.minsize(620, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.sv: dict[str, tk.StringVar] = {}
        self._build_status(nb)
        self._build_settings(nb)
        self._build_account(nb)
        self._build_unlock(nb)
        self._build_logs(nb)
        self._acct_state: tuple | None = None
        self._log_len = 0
        self.root.after(200, self._pump)
        self.root.after(300, self.refresh)

    # ---- thread hand-off ---------------------------------------------------------------------------
    def post(self, fn) -> None:
        self._q.put(fn)

    def _pump(self) -> None:
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            log.exception("ui callback failed")
        self.root.after(150, self._pump)

    def show(self) -> None:
        self._load_settings()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self) -> None:
        self.root.withdraw()

    def quit(self) -> None:
        if messagebox.askyesno("Quit RemoteLink", "Quit the agent? The phone will not be able to reach this PC until it is started again."):
            self._on_quit()

    def mainloop(self) -> None:
        self.root.mainloop()

    def destroy(self) -> None:
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---- status tab ------------------------------------------------------------------------------------
    def _build_status(self, nb) -> None:
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Status")
        rows = [("service", "Service"), ("account", "Account"), ("phone", "Phone"), ("internet", "Internet"),
                ("upnp", "Router (UPnP)"), ("duckdns", "DuckDNS"), ("tunnel", "Tunnel"), ("lan", "LAN address"),
                ("fingerprint", "Security fingerprint"), ("errors", "Problems")]
        for i, (key, label) in enumerate(rows):
            ttk.Label(f, text=label + ":", font=("Segoe UI", 9, "bold")).grid(row=i, column=0, sticky="nw", pady=3)
            self.sv[key] = tk.StringVar(value="...")
            ttk.Label(f, textvariable=self.sv[key], wraplength=470, justify="left").grid(row=i, column=1, sticky="nw", padx=10, pady=3)
        f.columnconfigure(1, weight=1)
        b = ttk.Frame(f)
        b.grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=(16, 0))
        for text, cmd in (("Control phone…", self.rt.open_viewer), ("Pair new phone (10 min)", self.pair),
                          ("Pause / resume", self.toggle_pause), ("Check wake-on-LAN", self.check_wol)):
            ttk.Button(b, text=text, command=cmd).pack(side="left", padx=(0, 6))
        ttk.Label(f, text="Compare the fingerprint with the one the phone shows the first time it connects.",
                  foreground="#666").grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def pair(self) -> None:
        self.rt.open_pairing()
        messagebox.showinfo("Pair new phone", "For the next 10 minutes a new phone can sign in and replace the current one.\n"
                            "On the phone: open RemoteLink and sign in with your username and password.")

    def toggle_pause(self) -> None:
        self.rt.set_paused(not self.rt.status().get("paused"))

    def check_wol(self) -> None:
        def work() -> None:
            try:
                d = wake.diagnose()
                lines = [f"{a.get('name')}: {a.get('media')} / {a.get('status')} / magic packet: {a.get('magic') or 'n/a'}"
                         for a in d["adapters"]] or ["No physical adapters found"]
                text = "\n".join(lines) + "\n\n" + "\n\n".join("• " + n for n in d["notes"])
            except Exception as e:
                text = f"Could not inspect this PC: {e}"
            self.post(lambda: messagebox.showinfo("Wake-on-LAN readiness", text))
        threading.Thread(target=work, daemon=True).start()

    # ---- settings tab ----------------------------------------------------------------------------------------
    def _build_settings(self, nb) -> None:
        outer = ttk.Frame(nb)
        nb.add(outer, text="Settings")
        canvas = tk.Canvas(outer, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        f = ttk.Frame(canvas, padding=12)
        f.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=f, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.flags = {k: tk.BooleanVar() for k, _ in FLAGS}
        self.autostart = tk.BooleanVar()
        self.upnp = tk.BooleanVar()
        r = 0
        ttk.Label(f, text="What the phone may do", font=("Segoe UI", 10, "bold")).grid(row=r, column=0, columnspan=2, sticky="w")
        for key, label in FLAGS:
            r += 1
            ttk.Checkbutton(f, text=label, variable=self.flags[key]).grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        ttk.Checkbutton(f, text="Start RemoteLink when I sign in to Windows", variable=self.autostart).grid(row=r, column=0, columnspan=2, sticky="w", pady=(10, 0))
        r += 1
        ttk.Label(f, text="Internet access", font=("Segoe UI", 10, "bold")).grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 2))
        self.e: dict[str, tk.StringVar] = {k: tk.StringVar() for k in
                                           ("port", "duckdns_subdomain", "duckdns_token", "tunnel_mode", "named_tunnel_hostname",
                                            "cf_token", "stream_preset", "stream_codec", "stream_max_fps", "stream_max_width")}

        def field(label, key, values=None, secret=False):
            nonlocal r
            r += 1
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            if values:
                w = ttk.Combobox(f, textvariable=self.e[key], values=values, state="readonly", width=24)
            else:
                w = ttk.Entry(f, textvariable=self.e[key], width=28, show="•" if secret else "")
            w.grid(row=r, column=1, sticky="w", padx=8)

        field("Public port (forward this on the router)", "port")
        r += 1
        ttk.Checkbutton(f, text="Ask the router to forward the port automatically (UPnP)", variable=self.upnp).grid(row=r, column=0, columnspan=2, sticky="w")
        field("DuckDNS subdomain (xxx.duckdns.org)", "duckdns_subdomain")
        field("DuckDNS token (leave blank to keep)", "duckdns_token", secret=True)
        field("Cloudflare tunnel", "tunnel_mode", TUNNEL_MODES)
        field("Named-tunnel hostname (optional)", "named_tunnel_hostname")
        field("Named-tunnel token (leave blank to keep)", "cf_token", secret=True)
        r += 1
        ttk.Label(f, text="Screen streaming", font=("Segoe UI", 10, "bold")).grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 2))
        field("Default quality preset", "stream_preset", PRESETS)
        field("Video codec", "stream_codec", CODECS)
        field("Max frames per second", "stream_max_fps")
        field("Max width (pixels)", "stream_max_width")
        r += 1
        ttk.Button(f, text="Save settings", command=self.save).grid(row=r, column=0, sticky="w", pady=16)
        ttk.Label(f, text="Port changes apply after restarting RemoteLink.", foreground="#666").grid(row=r, column=1, sticky="w")

    def _load_settings(self) -> None:
        if self.rt.agent is None:
            return
        c = self.rt.agent.cfg.get()
        for k in self.flags:
            self.flags[k].set(getattr(c, k))
        self.autostart.set(startup.is_enabled())
        self.upnp.set(c.enable_upnp)
        for k in ("port", "duckdns_subdomain", "tunnel_mode", "named_tunnel_hostname", "stream_preset", "stream_codec",
                  "stream_max_fps", "stream_max_width"):
            self.e[k].set(str(getattr(c, k)))
        self.e["duckdns_token"].set("")
        self.e["cf_token"].set("")

    def save(self) -> None:
        a = self.rt.agent
        if a is None:
            return
        try:
            changes = {k: v.get() for k, v in self.flags.items()}
            changes.update(enable_upnp=self.upnp.get(), duckdns_subdomain=self.e["duckdns_subdomain"].get().strip(),
                           tunnel_mode=self.e["tunnel_mode"].get(), named_tunnel_hostname=self.e["named_tunnel_hostname"].get().strip(),
                           stream_preset=self.e["stream_preset"].get(), stream_codec=self.e["stream_codec"].get(),
                           stream_max_fps=int(self.e["stream_max_fps"].get()), stream_max_width=int(self.e["stream_max_width"].get()),
                           port=int(self.e["port"].get()), start_with_windows=self.autostart.get())
            a.cfg.update(**changes)
        except (ValueError, TypeError) as e:
            return messagebox.showerror("Settings", f"Invalid value: {e}")
        if self.e["duckdns_token"].get().strip():
            self.rt.call(a.duckdns.set_token, self.e["duckdns_token"].get())  # shared store: the service reads it on its next update
        if self.e["cf_token"].get().strip():
            self.rt.call(a.tunnel.set_token, self.e["cf_token"].get())
        if not a.service_mode:  # in service mode the service owns these and reloads the shared config itself
            self.rt.call(a.duckdns.trigger)
            self.rt.call(a.upnp.trigger)
            self.rt.call(a.tunnel.trigger)
        ok, msg = startup.set_enabled(self.autostart.get())
        if not ok and sys.platform == "win32":
            messagebox.showwarning("Start with Windows", f"Could not change the startup task:\n{msg}\n\nRun install.ps1 as administrator.")
        self._load_settings()
        messagebox.showinfo("Settings", "Saved.")

    # ---- account tab -------------------------------------------------------------------------------------------
    def _build_account(self, nb) -> None:
        self.acct = ttk.Frame(nb, padding=12)
        nb.add(self.acct, text="Account")
        self.create_f, self.manage_f = ttk.Frame(self.acct), ttk.Frame(self.acct)
        self.av = {k: tk.StringVar() for k in ("user", "pw", "pw2", "old", "new", "new2")}

        def entry(parent, label, key, r, secret=True):
            ttk.Label(parent, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(parent, textvariable=self.av[key], show="•" if secret else "", width=30).grid(row=r, column=1, padx=8)

        ttk.Label(self.create_f, text="Create the RemoteLink account. You will sign in with it on the phone.", wraplength=520).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        entry(self.create_f, "Username", "user", 1, False)
        entry(self.create_f, "Password (12+ characters recommended)", "pw", 2)
        entry(self.create_f, "Repeat password", "pw2", 3)
        ttk.Button(self.create_f, text="Create account", command=self.create_account).grid(row=4, column=1, sticky="w", pady=10, padx=8)
        self.who = tk.StringVar()
        ttk.Label(self.manage_f, textvariable=self.who, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        entry(self.manage_f, "Current password", "old", 1)
        entry(self.manage_f, "New password", "new", 2)
        entry(self.manage_f, "Repeat new password", "new2", 3)
        ttk.Button(self.manage_f, text="Change password (signs the phone out)", command=self.change_password).grid(row=4, column=1, sticky="w", pady=8, padx=8)
        ttk.Label(self.manage_f, text="Paired phone", font=("Segoe UI", 10, "bold")).grid(row=5, column=0, columnspan=2, sticky="w", pady=(14, 2))
        self.tree = ttk.Treeview(self.manage_f, columns=("name", "seen"), show="headings", height=3)
        self.tree.heading("name", text="Device")
        self.tree.heading("seen", text="Last seen")
        self.tree.grid(row=6, column=0, columnspan=2, sticky="ew")
        ttk.Button(self.manage_f, text="Remove selected phone", command=self.revoke).grid(row=7, column=0, sticky="w", pady=6)

    def create_account(self) -> None:
        a = self.rt.agent
        if a is None:
            return
        if self.av["pw"].get() != self.av["pw2"].get():
            return messagebox.showerror("Account", "Passwords do not match")
        try:
            a.auth.create_account(self.av["user"].get().strip(), self.av["pw"].get())
        except ValueError as e:
            return messagebox.showerror("Account", str(e))
        for k in ("pw", "pw2"):
            self.av[k].set("")
        messagebox.showinfo("Account", "Account created. Now install the app on the phone and sign in.")

    def change_password(self) -> None:
        a = self.rt.agent
        if a is None or self.av["new"].get() != self.av["new2"].get():
            return messagebox.showerror("Account", "New passwords do not match")
        try:
            a.auth.change_password(self.av["new"].get(), self.av["old"].get())
        except ValueError as e:
            return messagebox.showerror("Account", str(e))
        for k in ("old", "new", "new2"):
            self.av[k].set("")
        messagebox.showinfo("Account", "Password changed. The phone must sign in again.")

    def revoke(self) -> None:
        sel = self.tree.selection()
        if sel and self.rt.agent and messagebox.askyesno("Remove phone", "Remove this phone? It must be paired again."):
            self.rt.agent.auth.revoke(sel[0])

    # ---- logs tab ---------------------------------------------------------------------------------------------------
    # ---- remote unlock tab -------------------------------------------------------------------------------------------
    def _build_unlock(self, nb) -> None:
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text="Unlock")
        self.uv = {k: tk.StringVar() for k in ("user", "domain", "pw", "state")}
        ttk.Label(f, text="Remote unlock (phone -> UNLOCK LAPTOP)", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, wraplength=560, justify="left", foreground="#444", text=(
            "When the laptop is locked, the phone can ask Windows to unlock it. Windows itself checks the password through the "
            "RemoteLink credential provider - RemoteLink never bypasses the lock screen. For that, the Windows account password "
            "is stored once in the Windows protected secret store (LSA), readable only by the RemoteLink service. It is NOT your "
            "RemoteLink phone password and is never sent to the phone.")).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 10))
        ttk.Label(f, textvariable=self.uv["state"], font=("Segoe UI", 9, "bold"), wraplength=560, justify="left").grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))

        def entry(label, key, r, secret=False):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(f, textvariable=self.uv[key], show="•" if secret else "", width=32).grid(row=r, column=1, sticky="w", padx=8)

        entry("Windows user name", "user", 3)
        entry("Domain (blank = this PC)", "domain", 4)
        entry("Windows password", "pw", 5, True)
        b = ttk.Frame(f)
        b.grid(row=6, column=1, sticky="w", pady=10, padx=8)
        ttk.Button(b, text="Verify with Windows and save", command=self.save_unlock).pack(side="left")
        ttk.Button(b, text="Remove", command=self.clear_unlock).pack(side="left", padx=6)
        ttk.Label(f, wraplength=560, justify="left", foreground="#666", text=(
            "A wrong password is checked once when you save it. If Windows ever rejects the stored password at the lock screen, "
            "RemoteLink stops trying (to protect the account from lockout) until you enter it again here. Microsoft-account "
            "users: use the account password, not the Windows Hello PIN.")).grid(row=7, column=0, columnspan=2, sticky="w", pady=(6, 0))
        try:
            self.uv["user"].set(os.environ.get("USERNAME", ""))
        except Exception:
            pass

    def save_unlock(self) -> None:
        a = self.rt.agent
        if a is None or a.service is None:
            return messagebox.showerror("Unlock", "The RemoteLink service is not installed. Run install.ps1 as administrator first.")
        user, domain, pw = self.uv["user"].get().strip(), self.uv["domain"].get().strip(), self.uv["pw"].get()
        if not user or not pw:
            return messagebox.showerror("Unlock", "Enter the Windows user name and password.")
        self.uv["state"].set("Checking with Windows…")

        def work() -> None:
            res = a.service.vault_set(user, domain, pw)
            def done() -> None:
                self.uv["pw"].set("")
                if res.get("ok"):
                    messagebox.showinfo("Unlock", "Saved. The phone can now unlock this PC when it is locked.")
                else:
                    messagebox.showerror("Unlock", res.get("msg") or res.get("err") or "Failed")
            self.post(done)
        threading.Thread(target=work, daemon=True).start()

    def clear_unlock(self) -> None:
        a = self.rt.agent
        if a is None or a.service is None:
            return
        if messagebox.askyesno("Unlock", "Remove the stored Windows password? The phone will no longer be able to unlock this PC."):
            threading.Thread(target=a.service.vault_clear, daemon=True).start()

    def _fill_unlock(self, st: dict) -> None:
        svc = st.get("service")
        if not st.get("service_mode"):
            self.uv["state"].set("The RemoteLink service is not installed (standalone mode): remote unlock is unavailable. Run install.ps1 as administrator.")
        elif not svc or not svc.get("connected"):
            self.uv["state"].set("The RemoteLink service is not reachable right now.")
        else:
            u = svc.get("unlock") or {}
            if not u.get("configured"):
                self.uv["state"].set("Not set up yet.")
            elif u.get("valid"):
                self.uv["state"].set(f"Ready: unlocks {u.get('account')}.")
            else:
                self.uv["state"].set(f"Windows rejected the stored password ({u.get('last_error') or 'invalid'}). Enter it again to re-enable unlock.")

    def _build_logs(self, nb) -> None:
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Logs")
        self.txt = tk.Text(f, height=24, wrap="none", font=("Consolas", 9), state="disabled")
        sb = ttk.Scrollbar(f, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        ttk.Button(self.root, text="Open log folder", command=lambda: os.startfile(paths.logs_dir()) if sys.platform == "win32" else None).pack(anchor="e", padx=10, pady=(0, 8))

    # ---- periodic refresh ----------------------------------------------------------------------------------------------
    def refresh(self) -> None:
        try:
            st = self.rt.status()
            self._fill_status(st)
            self._fill_account(st)
            self._fill_unlock(st)
            self._fill_logs()
            if self.tray:
                self.tray.update(st)
        except Exception:
            log.exception("refresh failed")
        self.root.after(1500, self.refresh)

    def _fill_status(self, st: dict) -> None:
        s = self.sv
        if st.get("starting") or st.get("error"):
            s["service"].set(st.get("error") or "Starting…")
            return
        s["service"].set(("PAUSED - remote control is switched off" if st["paused"] else "Running") + f"  ·  v{st['version']}  ·  up {fmt_uptime(st['uptime'])}"
                         + ("  ·  administrator" if st["admin"] else ""))
        s["account"].set(st["account"] or "No account yet - open the Account tab")
        p = st["phone"]
        s["phone"].set("Offline - no phone connected" if not p else
                       f"Connected: {p['name']} ({p['ip']})" + (f"  ·  {int(p['rtt'])} ms" if p.get("rtt") else "")
                       + (f"  ·  viewing screen via {p['transport']}" if p["streaming"] else ""))
        n = st["net"]
        s["internet"].set(("Online - " + n["public_ip"] + "  ·  " + WAN_TEXT.get(n["kind"], n["kind"])) if n["public_ip"] else "Checking / offline")
        s["upnp"].set(st["upnp"]["detail"])
        s["duckdns"].set(st["duckdns"]["detail"])
        t = st["tunnel"]
        s["tunnel"].set(t["detail"] + (f"  ·  {t['url']}" if t.get("url") else ""))
        s["lan"].set(", ".join(st["lan"]) + f"  ·  port {st['port']}" if st["lan"] else "n/a")
        s["fingerprint"].set(st["fingerprint"])
        s["errors"].set("\n".join(st["errors"]) or "none")

    def _fill_account(self, st: dict) -> None:
        if st.get("starting") or st.get("error"):
            return
        state = (st["has_account"], st["account"], tuple((d["id"], int(d["last_seen"])) for d in st["devices"]))
        if state == self._acct_state:
            return
        self._acct_state = state
        self.create_f.pack_forget()
        self.manage_f.pack_forget()
        if not st["has_account"]:
            self.create_f.pack(anchor="nw")
            return
        self.manage_f.pack(anchor="nw", fill="x")
        self.who.set(f"Signed-in account: {st['account']}")
        self.tree.delete(*self.tree.get_children())
        import time as _t
        for d in st["devices"]:
            seen = _t.strftime("%Y-%m-%d %H:%M", _t.localtime(d["last_seen"])) if d["last_seen"] else "never"
            self.tree.insert("", "end", iid=d["id"], values=(f"{d['name']} {d['model']}".strip(), seen))

    def _fill_logs(self) -> None:
        lines = rllog.RING.lines()
        if len(lines) == self._log_len:
            return
        self._log_len = len(lines)
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.insert("end", "\n".join(lines[-400:]))
        self.txt.see("end")
        self.txt.configure(state="disabled")
