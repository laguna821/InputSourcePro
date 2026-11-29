#!/usr/bin/env python3
"""Isolated blank editor; writes only text deliberately entered into this test.

Never reads another window, clipboard, terminal content or a document.
"""
import argparse
import json
from pathlib import Path
import sys
import gi

parser = argparse.ArgumentParser()
parser.add_argument("--gtk", choices=("3", "4"), default="4")
parser.add_argument("--output", required=True)
parser.add_argument("--id", default="org.achmage.InputSourcePro.ProbeGtk4")
args = parser.parse_args()
gi.require_version("Gtk", args.gtk + ".0")
from gi.repository import Gtk, Gio, GLib, Gdk
GLib.set_prgname(args.id)
if args.gtk == "3":
    Gdk.set_program_class(args.id)


def activate(app):
    win = Gtk.ApplicationWindow(application=app)
    win.set_title("Input Source Pro — isolated IME test")
    win.set_default_size(420, 120)
    entry = Gtk.Entry()
    entry.set_placeholder_text("자동 검증 전용 빈 입력란")
    if args.gtk == "4":
        win.set_child(entry)
        win.present()
    else:
        win.add(entry)
        win.show_all()
    entry.grab_focus()

    def changed(widget):
        Path(args.output).write_text(json.dumps({"text": entry.get_text()}, ensure_ascii=False))
    entry.connect("changed", changed)
    Path(args.output).write_text('{"text": ""}')

    def stdin_ready(fd, condition):
        # The managed runner's normal shutdown is stdin EOF.
        if not sys.stdin.buffer.read(1):
            app.quit()
            return False
        return True
    GLib.io_add_watch(sys.stdin.fileno(), GLib.IO_IN | GLib.IO_HUP, stdin_ready)


app = Gtk.Application(application_id=args.id, flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", activate)
app.run([sys.argv[0]])
