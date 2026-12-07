import csv
import glob
import logging
import os
import threading
import time
from collections import deque

import cv2

log = logging.getLogger(__name__)


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, float):
        return round(v, 3)
    return v


class CsvLogger:
    """Czarna skrzynka: jeden wiersz CSV na każdą przetworzoną klatkę."""

    FIELDS = ["t_s", "czas", "tryb", "omijanie", "uzbrojony", "zrodlo", "stan", "d_kam", "d_sonar",
              "awaria_sonaru", "d_fuzja", "d_filtr", "cel", "cmd", "lewy", "prawy", "fps",
              "d_stop", "d_slow"]

    def __init__(self, out_dir="logs", keep_runs=30):
        os.makedirs(out_dir, exist_ok=True)
        self._cleanup(out_dir, keep_runs)
        self.path = os.path.join(out_dir, time.strftime("run_%Y%m%d_%H%M%S.csv"))
        self._f = open(self.path, "w", newline="", encoding="utf-8")
        self._w = csv.writer(self._f)
        self._w.writerow(self.FIELDS)
        self._t0 = time.monotonic()
        self._last_flush = self._t0
        log.info("Czarna skrzynka: %s", self.path)

    @staticmethod
    def _cleanup(out_dir, keep_runs):
        runs = sorted(glob.glob(os.path.join(out_dir, "run_*.csv")))
        for old in runs[:max(0, len(runs) - (keep_runs - 1))]:
            try:
                os.remove(old)
                png = old[:-4] + ".png"
                if os.path.exists(png):
                    os.remove(png)
            except OSError:
                pass

    def write(self, **row):
        now = time.monotonic()
        row["t_s"] = now - self._t0
        row["czas"] = time.strftime("%H:%M:%S")
        self._w.writerow([_fmt(row.get(k)) for k in self.FIELDS])
        if now - self._last_flush >= 1.0:          # zapis na kartę co 1 s
            self._f.flush()
            self._last_flush = now

    def close(self):
        self._f.flush()
        self._f.close()


class ClipRecorder:
    """Zapisuje krótkie wideo (pre_s przed + post_s po) przy każdym wejściu w STOP."""

    def __init__(self, out_dir="logs/clips", fps=20, pre_s=3.0, post_s=3.0, keep_clips=50):
        os.makedirs(out_dir, exist_ok=True)
        self.out_dir = out_dir
        self.fps = fps
        self.keep_clips = keep_clips
        self._pre = deque(maxlen=int(pre_s * fps))
        self._post_frames = int(post_s * fps)
        self._current = None
        self._left = 0

    def add(self, frame, trigger=False):
        if self._current is not None:                # trwa nagrywanie "po zdarzeniu"
            self._current.append(frame)
            self._left -= 1
            if self._left <= 0:
                frames, self._current = self._current, None
                threading.Thread(target=self._write, args=(frames,), daemon=True).start()
        elif trigger:
            self._current = list(self._pre) + [frame]
            self._left = self._post_frames
            self._pre.clear()
            return
        self._pre.append(frame)

    def _write(self, frames):
        path = os.path.join(self.out_dir, time.strftime("stop_%Y%m%d_%H%M%S.avi"))
        h, w = frames[0].shape[:2]
        vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), self.fps, (w, h))
        for f in frames:
            vw.write(f)
        vw.release()
        log.info("Zapisano klip zdarzenia STOP: %s (%d klatek)", path, len(frames))
        clips = sorted(glob.glob(os.path.join(self.out_dir, "stop_*.avi")))
        for old in clips[:max(0, len(clips) - self.keep_clips)]:
            try:
                os.remove(old)
            except OSError:
                pass
