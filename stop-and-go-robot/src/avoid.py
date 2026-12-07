import json
import logging
import os

from STATE_MACHINE import State

log = logging.getLogger(__name__)

DEFAULTS = {
    "enabled": True,        # omijanie włączone
    "wait_s": 3.0,          # ile stać przed przeszkodą, zanim zacznie omijać (Stop and Go!)
    "step_s": 0.3,          # czas jednego "kroku" obrotu w miejscu
    "clear_m": 0.8,         # od ilu metrów wolnej drogi uznajemy kierunek za dobry
    "return_heading": True, # po ominięciu wróć na pierwotny kierunek jazdy
    "pass_s": 2.5,          # ile sekund jechać obok przeszkody, zanim obróci się z powrotem
}
LIMITS = {"wait_s": (0.5, 15.0), "step_s": (0.1, 1.0), "clear_m": (0.5, 2.0),
          "pass_s": (0.3, 6.0)}
BOOLS = ("enabled", "return_heading")

BACKUP_S = 0.6            # cofnięcie przed szukaniem drogi (z tyłu robot jest ślepy - krótko)
SETTLE_S = 0.45           # postój po każdym kroku, żeby sonar zmierzył spokojnie
EXTRA_STEPS = 2           # dodatkowe kroki po znalezieniu drogi - robot ma 40 cm, sonar widzi wąsko
MAX_STEPS = 4             # maks. kroków w jedną stronę (przy kroku ~25-30 st = ok. 100-120 st)
RETRY_S = 5.0             # po nieudanym szukaniu: przerwa przed kolejną próbą


class Avoider:
    """Omijanie przeszkód:
    STOP -> czekaj -> cofnij -> obracaj się krokami w lewo (potem w prawo), aż sonar
    zobaczy wolną drogę -> dodatkowy krok -> PRZEJAZD obok przeszkody ->
    POWRÓT: obrót o tyle samo kroków w przeciwną stronę = pierwotny kierunek.
    Kąt liczony z czasu kroków (brak enkoderów), więc powrót jest przybliżony."""

    def __init__(self, path="avoid.json", turn_speed=1.0, reverse_speed=0.8):
        self.path = path
        self.turn_speed = turn_speed
        self.reverse_speed = reverse_speed
        self.cfg = dict(DEFAULTS)
        self.phase = "IDLE"            # najpierw stan maszyny, dopiero potem wczytanie pliku
        self.done = False
        self.debt = 0                  # bilans kroków obrotu: + = w lewo, - = w prawo (do logu)
        self.debt_t = 0.0              # bilans CZASU obrotu [s]: + = w lewo - to on steruje powrotem
        self.pass_time = 0.0           # ile sekund już przejechał obok przeszkody
        self._last_now = None
        self._reset_scan()
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.update_cfg(json.load(f))
            except (OSError, ValueError) as e:
                log.warning("Nie udało się wczytać %s (%s)", path, e)

    # --- ustawienia ---------------------------------------------------------
    def update_cfg(self, data):
        for key, (lo, hi) in LIMITS.items():
            if key in data:
                try:
                    self.cfg[key] = min(max(float(data[key]), lo), hi)
                except (TypeError, ValueError):
                    pass
        for key in BOOLS:
            if key in data:
                self.cfg[key] = bool(data[key])
        if not self.cfg["enabled"]:
            self.reset()
        return self.cfg

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=2)
        log.info("Zapisano ustawienia omijania: %s", self.path)

    # --- maszyna stanów -------------------------------------------------------
    def _reset_scan(self):
        self.t = 0.0
        self.direction = 1          # +1 = w lewo, -1 = w prawo
        self.steps = 0
        self.limit = MAX_STEPS
        self.extra = 0
        self.turning = False
        self.turn_len = 0.0            # ile ma trwać bieżący obrót

    def reset(self):
        if self.phase not in ("IDLE", "WAIT"):
            log.info("Omijanie przerwane")
        self.phase = "IDLE"
        self.debt = 0
        self.debt_t = 0.0
        self.pass_time = 0.0
        self._reset_scan()

    def active(self):
        """Czy omijanie steruje teraz silnikami (w PASS steruje zwykła logika Stop and Go)."""
        return self.phase in ("BACKUP", "SCAN", "EXTRA", "GIVEUP", "RETURN")

    def eta(self, now):
        """Za ile sekund zacznie omijać (dla panelu)."""
        if self.phase != "WAIT":
            return None
        return max(0.0, self.cfg["wait_s"] - (now - self.t))

    def _after_obstacle(self):
        """Dokąd wrócić, gdy przeszkoda zniknęła: dokończ przejazd albo nic nie rób."""
        if self.cfg["return_heading"] and abs(self.debt_t) > 0.03:
            return "PASS"
        self.debt, self.debt_t = 0, 0.0
        return "IDLE"

    def _turn_cmd(self):
        s = self.turn_speed
        return (-s, s) if self.direction > 0 else (s, -s)

    def _start_turn(self, now, length=None):
        self.turning = True
        self.t = now
        self.turn_len = self.cfg["step_s"] if length is None else length
        return self._turn_cmd()

    def update(self, now, allowed, state, d_filtered, d_sonar, sonar_fault, d_stop):
        """Zwraca None (normalna logika Stop and Go) albo (lewe, prawe) - polecenie dla kół."""
        dt = 0.0 if self._last_now is None else now - self._last_now
        self._last_now = now
        if not self.cfg["enabled"] or not allowed or sonar_fault:
            self.reset()
            return None
        blocked = d_filtered is not None and d_filtered <= d_stop + 0.1

        if self.phase == "IDLE":
            if state == State.STOP and blocked:
                self.phase, self.t = "WAIT", now
            return None

        if self.phase == "PASS":                         # jazda obok przeszkody (zwykłe Stop and Go)
            if state == State.STOP and blocked:          # kolejna przeszkoda - omijamy ją też,
                self.phase, self.t = "WAIT", now         # bilans kroków zostaje
                return None
            if state != State.STOP:
                self.pass_time += dt                     # liczy się tylko czas faktycznej jazdy
            if self.pass_time >= self.cfg["pass_s"]:
                log.info("Minął przeszkodę - wracam na pierwotny kierunek (obrót %.2f s w %s)",
                         abs(self.debt_t), "prawo" if self.debt_t > 0 else "lewo")
                self.phase = "RETURN"
                self.turning, self.t = False, now      # najpierw stop i postój, potem obrót
                return 0.0, 0.0
            else:
                return None

        if self.phase == "WAIT":                         # zwykłe Stop and Go: może odejdzie
            if state != State.STOP or not blocked:
                self.phase = self._after_obstacle()
                return None
            if now - self.t >= self.cfg["wait_s"]:
                log.info("Przeszkoda nie znika od %.0f s - zaczynam omijanie", self.cfg["wait_s"])
                self.phase, self.t = "BACKUP", now
            else:
                return None

        if self.phase == "BACKUP":
            if now - self.t < BACKUP_S:
                return -self.reverse_speed, -self.reverse_speed
            self.phase = "SCAN"
            self._reset_scan()
            self.t = now                                 # najpierw postój i pomiar
            return 0.0, 0.0

        if self.phase == "GIVEUP":
            if now - self.t >= RETRY_S:
                self.phase = self._after_obstacle()      # spróbuje znowu, jeśli dalej zablokowany
            return 0.0, 0.0

        # SCAN / EXTRA / RETURN: na przemian krok obrotu i postój
        if self.turning:
            # koniec obrotu, gdy minął zadany czas (z tolerancją pół klatki 20 FPS)
            if now - self.t < self.turn_len - 0.025:
                return self._turn_cmd()
            self.debt_t += self.direction * (now - self.t)   # faktyczny czas obrotu
            self.debt += self.direction
            self.turning, self.t = False, now
            return 0.0, 0.0
        if now - self.t < SETTLE_S:
            return 0.0, 0.0

        if self.phase == "SCAN":
            clear = d_sonar is None or d_sonar > self.cfg["clear_m"]   # None = nic w zasięgu
            if clear:
                side = "lewo" if self.direction > 0 else "prawo"
                log.info("Wolna droga w %s (sonar=%s) - dodatkowy obrót na szerokość robota",
                         side, d_sonar)
                self.phase, self.extra = "EXTRA", 0
                return self._start_turn(now)
            self.steps += 1
            if self.steps >= self.limit:
                if self.direction > 0:
                    log.info("W lewo brak drogi - szukam w prawo")
                    self.direction, self.steps = -1, 0
                    self.limit = 2 * MAX_STEPS           # powrót przez środek i dalej w prawo
                else:
                    log.warning("Nie znaleziono wolnej drogi - stoję, ponowna próba za %.0f s",
                                RETRY_S)
                    self.phase, self.t = "GIVEUP", now
                    return 0.0, 0.0
            return self._start_turn(now)

        if self.phase == "EXTRA":
            self.extra += 1
            if self.extra >= EXTRA_STEPS:
                self.done = True                         # main.py: jedź dalej (DRIVING)
                if self.cfg["return_heading"] and abs(self.debt_t) > 0.03:
                    log.info("Droga wolna - mijam przeszkodę przez %.1f s", self.cfg["pass_s"])
                    self.phase, self.pass_time = "PASS", 0.0
                else:
                    log.info("Omijanie zakończone - jadę dalej w nowym kierunku")
                    self.phase, self.debt, self.debt_t = "IDLE", 0, 0.0
                self._reset_scan()
                return 0.0, 0.0
            return self._start_turn(now)

        if self.phase == "RETURN":
            if abs(self.debt_t) <= 0.03:                 # bilans wyzerowany = pierwotny kierunek
                log.info("Z powrotem na pierwotnym kierunku - jadę dalej")
                self.phase, self.debt, self.debt_t = "IDLE", 0, 0.0
                self._reset_scan()
                self.done = True
                return 0.0, 0.0
            self.direction = -1 if self.debt_t > 0 else 1   # obrót w przeciwną stronę,
            return self._start_turn(now, abs(self.debt_t))  # jednym ciągłym ruchem

        return None

    def pop_done(self):
        done, self.done = self.done, False
        return done
