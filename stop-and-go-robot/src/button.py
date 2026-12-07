import logging
import threading
import time

try:
    import pigpio
except ImportError:
    pigpio = None

log = logging.getLogger(__name__)


class ToggleButton:
    """Jeden przycisk, trzy funkcje (decyduje czas trzymania):
    - puszczenie przed mode_hold_s (3 s)        -> START/STOP,
    - puszczenie między 3 s a shutdown_hold_s     -> zmiana trybu AUTO <-> RĘCZNY,
    - trzymanie do shutdown_hold_s (10 s)         -> wyłączenie Raspberry Pi.
    Podłączenie: GPIO -> przycisk -> GND (pull-up wewnętrzny)."""

    def __init__(self, pin=5, debounce_ms=20, lockout_s=0.4,
                 mode_hold_s=3.0, warn_s=8.0, shutdown_hold_s=10.0):
        if pigpio is None:
            raise RuntimeError("Brak modułu pigpio")
        self.pi = pigpio.pi()
        if not self.pi.connected:
            raise RuntimeError("pigpiod nie działa")

        self.pin = pin
        self.lockout_s = lockout_s
        self.mode_hold_s = mode_hold_s
        self.warn_s = warn_s
        self.shutdown_hold_s = shutdown_hold_s
        self._lock = threading.Lock()
        self._armed = False                  # po starcie programu robot ZAWSZE rozbrojony
        self.source = "start"
        self._last_toggle = 0.0
        self._pressed = False
        self._press_t = 0.0
        self._long_fired = False
        self._timer = None
        self._mode_toggle = False
        self.long_press_requested = False

        self.pi.set_mode(pin, pigpio.INPUT)
        self.pi.set_pull_up_down(pin, pigpio.PUD_UP)
        self.pi.set_glitch_filter(pin, debounce_ms * 1000)
        self._cb = self.pi.callback(pin, pigpio.EITHER_EDGE, self._on_edge)
        log.info("Przycisk GPIO%d: <%.0f s START/STOP, %.0f-%.0f s tryb ręczny, %.0f s wyłączenie",
                 pin, mode_hold_s, mode_hold_s, shutdown_hold_s, shutdown_hold_s)

    def _on_edge(self, gpio, level, tick):
        now = time.monotonic()
        if level == 0:                                   # wciśnięcie
            with self._lock:
                self._pressed = True
                self._press_t = now
                self._long_fired = False
                self._timer = threading.Timer(self.shutdown_hold_s, self._on_shutdown_hold)
                self._timer.daemon = True
                self._timer.start()
        elif level == 1:                                 # puszczenie
            with self._lock:
                if not self._pressed:
                    return
                self._pressed = False
                if self._timer is not None:
                    self._timer.cancel()
                    self._timer = None
                if self._long_fired:
                    return                               # już wyłączamy system
                held = now - self._press_t
                if held >= self.mode_hold_s:
                    self._mode_toggle = True             # odbierze to pętla główna
                    msg = ("Przycisk trzymany %.1f s - zmiana trybu", held)
                else:
                    if now - self._last_toggle < self.lockout_s:
                        return
                    self._last_toggle = now
                    self._armed = not self._armed
                    self.source = "przycisk"
                    msg = ("Przycisk: %s", "START" if self._armed else "STOP")
            log.info(*msg)

    def _on_shutdown_hold(self):
        with self._lock:
            if not self._pressed:
                return
            self._long_fired = True
            self._armed = False                          # najpierw zawsze stop
            self.source = "przytrzymanie"
            self.long_press_requested = True
        log.warning("Przycisk trzymany %.0f s - zatrzymuję i wyłączam", self.shutdown_hold_s)

    def hold_phase(self):
        """0 = nic/krótko, 1 = minęły 3 s (puść = tryb), 2 = minęło 8 s (zaraz wyłączenie)."""
        with self._lock:
            if not self._pressed:
                return 0
            held = time.monotonic() - self._press_t
        if held >= self.warn_s:
            return 2
        if held >= self.mode_hold_s:
            return 1
        return 0

    def pop_mode_toggle(self):
        with self._lock:
            requested, self._mode_toggle = self._mode_toggle, False
        return requested

    @property
    def armed(self):
        with self._lock:
            return self._armed

    def set_armed(self, value, source):
        with self._lock:
            self._armed = bool(value)
            self.source = source

    def close(self):
        if self._timer is not None:
            self._timer.cancel()
        self._cb.cancel()
        self.pi.set_glitch_filter(self.pin, 0)
        self.pi.stop()


class AlwaysArmed:
    """Zastępstwo przycisku do testów na biurku (tylko w symulacji)."""

    def __init__(self):
        self.armed = True
        self.source = "brak przycisku"
        self.long_press_requested = False

    def set_armed(self, value, source):
        self.armed = bool(value)
        self.source = source

    def hold_phase(self):
        return 0

    def pop_mode_toggle(self):
        return False

    def close(self):
        pass
