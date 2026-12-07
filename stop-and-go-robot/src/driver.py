import time
import logging

try:
    import pigpio
except ImportError:
    pigpio = None

log = logging.getLogger(__name__)


class MotorDriver:
    # Twardy limit wypełnienia: 0.30 * 12.6 V (pełny 3S) = 3.8 V średnio na silniku.
    # Absolutne maksimum dla silników 6 V to 6.0 / 12.6 = 0.476 - NIE przekraczać.
    MAX_PWM_LIMIT = 0.30
    PWM_FREQ = 2000          # pigpio (próbkowanie 5 us): 2 kHz daje 100 realnych kroków
    PWM_RANGE = 1000         # zakres logiczny, pigpio przeskaluje go wewnętrznie
    REVERSE_DEADTIME_S = 0.15

    # numeracja BCM, zgodnie z Twoim okablowaniem
    PINS = {
        "L": {"fwd": 13, "rev": 19, "r_en": 22, "l_en": 27},
        "R": {"fwd": 12, "rev": 18, "r_en": 23, "l_en": 24},
    }

    def __init__(self, simulate=True):
        # bezpiecznik w kodzie: program nie wystartuje z limitem > 6 V przy pełnym Li-Po
        if not 0.0 < self.MAX_PWM_LIMIT <= 0.476:
            raise ValueError(f"MAX_PWM_LIMIT={self.MAX_PWM_LIMIT} poza zakresem (0, 0.476]")
        self.simulate = simulate
        self.pi = None
        self._st = {s: {"dir": 0, "last_dir": 0, "zero_since": 0.0, "out": (0, 0)}
                    for s in self.PINS}

        if simulate:
            log.info("MotorDriver: tryb symulacji")
            return

        if pigpio is None:
            raise RuntimeError("Brak modułu pigpio: sudo apt install pigpio python3-pigpio")
        self.pi = pigpio.pi()
        if not self.pi.connected:
            raise RuntimeError("pigpiod nie działa: sudo systemctl enable --now pigpiod")

        for pins in self.PINS.values():
            for p in (pins["r_en"], pins["l_en"]):
                self.pi.set_mode(p, pigpio.OUTPUT)
                self.pi.write(p, 0)                  # najpierw wyłącz mostek
            for p in (pins["fwd"], pins["rev"]):
                self.pi.set_mode(p, pigpio.OUTPUT)
                self.pi.set_PWM_frequency(p, self.PWM_FREQ)
                self.pi.set_PWM_range(p, self.PWM_RANGE)
                self.pi.set_PWM_dutycycle(p, 0)      # oba PWM na 0
        self._enable(True)                           # dopiero teraz załącz EN

    def _enable(self, on):
        if self.simulate:
            return
        for pins in self.PINS.values():
            self.pi.write(pins["r_en"], 1 if on else 0)
            self.pi.write(pins["l_en"], 1 if on else 0)

    def _write(self, side, fwd, rev):
        st = self._st[side]
        if st["out"] == (fwd, rev):
            return
        st["out"] = (fwd, rev)
        if self.simulate:
            print(f"[SIM] {side}: RPWM={fwd / self.PWM_RANGE:.2f} LPWM={rev / self.PWM_RANGE:.2f}")
            return
        pins = self.PINS[side]
        # zawsze najpierw zeruj kanał, który ma być nieaktywny
        if fwd == 0:
            self.pi.set_PWM_dutycycle(pins["fwd"], 0)
            self.pi.set_PWM_dutycycle(pins["rev"], rev)
        else:
            self.pi.set_PWM_dutycycle(pins["rev"], 0)
            self.pi.set_PWM_dutycycle(pins["fwd"], fwd)

    def _apply(self, side, speed):
        speed = max(-1.0, min(1.0, float(speed)))
        direction = (speed > 0) - (speed < 0)
        duty = int(round(abs(speed) * self.MAX_PWM_LIMIT * self.PWM_RANGE))
        st = self._st[side]
        now = time.monotonic()

        if direction == 0 or duty == 0:
            self._write(side, 0, 0)
            if st["dir"] != 0:
                st["zero_since"] = now
            st["dir"] = 0
            return

        if st["dir"] == -direction:                  # nagłe odwrócenie -> najpierw zero
            self._write(side, 0, 0)
            st["dir"] = 0
            st["zero_since"] = now
            return

        if (st["dir"] == 0 and st["last_dir"] == -direction
                and now - st["zero_since"] < self.REVERSE_DEADTIME_S):
            return                                   # czekamy, aż silnik wytraci obroty

        self._write(side, duty if direction > 0 else 0, duty if direction < 0 else 0)
        st["dir"] = direction
        st["last_dir"] = direction

    def set_speed(self, left, right=None):
        self._apply("L", left)
        self._apply("R", left if right is None else right)

    def stop(self):
        self.set_speed(0.0, 0.0)

    def cleanup(self):
        self.stop()
        self._enable(False)
        if self.pi is not None:
            self.pi.stop()
            self.pi = None
