#!/usr/bin/env python3
"""Run Niri on an owned Xvfb display so it retains genuine keyboard focus.

The live compositor, Fcitx daemon, and user's focus are never modified.
"""
import os
from pathlib import Path
import select
import signal
import subprocess
import sys

directory = Path(sys.argv[1]).resolve()
directory.mkdir(parents=True, exist_ok=True)
read_fd, write_fd = os.pipe()
log = (directory / "xvfb.log").open("w")
server = subprocess.Popen([sys.argv[2], "-displayfd", str(write_fd), "-screen", "0", "1280x800x24",
                           "-nolisten", "tcp", "-ac"], pass_fds=(write_fd,), stdout=log, stderr=log)
os.close(write_fd)
try:
    assert select.select([read_fd], [], [], 5)[0], "Xvfb did not start"
    number = os.read(read_fd, 30).decode().strip(); assert number.isdigit()
    env = dict(os.environ, ISP_HEADLESS_DISPLAY=":" + number, ISP_TEST_PHYSICAL_XDISPLAY=":" + number)
    result = subprocess.call(["dbus-run-session", "--", sys.executable,
                              str(Path(__file__).with_name("nested_session.py")), str(directory / "session")], env=env)
finally:
    os.close(read_fd)
    server.send_signal(signal.SIGTERM)
    server.wait(timeout=5)
    log.close()
raise SystemExit(result)
