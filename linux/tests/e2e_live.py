#!/usr/bin/env python3
"""Owned GTK4/GTK3 editors, real IME composition, no clipboard access.

All fixtures are created, used and normally closed in one invocation. Native
Wayland uses wtype; Xwayland uses XTest with its actual keymap, not wtype's
temporary virtual keymap. Restore the previous source and window in finally.
"""
import ctypes as C
import ctypes.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import signal

def interrupted(signum, frame):
    raise SystemExit(128 + signum)
signal.signal(signal.SIGTERM, interrupted)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from input_source_pro_linux import control

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
processes = []
before = control("status")
original = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))
report = {}


def windows():
    return json.loads(subprocess.check_output(["niri", "msg", "--json", "windows"]))


def focused():
    return json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))


def wait_for(predicate, timeout=4):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(.04)
    raise AssertionError("Timed out waiting for owned test fixture/state")


def start(gtk, backend):
    app = f"org.achmage.InputSourcePro.ProbeGtk{gtk}"
    env = dict(os.environ, GDK_BACKEND=backend)
    if gtk == 4:
        env.pop("GTK_IM_MODULE", None)
    else:
        env["GTK_IM_MODULE"] = "fcitx"
    path = out / f"gtk{gtk}-live.json"
    log = (out / f"gtk{gtk}-probe.log").open("w")
    p = subprocess.Popen([sys.executable, str(ROOT / "tests/ime_probe.py"), "--gtk", str(gtk),
                          "--output", str(path), "--id", app], env=env, stdin=subprocess.PIPE,
                         stdout=log, stderr=log)
    processes.append((p, log))
    win = wait_for(lambda: next((w for w in windows() if w.get("app_id") == app), None))
    return win, path


def focus(win, delay=.55):
    subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(win["id"])],
                   check=True, stdout=subprocess.DEVNULL)
    time.sleep(delay)
    assert focused()["id"] == win["id"], "Focus changed; refuse input"


def native_keys(win, *args):
    assert focused()["id"] == win["id"], "Refuse input outside owned probe"
    subprocess.run([os.environ.get("ISP_TEST_KEY_TOOL", "wtype"), *args], check=True)
    time.sleep(.12)


def xtest_typist(win):
    if os.environ.get("ISP_TEST_PHYSICAL_XDISPLAY"):
        def through_niri(text):
            assert focused()["id"] == win["id"], "Refuse input outside owned probe"
            subprocess.run([os.environ["ISP_TEST_KEY_TOOL"], text], check=True)
            time.sleep(.15)
        return through_niri
    X, T = C.CDLL(ctypes.util.find_library("X11")), C.CDLL(ctypes.util.find_library("Xtst"))
    X.XOpenDisplay.argtypes, X.XOpenDisplay.restype = [C.c_char_p], C.c_void_p
    X.XStringToKeysym.argtypes, X.XStringToKeysym.restype = [C.c_char_p], C.c_ulong
    X.XKeysymToKeycode.argtypes, X.XKeysymToKeycode.restype = [C.c_void_p, C.c_ulong], C.c_uint
    X.XFlush.argtypes = [C.c_void_p]
    T.XTestFakeKeyEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
    display = X.XOpenDisplay(None)
    assert display

    def type_text(text):
        for char in text:
            assert focused()["id"] == win["id"], "Refuse input outside owned probe"
            code = X.XKeysymToKeycode(display, X.XStringToKeysym(("space" if char == " " else char).encode()))
            assert code
            T.XTestFakeKeyEvent(display, code, 1, 0)
            T.XTestFakeKeyEvent(display, code, 0, 0)
            X.XFlush(display)
            time.sleep(.035)
        time.sleep(.15)
    return type_text


try:
    # XTest must run before wtype changes the seat's virtual keymap. Niri26.04
    # restores that map on physical events, which an isolated fixture lacks.
    b, file_b = start(3, "x11")
    control("ko")
    time.sleep(.5)
    focus(b)
    assert control("status")["actual"] == "ko"
    xkeys = xtest_typist(b)
    xkeys("gksrmf ")
    control("en")
    time.sleep(.5)
    xkeys("abc")
    control("ko")
    time.sleep(.5)
    control("recover")
    wait_for(lambda: not control("status")["recovering"])
    time.sleep(.5)
    report["recovery_focus_restored"] = focused()["id"] == b["id"]
    assert report["recovery_focus_restored"]
    xkeys("gksrmf ")
    report["gtk3_x11_text"] = json.loads(file_b.read_text())["text"]
    assert report["gtk3_x11_text"] == "한글 abc한글 "
    a, file_a = start(4, "wayland")
    focus(a)
    control("en")
    time.sleep(.5)
    count = control("status")["manual_requests"]
    native_keys(a, "-k", "Hangul")
    time.sleep(.55)
    state = control("status")
    report["compositor_hotkey_reached_daemon"] = state["manual_requests"] == count + 1
    report["native_toggle_source"] = state["actual"]
    assert state["actual"] == "ko"
    native_keys(a, "-d", "35", "gksrmf", "-k", "space")
    native_keys(a, "-k", "Hangul")
    time.sleep(.55)
    native_keys(a, "abc")
    report["gtk4_text"] = json.loads(file_a.read_text())["text"]
    assert report["gtk4_text"] == "한글 abc"
    rules = json.loads(json.dumps(before["config"]))
    rules["rules"][a["app_id"]] = "remember"
    rules["rules"][b["app_id"]] = "en"
    focus(a)
    control("ko")
    time.sleep(.5)
    control("configure", config=rules)
    focus(b)
    assert control("status")["actual"] == "en"
    focus(a)
    assert control("status")["actual"] == "ko"
    report["per_app_memory"] = True
    control("configure", config=before["config"])
    control("ko")
    for win in (b, a, b, a):
        focus(win, .045)
    time.sleep(.6)
    assert control("status")["actual"] == "ko"
    report["rapid_focus_latest_intent"] = True
    report["ok"] = True
finally:
    control("configure", config=before["config"])
    control(before["source"])
    for process, log in processes:
        if process.poll() is None:
            process.stdin.close()  # tested normal shutdown, not force kill
            process.wait(timeout=4)
        log.close()
    if original and any(w["id"] == original["id"] for w in windows()):
        subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(original["id"])],
                       check=False, stdout=subprocess.DEVNULL)
    (out / "live-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
