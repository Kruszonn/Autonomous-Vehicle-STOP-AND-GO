import threading
import time
import logging

import cv2

log = logging.getLogger(__name__)


class Camera:
    def __init__(self, src=0, width=320, height=240, fps=20, rotate180=False):
        self.width, self.height, self.fps = width, height, fps
        self.rotate180 = rotate180         # kamera zamontowana do góry nogami
        self._soft_rotate = False          # obracanie w OpenCV (tylko gdy ISP nie może)
        self.lock = threading.Lock()
        self.frame = None
        self.frame_id = 0
        self.frame_time = 0.0
        self.running = False
        self._thread = None
        self.use_picam2 = False
        self.cap = None

        try:
            from picamera2 import Picamera2
            self.picam2 = Picamera2()
            frame_us = int(1_000_000 / fps)
            extra = {}
            if rotate180:
                from libcamera import Transform
                extra["transform"] = Transform(hflip=1, vflip=1)   # obrót 180 st. w ISP
            config = self.picam2.create_video_configuration(
                main={"size": (width, height), "format": "RGB888"},
                **extra,
                # pełna matryca IMX219 z binningiem 2x2 -> pełny kąt widzenia
                # (tryb 640x480 to tylko wycinek ze środka matrycy)
                sensor={"output_size": (1640, 1232), "bit_depth": 10},
                controls={"FrameDurationLimits": (frame_us, frame_us)},
                buffer_count=2,
            )
            self.picam2.configure(config)
            self.picam2.start()
            self.use_picam2 = True
            log.info("Kamera: Picamera2 (CSI) uruchomiona%s", ", obraz obrócony o 180°" if rotate180 else "")
        except Exception as e:
            log.warning("Picamera2 niedostępna (%s), fallback na V4L2", e)
            self.cap = cv2.VideoCapture(src, cv2.CAP_V4L2)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            self.cap.set(cv2.CAP_PROP_FPS, fps)
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self._soft_rotate = rotate180

    def _reader(self):
        while self.running:
            try:
                if self.use_picam2:
                    # "RGB888" w libcamera = bajty w kolejności B,G,R -> to już jest BGR dla OpenCV
                    frame = self.picam2.capture_array()
                else:
                    ok, frame = self.cap.read()
                    if not ok:
                        time.sleep(0.01)
                        continue
            except Exception as e:
                log.error("Błąd odczytu kamery: %s", e)
                time.sleep(0.1)
                continue
            if self._soft_rotate:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            with self.lock:
                self.frame = frame
                self.frame_id += 1
                self.frame_time = time.monotonic()

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        return self

    def get_latest(self):
        """Zwraca (klatka_BGR, id_klatki, czas_klatki) albo (None, 0, 0.0)."""
        with self.lock:
            if self.frame is None:
                return None, 0, 0.0
            return self.frame.copy(), self.frame_id, self.frame_time

    def stop(self):
        self.running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self.use_picam2:
            self.picam2.stop()
        elif self.cap is not None and self.cap.isOpened():
            self.cap.release()
