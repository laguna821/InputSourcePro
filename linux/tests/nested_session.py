#!/usr/bin/env python3
"""Isolated Niri/Fcitx D-Bus session. Never --session, never touches host IME."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import ctypes as C
import ctypes.util

ROOT = Path(__file__).resolve().parents[1]
directory = Path(sys.argv[1]).resolve()
directory.mkdir(parents=True, exist_ok=True)
runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / f"isp-test-{os.getpid()}"
runtime.mkdir(mode=0o700, exist_ok=False)
config = directory / "config"; (config / "fcitx5").mkdir(parents=True, exist_ok=True)
for name in ("config", "profile"):
    shutil.copy2(Path.home() / ".config/fcitx5" / name, config / "fcitx5" / name)
outer = dict(os.environ)
outer_socket = os.environ["NIRI_SOCKET"]
outer_focused = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))
parent_display = os.environ["WAYLAND_DISPLAY"]
if not parent_display.startswith("/"):
    parent_display = str(Path(os.environ["XDG_RUNTIME_DIR"]) / parent_display)
os.environ.update(XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_HOME=str(config),
                  XDG_STATE_HOME=str(directory / "state"), WAYLAND_DISPLAY=parent_display,
                  GDK_BACKEND="wayland", GTK_IM_MODULE="fcitx", XMODIFIERS="@im=fcitx")
os.environ.pop("NIRI_SOCKET", None)
os.environ.pop("DISPLAY", None)
headless_display = os.environ.get("ISP_HEADLESS_DISPLAY")
if headless_display:
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ["DISPLAY"] = headless_display
    os.environ["XDG_SESSION_TYPE"] = "x11"
envfile = directory / "session.json"
dump = directory / "dump-env.py"
dump.write_text("import os,json,pathlib\nkeys=['NIRI_SOCKET','WAYLAND_DISPLAY','DISPLAY','XDG_RUNTIME_DIR','XDG_CONFIG_HOME','XDG_STATE_HOME','DBUS_SESSION_BUS_ADDRESS','GTK_IM_MODULE','XMODIFIERS','QT_QPA_PLATFORM']\npathlib.Path(" + repr(str(envfile)) + ").write_text(json.dumps({k:os.environ[k] for k in keys if k in os.environ}))\n")
cfg = directory / "niri.kdl"
cfg.write_text('''input {
    keyboard {
        xkb {
            layout "us"
            options "korean:ralt_hangul,korean:rctrl_hanja"
        }
    }
}
prefer-no-csd
environment { GTK_IM_MODULE "fcitx"; XMODIFIERS "@im=fcitx"; QT_QPA_PLATFORM "wayland"; }
binds {
    Hangul repeat=false { spawn "/home/achamge/.local/bin/input-source-pro" "toggle"; }
    Ctrl+Space repeat=false { spawn "/home/achamge/.local/bin/input-source-pro" "toggle"; }
}
window-rule {
    match app-id=r#"^org\\.achmage\\.InputSourcePro$"# title="^__ISP_RECOVERY__$"
    open-floating true
    default-column-width { fixed 12; }
    default-window-height { fixed 12; }
}
'''.replace("/home/achamge", str(Path.home())))
logs = []
processes = []


def launch(args, name, env=None):
    log = (directory / name).open("w"); logs.append(log)
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=log, stderr=log, env=env)
    processes.append(process)
    return process


try:
    niri = launch(["niri", "--config", str(cfg), "--", sys.executable, str(dump)], "niri.log")
    for _ in range(140):
        if envfile.exists():
            break
        if niri.poll() is not None:
            raise RuntimeError("Nested Niri exited: " + (directory / "niri.log").read_text()[-2000:])
        time.sleep(.05)
    env = json.loads(envfile.read_text())
    assert env["XDG_RUNTIME_DIR"] == str(runtime)
    assert str(runtime) in env["NIRI_SOCKET"]
    os.environ.update(env)
    # Startup command needs full environment locally, but don't retain credentials.
    envfile.write_text(json.dumps({k: env[k] for k in ["NIRI_SOCKET", "WAYLAND_DISPLAY", "DISPLAY", "XDG_RUNTIME_DIR"] if k in env}))
    if headless_display:
        # Only this dedicated X server is touched. Its sole application is our
        # nested Niri; no live desktop window or keyboard focus is changed.
        X = C.CDLL(ctypes.util.find_library("X11"))
        X.XOpenDisplay.argtypes, X.XOpenDisplay.restype = [C.c_char_p], C.c_void_p
        X.XDefaultRootWindow.argtypes, X.XDefaultRootWindow.restype = [C.c_void_p], C.c_ulong
        X.XQueryTree.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.POINTER(C.c_ulong), C.POINTER(C.POINTER(C.c_ulong)), C.POINTER(C.c_uint)]
        X.XSetInputFocus.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_ulong]
        X.XFlush.argtypes = [C.c_void_p]
        d = X.XOpenDisplay(headless_display.encode()); assert d
        root, parent, count = C.c_ulong(), C.c_ulong(), C.c_uint()
        children = C.POINTER(C.c_ulong)()
        X.XQueryTree(d, X.XDefaultRootWindow(d), C.byref(root), C.byref(parent), C.byref(children), C.byref(count))
        assert count.value
        X.XSetInputFocus(d, children[count.value-1], 2, 0); X.XFlush(d)
    else:
        current_outer = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"], env=outer))
        if current_outer and (current_outer.get("pid") == niri.pid or (current_outer.get("app_id") or "").lower() == "niri") and outer_focused:
            subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(outer_focused["id"])], env=outer, check=False)
    fcitx = launch(["fcitx5"], "fcitx.log")
    for _ in range(70):
        if subprocess.run(["fcitx5-remote", "--check"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(.05)
    daemon = launch([sys.executable, str(ROOT / "src/input_source_pro_linux.py"), "daemon"], "port.log")
    for _ in range(70):
        if (runtime / "input-source-pro-linux/control.sock").exists():
            break
        time.sleep(.05)
    reports = {}
    suite = ("e2e_wine.py",) if os.environ.get("ISP_TEST_SUITE") == "wine" else ("e2e_live.py", "e2e_toolkits.py")
    for script in suite:
        with (directory / (script + ".log")).open("w") as log:
            test = subprocess.Popen([sys.executable, str(ROOT / "tests" / script), str(directory / script.removesuffix(".py"))], stdout=log, stderr=log)
            try:
                reports[script] = test.wait(timeout=75)
            except subprocess.TimeoutExpired:
                test.send_signal(signal.SIGTERM)
                reports[script] = test.wait(timeout=10)
    (directory / "matrix.json").write_text(json.dumps(reports, indent=2))
    print(json.dumps(reports))
finally:
    # Every shutdown targets processes launched above and the unique test bus.
    for process in reversed(processes):
        if process.poll() is not None:
            continue
        if process is locals().get("fcitx"):
            subprocess.run(["fcitx5-remote", "-e"], check=False, timeout=2)
        else:
            process.send_signal(signal.SIGTERM)
        process.wait(timeout=6)
    for log in logs:
        log.close()
    shutil.rmtree(runtime)
