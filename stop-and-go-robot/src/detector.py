import cv2
import numpy as np


class Detector:
    def __init__(self, frame_width=320, frame_height=240,
                 min_weight=0.5, scale=1.1):
        self.width = frame_width
        self.height = frame_height
        self.min_weight = min_weight   # próg pewności detekcji HOG
        self.scale = scale             # krok piramidy skal (1.1 ~2x szybciej niż 1.05)

        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        # Trapezowa strefa ROI przed robotem
        self.roi_points = np.array([
            [int(self.width * 0.1), self.height],
            [int(self.width * 0.3), int(self.height * 0.4)],
            [int(self.width * 0.7), int(self.height * 0.4)],
            [int(self.width * 0.9), self.height],
        ], np.int32)

        self.last_bbox = None

    def update(self, frame_gray):
        if frame_gray is None:
            return None

        boxes, weights = self.hog.detectMultiScale(
            frame_gray, winStride=(8, 8), padding=(4, 4), scale=self.scale)
        weights = np.ravel(weights)

        best_box = None
        max_area = 0
        for (x, y, w, h), wt in zip(boxes, weights):
            if float(wt) < self.min_weight:
                continue                                   # słaba detekcja - odrzuć
            cx = float(x + w / 2.0)                        # środek dolnej krawędzi
            cy = float(y + h)                              # = punkt "stóp"
            if cv2.pointPolygonTest(self.roi_points, (cx, cy), False) >= 0:
                area = int(w) * int(h)
                if area > max_area:
                    max_area = area
                    best_box = (int(x), int(y), int(w), int(h))

        self.last_bbox = best_box
        return best_box

    def draw_debug(self, frame_color):
        debug_frame = frame_color.copy()
        cv2.polylines(debug_frame, [self.roi_points], isClosed=True,
                      color=(0, 255, 255), thickness=1)
        if self.last_bbox is not None:
            x, y, w, h = self.last_bbox
            cv2.rectangle(debug_frame, (x, y), (x + w, y + h), (0, 255, 0), 2)
        return debug_frame
