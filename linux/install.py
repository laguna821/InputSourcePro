#!/usr/bin/env python3
"""Local installation with exact backups and an ownership-checked rollback."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

SOURCE = Path(__file__).resolve().parent
HOME = Path.home()
DEST = HOME / ".local/share/input-source-pro-linux"
BIN = HOME / ".local/bin/input-source-pro"
SERVICE = HOME / ".config/systemd/user/input-source-pro-linux.service"
DESKTOP = HOME / ".local/share/applications/input-source-pro-linux.desktop"
CONFIG = HOME / ".config/input-source-pro-linux/config.json"
ACTIVE = HOME / ".config/macshell-niri/niri/config.kdl"
BINDINGS = ACTIVE.parent / "input-source-pro-linux.kdl"
STATE = HOME / ".local/state/input-source-pro-linux"


def run(*args):
    return subprocess.run(args, check=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def backup(paths):
    root = STATE / "backups" / time.strftime("%Y%m%d-%H%M%S")
    root.mkdir(mode=0o700, parents=True)
    records = []
    for i, path in enumerate(paths):
        record = {"path": str(path), "existed": path.exists()}
        if path.exists():
            copy = root / str(i)
            shutil.copy2(path, copy)
            record["backup"] = str(copy)
        records.append(record)
    return root, records


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".isp-tmp")
    tmp.write_text(text)
    tmp.chmod(mode)
    os.replace(tmp, path)


def install():
    if (STATE / "installation.json").exists() and SERVICE.exists() and BIN.exists():
        return update()
    if not ACTIVE.exists():
        raise SystemExit("활성 MacShell Niri 설정 경로를 확인해 주세요.")
    paths = [ACTIVE, BINDINGS, BIN, SERVICE, DESKTOP, CONFIG]
    root, records = backup(paths)
    DEST.mkdir(parents=True, exist_ok=True)
    for name in ("src", "assets"):
        shutil.copytree(SOURCE / name, DEST / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(SOURCE.parent / "LICENSE", DEST / "LICENSE")
    for name in ("README.md", "UPSTREAM.json"):
        if (SOURCE / name).exists():
            shutil.copy2(SOURCE / name, DEST / name)
    write(BIN, f'#!/bin/sh\nexec /usr/bin/python3 "{DEST}/src/input_source_pro_linux.py" "$@"\n', 0o755)
    if not CONFIG.exists():
        write(CONFIG, json.dumps({"schema_version": 1, "default_mode": "global", "rules": {}}, indent=2) + "\n", 0o600)
    bindings = '''// Input Source Pro Linux: this include is managed by linux/install.py.
binds {
    Hangul repeat=false allow-inhibiting=false hotkey-overlay-title="한/영 전환" {
        spawn "/home/achamge/.local/bin/input-source-pro" "toggle";
    }
    Ctrl+Space repeat=false allow-inhibiting=false hotkey-overlay-title="한/영 전환 (보조)" {
        spawn "/home/achamge/.local/bin/input-source-pro" "toggle";
    }
    Mod+Hangul repeat=false allow-inhibiting=false hotkey-overlay-title="한영 입력 연결 복구" {
        spawn "/home/achamge/.local/bin/input-source-pro" "recover";
    }
}
window-rule {
    match app-id=r#"^org\\.achmage\\.InputSourcePro$"# title="^__ISP_RECOVERY__$"
    open-floating true
    default-column-width { fixed 12; }
    default-window-height { fixed 12; }
    default-floating-position x=8 y=8 relative-to="bottom-right"
    border { off; }
    focus-ring { off; }
    shadow { off; }
    opacity 0.01
}
window-rule {
    match app-id=r#"^org\\.achmage\\.InputSourcePro$"# title="^입력 전환 도우미$"
    open-floating true
    default-column-width { fixed 540; }
    default-window-height { fixed 550; }
}
'''.replace("/home/achamge/.local/bin/input-source-pro", str(BIN))
    # Validate against the real profile BEFORE activating any keyboard changes.
    candidate = root / "bindings.kdl"
    candidate.write_text(bindings)
    validate = root / "validate.kdl"
    validate.write_text(f'include "{ACTIVE}"\ninclude "{candidate}"\n')
    run("niri", "validate", "--config", str(validate))
    write(BINDINGS, bindings)
    write(SERVICE, f'''[Unit]
Description=Input Source Pro Linux (Niri and Fcitx5)
PartOf=graphical-session.target
After=graphical-session.target

[Service]
Type=notify
NotifyAccess=main
TimeoutStartSec=10
ExecStart=/usr/bin/python3 {DEST}/src/input_source_pro_linux.py daemon
Environment=GDK_BACKEND=wayland
Environment=GTK_IM_MODULE=fcitx
Restart=on-failure
RestartSec=2
Slice=app.slice

[Install]
WantedBy=graphical-session.target
''')
    write(DESKTOP, f'''[Desktop Entry]
Type=Application
Name=Input Source Pro Linux
Name[ko]=입력 전환 도우미
Comment=한영 전환과 앱별 입력 상태 관리
Exec={BIN} show
Icon={DEST}/assets/ko.svg
Terminal=false
Categories=Utility;Accessibility;
StartupWMClass=org.achmage.InputSourcePro
''')
    run("systemctl", "--user", "daemon-reload")
    run("systemctl", "--user", "enable", "--now", SERVICE.name)
    time.sleep(0.5)
    run(str(BIN), "status", "--json")
    text = ACTIVE.read_text()
    include = 'include "./input-source-pro-linux.kdl"'
    if include not in text:
        write(ACTIVE, text.rstrip() + "\n\n" + include + "\n")
    run("niri", "validate", "--config", str(ACTIVE))
    run("niri", "msg", "action", "load-config-file", "--path", str(ACTIVE))
    for record in records:
        record["installed_sha256"] = digest(Path(record["path"]))
    manifest = {"backup_dir": str(root), "files": records, "installed_at": time.time()}
    write(root / "manifest.json", json.dumps(manifest, indent=2), 0o600)
    write(STATE / "installation.json", json.dumps(manifest, indent=2), 0o600)
    print("Installed. Rollback manifest:", root / "manifest.json")


def rollback():
    manifest = json.loads((STATE / "installation.json").read_text())
    records = manifest["files"]
    # Never overwrite settings the user edited after this installation.
    conflicts = [r["path"] for r in records if Path(r["path"]) != CONFIG
                 and digest(Path(r["path"])) != r["installed_sha256"]]
    if conflicts:
        raise SystemExit("설치 후 변경된 파일이 있어 자동 복원을 멈춥니다: " + ", ".join(conflicts))
    run("systemctl", "--user", "disable", "--now", SERVICE.name)
    for record in reversed(records):
        path = Path(record["path"])
        if path == CONFIG:
            print("Preserved preferences:", path)
            continue
        if record["existed"]:
            shutil.copy2(record["backup"], path)
        else:
            path.unlink(missing_ok=True)
    run("systemctl", "--user", "daemon-reload")
    run("niri", "validate", "--config", str(ACTIVE))
    run("niri", "msg", "action", "load-config-file", "--path", str(ACTIVE))
    print("Previous configuration restored. Backups and application files retained.")


def update():
    if not SERVICE.exists() or not BIN.exists():
        return install()
    for name in ("src", "assets"):
        shutil.copytree(SOURCE / name, DEST / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("README.md", "UPSTREAM.json"):
        if (SOURCE / name).exists():
            shutil.copy2(SOURCE / name, DEST / name)
    shutil.copy2(SOURCE.parent / "LICENSE", DEST / "LICENSE")
    text = SERVICE.read_text()
    if "Type=simple" in text:
        text = text.replace("Type=simple", "Type=notify\nNotifyAccess=main\nTimeoutStartSec=10", 1)
        write(SERVICE, text)
        run("systemctl", "--user", "daemon-reload")
        manifest = json.loads((STATE / "installation.json").read_text())
        for record in manifest["files"]:
            if record["path"] == str(SERVICE):
                record["installed_sha256"] = digest(SERVICE)
        write(STATE / "installation.json", json.dumps(manifest, indent=2), 0o600)
        write(Path(manifest["backup_dir"]) / "manifest.json", json.dumps(manifest, indent=2), 0o600)
    run("systemctl", "--user", "restart", SERVICE.name)
    print("Application updated; preferences, original backups and Niri bindings preserved.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    rollback() if args.rollback else update() if args.update else install()
