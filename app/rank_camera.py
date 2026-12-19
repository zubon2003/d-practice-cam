"""ランキングのウィンドウに出す2台目のカメラ（コース全体を映す UVC カメラ）。比較明合成で機体の光の軌跡を残せる。

比較明合成（lighten）: 画素ごとに、それまでの合成とその時のフレームの明るい方を残す（cv2.max）。
残像は trail_sec 秒で、真っ白が真っ黒になる速さで線形に暗くする（1フレームで1段に満たない分は持ち越すので、
60fps で 10 秒のようなゆっくりした減り方も 8 ビットで表せる）。trail_sec が 0 なら消えない（C キーで消すまで）。
atem_pinp_overlay の比較明合成と同じ計算。

カメラはデバイスパス（つないでいる USB ポート）で選び、無ければデバイス名（部分一致）で探す。
選んだカメラは受信器の検索から外す（同じ型のカメラを受信器にも使っていることがあるため。main.find_devices）。
"""
from __future__ import annotations

import logging
import threading
import time

import cv2
import numpy as np

from .receivers import Receiver, list_devices

log = logging.getLogger(__name__)

REOPEN_SEC = 2.0        # 開けない・映像が止まったときに開き直す間隔
LOST_FAILS = 30         # 続けて読めなかったら開き直す
NO_SIGNAL_SEC = 1.5     # これ以上フレームが来なければ NO SIGNAL
MAX_TRAIL_SEC = 60.0


def find_camera(cfg: dict, devices: list[Receiver] | None = None) -> Receiver | None:
    """設定のカメラを探す。デバイスパスが一致するものを優先し、無ければ名前（部分一致）の最初の1台。"""
    path = str(cfg.get("device_path") or "")
    name = str(cfg.get("device_name") or "").strip().lower()
    if not path and not name:
        return None
    devices = list_devices() if devices is None else devices
    if path:
        for d in devices:
            if d.path and d.path == path:
                return d
    if name:
        for d in sorted(devices, key=lambda d: (d.path or "~", d.index)):
            if name in d.name.lower():
                return d
    return None


class Lighten:
    """比較明合成の計算（スレッドとは別にしてテストできるようにする）。"""

    def __init__(self, trail_sec: float = 3.0):
        self.trail_sec = trail_sec
        self.acc: np.ndarray | None = None
        self._carry = 0.0
        self._last_t = 0.0

    def reset(self):
        self.acc = None
        self._carry = 0.0

    def add(self, frame: np.ndarray, t: float) -> np.ndarray:
        """frame（時刻 t 秒）を重ね、合成した画像を返す（返した配列は次の add で書き換わる）。"""
        dt = min(max(t - self._last_t, 0.0), 0.2) if self._last_t else 0.0
        self._last_t = t
        if self.acc is None or self.acc.shape != frame.shape:
            self.acc = frame.copy()
            self._carry = 0.0
            return self.acc
        if self.trail_sec > 0:
            self._carry += 255.0 * dt / min(max(self.trail_sec, 0.1), MAX_TRAIL_SEC)
            k = int(self._carry)
            if k >= 1:
                self._carry -= k
                cv2.subtract(self.acc, (k, k, k, 0), self.acc)
        cv2.max(self.acc, frame, self.acc)
        return self.acc


class RankCamera:
    """カメラを別スレッドで読み、最新の画像（比較明合成がオンなら合成したもの）を持っておく。
    source はデバイス番号か動画ファイルのパス（テスト用）。"""

    def __init__(self, source, backend: int | None, cfg: dict, name: str = ""):
        self.source = source
        self.backend = backend
        self.cfg = dict(cfg or {})
        self.name = name or str(source)
        self.lighten_on = bool(self.cfg.get("lighten", True))
        self._lighten = Lighten(float(self.cfg.get("trail_sec", 3.0) or 0))
        self._lock = threading.Lock()
        self._image: np.ndarray | None = None
        self.seq = 0
        self.frame_t = 0.0
        self.fps = 0.0
        self._reset = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="rank-camera", daemon=True)

    # ---- 外部から呼ぶ ----
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)

    def reset_trail(self):
        """残像を消す（C キー）。次のフレームから重ね直す。"""
        self._reset = True

    def latest(self):
        """(seq, 画像)。まだ無ければ (0, None)。画像はコピーなので書き換えてよい。"""
        with self._lock:
            return self.seq, (None if self._image is None else self._image.copy())

    def no_signal(self) -> bool:
        return not self.frame_t or time.monotonic() - self.frame_t > NO_SIGNAL_SEC

    def label(self) -> str:
        """映像の隅に出す説明。"""
        if not self.lighten_on:
            return "LIVE"
        sec = self._lighten.trail_sec
        return f"LIGHTEN {sec:g}s (C: clear)" if sec > 0 else "LIGHTEN HOLD (C: clear)"

    # ---- スレッド本体 ----
    def _open(self):
        if isinstance(self.source, str):
            return cv2.VideoCapture(self.source)
        cap = cv2.VideoCapture(self.source, self.backend) if self.backend is not None \
            else cv2.VideoCapture(self.source)
        fourcc = str(self.cfg.get("fourcc", "MJPG") or "")
        if len(fourcc) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.get("width", 1280))
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.get("height", 720))
        cap.set(cv2.CAP_PROP_FPS, self.cfg.get("fps", 30))
        return cap

    def _run(self):
        is_file = isinstance(self.source, str)
        cap, fails = None, 0
        fps_count, fps_t0 = 0, time.monotonic()
        interval, next_t = 0.0, 0.0
        while not self._stop.is_set():
            if cap is None or not cap.isOpened():
                cap = self._open()
                if not cap.isOpened():
                    log.warning("ranking camera: cannot open %s. Retrying in %.0f s", self.name, REOPEN_SEC)
                    self._stop.wait(REOPEN_SEC)
                    continue
                fails = 0
                interval = 1.0 / (cap.get(cv2.CAP_PROP_FPS) or 30) if is_file else 0.0
                next_t = time.monotonic()
                log.info("ranking camera: %s %dx%d %.0f fps", self.name, cap.get(cv2.CAP_PROP_FRAME_WIDTH),
                         cap.get(cv2.CAP_PROP_FRAME_HEIGHT), cap.get(cv2.CAP_PROP_FPS))
            ok, frame = cap.read()
            t = time.monotonic()
            if not ok or frame is None:
                if is_file:             # 動画ファイルは最初から繰り返す
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    self._stop.wait(0.05)
                    continue
                fails += 1
                if fails > LOST_FAILS:
                    log.warning("ranking camera: video lost. Reconnecting")
                    cap.release()
                    cap = None
                    self._stop.wait(REOPEN_SEC)
                else:
                    self._stop.wait(0.01)
                continue
            fails = 0
            if self._reset:
                self._reset = False
                self._lighten.reset()
            image = self._lighten.add(frame, t).copy() if self.lighten_on else frame
            with self._lock:
                self._image, self.frame_t = image, t
                self.seq += 1
            fps_count += 1
            if t - fps_t0 >= 1.0:
                self.fps = fps_count / (t - fps_t0)
                fps_count, fps_t0 = 0, t
            if is_file:                 # 動画ファイルは実時間で読む
                next_t += interval
                wait = next_t - time.monotonic()
                if wait > 0:
                    self._stop.wait(wait)
        if cap is not None:
            cap.release()
