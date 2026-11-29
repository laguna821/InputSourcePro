#!/usr/bin/env python3
"""Render only this application's preferences; no screen or clipboard read."""
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from input_source_pro_linux import Daemon


class IndicatorStub:
    def __getattr__(self, name):
        return lambda *args: None


daemon = Daemon()
daemon.app.register(None)
daemon.indicator = IndicatorStub()
windows = json.loads(subprocess.check_output(["niri", "msg", "--json", "windows"]))
daemon.windows = {w["id"]: w.get("app_id") or "" for w in windows}
daemon.show_panel(present=False)
content = daemon.panel.get_child()
daemon.panel.remove(content)
daemon.panel.destroy()
offscreen = daemon.Gtk.OffscreenWindow()
offscreen.set_border_width(22)
offscreen.set_default_size(540, 510)
offscreen.add(content)
offscreen.show_all()


def capture():
    offscreen.get_pixbuf().savev(sys.argv[1], "png", [], [])
    offscreen.destroy()
    daemon.Gtk.main_quit()
    return False


daemon.GLib.timeout_add(250, capture)
daemon.Gtk.main()
