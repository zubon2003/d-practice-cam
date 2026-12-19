"""QRコードからパイロット名を読む（ドローン起動時に映像へ表示されるQR）。"""
from __future__ import annotations

import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

MAX_NAME_LEN = 32
UPSCALE_MAX = 960       # これ以下の大きさの映像は、読めなければ 2 倍に拡大して読み直す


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
        name, pts = self._decode(gray)
        if not name and max(gray.shape[:2]) <= UPSCALE_MAX:
            # 小さい映像（HDMI 4 in 1 の 1 画面など）では QR の 1 マスが 2〜3 画素しかなく読めないことがあるので、
            # 2 倍に拡大し、ぼかしてから場所ごとに白黒にして読み直す（OSD の QR はマスの形が崩れているので、
            # そのまま拡大しただけでは読めないことが多い。実機の HDMI 4 in 1 を 1080p で取り込んだ1画面で
            # 拡大だけ 4/20、白黒にもすると 17/20。読めたときは時間がかかる処理を省く）
            big = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            big = cv2.adaptiveThreshold(cv2.GaussianBlur(big, (0, 0), 1.6), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                        cv2.THRESH_BINARY, 63, 0)
            name, pts = self._decode(big)
            if pts is not None:
                pts = pts / 2.0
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
