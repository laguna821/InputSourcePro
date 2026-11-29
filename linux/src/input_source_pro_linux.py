#!/usr/bin/env python3
"""Input Source Pro Linux: Niri + Fcitx5 adapter, GPL-3.0."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time

from isp_core import Reconciler, config_valid

APP_ID = "org.achmage.InputSourcePro"
NAME = "Input Source Pro Linux"
ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "input-source-pro-linux"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "input-source-pro-linux"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "input-source-pro-linux"
SOCKET = RUNTIME / "control.sock"
DEFAULT_CONFIG = {"schema_version": 1, "default_mode": "global", "rules": {}}


class RequestUncertain(RuntimeError):
    """The request may already have run. Never replay a toggle in this case."""


def atomic_json(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default.copy()


def control(command, **values):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(2)
        conn.connect(str(SOCKET))
        conn.sendall((json.dumps({"command": command, **values}) + "\n").encode())
        try:
            data = b""
            while b"\n" not in data and len(data) < 65536:
                part = conn.recv(8192)
                if not part:
                    break
                data += part
            return json.loads(data)
        except (OSError, ValueError) as exc:
            raise RequestUncertain("전환 응답을 확인하지 못했습니다. 중복 전환을 피하기 위해 재전송하지 않습니다.") from exc


class Fcitx:
    def __init__(self, bus, dbus):
        self.bus, self.dbus = bus, dbus
        self.error = ""

    def call(self, method, *args):
        obj = self.bus.get_object("org.fcitx.Fcitx5", "/controller", introspect=False)
        return obj.get_dbus_method(method, "org.fcitx.Fcitx.Controller1")(*args, timeout=0.4)

    def read(self):
        try:
            state = int(self.call("State"))
            self.error = ""
            return "ko" if state == 2 else "en" if state == 1 else None
        except self.dbus.DBusException:
            self.error = "입력기 연결을 기다리고 있습니다."
            return None

    def select(self, source, force=False):
        try:
            if force or self.read() != source:
                if source == "ko":
                    self.call("SetCurrentIM", "hangul")
                    self.call("Activate")
                else:
                    self.call("Deactivate")
            return True
        except self.dbus.DBusException:
            self.error = "입력기 연결을 기다리고 있습니다."
            return False


class Daemon:
    def __init__(self):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import Gtk, GLib, Gio, Gdk, AyatanaAppIndicator3
        GLib.set_prgname(APP_ID)
        GLib.set_application_name("입력 전환 도우미")
        Gdk.set_program_class(APP_ID)
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        DBusGMainLoop(set_as_default=True)
        self.Gtk, self.GLib, self.Gio, self.Gdk = Gtk, GLib, Gio, Gdk
        self.Indicator = AyatanaAppIndicator3
        self.bus = dbus.SessionBus()
        self.backend = Fcitx(self.bus, dbus)
        self.config = config_valid(read_json(CONFIG_DIR / "config.json", DEFAULT_CONFIG))
        state = read_json(STATE_DIR / "state.json", {})
        initial = self.backend.read() or state.get("source", "en")
        if initial not in ("ko", "en"):
            initial = "en"
        self.engine = Reconciler(initial, self.config["default_mode"], self.config["rules"], state.get("remembered", {}))
        self.windows = {}
        self.focused = None
        self.niri = None
        self.niri_buffer = b""
        self.niri_connected = False
        self.clients = set()
        self.actual = initial
        self.paused = False
        self.policy_dirty = False
        self.last_icon = None
        self.last_save = None
        self.manual_requests = 0
        self.panel = None
        self.recovery = None
        self.recovery_origin = None
        self.recovery_id = None
        self.recovery_token = 0
        self.startup_error = None
        self.app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.app.connect("activate", self.start)

    def start(self, app):
        app.hold()
        try:
            self.make_server()
        except (OSError, RuntimeError) as exc:
            self.startup_error = str(exc)
            print(self.startup_error, file=sys.stderr)
            app.quit()
            return
        self.make_indicator()
        self.connect_niri()
        self.GLib.timeout_add(500, self.heartbeat)
        self.GLib.unix_signal_add(self.GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.stop)
        self.GLib.unix_signal_add(self.GLib.PRIORITY_DEFAULT, signal.SIGINT, self.stop)
        address = os.environ.get("NOTIFY_SOCKET")
        if address:
            if address.startswith("@"):
                address = "\0" + address[1:]
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
                notify.connect(address)
                notify.sendall(b"READY=1\nSTATUS=Input controller ready")

    def stop(self):
        if self.recovery:
            self.recovery.destroy()
        self.save()
        SOCKET.unlink(missing_ok=True)
        self.app.quit()
        return False

    def make_server(self):
        RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(RUNTIME, 0o700)
        # The service owns its socket. Refuse a second live instance.
        if SOCKET.exists():
            try:
                control("status")
            except (OSError, ValueError):
                SOCKET.unlink()
            else:
                raise RuntimeError("도우미가 이미 실행 중입니다.")
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(SOCKET))
        os.chmod(SOCKET, 0o600)
        self.server.listen(8)
        self.server.setblocking(False)
        self.GLib.io_add_watch(self.server.fileno(), self.GLib.IO_IN, self.accept)

    def accept(self, fd, condition):
        conn, _ = self.server.accept()
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid() or len(self.clients) >= 16:
            conn.close()
            return True
        conn.setblocking(False)
        self.clients.add(conn)
        buffer = bytearray()

        def read_request(fd, condition):
            try:
                part = conn.recv(8192)
                buffer.extend(part)
                if len(buffer) > 8192:
                    raise ValueError("요청이 너무 큽니다.")
                if b"\n" not in buffer and part:
                    return True
                request = json.loads(buffer)
                if not isinstance(request, dict):
                    raise ValueError("요청 형식이 올바르지 않습니다.")
                answer = self.command(request)
            except (ValueError, OSError) as exc:
                answer = {"ok": False, "error": str(exc)}
            try:
                conn.send((json.dumps(answer, ensure_ascii=False) + "\n").encode())
            except OSError:
                pass
            self.clients.discard(conn)
            conn.close()
            return False

        self.GLib.io_add_watch(conn.fileno(), self.GLib.IO_IN | self.GLib.IO_HUP, read_request)
        return True

    def connect_niri(self):
        try:
            address = os.environ.get("NIRI_SOCKET")
            if not address or not Path(address).exists():
                candidates = list(RUNTIME.parent.glob("niri.*.sock"))
                address = str(max(candidates, key=lambda p: p.stat().st_mtime)) if candidates else ""
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            conn.settimeout(0.4)
            conn.connect(address)
            conn.sendall(b'"EventStream"\n')
            conn.setblocking(False)
            self.niri = conn
            self.niri_buffer = b""
            self.niri_connected = True
            self.GLib.io_add_watch(conn.fileno(), self.GLib.IO_IN | self.GLib.IO_HUP, self.read_niri)
        except OSError:
            self.niri_connected = False
            self.GLib.timeout_add(1500, self.reconnect_niri)

    def reconnect_niri(self):
        if not self.niri_connected:
            self.connect_niri()
        return False

    def read_niri(self, fd, condition):
        try:
            data = self.niri.recv(65536)
            if not data:
                raise OSError("Niri disconnected")
            self.niri_buffer += data
            if len(self.niri_buffer) > 2_000_000:
                raise OSError("Niri event exceeds limit")
            while b"\n" in self.niri_buffer:
                line, self.niri_buffer = self.niri_buffer.split(b"\n", 1)
                self.niri_event(json.loads(line))
            return True
        except (OSError, ValueError):
            self.niri.close()
            self.niri_connected = False
            self.GLib.timeout_add(1500, self.reconnect_niri)
            return False

    def niri_event(self, event):
        if "WindowsChanged" in event:
            self.windows.clear()
            for win in event["WindowsChanged"]["windows"]:
                self.add_window(win)
            for win in event["WindowsChanged"]["windows"]:
                if win.get("is_focused"):
                    self.focus(win["id"])
        elif "WindowOpenedOrChanged" in event:
            win = event["WindowOpenedOrChanged"]["window"]
            self.add_window(win)
            if win.get("is_focused"):
                self.focus(win["id"])
        elif "WindowFocusChanged" in event:
            self.focus(event["WindowFocusChanged"]["id"])
        elif "WindowClosed" in event:
            self.windows.pop(event["WindowClosed"]["id"], None)

    def add_window(self, win):
        app = win.get("app_id") or ""
        # Never retain window titles, typed text, URLs, or process arguments.
        self.windows[win["id"]] = app
        if app == APP_ID and win.get("title") == "__ISP_RECOVERY__":
            self.recovery_id = win["id"]

    def focus(self, window):
        self.focused = window
        app = self.windows.get(window, "")
        if self.recovery and window is not None and app != APP_ID and window != self.recovery_origin:
            self.cancel_recovery()
        if window is None or not app or app == APP_ID:
            return
        if self.paused:
            self.engine.window, self.engine.app = window, app
            return
        if self.policy_dirty:
            self.engine.window = None
            self.policy_dirty = False
        generation = self.engine.focus(window, app)
        if generation is not None:
            self.schedule(generation)

    def schedule(self, generation):
        # New focus/shortcut generations cancel obsolete requests without ever
        # allowing their readback to become the user's new remembered choice.
        for delay, final in [(40, False), (150, False), (400, True)]:
            self.GLib.timeout_add(delay, self.reconcile, generation, final)

    def reconcile(self, generation, final=False):
        if not self.engine.valid(generation) or self.paused or self.recovery:
            return False
        self.backend.select(self.engine.desired)
        self.actual = self.backend.read()
        if final:
            self.engine.settling = False
        self.update_indicator()
        self.save()
        return False

    def choose(self, source):
        self.cancel_recovery()
        generation = self.engine.choose(source)
        self.backend.select(source)
        self.actual = self.backend.read()
        if self.paused:
            self.engine.settling = False
        else:
            self.schedule(generation)
        self.update_indicator()

    def heartbeat(self):
        previous = self.actual
        self.actual = self.backend.read()
        if previous is None and self.actual is not None and not self.paused:
            self.schedule(self.engine.choose(self.engine.desired))
        if not self.recovery:
            self.engine.observe(self.actual)
        self.update_indicator()
        self.save()
        return True

    def save(self):
        value = {"source": self.engine.desired, "remembered": self.engine.remembered}
        if value != self.last_save:
            atomic_json(STATE_DIR / "state.json", value)
            self.last_save = json.loads(json.dumps(value))

    def status(self):
        return {"ok": True, "source": self.engine.desired, "actual": self.actual,
                "app": self.engine.app, "window": self.engine.window,
                "focused": self.focused, "paused": self.paused,
                "niri_connected": self.niri_connected,
                "fcitx_connected": not bool(self.backend.error),
                "error": self.backend.error, "recovering": bool(self.recovery),
                "manual_requests": self.manual_requests, "generation": self.engine.generation,
                "apps": sorted(set(a for a in self.windows.values() if a and a != APP_ID)),
                "config": self.config}

    def command(self, request):
        command = request.get("command")
        if command in ("toggle", "ko", "en"):
            self.manual_requests += 1
            target = ("en" if self.engine.desired == "ko" else "ko") if command == "toggle" else command
            self.choose(target)
        elif command == "recover":
            self.recover()
        elif command == "show":
            self.show_panel()
        elif command == "pause":
            self.paused = not self.paused
            self.engine.generation += 1
            self.engine.settling = False
        elif command == "configure":
            config = config_valid(request.get("config"))
            atomic_json(CONFIG_DIR / "config.json", config)
            self.config = config
            self.engine.default_mode, self.engine.rules = config["default_mode"], config["rules"]
            self.policy_dirty = True
            self.focus(self.focused)
        elif command != "status":
            return {"ok": False, "error": "알 수 없는 명령입니다."}
        return self.status()

    def recover(self):
        origin = self.engine.window
        if origin not in self.windows or self.recovery:
            return
        self.recovery_origin = origin
        self.recovery_token += 1
        token = self.recovery_token
        self.engine.generation += 1
        self.engine.settling = True
        Gtk = self.Gtk
        win = Gtk.ApplicationWindow(application=self.app)
        win.set_title("__ISP_RECOVERY__")
        win.set_decorated(False)
        win.set_default_size(8, 8)
        win.set_opacity(0.01)
        entry = Gtk.Entry()
        entry.set_width_chars(1)
        entry.set_max_width_chars(1)
        provider = Gtk.CssProvider()
        provider.load_from_data(b"entry { min-width: 0; min-height: 0; padding: 0; border: 0; font-size: 1px; }")
        entry.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win.add(entry)
        self.recovery = win
        win.show_all()
        entry.grab_focus()
        win.present()

        def activate():
            if self.recovery_token != token or not self.recovery:
                return False
            if self.recovery_id is not None:
                self.niri_focus(self.recovery_id)
            self.backend.select(self.engine.desired, force=True)
            self.GLib.timeout_add(100, finish)
            return False

        def finish():
            if self.recovery_token != token or not self.recovery:
                return False
            may_restore = self.focused == self.recovery_id
            self.recovery.destroy()
            self.recovery = None
            self.recovery_origin = None
            self.recovery_id = None
            if may_restore and origin in self.windows:
                self.niri_focus(origin)
            self.schedule(self.engine.generation)
            return False

        self.GLib.timeout_add(140, activate)

    def cancel_recovery(self):
        if self.recovery:
            self.recovery_token += 1
            self.recovery.destroy()
            self.recovery = None
            self.recovery_origin = None
            self.recovery_id = None
            self.engine.settling = False

    @staticmethod
    def niri_focus(window):
        try:
            return subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(window)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1, check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def make_indicator(self):
        self.indicator = self.Indicator.Indicator.new(
            "input-source-pro-linux", str(ROOT / "assets/en.svg"),
            self.Indicator.IndicatorCategory.HARDWARE)
        self.indicator.set_status(self.Indicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title(NAME)
        menu = self.Gtk.Menu()
        for label, callback in [
            ("한/영 전환", lambda *_: self.choose("en" if self.engine.desired == "ko" else "ko")),
            ("한글로 전환", lambda *_: self.choose("ko")),
            ("영문으로 전환", lambda *_: self.choose("en")),
            ("입력 연결 복구", lambda *_: self.recover()),
            ("설정 열기", lambda *_: self.show_panel()),
            ("자동 유지 잠시 멈춤 / 재개", lambda *_: self.command({"command": "pause"})),
        ]:
            item = self.Gtk.MenuItem(label=label)
            item.connect("activate", callback)
            menu.append(item)
        menu.show_all()
        self.indicator.set_menu(menu)
        self.update_indicator()

    def update_indicator(self):
        source = self.actual or self.engine.desired
        state = (source, self.paused, bool(self.backend.error))
        if state != self.last_icon:
            label = "한" if source == "ko" else "A"
            if self.backend.error:
                label = "…"
            self.indicator.set_icon_full(str(ROOT / f"assets/{source}.svg"), label)
            self.indicator.set_label(label + (" ·" if self.paused else ""), "한 ·")
            self.last_icon = state
        if self.panel:
            mode = "한글" if source == "ko" else "영문"
            self.panel_status.set_text(self.backend.error or f"현재 입력: {mode}")
            self.panel_app.set_text("최근 사용 앱: " + self.engine.app)

    def show_panel(self, present=True):
        if self.panel:
            self.panel.present()
            return
        Gtk = self.Gtk
        win = Gtk.ApplicationWindow(application=self.app)
        win.set_title("입력 전환 도우미")
        win.set_default_size(540, 510)
        win.set_border_width(22)
        win.connect("destroy", lambda *_: setattr(self, "panel", None))
        self.panel = win
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        win.add(outer)
        title = Gtk.Label(xalign=0)
        title.set_markup('<span size="x-large" weight="bold">입력 전환 도우미</span>')
        outer.pack_start(title, False, False, 0)
        self.panel_status = Gtk.Label(xalign=0)
        self.panel_app = Gtk.Label(xalign=0)
        self.panel_app.set_ellipsize(3)
        outer.pack_start(self.panel_status, False, False, 0)
        outer.pack_start(self.panel_app, False, False, 0)
        keys = Gtk.Label(label="한/영: 오른쪽 Alt · 입력 복구: Win + 한/영", xalign=0)
        keys.set_line_wrap(True)
        outer.pack_start(keys, False, False, 0)
        actions = Gtk.Box(spacing=8)
        for label, command in [("한/영 전환", "toggle"), ("입력 연결 복구", "recover")]:
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, c=command: self.command({"command": c}))
            actions.pack_start(button, False, False, 0)
        outer.pack_start(actions, False, False, 0)
        default = Gtk.ComboBoxText()
        default.append("global", "앱을 바꿔도 마지막 한영 상태 유지")
        default.append("remember", "앱마다 마지막 한영 상태 기억")
        default.set_active_id(self.config["default_mode"])
        outer.pack_start(default, False, False, 0)
        outer.pack_start(Gtk.Label(label="앱별 설정", xalign=0), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroll.add(rows)
        outer.pack_start(scroll, True, True, 0)
        apps = sorted(set(self.status()["apps"]) | set(self.config["rules"]))
        rule_widgets = {}
        labels = {"obsidian": "Obsidian", "firefox": "Firefox", "orca": "Orca",
                  "Alacritty": "터미널 · Alacritty", "kakaotalk.exe": "카카오톡"}
        for app in apps:
            row = Gtk.Box(spacing=8)
            label = Gtk.Label(label=labels.get(app, app), xalign=0)
            label.set_ellipsize(3)
            row.pack_start(label, True, True, 0)
            combo = Gtk.ComboBoxText()
            for key, name in [("default", "기본 동작"), ("remember", "이 앱의 상태 기억"),
                              ("ko", "한글로 시작"), ("en", "영문으로 시작"), ("ignore", "자동 유지 제외")]:
                combo.append(key, name)
            combo.set_active_id(self.config["rules"].get(app, "default"))
            rule_widgets[app] = combo
            row.pack_start(combo, False, False, 0)
            rows.pack_start(row, False, False, 0)
        save_button = Gtk.Button(label="설정 저장")

        def save_preferences(_):
            config = {"schema_version": 1, "default_mode": default.get_active_id(), "rules": {}}
            for app, combo in rule_widgets.items():
                mode = combo.get_active_id()
                if mode and mode != "default":
                    config["rules"][app] = mode
            self.command({"command": "configure", "config": config})
            save_button.set_label("저장됨")
        save_button.connect("clicked", save_preferences)
        outer.pack_start(save_button, False, False, 0)
        note = Gtk.Label(label="입력한 글이나 창 제목은 기록하지 않습니다.", xalign=0)
        note.get_style_context().add_class("dim-label")
        outer.pack_start(note, False, False, 0)
        self.update_indicator()
        if present:
            win.show_all()
            win.present()

    def change_policy(self, default=None, app=None, mode=None):
        config = json.loads(json.dumps(self.config))
        if default:
            config["default_mode"] = default
        if app and mode == "default":
            config["rules"].pop(app, None)
        elif app and mode:
            config["rules"][app] = mode
        self.command({"command": "configure", "config": config})


def main():
    parser = argparse.ArgumentParser(description=NAME)
    parser.add_argument("command", nargs="?", default="show",
                        choices=("daemon", "show", "toggle", "ko", "en", "recover", "status", "pause"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command == "daemon":
        os.environ.setdefault("GDK_BACKEND", "wayland")
        daemon = Daemon()
        result = daemon.app.run([sys.argv[0]])
        return 1 if daemon.startup_error else result
    try:
        try:
            response = control(args.command)
        except (OSError, ValueError):
            if args.command == "status":
                raise
            subprocess.run(["systemctl", "--user", "start", "input-source-pro-linux.service"],
                           check=False, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            response = control(args.command)
        if args.json:
            print(json.dumps(response, ensure_ascii=False))
        elif not response.get("ok"):
            print(response.get("error", "입력 전환을 확인해 주세요."), file=sys.stderr)
        elif args.command == "status":
            print(("한글" if response["source"] == "ko" else "영문") + " · " + response["app"])
        return 0 if response.get("ok") else 1
    except RequestUncertain as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        # Retain a working key even if this optional daemon cannot start.
        if args.command in ("toggle", "ko", "en"):
            flag = {"toggle": "-t", "ko": "-o", "en": "-c"}[args.command]
            return subprocess.run(["fcitx5-remote", "--check", flag], check=False).returncode
        print("입력 도우미에 연결할 수 없습니다: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
