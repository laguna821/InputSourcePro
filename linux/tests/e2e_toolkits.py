#!/usr/bin/env python3
"""Qt6, Electron and terminal text entry in owned blank fixtures only."""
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

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
original = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))
before = control("status")
report = {}; process = None; logfile = None; owned_window = None


def windows():
    return json.loads(subprocess.check_output(["niri", "msg", "--json", "windows"]))


def wait_window(pid):
    for _ in range(80):
        found = next((w for w in windows() if w.get("pid") == pid or w.get("title") == "Input Source Pro Electron input test"), None)
        if found:
            return found
        time.sleep(.05)
    raise AssertionError("Owned test window did not open")


def type_keys(*args):
    now = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))
    assert now["id"] == owned_window["id"], "Refuse input outside owned probe; focused=" + str((now["id"], now["app_id"]))
    subprocess.run([os.environ.get("ISP_TEST_KEY_TOOL", "wtype"), *args], check=True)
    time.sleep(.15)


def begin(command, env, log):
    global process, logfile, owned_window
    logfile = log.open("w")
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=logfile, stderr=logfile, env=env)
    owned_window = wait_window(process.pid)
    subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(owned_window["id"])],
                   check=True, stdout=subprocess.DEVNULL)
    time.sleep(.6)


def close():
    global process, logfile, owned_window
    if process and process.poll() is None:
        # GUI close is a normal close request to this exact newly-created window.
        if owned_window and any(w["id"] == owned_window["id"] for w in windows()):
            subprocess.run(["niri", "msg", "action", "close-window", "--id", str(owned_window["id"])],
                           check=False, stdout=subprocess.DEVNULL)
        process.stdin.close()
        process.wait(timeout=5)
    if logfile:
        logfile.close()
    process = logfile = owned_window = None


def compose():
    control("ko"); time.sleep(.5)
    type_keys("-d", "35", "gksrmf", "-k", "space")
    control("en"); time.sleep(.5)
    type_keys("abc")


try:
    env = dict(os.environ, QT_QPA_PLATFORM="wayland", QT_LOGGING_RULES="qml.debug=true;qml.warning=true", QT_FORCE_STDERR_LOGGING="1")
    if os.environ.get("ISP_TEST_QT_IM_MODULE"):
        env["QT_IM_MODULE"] = os.environ["ISP_TEST_QT_IM_MODULE"]
    else:
        env.pop("QT_IM_MODULE", None)
    log = out / "qt6.log"
    begin(["qml6", str(ROOT / "tests/probe.qml")], env, log)
    compose()
    lines = log.read_text().splitlines()
    text = json.loads(next(l.split("ISP_TEXT:", 1)[1] for l in reversed(lines) if "ISP_TEXT:" in l))
    report["qt6_wayland"] = text
    assert text == "한글 abc", text
    close()
    env = dict(os.environ, ISP_TEST_USER_DATA=str(out / "electron-profile"), ISP_TEST_OUTPUT=str(out / "electron-text.json"))
    flags = ["--ozone-platform=" + os.environ.get("ISP_TEST_ELECTRON_BACKEND", "wayland"),
             "--enable-wayland-ime", "--wayland-text-input-version=3"]
    if os.environ.get("ISP_TEST_ELECTRON_FEATURES"):
        flags.append("--enable-features=" + os.environ["ISP_TEST_ELECTRON_FEATURES"])
    begin(["electron43", str(ROOT / "tests/electron_probe.cjs"), *flags], env, out / "electron.log")
    compose()
    text = json.loads((out / "electron-text.json").read_text())["text"]
    report["electron43_wayland"] = text
    assert text == "한글 abc", text
    close()
    program = "import pathlib,sys,json; a=input(); b=input(); pathlib.Path(sys.argv[1]).write_text(json.dumps([a,b],ensure_ascii=False))"
    begin(["alacritty", "--class", "org.achmage.InputSourcePro.ProbeTerminal", "--title", "Input Source Pro terminal input test",
           "-e", sys.executable, "-c", program, str(out / "terminal-text.json")], dict(os.environ), out / "terminal.log")
    control("ko"); time.sleep(.5)
    type_keys("-d", "35", "gksrmf", "-k", "Return")
    control("en"); time.sleep(.5)
    type_keys("abc", "-k", "Return")
    process.wait(timeout=4)
    text = json.loads((out / "terminal-text.json").read_text())
    report["alacritty_wayland"] = text
    assert text == ["한글", "abc"], text
    close()
    report["ok"] = True
finally:
    close()
    control(before["source"])
    if original and any(w["id"] == original["id"] for w in windows()):
        subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(original["id"])],
                       check=False, stdout=subprocess.DEVNULL)
    (out / "toolkits-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
