"""HDMI の 4 in 1 受信器（4 ch を 2×2 に並べた1本の映像）を、4 つの ch に分ける。

受信器の HDMI を USB の HDMI キャプチャで取り込み、1つのスレッドで読んだフレームを
左上・右上・左下・右下の4つに切り分けて、ch ごとの ChannelWorker に渡す。
ChannelWorker からは cv2.VideoCapture と同じように見える（isOpened / read / release / get）。
"""
from __future__ import annotations

import logging
import threading
import time

import cv2

log = logging.getLogger(__name__)

POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
# 既定の切り分け（映像の幅・高さに対する割合 x, y, w, h）。2×2 の等分
DEFAULT_TILES = [[0.0, 0.0, 0.5, 0.5], [0.5, 0.0, 0.5, 0.5], [0.0, 0.5, 0.5, 0.5], [0.5, 0.5, 0.5, 0.5]]
READ_TIMEOUT = 0.5      # ch 側がこれだけ新しいフレームを待っても来なければ、読めなかったことにする
REOPEN_SEC = 2.0
OPEN_WAIT_SEC = 3.0     # ch 側がキャプチャの開くのを待つ時間（開けなければ ch 側も開き直しを待つ）
LOST_FAILS = 30         # 続けてこの回数読めなければ開き直す


def tile_rects(cfg: dict | None) -> list[tuple[float, float, float, float]]:
    """設定の tiles（4つの [x, y, w, h]、割合）を確かめて返す。おかしければ既定の 2×2。"""
    tiles = (cfg or {}).get("tiles") or DEFAULT_TILES
    out = []
    try:
        for t in tiles[:4]:
            x, y, w, h = (float(v) for v in t)
            if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 - x + 1e-9 and 0 < h <= 1 - y + 1e-9):
                raise ValueError(t)
            out.append((x, y, w, h))
    except (TypeError, ValueError) as e:
        log.warning("quad.tiles is not valid (%s). Using the 2x2 split", e)
        return [tuple(t) for t in DEFAULT_TILES]
    if len(out) < 4:
        log.warning("quad.tiles needs 4 entries. Using the 2x2 split")
        return [tuple(t) for t in DEFAULT_TILES]
    return out


def crop(frame, rect):
    """frame から割合の rect を切り出す（コピーを返す。ch 側で描いたり持ち続けたりするため）。"""
    h, w = frame.shape[:2]
    x, y, tw, th = rect
    x0, y0 = int(round(x * w)), int(round(y * h))
    x1, y1 = min(w, int(round((x + tw) * w))), min(h, int(round((y + th) * h)))
    return frame[y0:y1, x0:x1].copy()


def configure_capture(cap, cfg: dict) -> None:
    """HDMI キャプチャに FOURCC・解像度・fps を頼む。
    HDMI キャプチャは MJPG でないと 720p 以上で fps が出ないことが多い。DirectShow では解像度を変えると
    形式が YUY2 に戻ることがある（Hagibis の 1280×720 は YUY2 になり、USB 2.0 の帯域で 20fps しか出なかった）ので、
    解像度と fps の後にもう一度 FOURCC を頼む。"""
    fourcc = str(cfg.get("fourcc", "MJPG") or "")
    code = cv2.VideoWriter_fourcc(*fourcc) if len(fourcc) == 4 else None
    if code is not None:
        cap.set(cv2.CAP_PROP_FOURCC, code)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.get("width", 1280))
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.get("height", 720))
    cap.set(cv2.CAP_PROP_FPS, cfg.get("fps", 30))
    if code is not None and int(cap.get(cv2.CAP_PROP_FOURCC)) != code:
        cap.set(cv2.CAP_PROP_FOURCC, code)


class QuadSource:
    """4 分割の映像を1つ読み、ch ごとに切り分けて渡す。source はデバイス番号か動画ファイルのパス（テスト用）。"""

    def __init__(self, source, backend: int | None, capture_cfg: dict, tiles=None):
        self.source = source
        self.backend = backend
        self.capture_cfg = capture_cfg or {}
        self.tiles = list(tiles or tile_rects(None))
        self.cond = threading.Condition()
        self.frame = None
        self.seq = 0
        self.frame_t = 0.0
        self.opened = False
        self.ended = False          # 動画ファイルを最後まで読んだ
        self.fps = 0.0              # 取り込みの fps（キャプチャ全体）
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="quad", daemon=True)

    # ---- 外部から呼ぶ ----
    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self.cond:
            self.cond.notify_all()
        self._thread.join(timeout=3)

    def tile(self, n: int) -> "TileSource":
        return TileSource(self, n)

    # ---- スレッド本体 ----
    def _open(self):
        if isinstance(self.source, str):
            return cv2.VideoCapture(self.source)
        cap = cv2.VideoCapture(self.source, self.backend) if self.backend is not None \
            else cv2.VideoCapture(self.source)
        configure_capture(cap, self.capture_cfg)
        return cap

    def _set_open(self, on: bool):
        with self.cond:
            self.opened = on
            self.cond.notify_all()

    def _run(self):
        is_file = isinstance(self.source, str)
        cap, fails = None, 0
        fps_count, fps_t0 = 0, time.monotonic()
        file_interval, file_next = 0.0, 0.0
        while not self._stop.is_set():
            if cap is None or not cap.isOpened():
                cap = self._open()
                if not cap.isOpened():
                    self._set_open(False)
                    log.warning("quad: cannot open the HDMI capture. Retrying in %.0f s", REOPEN_SEC)
                    self._stop.wait(REOPEN_SEC)
                    continue
                fails = 0
                self._set_open(True)
                if is_file:
                    file_interval = 1.0 / (cap.get(cv2.CAP_PROP_FPS) or 30)
                    file_next = time.monotonic()
                else:
                    log.info("quad: HDMI capture %dx%d %.0f fps",
                             cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT),
                             cap.get(cv2.CAP_PROP_FPS))
            ok, frame = cap.read()
            t = time.monotonic()
            if not ok or frame is None:
                if is_file:         # 動画ファイルは最後まで読んだら止める
                    with self.cond:
                        self.ended = True
                        self.cond.notify_all()
                    self._stop.wait(0.2)
                    continue
                fails += 1
                if fails > LOST_FAILS:
                    log.warning("quad: HDMI capture video lost. Reconnecting")
                    cap.release()
                    cap = None
                    self._set_open(False)
                    self._stop.wait(REOPEN_SEC)
                else:
                    self._stop.wait(0.01)
                continue
            fails = 0
            with self.cond:
                self.frame, self.frame_t = frame, t
                self.seq += 1
                self.cond.notify_all()
            fps_count += 1
            if t - fps_t0 >= 1.0:
                self.fps = fps_count / (t - fps_t0)
                fps_count, fps_t0 = 0, t
            if is_file:             # 動画ファイルは実時間で読む
                file_next += file_interval
                wait = file_next - time.monotonic()
                if wait > 0:
                    self._stop.wait(wait)
        if cap is not None:
            cap.release()
        self._set_open(False)

    def wait_open(self, timeout: float = OPEN_WAIT_SEC) -> bool:
        """キャプチャが開くまで待つ（ch の取り込みを先に始めても、最初のフレームから読めるように）。"""
        deadline = time.monotonic() + timeout
        with self.cond:
            while not self.opened and not self._stop.is_set():
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            return self.opened

    def wait_frame(self, after_seq: int, timeout: float = READ_TIMEOUT):
        """after_seq より新しいフレームを待って (seq, frame) を返す。来なければ (after_seq, None)。"""
        deadline = time.monotonic() + timeout
        with self.cond:
            while self.seq <= after_seq and not self._stop.is_set() and not self.ended:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            if self.seq > after_seq and self.frame is not None:
                return self.seq, self.frame
            return after_seq, None


class TileSource:
    """ChannelWorker の source に渡すもの。open() で cv2.VideoCapture の代わりになるものを返す。"""

    def __init__(self, quad: QuadSource, n: int):
        self.quad = quad
        self.n = n

    def open(self) -> "TileCapture":
        self.quad.wait_open()
        return TileCapture(self.quad, self.n)

    def __str__(self) -> str:
        return f"quad:{POSITIONS[self.n]}"


class TileCapture:
    """4 分割の1つ。cv2.VideoCapture と同じ呼び方で、新しいフレームが来るたびに自分の部分を返す。"""

    def __init__(self, quad: QuadSource, n: int):
        self.quad = quad
        self.n = n
        self._seq = quad.seq        # 開いたときより後のフレームから返す

    def isOpened(self) -> bool:
        return self.quad.opened

    def read(self):
        self._seq, frame = self.quad.wait_frame(self._seq)
        if frame is None:
            return False, None
        return True, crop(frame, self.quad.tiles[self.n])

    def get(self, prop):
        return 0.0

    def release(self):
        pass        # キャプチャは QuadSource が持つ（App が止める）
