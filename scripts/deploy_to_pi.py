"""
scripts/deploy_to_pi.py – TouchControl auf Raspberry Pi ausrollen
==================================================================

Überträgt das Projektverzeichnis per SFTP (kein GitHub nötig),
installiert alle System-Abhängigkeiten (inklusive Option B: rtpmidid)
und richtet eine virtuelle Python-Umgebung ein.

Voraussetzungen (Mac):
    pip install paramiko          # falls nicht vorhanden

Umgebungsvariablen:
    SSH_USERNAME   Benutzername auf dem Pi  (Standard: "pi")
    SSH_PASSWORD   SSH-Passwort des Benutzers

Aufruf:
    python scripts/deploy_to_pi.py <IP-DES-PI> [--service] [--setup]

Optionen:
    --service      Richtet den systemd-Autostart-Dienst ein
    --setup        Erzwingt das vollständige System- und Kivy-Setup (standardmäßig
                   übersprungen, wenn .venv auf dem Pi bereits existiert)

Beispiel:
    SSH_USERNAME=pi SSH_PASSWORD=geheim python scripts/deploy_to_pi.py 192.168.1.42
"""

from __future__ import annotations

import io
import os
import sys
import tarfile
from pathlib import Path

import paramiko

# Verzeichnisse und Dateimuster, die NICHT übertragen werden
EXCLUDE: set[str] = {
    ".venv", ".git", "__pycache__", ".pytest_cache",
    "htmlcov", ".coverage", "test-results.xml", ".DS_Store",
}

REPO_ROOT   = Path(__file__).resolve().parent.parent
REMOTE_DIR  = "~/TouchHUI"


# ──────────────────────────────────────────── SSH-Verbindung


def get_credentials() -> tuple[str, str]:
    username = os.getenv("SSH_USERNAME", "pi")
    password = os.getenv("SSH_PASSWORD", "")
    if not password:
        raise ValueError(
            "SSH_PASSWORD muss als Umgebungsvariable gesetzt sein.\n"
            "  export SSH_PASSWORD=<dein-passwort>"
        )
    return username, password


def connect(hostname: str, username: str, password: str) -> paramiko.SSHClient:
    print(f"[INFO] Verbinde mit {username}@{hostname} …")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(hostname, username=username, password=password)
    print("[INFO] Verbindung hergestellt.")
    return ssh


def run(ssh: paramiko.SSHClient, cmd: str, password: str = "") -> None:
    print(f"[CMD]  {cmd}")
    stdin, stdout, stderr = ssh.exec_command(cmd)
    if password and "sudo -S" in cmd:
        stdin.write(password + "\n")
        stdin.flush()
    for line in iter(stdout.readline, ""):
        print(f"  {line}", end="")
    for line in iter(stderr.readline, ""):
        print(f"  [ERR] {line}", end="")
    stdout.channel.recv_exit_status()


# ──────────────────────────────────────────── Tarball erstellen


def _should_exclude(path: Path) -> bool:
    return any(part in EXCLUDE for part in path.parts)


def build_tarball() -> bytes:
    """Packt das Projektverzeichnis (ohne EXCLUDE) in einen In-Memory-Tarball."""
    print("[INFO] Erstelle Archiv …")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for item in sorted(REPO_ROOT.rglob("*")):
            rel = item.relative_to(REPO_ROOT)
            if _should_exclude(rel):
                continue
            tar.add(item, arcname=str(rel))
    size_kb = buf.tell() // 1024
    print(f"[INFO] Archiv: {size_kb} KB")
    buf.seek(0)
    return buf.read()


# ──────────────────────────────────────────── Übertragen & einrichten


def upload(ssh: paramiko.SSHClient, data: bytes) -> None:
    remote_tar = "/tmp/touchcontrol_deploy.tar.gz"
    print(f"[INFO] Übertrage {len(data)//1024} KB nach {remote_tar} …")
    sftp = ssh.open_sftp()
    sftp.putfo(io.BytesIO(data), remote_tar)
    sftp.close()
    print("[INFO] Übertragung abgeschlossen.")

    print("[INFO] Entpacke auf Pi …")
    run(ssh, f"mkdir -p {REMOTE_DIR}")
    run(ssh, f"tar -xzf {remote_tar} -C {REMOTE_DIR}")
    run(ssh, f"rm {remote_tar}")


def check_and_patch_rtpmidid(ssh: paramiko.SSHClient, password: str) -> None:
    # Prüfen, ob rtpmidid installiert und gepatcht ist
    print("[INFO] Prüfe, ob rtpmidid installiert und gepatcht ist …")
    _, stdout, _ = ssh.exec_command("which rtpmidid")
    has_rtpmidid = bool(stdout.read().decode().strip())

    is_patched = False
    if has_rtpmidid:
        # Prüfen, ob die Log-Meldung für einen fehlgeschlagenen Journal-Parse im Binary vorhanden ist
        _, stdout, _ = ssh.exec_command("strings /usr/local/bin/rtpmidid 2>/dev/null | grep -q 'Failed to parse journal' && echo 'patched'")
        is_patched = stdout.read().decode().strip() == "patched"

    if not has_rtpmidid or not is_patched:
        if not has_rtpmidid:
            print("[INFO] rtpmidid ist nicht installiert. Installiere Option B (rtpmidid) mit Journal-Patch …")
        else:
            print("[INFO] rtpmidid ist installiert, aber nicht gepatcht. Kompiliere und installiere gepatchte Version …")

        run(ssh, "rm -rf /tmp/rtpmidid && git clone --depth=1 https://github.com/davidmoreno/rtpmidid.git /tmp/rtpmidid")

        # Patch-Skript hochladen und ausführen
        patch_script = r"""import re
path = '/tmp/rtpmidid/lib/rtppeer.cpp'
with open(path, 'r') as f:
    content = f.read()
pattern = r"void rtppeer_t::parse_journal\(io_bytes_reader\s*&\s*journal_data\)\s*\{.*?\n\}"
new_code = '''void rtppeer_t::parse_journal(io_bytes_reader &journal_data) {
  try {
    journal_data.read_uint8();
    uint16_t seqnum = journal_data.read_uint16();
    send_feedback(seqnum);
  } catch (const std::exception &e) {
    WARNING("Failed to parse journal: {}", e.what());
  }
}'''
new_content, count = re.subn(pattern, new_code, content, flags=re.DOTALL)
if count > 0:
    with open(path, 'w') as f:
        f.write(new_content)
    print("PATCH_SUCCESS")
else:
    print("PATCH_ERROR")
"""
        sftp = ssh.open_sftp()
        sftp.putfo(io.BytesIO(patch_script.encode("utf-8")), "/tmp/patch_rtpmidid.py")
        sftp.close()

        print("[INFO] Wende Journal-Patch an …")
        run(ssh, "python3 /tmp/patch_rtpmidid.py")
        run(ssh, "rm /tmp/patch_rtpmidid.py")

        run(ssh, "cd /tmp/rtpmidid && mkdir -p build && cd build && cmake .. && make -j$(nproc)")

        # Kopiere das kompilierte Binary manuell nach /usr/local/bin
        run(ssh, "sudo -S systemctl stop rtpmidid 2>/dev/null || true", password)
        run(ssh, "sudo -S cp /tmp/rtpmidid/build/src/rtpmidid /usr/local/bin/rtpmidid", password)
        run(ssh, "sudo -S chmod +x /usr/local/bin/rtpmidid", password)

        if not has_rtpmidid:
            # Erstelle eine eigene systemd-Service-Datei für rtpmidid
            rtpmidid_service = """[Unit]
Description=RTP MIDI Daemon
After=network.target avahi-daemon.service
Wants=avahi-daemon.service

[Service]
ExecStart=/usr/local/bin/rtpmidid --port 5004
Restart=always
RestartSec=5
User=root
RuntimeDirectory=rtpmidid

[Install]
WantedBy=multi-user.target
"""
            sftp = ssh.open_sftp()
            sftp.putfo(io.BytesIO(rtpmidid_service.encode("utf-8")), "/tmp/rtpmidid.service")
            sftp.close()

            run(ssh, "sudo -S mv /tmp/rtpmidid.service /etc/systemd/system/rtpmidid.service", password)
            run(ssh, "sudo -S bash -c \"systemctl daemon-reload && systemctl enable rtpmidid && systemctl restart rtpmidid\"", password)
            print("[INFO] rtpmidid erfolgreich installiert und gestartet.")
        else:
            run(ssh, "sudo -S systemctl restart rtpmidid", password)
            print("[INFO] rtpmidid erfolgreich gepatcht und neu gestartet.")
    else:
        print("[INFO] rtpmidid ist bereits installiert und gepatcht.")


def setup(ssh: paramiko.SSHClient, password: str) -> None:
    print("[INFO] Installiere System-Build-Abhängigkeiten für Kivy und RTP-MIDI …")
    # Benutze sudo -S bash -c, um das Passwort über stdin zu übergeben
    run(ssh, (
        f"sudo -S bash -c \"apt-get update && apt-get install -y "
        f"libsdl2-dev libsdl2-image-dev libsdl2-mixer-dev libsdl2-ttf-dev "
        f"libmtdev-dev libjpeg-dev pkg-config libgl1-mesa-dev libgles2-mesa-dev "
        f"libasound2-dev cmake libavahi-client-dev libfmt-dev git build-essential python3-dev\""
    ), password)

    # rtpmidid prüfen und patchen/installieren
    check_and_patch_rtpmidid(ssh, password)

    print("[INFO] Richte Python-Umgebung ein …")
    run(ssh, f"cd {REMOTE_DIR} && rm -rf .venv && python3 -m venv .venv")
    # pip upgraden: ältere Versionen unterstützen pyproject.toml nicht vollständig
    run(ssh, f"cd {REMOTE_DIR} && .venv/bin/pip install --quiet --upgrade pip")
    # Kivy 2.3+ aus PyPI
    print("[INFO] Installiere Kivy (kann 5-10 min dauern) …")
    run(ssh, f"cd {REMOTE_DIR} && .venv/bin/pip install --quiet 'kivy[base]'")
    # Projekt installieren (bezieht python-rtmidi mit ein)
    print("[INFO] Installiere Projekt-Abhängigkeiten …")
    run(ssh, f"cd {REMOTE_DIR} && .venv/bin/pip install --quiet .")
    print("[INFO] Python-Umgebung fertig.")

    print("[INFO] Richte Kivy-Konfiguration ein …")
    kivy_cfg = r"""
mkdir -p ~/.kivy
cat > ~/.kivy/config.ini << 'EOF'
[kivy]
keyboard_mode = system

[graphics]
fullscreen = 1

[input]
mouse = mouse
%(name)s = probesysfs,provider=mtdev
EOF
"""
    run(ssh, kivy_cfg.strip())
    print("[INFO] Kivy-Konfiguration fertig.")

    print("[INFO] Füge Benutzer zur Gruppe 'video' hinzu (für vcgencmd) …")
    run(ssh, "sudo -S usermod -aG video $USER 2>/dev/null || true", password)


def print_next_steps(hostname: str) -> None:
    print()
    print("=" * 56)
    print("  Deployment abgeschlossen!")
    print()
    print("  App starten:")
    print(f"    ssh pi@{hostname}")
    print(f"    cd TouchHUI")
    print(f"    PYTHONPATH=src .venv/bin/python scripts/mixer_demo.py")
    print()
    print("  Autostart einrichten (optional):")
    print(f"    python scripts/deploy_to_pi.py {hostname} --service")
    print("=" * 56)


def restart_app(ssh: paramiko.SSHClient, password: str) -> None:
    """Startet den touchcontrol-Service neu, falls er installiert ist."""
    print("[INFO] Starte App neu …")
    _, stdout, _ = ssh.exec_command("systemctl is-active touchcontrol 2>/dev/null")
    status = stdout.read().decode().strip()
    if status in ("active", "activating", "inactive", "failed"):
        run(ssh, "sudo -S systemctl restart touchcontrol", password)
        print("[INFO] Service neu gestartet.")
    else:
        print("[INFO] touchcontrol-Service nicht installiert – kein Neustart.")


def install_service(ssh: paramiko.SSHClient, username: str, password: str) -> None:
    service = f"""[Unit]
Description=TouchControl Mixer Service
After=network.target rtpmidid.service

[Service]
User={username}
WorkingDirectory=/home/{username}/TouchHUI
Environment=PYTHONPATH=src
Environment=PYTHONUNBUFFERED=1
Environment=SDL_VIDEODRIVER=kmsdrm
Environment=SDL_AUDIODRIVER=dummy
ExecStart=/home/{username}/TouchHUI/.venv/bin/python scripts/mixer_demo.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
"""
    print("[INFO] Installiere systemd-Service …")
    # Per SFTP als temporäre Datei hochladen und dann mit sudo verschieben
    sftp = ssh.open_sftp()
    sftp.putfo(io.BytesIO(service.encode("utf-8")), "/tmp/touchcontrol.service")
    sftp.close()

    run(ssh, "sudo -S mv /tmp/touchcontrol.service /etc/systemd/system/touchcontrol.service", password)
    run(ssh, "sudo -S bash -c \"systemctl daemon-reload && systemctl enable touchcontrol && systemctl restart touchcontrol\"", password)
    print("[INFO] Service 'touchcontrol' läuft.")


# ──────────────────────────────────────────── Einstiegspunkt


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Aufruf: python scripts/deploy_to_pi.py <IP> [--service] [--setup]")
        sys.exit(1)

    hostname   = sys.argv[1]
    with_svc   = "--service" in sys.argv
    run_setup  = "--setup" in sys.argv

    username, password = get_credentials()

    try:
        ssh  = connect(hostname, username, password)
        data = build_tarball()
        upload(ssh, data)

        # Prüfen, ob die virtuelle Umgebung bereits existiert
        _, stdout, _ = ssh.exec_command(f"[ -d {REMOTE_DIR}/.venv ] && echo 'exists'")
        venv_exists = stdout.read().decode().strip() == "exists"

        if run_setup or not venv_exists:
            setup(ssh, password)
        else:
            print("[INFO] .venv existiert bereits. Überspringe System-Setup und Kivy-Installation.")
            # Unkonditionell prüfen/patchen von rtpmidid, falls normaler Code-Deploy
            check_and_patch_rtpmidid(ssh, password)
            print("[INFO] Installiere aktualisierten Projekt-Code …")
            # Nur Projekt installieren (geht in wenigen Sekunden)
            run(ssh, f"cd {REMOTE_DIR} && .venv/bin/pip install --quiet .")

        if with_svc:
            install_service(ssh, username, password)  # beinhaltet bereits einen Neustart
        else:
            restart_app(ssh, password)
        print_next_steps(hostname)
    except Exception as exc:
        print(f"[FEHLER] {exc}")
        sys.exit(1)
    finally:
        if "ssh" in locals():
            ssh.close()
