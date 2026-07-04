"""Demo: 8 Kanalzuege mit vollstaendiger MIDI-Anbindung an Cubase.

Verbindet alle bisher gebauten Bausteine zu einer lauffaehigen App:

    DAW (Cubase)
      |  MIDI (TouchControl-Port)
      v
    MidiBackend.poll()          -- holt Bytes aus der thread-sicheren Queue
      |
      v
    McuDecoder.decode_many()    -- Bytes -> semantische Events
      |
      +-- HostConnectionQueryEvent -> McuEncoder.host_connection_reply() -> senden
      |
      +-- FaderEvent -> MixerState.apply_event()
                           |
                           v
                        ChannelState.update()
                           |
                           v
                        ChannelStripWidget._on_state_changed()  (Observer)
                           |
                           v
                        Slider / Label / Meter werden aktualisiert

Ausserdem: Benutzer zieht Fader in der UI -> ChannelStripWidget sendet
MCU-Pitch-Bend -> Cubase bewegt den Kanal-Fader.

Start (im Projektordner):
    .venv/bin/python scripts/mixer_demo.py

Voraussetzung: In Cubase Studio-Setup -> Mackie Control ->
MIDI-Eingang und -Ausgang: "TouchControl".
Beenden mit Fenster schliessen oder Strg+C.
"""

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window

from touchcontrol.controller import SurfaceController
from touchcontrol.midi import MidiBackend
from touchcontrol.model import MixerState
from touchcontrol.profile import get_profile
from touchcontrol.ui import ThemedAppMixin, build_root
from touchcontrol.ui.theme import DEFAULT_THEME

# Name des virtuellen Ports, den Cubase/Ableton als MCU-Ein-/Ausgang sieht.
PORT_NAME = "TouchControl"
# DAW-Profil: "cubase", "ableton" oder "generic"
DAW = "cubase"
# Geraete-ID: 0x14 = Mackie Control (Main).
DEVICE_ID = 0x14
# Wie oft pro Sekunde MIDI abholen.
POLL_HZ = 60

# Zielaufloesung des 10.1"-Touchscreens (Querformat).
Window.size = (1280, 800)


class MixerDemoApp(ThemedAppMixin, App):
    """Haupt-App: oeffnet den MIDI-Port und zeigt 8 Kanalzuege."""

    def _find_rtp_port(self, backend: MidiBackend,
                       timeout: float = 25.0) -> str | None:
        """Wartet auf den richtigen rtpmidid Inbound-Port.

        rtpmidid erstellt mehrere ALSA-Ports:
        - Erster FG-Port  = Pi->Mac (Outbound), erscheint sofort
        - Zweiter FG-Port = Mac->Pi (Inbound), erscheint erst wenn Mac verbindet

        Strategie: Nach dem ersten Port 5 s warten (damit Mac verbindet
        und der zweite Port erscheint), dann den LETZTEN nehmen.
        """
        import time
        SETTLE_S = 5.0   # Wartezeit nach erstem Fund
        deadline = time.monotonic() + timeout
        first_found: float | None = None
        rtp_ports: list[str] = []

        while time.monotonic() < deadline:
            ports = backend.available_inputs()
            rtp_ports = [
                p for p in ports
                if "rtpmidid" in p.lower() and "announcements" not in p.lower()
            ]

            if rtp_ports:
                if first_found is None:
                    first_found = time.monotonic()
                    print(
                        f"RTP-Port gefunden ({len(rtp_ports)}x), "
                        f"warte {SETTLE_S:.0f}s auf Inbound-Port ...",
                        flush=True,
                    )
                elif time.monotonic() - first_found >= SETTLE_S:
                    # Settle-Zeit abgelaufen → letzten Port nehmen
                    break
            else:
                first_found = None   # Ports verschwunden, neu starten
                if time.monotonic() > deadline - timeout + 1:
                    print(f"Warte auf RTP-MIDI Port (max {timeout:.0f} s) ...",
                          flush=True)

            time.sleep(1.0)

        if rtp_ports:
            chosen = rtp_ports[-1]
            print(f"Nehme Port: {chosen}  ({len(rtp_ports)} verfügbar)", flush=True)
            return chosen
        return None

    def build(self):
        self.set_theme(DEFAULT_THEME)
        self.load_style_settings()

        backend = MidiBackend()
        mixer   = MixerState()

        # RTP-MIDI auf dem Pi automatisch erkennen; wartet bis zu 20 s.
        # Auf dem Mac (kein rtpmidid) laeuft der Timeout durch und oeffnet
        # einen virtuellen Port – unveraendertes Verhalten fuer die Entwicklung.
        rtp_port = self._find_rtp_port(backend, timeout=20.0)
        if rtp_port:
            name = rtp_port.split(":")[1].split()[0] if ":" in rtp_port else rtp_port
            backend.open(input_name=name, output_name=name)
            print(f"RTP-MIDI Port '{name}' verbunden.", flush=True)
        else:
            backend.open_virtual(PORT_NAME)
            print(f"Virtueller Port '{PORT_NAME}' geoeffnet.", flush=True)

        self._surface = SurfaceController(
            backend=backend,
            profile=get_profile(DAW),
            mixer_state=mixer,
            device_id=DEVICE_ID,
        )

        # Profil an die App binden → ModernFader nutzt kalibrierte Kennlinie
        self.set_fader_profile(get_profile(DAW))

        # ui_scale berechnen und bei Fenstergroessenwechsel aktualisieren
        self.update_ui_scale()
        Window.bind(on_resize=lambda *_: self.update_ui_scale())

        Clock.schedule_interval(self._surface.poll, 1.0 / POLL_HZ)

        return build_root(
            mixer_state=mixer,
            backend=backend,
            encoder=self._surface._encoder,
        )

    def on_stop(self) -> None:
        self._surface.close()


if __name__ == "__main__":
    MixerDemoApp().run()
