"""QRコードからパイロット名を読む（ドローン起動時に映像へ表示されるQR）。"""
from __future__ import annotations

import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

MAX_NAME_LEN = 32
UPSCALE_MAX = 960       # これ以下の大きさの映像（受信器の1画面）は、QR の位置を探してからその周りを読む
ROI_MARGIN = 0.25       # 見つけた QR の周りをどれだけ広げて読むか（QR の大きさに対する割合）


def clean_name(text: str) -> str:
    """QRの文字列をパイロット名として使える形にする（制御文字を除き、前後の空白を取り、長さを制限）。"""
    s = "".join(ch for ch in (text or "") if ch.isprintable()).strip()
    return s[:MAX_NAME_LEN]


class QRReader:
    def __init__(self):
        self.detector = cv2.QRCodeDetector()

    def read(self, frame: np.ndarray) -> tuple[str, np.ndarray | None]:
        """パイロット名と QR の四隅を返す。読めなければ ("", None)。"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        if max(gray.shape[:2]) > UPSCALE_MAX:
            return self._decode(gray)
        # 受信器の映像（HDMI 4 in 1 の 1 画面など）の OSD の QR は小さく、マスの形も崩れているので、そのままでは
        # 位置も見つからない。まず場所ごとに白黒にした等倍の画像で QR の位置だけを探し（軽い）、見つかったときだけ、
        # その周りを読む（そのまま → 2 倍に拡大し、ぼかしてから白黒にして）。画面全体を 2 倍にして読むより約 3 倍軽い
        # （1080p の1画面で、QR が無いとき 92 → 31 ms）。実機の HDMI 4 in 1 を 1080p で取り込んだ1画面で、
        # 拡大だけでは 4/20、白黒にもすると 17/20 読めた
        try:
            found, loc = self.detector.detect(cv2.adaptiveThreshold(
                cv2.GaussianBlur(gray, (0, 0), 0.8), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 0))
        except cv2.error:
            found, loc = False, None
        if not found or loc is None:
            return "", None
        p = loc.reshape(-1, 2)
        span = p.max(axis=0) - p.min(axis=0)
        x0, y0 = np.maximum(p.min(axis=0) - span * ROI_MARGIN, 0).astype(int)
        x1, y1 = np.minimum(p.max(axis=0) + span * ROI_MARGIN, (gray.shape[1], gray.shape[0])).astype(int)
        roi = gray[y0:y1, x0:x1]
        if roi.size == 0:
            return "", None
        name, pts = self._decode(roi)
        if not name:
            big = cv2.resize(roi, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            big = cv2.adaptiveThreshold(cv2.GaussianBlur(big, (0, 0), 1.6), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                        cv2.THRESH_BINARY, 63, 0)
            name, pts = self._decode(big)
            if pts is not None:
                pts = pts / 2.0
        if pts is not None:
            pts = pts + np.array([x0, y0], np.float32)       # 画面全体の座標に戻す
        return name, pts

    def _decode(self, gray: np.ndarray) -> tuple[str, np.ndarray | None]:
        try:
            text, pts, _ = self.detector.detectAndDecode(gray)
        except cv2.error as e:
            log.debug("QR read failed: %s", e)
            return "", None
        name = clean_name(text)
        if not name or pts is None:
            return "", None
        return name, pts.reshape(4, 2)
