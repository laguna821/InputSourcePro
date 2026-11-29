#!/usr/bin/env python3
"""A fresh, isolated Wine Notepad document; never uses KakaoTalk's prefix."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from input_source_pro_linux import control

directory = Path(sys.argv[1]).resolve(); directory.mkdir(parents=True, exist_ok=True)
prefix = directory / "prefix"
home = directory / "home"; home.mkdir(exist_ok=True)
env = dict(os.environ, WINEPREFIX=str(prefix), WINEARCH="win64", HOME=str(home),
           LC_ALL="ko_KR.UTF-8", XMODIFIERS="@im=fcitx", WINEDEBUG="-all",
           WINEDLLOVERRIDES="winemenubuilder.exe,mscoree,mshtml=")
log = (directory / "wine.log").open("w")
process = None
window = None
report = {}


def windows():
    return json.loads(subprocess.check_output(["niri", "msg", "--json", "windows"]))


def keys(*args):
    now = json.loads(subprocess.check_output(["niri", "msg", "--json", "focused-window"]))
    assert now and now["id"] == window["id"], "Refuse input outside owned Notepad"
    subprocess.run([os.environ["ISP_TEST_KEY_TOOL"], *args], check=True)
    time.sleep(.15)


try:
    subprocess.run(["wineboot", "--init"], env=env, cwd=directory, stdout=log, stderr=log, check=True)
    document = prefix / "drive_c/isp-probe.txt"
    document.write_text("\ufeff", encoding="utf-8")
    before = {w["id"] for w in windows()}
    process = subprocess.Popen(["wine", "notepad.exe", r"C:\isp-probe.txt"], env=env, cwd=directory, stdout=log, stderr=log)
    for _ in range(160):
        window = next((w for w in windows() if w["id"] not in before and "notepad" in (w.get("app_id") or "").lower()), None)
        if window:
            break
        time.sleep(.05)
    assert window, "Owned Notepad did not open"
    subprocess.run(["niri", "msg", "action", "focus-window", "--id", str(window["id"])], check=True, stdout=subprocess.DEVNULL)
    time.sleep(.6)
    control("en"); time.sleep(.4)
    count = control("status")["manual_requests"]
    keys("-k", "Hangul"); time.sleep(.5)
    report["global_key_reached_daemon"] = control("status")["manual_requests"] == count + 1
    assert report["global_key_reached_daemon"]
    keys("-d", "35", "gksrmf", "-k", "space")
    keys("-k", "Hangul"); time.sleep(.5)
    keys("abc")
    control("ko"); time.sleep(.4)
    control("recover"); time.sleep(.7)
    keys("-d", "35", "gksrmf", "-k", "space")
    control("en"); time.sleep(.4)
    keys("-M", "ctrl", "s", "-m", "ctrl")
    time.sleep(.5)
    raw = document.read_bytes()
    text = raw.decode("utf-16") if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else raw.decode("utf-8-sig")
    report["text"] = text
    report["ok"] = text == "한글 abc한글 "
    assert report["ok"], repr(text)
finally:
    if window and any(w["id"] == window["id"] for w in windows()):
        subprocess.run(["niri", "msg", "action", "close-window", "--id", str(window["id"])], check=False, stdout=subprocess.DEVNULL)
    if process and process.poll() is None:
        process.wait(timeout=5)
    if prefix.exists():
        subprocess.run(["wineboot", "--end-session", "--shutdown"], env=env, cwd=directory, stdout=log, stderr=log, check=False)
    log.close()
    (directory / "wine-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
