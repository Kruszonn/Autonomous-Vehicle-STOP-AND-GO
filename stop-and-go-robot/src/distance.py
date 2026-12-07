import logging
import os

import numpy as np

log = logging.getLogger(__name__)


class DistanceEstimator:
    def __init__(self, calib_file=None):
        self.focal_length_px = 280.0   # dla 320x240
        # Szerokość RAMKI HOG w metrach (nie barków!): ramka 64x128 obejmuje margines,
        # dla osoby ~1.75 m wychodzi ~1.15 m. Skalibruj na swoich nagraniach.
        self.real_width_m = 1.15

        if calib_file and os.path.exists(calib_file):
            try:
                with np.load(calib_file) as data:
                    if "focal_length" in data:
                        self.focal_length_px = float(data["focal_length"])
                    if "real_width" in data:
                        self.real_width_m = float(data["real_width"])
                log.info("Kalibracja z %s: f=%.1f px, W=%.2f m",
                         calib_file, self.focal_length_px, self.real_width_m)
            except Exception as e:
                log.warning("Błąd odczytu %s (%s) - wartości domyślne", calib_file, e)
        else:
            log.warning("Brak pliku kalibracji %s - wartości domyślne", calib_file)

    def estimate(self, bbox):
        if bbox is None:
            return None
        _, _, w_px, _ = bbox
        if w_px <= 0:
            return None
        return round((self.real_width_m * self.focal_length_px) / float(w_px), 2)
