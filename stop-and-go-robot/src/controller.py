from typing import Optional

from STATE_MACHINE import State


class DriverControll:
    def __init__(self, d_slow=0.9, d_stop=0.35, max_speed=1.0, min_speed=0.6):
        self.d_slow = d_slow
        self.d_stop = d_stop
        self.max_speed = max_speed
        self.min_speed = min_speed

    def update(self, state: State, distance_m: Optional[float] = None) -> float:
        if state == State.STOP:
            return 0.0

        if state == State.DRIVING:
            return self.max_speed

        if state == State.SLOWING:
            if distance_m is None:
                return self.min_speed          # niepewność -> ostrożnie, nie pełna prędkość
            if distance_m >= self.d_slow:
                return self.max_speed          # pasmo histerezy 1.5-1.6 m
            if distance_m <= self.d_stop:
                return 0.0

            # Liniowe wyhamowywanie: d_slow -> max_speed, d_stop -> min_speed
            ratio = (distance_m - self.d_stop) / (self.d_slow - self.d_stop)
            speed = self.min_speed + ratio * (self.max_speed - self.min_speed)
            return round(max(self.min_speed, min(self.max_speed, speed)), 2)

        return 0.0                             # nieznany stan -> stój
