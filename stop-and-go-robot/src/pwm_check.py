"""Pomiar rzeczywistego PWM na pinach silników.
Uruchamiaj NAJPIERW bez akumulatora Li-Po (silniki się nie kręcą).
Z akumulatorem tylko z kołami w powietrzu!"""
import time

import pigpio

from driver import MotorDriver

WINDOW_S = 0.3            # czas pomiaru jednego pinu


def measure(pi, pin, window_s=WINDOW_S):
    """Zwraca (wypełnienie 0..1, częstotliwość Hz) mierzone na pinie."""
    st = {"lvl": pi.read(pin), "tick": pi.get_current_tick(), "high": 0, "edges": 0}

    def on_edge(gpio, level, tick):
        if st["lvl"] == 1:
            st["high"] += pigpio.tickDiff(st["tick"], tick)
        st["lvl"], st["tick"] = level, tick
        st["edges"] += 1

    cb = pi.callback(pin, pigpio.EITHER_EDGE, on_edge)
    st["lvl"], st["tick"] = pi.read(pin), pi.get_current_tick()
    start = st["tick"]
    time.sleep(window_s)
    end = pi.get_current_tick()
    cb.cancel()

    if st["lvl"] == 1:                          # domknij ostatni odcinek stanu wysokiego
        st["high"] += pigpio.tickDiff(st["tick"], end)
    total = pigpio.tickDiff(start, end)
    duty = st["high"] / total if total else 0.0
    freq = st["edges"] / 2 / (total * 1e-6) if total else 0.0
    return duty, freq


def main():
    m = MotorDriver(simulate=False)
    limit = m.MAX_PWM_LIMIT
    ok = True
    print(f"MAX_PWM_LIMIT = {limit:.2f} -> max {limit * 12.6:.2f} V przy pełnym 3S (12.6 V)\n")
    try:
        for speed in (1.0, 0.5, -1.0):
            m.stop()
            time.sleep(0.2)                     # przerwa na zmianę kierunku w driverze
            m.set_speed(speed)
            time.sleep(0.1)
            print(f"Zadana prędkość {speed:+.1f} (oczekiwane {abs(speed) * limit:.0%}):")
            for side, pins in m.PINS.items():
                for name in ("fwd", "rev"):
                    duty, freq = measure(m.pi, pins[name])
                    bad = duty > limit + 0.02
                    ok &= not bad
                    print(f"  {side} {name:>3} GPIO{pins[name]:<2}: "
                          f"wypełnienie {duty:6.1%}  f={freq:6.0f} Hz"
                          f"{'  <-- PRZEKROCZONY LIMIT!' if bad else ''}")
            print()
    finally:
        m.cleanup()
    print("WYNIK:", "OK - limit zachowany" if ok else "BŁĄD - sprawdź driver.py!")


if __name__ == "__main__":
    main()
