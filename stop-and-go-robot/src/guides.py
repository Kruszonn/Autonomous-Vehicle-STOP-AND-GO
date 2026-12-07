import json
import logging
import math
import os

import cv2
import numpy as np

log = logging.getLogger(__name__)

DEFAULTS = {
    "enabled": True,
    "cam_height_m": 0.20,     # wysokość obiektywu nad podłogą
    "tilt_deg": 10.0,         # pochylenie kamery w dół (0 = patrzy poziomo)
    "cam_offset_m": 0.05,     # o ile kamera jest cofnięta względem przedniej krawędzi robota
    "robot_width_m": 0.40,    # szerokość robota
    "margin_m": 0.05,         # zapas z każdej strony
    "focal_px": 265.0,        # ogniskowa w pikselach dla 320x240
}
LIMITS = {
    "cam_height_m": (0.03, 1.0),
    "tilt_deg": (-15.0, 60.0),
    "cam_offset_m": (0.0, 0.5),
    "robot_width_m": (0.10, 1.0),
    "margin_m": (0.0, 0.30),
    "focal_px": (100.0, 1000.0),
}


class GuideLines:
    """Linie pomocnicze jak w kamerze cofania: pokazują na obrazie, którędy
    przejadą boki robota, oraz gdzie wypadają progi STOP i SLOWING."""

    def __init__(self, path="guides.json", width=320, height=240, focal_px=None):
        self.path = path
        self.img_w, self.img_h = width, height
        self.cfg = dict(DEFAULTS)
        if focal_px:
            self.cfg["focal_px"] = float(focal_px)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.update(json.load(f))
                log.info("Linie pomocnicze z %s", path)
            except (OSError, ValueError) as e:
                log.warning("Nie udało się wczytać %s (%s) - wartości domyślne", path, e)

    def update(self, data):
        """Przyjmuje nowe ustawienia (z panelu albo pliku), przycina je do LIMITS."""
        for key, (lo, hi) in LIMITS.items():
            if key in data:
                try:
                    self.cfg[key] = min(max(float(data[key]), lo), hi)
                except (TypeError, ValueError):
                    pass
        if "enabled" in data:
            self.cfg["enabled"] = bool(data["enabled"])
        return self.cfg

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=2)
        log.info("Zapisano linie pomocnicze: %s", self.path)

    def project(self, x_m, d_front_m):
        """Punkt na podłodze -> piksel (u, v).
        x_m: przesunięcie w bok od osi robota (+ w prawo),
        d_front_m: odległość przed przednią krawędzią robota."""
        c = self.cfg
        z = d_front_m + c["cam_offset_m"]               # odległość od kamery w poziomie
        h = c["cam_height_m"]
        th = math.radians(c["tilt_deg"])
        z_cam = z * math.cos(th) + h * math.sin(th)     # oś optyczna (do przodu)
        y_cam = h * math.cos(th) - z * math.sin(th)     # w dół w układzie kamery
        if z_cam <= 0.01:
            return None                                 # punkt za kamerą
        u = self.img_w / 2 + c["focal_px"] * x_m / z_cam
        v = self.img_h / 2 + c["focal_px"] * y_cam / z_cam
        if abs(u) > 10000 or abs(v) > 10000:
            return None
        return int(round(u)), int(round(v))

    def draw(self, img, d_stop, d_slow):
        c = self.cfg
        if not c["enabled"]:
            return
        half = c["robot_width_m"] / 2 + c["margin_m"]

        # boki robota: od samej przedniej krawędzi do 2 m przed robotem
        for side in (-1, 1):
            pts = [self.project(side * half, d / 100) for d in range(0, 201, 5)]
            pts = [p for p in pts if p is not None]
            if len(pts) >= 2:
                cv2.polylines(img, [np.array(pts, np.int32)], False, (0, 220, 0), 2)

        # poprzeczki: próg STOP (czerwona), SLOWING (pomarańczowa), 1 m (biała)
        ticks = [(d_stop, (0, 0, 255)), (d_slow, (0, 165, 255))]
        if abs(d_slow - 1.0) > 0.1 and abs(d_stop - 1.0) > 0.1:
            ticks.append((1.0, (255, 255, 255)))
        for d, color in ticks:
            a = self.project(-half, d)
            b = self.project(half, d)
            if a is None or b is None:
                continue
            cv2.line(img, a, b, color, 1)
            # etykieta przy prawym końcu, ale zawsze w obrębie obrazu
            if 0 <= b[1] < self.img_h:
                x = min(max(b[0] + 3, 0), self.img_w - 30)
                cv2.putText(img, f"{d:.2f}", (x, b[1] + 4),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, color, 1)
