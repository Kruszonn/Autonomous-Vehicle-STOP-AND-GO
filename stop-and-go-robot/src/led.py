import logging
import os
import re
import threading
import time

log = logging.getLogger(__name__)

# (stan diody, czas w sekundach) - wzór powtarzany w pętli
PATTERNS = {
    "off":    [(0, 0.5)],                                   # przytrzymanie 3-8 s: "puść = tryb"
    "on":     [(1, 0.5)],                                   # jedzie
    "slow":   [(1, 0.5), (0, 0.5)],                         # rozbrojony
    "fast":   [(1, 0.125), (0, 0.125)],                     # STOP / awaria
    "double": [(1, 0.12), (0, 0.12), (1, 0.12), (0, 0.64)], # tryb ręczny
    "panic":  [(1, 0.05), (0, 0.05)],                       # przytrzymanie 8-10 s: zaraz wyłączenie
}


class StatusLed:
    """Zielona dioda ACT na płytce Raspberry Pi jako wskaźnik stanu robota."""

    def __init__(self):
        self.path = None
        self._orig_trigger = None
        self._pattern = "slow"
        self._lock = threading.Lock()
        self._running = False

        for name in ("ACT", "led0"):                # nazwa zależy od wersji jądra
            p = f"/sys/class/leds/{name}"
            if os.path.isdir(p):
                self.path = p
                break
        if self.path is None:
            log.warning("Nie znaleziono diody ACT - wskaźnik LED wyłączony")
            return

        try:
            with open(f"{self.path}/trigger") as f:
                m = re.search(r"\[(.+?)\]", f.read())
                self._orig_trigger = m.group(1) if m else "mmc0"
            self._write_file("trigger", "none")       # przejmujemy diodę od systemu
        except OSError as e:
            log.warning("Brak dostępu do diody ACT (%s) - dodaj regułę udev "
                        "99-robot-led.rules; robot działa dalej bez LED", e)
            self.path = None
            return

        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _write_file(self, name, value):
        with open(f"{self.path}/{name}", "w") as f:
            f.write(value)

    def set(self, pattern):
        with self._lock:
            self._pattern = pattern

    def _current(self):
        with self._lock:
            return self._pattern

    def _loop(self):
        while self._running:
            pat = self._current()
            for level, duration in PATTERNS.get(pat, PATTERNS["slow"]):
                try:
                    self._write_file("brightness", "1" if level else "0")
                except OSError:
                    pass
                end = time.monotonic() + duration
                while time.monotonic() < end and self._running:
                    time.sleep(0.02)
                    if self._current() != pat:      # nowy wzór - przerwij od razu
                        break
                if self._current() != pat or not self._running:
                    break

    def close(self):
        if self.path is None:
            return
        self._running = False
        self._thread.join(timeout=0.5)
        try:
            self._write_file("trigger", self._orig_trigger or "mmc0")   # oddaj diodę systemowi
        except OSError:
            pass
