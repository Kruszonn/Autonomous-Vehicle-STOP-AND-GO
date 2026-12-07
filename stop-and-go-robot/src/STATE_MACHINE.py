import time
from enum import Enum, auto


class State(Enum):
    DRIVING = auto()
    SLOWING = auto()
    STOP = auto()


class StopANDGoFSM:
    """Maszyna stanów z histerezą, tolerancją na zgubienie obiektu
    i opóźnionym wznowieniem jazdy po STOP."""

    def __init__(self, d_slow=0.9, d_stop=0.35, hysteresis=0.1,
                 lost_timeout_s=0.7, resume_delay_s=2.0):
        self.D_SLOW = d_slow
        self.D_STOP = d_stop
        self.HYSTERESIS = hysteresis
        self.LOST_TIMEOUT_S = lost_timeout_s   # jak długo "pamiętamy" zgubiony obiekt
        self.RESUME_DELAY_S = resume_delay_s   # jak długo droga musi być wolna, by ruszyć ze STOP

        self.current_state = State.STOP        # start zawsze z postoju
        self.last_distance = None              # przefiltrowany dystans (do kontrolera)
        self._last_seen = None                 # czas ostatniej detekcji
        self._clear_since = None               # od kiedy droga jest wolna (tylko w STOP)

    def _set_state(self, new_state):
        if new_state != self.current_state:
            self.current_state = new_state
            self._clear_since = None

    def update(self, distance_m, now=None):
        now = time.monotonic() if now is None else now

        # 1) Filtr zgubienia obiektu: przez LOST_TIMEOUT_S trzymamy ostatni pomiar
        if distance_m is not None:
            self._last_seen = now
            self.last_distance = distance_m
        elif self._last_seen is None or (now - self._last_seen) > self.LOST_TIMEOUT_S:
            self.last_distance = None
        d = self.last_distance

        # 2) Przejścia
        if self.current_state == State.DRIVING:
            if d is not None and d <= self.D_STOP:
                self._set_state(State.STOP)
            elif d is not None and d <= self.D_SLOW:
                self._set_state(State.SLOWING)

        elif self.current_state == State.SLOWING:
            if d is not None and d <= self.D_STOP:
                self._set_state(State.STOP)
            elif d is None or d > self.D_SLOW + self.HYSTERESIS:
                self._set_state(State.DRIVING)

        elif self.current_state == State.STOP:
            clear = d is None or d > self.D_STOP + self.HYSTERESIS
            if not clear:
                self._clear_since = None
            else:
                if self._clear_since is None:
                    self._clear_since = now
                if now - self._clear_since >= self.RESUME_DELAY_S:
                    if d is not None and d <= self.D_SLOW + self.HYSTERESIS:
                        self._set_state(State.SLOWING)
                    else:
                        self._set_state(State.DRIVING)

        return self.current_state
