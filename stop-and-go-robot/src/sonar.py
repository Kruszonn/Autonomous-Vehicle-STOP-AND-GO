import logging
import statistics
import threading
import time
from collections import deque

try:
    import pigpio
except ImportError:
    pigpio = None

log = logging.getLogger(__name__)


class Ultrasonic:
    """HC-SR04 odczytywany przez pigpio (znaczniki czasu z DMA, dokładność ~1 us)."""

    SPEED_OF_SOUND = 343.0   # m/s przy ~20 °C

    def __init__(self, trig=16, echo=26, max_range_m=2.5, period_s=0.06,
                 window=5, fault_timeout_s=0.5):
        if pigpio is None:
            raise RuntimeError("Brak modułu pigpio")
        self.pi = pigpio.pi()
        if not self.pi.connected:
            raise RuntimeError("pigpiod nie działa")

        self.trig, self.echo = trig, echo
        self.max_range_m = max_range_m
        self.period_s = period_s
        self.fault_timeout_s = fault_timeout_s

        self.pi.set_mode(trig, pigpio.OUTPUT)
        self.pi.write(trig, 0)
        self.pi.set_mode(echo, pigpio.INPUT)
        self.pi.set_pull_up_down(echo, pigpio.PUD_DOWN)

        self._lock = threading.Lock()
        self._readings = deque(maxlen=window)
        self._rise_tick = None
        self._last_echo = time.monotonic()

        self._cb = self.pi.callback(echo, pigpio.EITHER_EDGE, self._on_edge)
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        log.info("HC-SR04: TRIG=GPIO%d ECHO=GPIO%d", trig, echo)

    def _on_edge(self, gpio, level, tick):
        if level == 1:
            self._rise_tick = tick
        elif level == 0 and self._rise_tick is not None:
            width_us = pigpio.tickDiff(self._rise_tick, tick)
            self._rise_tick = None
            d = width_us * 1e-6 * self.SPEED_OF_SOUND / 2.0
            with self._lock:
                self._readings.append(d if d <= self.max_range_m else None)
                self._last_echo = time.monotonic()

    def _loop(self):
        while self._running:
            self.pi.gpio_trigger(self.trig, 10, 1)   # impuls 10 us na TRIG
            time.sleep(self.period_s)

    def read(self):
        """Zwraca (dystans_m albo None, awaria: bool)."""
        with self._lock:
            fault = time.monotonic() - self._last_echo > self.fault_timeout_s
            if fault or not self._readings:
                return None, fault
            valid = [r for r in self._readings if r is not None]
            if len(valid) <= len(self._readings) // 2:
                return None, False                   # większość: brak przeszkody w zasięgu
            return round(statistics.median(valid), 2), False

    def close(self):
        self._running = False
        self._thread.join(timeout=0.5)
        self._cb.cancel()
        self.pi.write(self.trig, 0)
        self.pi.stop()
