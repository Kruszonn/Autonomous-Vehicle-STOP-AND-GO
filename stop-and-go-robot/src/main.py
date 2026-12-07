import argparse
import logging
import os
import signal
import subprocess
import time

import cv2

from camera import Camera
from detector import Detector
from distance import DistanceEstimator
from STATE_MACHINE import StopANDGoFSM, State
from controller import DriverControll
from driver import MotorDriver
from sonar import Ultrasonic
from button import ToggleButton, AlwaysArmed
from web import WebPanel
from blackbox import CsvLogger, ClipRecorder
from led import StatusLed
from guides import GuideLines
from avoid import Avoider

BUTTON_PIN = 5             # GPIO5 = fizyczny pin 29, druga nóżka przycisku do GND (pin 30)
CAMERA_ROTATE_180 = True   # kamera zamontowana do góry nogami -> obraz obracany o 180 st.

FRAME_TIMEOUT_S = 0.3      # klatka starsza niż to = kamera "zamarzła" -> stój
ACCEL_PER_S = 0.8          # max przyrost prędkości na sekundę (hamowanie bez limitu)
WEB_HEARTBEAT_S = 1.5      # robot uzbrojony z telefonu staje po takiej ciszy
D_STOP_RANGE = (0.2, 1.0)  # dozwolone progi ustawiane z panelu
D_SLOW_GAP = 0.2           # SLOWING musi być co najmniej tyle dalej niż STOP
D_SLOW_MAX = 2.5

# Tryb ręczny
MANUAL_CMD_TIMEOUT_S = 0.5 # brak polecenia z telefonu dłużej niż to = stój
MANUAL_MIN_SPEED = 0.4     # dolna granica suwaka prędkości (część limitu PWM)
REVERSE_FACTOR = 1.0       # cofanie z tą samą mocą co jazda do przodu (przy 0.8 koła nie ruszały)
TURN_SPEED = 1.0           # obrót w miejscu (skid-steer) ZAWSZE pełną mocą limitu -
                           # boczne przeciąganie kół wymaga dużo więcej siły niż jazda prosto
KICK_S = 0.4               # "kopnięcie": przez 0.4 s po ruszeniu/zmianie kierunku pełna moc,
                           # żeby silniki pokonały tarcie statyczne

log = logging.getLogger("robot")


def parse_args():
    p = argparse.ArgumentParser(description="Robot Stop and Go")
    p.add_argument("--live", action="store_true",
                   help="steruj prawdziwymi silnikami (domyślnie symulacja)")
    p.add_argument("--headless", action="store_true",
                   help="bez okna podglądu (wymuszane automatycznie, gdy brak DISPLAY)")
    p.add_argument("--snapshot", default=None,
                   help="ścieżka JPG, do której co 1 s zapisywany jest podgląd debug")
    p.add_argument("--no-sonar", action="store_true",
                   help="wyłącz HC-SR04 (dozwolone tylko w symulacji)")
    p.add_argument("--no-button", action="store_true",
                   help="bez przycisku, od razu uzbrojony (tylko w symulacji)")
    p.add_argument("--stream", type=int, nargs="?", const=8080, default=None,
                   metavar="PORT", help="panel WWW na telefon/laptop (domyślny port 8080)")
    p.add_argument("--token", default=None,
                   help="hasło do panelu WWW (adres: http://robot.local:8080/?token=...)")
    p.add_argument("--no-log", action="store_true", help="wyłącz czarną skrzynkę (CSV)")
    p.add_argument("--clips", action="store_true",
                   help="zapisuj klipy wideo przy każdym zatrzymaniu (logs/clips)")
    return p.parse_args()


def clamp_config(cfg, d_stop, d_slow):
    """Bezpieczne progi z panelu: STOP 0.2-1.0 m, SLOWING co najmniej 0.2 m dalej."""
    try:
        new_stop = float(cfg.get("d_stop", d_stop))
        new_slow = float(cfg.get("d_slow", d_slow))
    except (TypeError, ValueError):
        return d_stop, d_slow
    new_stop = min(max(new_stop, D_STOP_RANGE[0]), D_STOP_RANGE[1])
    new_slow = min(max(new_slow, new_stop + D_SLOW_GAP), D_SLOW_MAX)
    return round(new_stop, 2), round(new_slow, 2)


def manual_wheels(direction, speed):
    """Kierunek ze strzałek -> prędkości (lewe, prawe) w zakresie -1..1."""
    s = min(max(speed, MANUAL_MIN_SPEED), 1.0)
    if direction == "up":
        return s, s
    if direction == "down":
        r = max(s * REVERSE_FACTOR, MANUAL_MIN_SPEED)
        return -r, -r
    if direction == "left":                       # lewa strona do tyłu, prawa do przodu
        return -TURN_SPEED, TURN_SPEED
    if direction == "right":                      # lewa strona do przodu, prawa do tyłu
        return TURN_SPEED, -TURN_SPEED
    return 0.0, 0.0


def sign(x):
    return (x > 0) - (x < 0)


def already_running(port):
    """True, jeśli port panelu jest zajęty - zwykle przez usługę stopandgo w tle."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return False
        except OSError:
            return True


def main():
    args = parse_args()
    if args.stream and already_running(args.stream):
        raise SystemExit(
            f"\nRobot JUŻ DZIAŁA w tle (port {args.stream} zajęty przez usługę stopandgo).\n"
            "  Wczytanie nowego kodu:   sudo systemctl restart stopandgo\n"
            "  Ręczne uruchomienie:     sudo systemctl stop stopandgo  i dopiero wtedy python3 main.py ...\n"
            "  Log usługi:              journalctl -u stopandgo -f\n")
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    headless = args.headless or not os.environ.get("DISPLAY")

    stop_requested = False
    shutdown_requested = False

    def on_signal(signum, _frame):
        nonlocal stop_requested
        log.info("Otrzymano sygnał %s, zatrzymuję", signal.Signals(signum).name)
        stop_requested = True

    signal.signal(signal.SIGTERM, on_signal)   # systemctl stop
    signal.signal(signal.SIGINT, on_signal)    # Ctrl+C
    signal.signal(signal.SIGHUP, on_signal)    # zamknięty terminal / zerwane SSH

    motors = MotorDriver(simulate=not args.live)
    cam = Camera(src=0, width=320, height=240, fps=20,
                 rotate180=CAMERA_ROTATE_180).start()
    detector = Detector(frame_width=320, frame_height=240)
    dist_est = DistanceEstimator("calibration.npz")
    guides = GuideLines("guides.json", 320, 240, focal_px=dist_est.focal_length_px)
    avoider = Avoider("avoid.json", turn_speed=TURN_SPEED, reverse_speed=REVERSE_FACTOR)
    fsm = StopANDGoFSM()
    d_stop, d_slow = fsm.D_STOP, fsm.D_SLOW
    controller = DriverControll(d_slow=d_slow, d_stop=d_stop)

    sonar = None
    if args.no_sonar:
        if args.live:
            raise SystemExit("--no-sonar jest niedozwolone razem z --live")
    else:
        try:
            sonar = Ultrasonic(trig=16, echo=26)
        except RuntimeError as e:
            if args.live:
                raise                    # bez sonaru robot nie może jechać naprawdę
            log.warning("HC-SR04 niedostępny (%s) - kontynuuję tylko z kamerą", e)

    if args.no_button:
        if args.live:
            raise SystemExit("--no-button jest niedozwolone razem z --live")
        button = AlwaysArmed()
    else:
        button = ToggleButton(pin=BUTTON_PIN)   # bez przycisku robot nie ruszy
    was_armed = False

    web = WebPanel(port=args.stream, token=args.token) if args.stream else None
    blackbox = None if args.no_log else CsvLogger("logs")
    clips = ClipRecorder("logs/clips", fps=20) if args.clips else None
    led = StatusLed()

    log.info("Start: live=%s headless=%s", args.live, headless)
    if not button.armed:
        log.info("Robot ROZBROJONY - naciśnij przycisk, aby wystartować")

    mode = "AUTO"                # "AUTO" albo "MANUAL"
    speed_cmd = 0.0
    last_fid = 0
    last_t = time.monotonic()
    last_log = 0.0
    last_snap = 0.0
    frames = 0
    fps = 0.0
    prev_state = None
    last_state = State.STOP
    last_fault = False
    last_sig = (0, 0)            # kierunki kół w poprzedniej klatce (do "kopnięcia")
    kick_until = 0.0

    def set_mode(new_mode, reason):
        nonlocal mode, speed_cmd, was_armed
        if new_mode == mode:
            return
        mode = new_mode
        button.set_armed(False, reason)         # każda zmiana trybu = rozbrojenie
        was_armed = False
        speed_cmd = 0.0
        motors.stop()
        if mode == "MANUAL":
            log.info("TRYB RĘCZNY (%s) - steruj strzałkami w panelu", reason)
            if web is None:
                log.warning("Tryb ręczny wymaga panelu: uruchom z flagą --stream")
        else:
            log.info("TRYB AUTO (%s) - robot rozbrojony", reason)

    try:
        while not stop_requested:
            # 1) Przytrzymanie 10 s = zatrzymaj i wyłącz Pi
            if button.long_press_requested:
                motors.stop()
                shutdown_requested = True
                break

            # 2) Polecenia z panelu WWW
            if web is not None:
                for cmd in web.pop_commands():
                    if cmd == "arm" and mode == "AUTO":
                        button.set_armed(True, "telefon")
                    elif cmd == "disarm":
                        button.set_armed(False, "telefon")
                    elif cmd == "manual_on":
                        set_mode("MANUAL", "telefon")
                    elif cmd == "manual_off":
                        set_mode("AUTO", "telefon")
                av = web.pop_avoid()
                if av:
                    avoider.update_cfg(av)
                    if av.get("save"):
                        avoider.save()
                g = web.pop_guides()
                if g:
                    guides.update(g)
                    if g.get("save"):
                        guides.save()
                cfg = web.pop_config()
                if cfg:
                    d_stop, d_slow = clamp_config(cfg, d_stop, d_slow)
                    fsm.D_STOP, fsm.D_SLOW = d_stop, d_slow
                    controller.d_stop, controller.d_slow = d_stop, d_slow
                    log.info("Nowe progi z panelu: STOP=%.2f m, SLOWING=%.2f m", d_stop, d_slow)

            # 3) Przycisk: 3-10 s = zmiana trybu; krótko w trybie ręcznym = wyjście z niego
            if button.pop_mode_toggle():
                set_mode("AUTO" if mode == "MANUAL" else "MANUAL", "przycisk")
            if mode == "MANUAL" and button.armed:
                set_mode("AUTO", "przycisk")

            # 4) Heartbeat: robot uruchomiony z telefonu staje, gdy telefon zamilknie
            if (web is not None and mode == "AUTO" and button.armed
                    and button.source == "telefon"
                    and web.seconds_since_heartbeat() > WEB_HEARTBEAT_S):
                button.set_armed(False, "utrata połączenia")
                log.warning("Brak sygnału z telefonu > %.1f s - STOP", WEB_HEARTBEAT_S)

            # 5) Dioda LED (najpierw sygnały przytrzymania przycisku)
            hold = button.hold_phase()
            armed = button.armed
            if hold == 2:
                led.set("panic")
            elif hold == 1:
                led.set("off")
            elif mode == "MANUAL":
                led.set("double")
            elif not armed:
                led.set("slow")
            elif last_state == State.STOP or last_fault:
                led.set("fast")
            else:
                led.set("on")

            # 6) Zmiana stanu uzbrojenia (tryb AUTO)
            if armed and not was_armed:
                fsm = StopANDGoFSM(d_slow=d_slow, d_stop=d_stop)   # 2 s na odejście
                speed_cmd = 0.0
                log.info("UZBROJONY (%s) - ruszam za %.0f s, jeśli droga wolna",
                         button.source, fsm.RESUME_DELAY_S)
            elif was_armed and not armed:
                speed_cmd = 0.0
                motors.stop()
                log.info("ROZBROJONY (%s) - silniki zatrzymane", button.source)
            was_armed = armed

            # 7) Kamera + watchdog
            frame, fid, ftime = cam.get_latest()
            now = time.monotonic()
            if frame is None or now - ftime > FRAME_TIMEOUT_S:
                if speed_cmd != 0.0:
                    log.warning("Brak świeżej klatki z kamery - STOP")
                speed_cmd = 0.0
                motors.stop()
                time.sleep(0.02)
                continue
            if fid == last_fid:          # ta sama klatka co poprzednio - nie licz drugi raz
                time.sleep(0.002)
                continue
            last_fid = fid

            # 8) Detekcja i fuzja odległości (w obu trybach)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            bbox = detector.update(gray)
            d_cam = dist_est.estimate(bbox)
            d_sonar, sonar_fault = sonar.read() if sonar else (None, False)
            if sonar_fault:
                distance_m = 0.0
            else:
                measured = [d for d in (d_cam, d_sonar) if d is not None]
                distance_m = min(measured) if measured else None
            state = fsm.update(distance_m, now)
            last_state, last_fault = state, sonar_fault
            dt = now - last_t
            last_t = now

            # 9) Sterowanie silnikami
            drive_dir, blocked = "stop", False
            left = right = 0.0
            if mode == "AUTO":
                last_sig = (0, 0)
                target = controller.update(state, fsm.last_distance)
                if target <= speed_cmd:
                    speed_cmd = target
                else:
                    speed_cmd = min(target, speed_cmd + ACCEL_PER_S * dt)
                if not armed or state == State.STOP or hold >= 1:
                    speed_cmd = 0.0
                left = right = speed_cmd
                # Omijanie: po wait_s stania przed przeszkodą przejmuje koła
                av_cmd = avoider.update(now, armed and hold == 0, state, fsm.last_distance,
                                        d_sonar, sonar_fault, d_stop)
                if av_cmd is not None:
                    left, right = av_cmd
                    target = speed_cmd = max(abs(left), abs(right))
                if avoider.pop_done():
                    fsm = StopANDGoFSM(d_slow=d_slow, d_stop=d_stop)
                    fsm.current_state = State.DRIVING   # droga sprawdzona - bez 2 s czekania
                                                         # (po EXTRA: przejazd obok, po RETURN: dalej)
                    speed_cmd = 0.0                      # rusza płynnie po rampie
            else:
                avoider.reset()
                if web is not None:
                    drive_dir, drive_speed, age = web.get_drive()
                    if age > MANUAL_CMD_TIMEOUT_S:
                        drive_dir = "stop"          # telefon zamilkł -> stój
                else:
                    drive_speed = 0.0
                # blokada przodu: przeszkoda bliżej niż próg STOP albo awaria sonaru
                if drive_dir == "up" and (sonar_fault or
                                          (distance_m is not None and distance_m <= d_stop)):
                    blocked = True
                if hold >= 1 or blocked:
                    left = right = 0.0
                else:
                    left, right = manual_wheels(drive_dir, drive_speed)
                # Kopnięcie: nowy kierunek któregoś koła -> przez KICK_S pełna moc
                sig = (sign(left), sign(right))
                if sig != last_sig and sig != (0, 0):
                    kick_until = now + KICK_S
                last_sig = sig
                if now < kick_until:
                    left, right = float(sig[0]), float(sig[1])
                target = speed_cmd = max(abs(left), abs(right))

            if left == 0.0 and right == 0.0:
                motors.stop()
            else:
                motors.set_speed(left, right)

            stop_event = (mode == "AUTO" and armed and state == State.STOP
                          and prev_state not in (None, State.STOP))
            if stop_event:
                log.info("Zdarzenie STOP przy d=%s m", fsm.last_distance)
            prev_state = state if (armed and mode == "AUTO") else None

            # 10) Czarna skrzynka i log
            if blackbox is not None:
                blackbox.write(tryb="RECZNY" if mode == "MANUAL" else "AUTO",
                               omijanie=avoider.phase,
                               uzbrojony=armed, zrodlo=button.source, stan=state.name,
                               d_kam=d_cam, d_sonar=d_sonar, awaria_sonaru=sonar_fault,
                               d_fuzja=distance_m, d_filtr=fsm.last_distance, cel=target,
                               cmd=speed_cmd, lewy=left, prawy=right,
                               fps=(1.0 / dt if dt > 0.01 else None),
                               d_stop=d_stop, d_slow=d_slow)
            frames += 1
            if now - last_log >= 1.0:
                fps = frames / (now - last_log) if last_log else 0.0
                if avoider.active():
                    log.info("OMIJANIE faza=%s kierunek=%s krok=%d L=%.2f P=%.2f sonar=%s",
                             avoider.phase, "lewo" if avoider.direction > 0 else "prawo",
                             avoider.steps, left, right, d_sonar)
                elif mode == "MANUAL":
                    log.info("RĘCZNY jazda=%s%s L=%.2f P=%.2f dyst=%s fps=%.1f",
                             drive_dir, " (ZABLOKOWANA)" if blocked else "",
                             left, right, distance_m, fps)
                else:
                    log.info("%s stan=%s dyst=%s (kam=%s sonar=%s%s) cel=%.2f cmd=%.2f fps=%.1f",
                             "UZBR" if armed else "ROZBR",
                             state.name, fsm.last_distance, d_cam, d_sonar,
                             " AWARIA" if sonar_fault else "", target, speed_cmd, fps)
                frames = 0
                last_log = now

            if web is not None:
                web.set_status(mode=mode, armed=armed, source=button.source, state=state.name,
                               d=fsm.last_distance, d_cam=d_cam, d_sonar=d_sonar,
                               sonar_fault=sonar_fault, cmd=speed_cmd, fps=fps,
                               d_stop=d_stop, d_slow=d_slow, live=args.live,
                               drive=drive_dir, blocked=blocked, hold=hold,
                               guides=dict(guides.cfg),
                               avoid=dict(avoider.cfg), avoid_phase=avoider.phase,
                               avoid_eta=avoider.eta(now))

            # 11) Obraz z nakładkami: okno / snapshot / panel / klipy
            need_snap = args.snapshot and now - last_snap >= 1.0
            want_web = web is not None and web.wants_frame()
            if not headless or need_snap or want_web or clips is not None:
                dbg = detector.draw_debug(frame)
                guides.draw(dbg, d_stop, d_slow)
                if mode == "MANUAL":
                    label = "RECZNY " + ("BLOKADA" if blocked else drive_dir)
                elif avoider.active() or avoider.phase == "PASS":
                    label = "OMIJA " + avoider.phase
                else:
                    label = state.name if armed else "ROZBROJONY"
                cv2.putText(dbg, f"{label} cmd={speed_cmd:.2f}", (10, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                if fsm.last_distance is not None:
                    cv2.putText(dbg, f"d={fsm.last_distance:.2f} m", (10, 50),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
                cv2.putText(dbg, f"kam={d_cam} sonar={d_sonar}", (10, 75),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 200, 0), 1)
                cv2.putText(dbg, time.strftime("%H:%M:%S"), (250, 230),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
                if want_web:
                    web.update(dbg)
                if clips is not None:
                    clips.add(dbg, trigger=stop_event)
                if need_snap:
                    cv2.imwrite(args.snapshot, dbg)
                    last_snap = now
                if not headless:
                    cv2.imshow("Robot Vision - Stop and Go", dbg)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
    finally:
        motors.stop()
        motors.cleanup()
        cam.stop()
        if sonar is not None:
            sonar.close()
        button.close()
        if web is not None:
            web.close()
        if blackbox is not None:
            blackbox.close()
        led.close()
        if not headless:
            cv2.destroyAllWindows()
        log.info("Zatrzymano.")

    if shutdown_requested:
        if args.live:
            log.warning("Wyłączam Raspberry Pi...")
            r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"],
                               capture_output=True, text=True)
            if r.returncode != 0:
                log.error("Nie udało się wyłączyć Pi (%s). Brakuje reguły sudoers?",
                          r.stderr.strip())
        else:
            log.info("Symulacja: przytrzymanie przycisku tylko kończy program (bez wyłączania Pi)")


if __name__ == "__main__":
    main()
