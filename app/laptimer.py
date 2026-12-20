"""マーカーの検出（ArUco。FGM は fpv-gate-marker の fgm）と、ゲート通過（ラップ）の判定。"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
from fgm import FGM_MIN_SIZE_PCT, FGM_TOL, FgmDetector   # FpvGateMarker（別プロジェクト fpv-gate-marker）

MAX_LAP = 999.0  # lap2firebase と同じく 999 秒以上は 999。最初の通過（起点）も 999


# ゲート（ラップを数える）に使う ArUco の ID（固定。0〜3 は TinyViewPlus のマーカーと同じ。設定はしない）。
# 5〜49 はパイロットを見分けるマーカー（app/pilot_markers.py。ゲートとしては数えない）
GATE_IDS = (0, 1, 2, 3, 4)
DETECT_MAX_W = 640      # ArUco はこの幅まで縮めてから探す
ARUCO_IDS = GATE_IDS


@dataclass
class Detection:
    visible: bool                 # 有効なマーカーが見えているか
    corners: list = field(default_factory=list)   # 描画用（有効なマーカーの四隅）
    ids: list = field(default_factory=list)
    gates: frozenset = frozenset()  # セクタータイムのとき、見えているゲートのマーカー（"fgm" / "0"〜"4"）


class MarkerDetector:
    def __init__(self, dictionary: str = "DICT_4X4_50", ids=ARUCO_IDS,
                 min_size_pct: float = 5.0, min_markers: int = 1):
        dict_id = getattr(cv2.aruco, dictionary)
        self.detector = cv2.aruco.ArucoDetector(
            cv2.aruco.getPredefinedDictionary(dict_id), cv2.aruco.DetectorParameters())
        self.ids = set(int(i) for i in ids)
        self.min_size_pct = float(min_size_pct)
        self.min_markers = max(1, int(min_markers))

    def detect(self, frame: np.ndarray) -> Detection:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        # 大きい映像（HDMI 4 in 1 を 1080p で取り込んだ 960×540 など）は幅 DETECT_MAX_W まで縮めて探す（約半分の重さ）。
        # ゲートのマーカーは大きいので縮めても見つかる。大きさの下限は高さに対する割合なので変わらない
        scale = 1.0
        if gray.shape[1] > DETECT_MAX_W:
            scale = DETECT_MAX_W / gray.shape[1]
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        corners, ids, _ = self.detector.detectMarkers(gray)
        if ids is None:
            return Detection(False)
        if scale != 1.0:
            corners = [c / scale for c in corners]
            gray_h = frame.shape[0]
        else:
            gray_h = gray.shape[0]
        min_side = gray_h * self.min_size_pct / 100.0       # 元の映像の座標で比べる
        ok_corners, ok_ids = [], []
        for c, i in zip(corners, ids.flatten()):
            if int(i) not in self.ids:
                continue
            pts = c.reshape(4, 2)
            side = np.mean([np.linalg.norm(pts[k] - pts[(k + 1) % 4]) for k in range(4)])
            if side < min_side:
                continue
            ok_corners.append(pts)
            ok_ids.append(int(i))
        return Detection(len(ok_ids) >= self.min_markers, ok_corners, ok_ids)


def _fgm_detector(cfg: dict) -> FgmDetector:
    return FgmDetector(cfg.get("fgm_line_step", 4), cfg.get("fgm_min_lines", 3),
                       cfg.get("fgm_min_size_pct", FGM_MIN_SIZE_PCT), cfg.get("fgm_tol", FGM_TOL))


# ---- セクタータイム ----
# スタート・S1・S2・S3 のゲートに使えるマーカー（FGM か ArUco の ID 0〜4）。設定の sectors.gates の値
GATE_CHOICES = ("fgm", "0", "1", "2", "3", "4")
SECTOR_NAMES = ("Start", "S1", "S2", "S3")


def sector_gates(cfg: dict | None) -> list[str] | None:
    """設定の sectors（enabled, gates: [スタート, S1, S2, S3]）から、使うときだけゲートのマーカーの並びを返す。
    オフ・おかしい値（同じマーカーを2つのゲートに使っているなど）なら None（いつも通りラップだけ測る）。"""
    if not cfg or not cfg.get("enabled"):
        return None
    gates = [str(g).strip().lower() for g in (cfg.get("gates") or [])]
    if len(gates) != 4 or any(g not in GATE_CHOICES for g in gates) or len(set(gates)) != 4:
        return None
    return gates


class SectorDetector:
    """セクタータイム用: スタート・S1・S2・S3 のどのゲートのマーカーが見えているかを返す。
    FGM を使うゲートがあれば FGM を、ArUco を使うゲートがあればその ID だけを探す。
    Detection.gates に見えているマーカー（"fgm" / "0"〜"4"）が入る。"""

    def __init__(self, cfg: dict, gates: list[str]):
        self.gates = list(gates)
        self.fgm = _fgm_detector(cfg) if "fgm" in gates else None
        ids = [int(g) for g in gates if g != "fgm"]
        # 1つのゲートに ArUco が1枚でも見えれば、そのゲート（min_markers は使わない）
        self.aruco = MarkerDetector(cfg.get("dictionary", "DICT_4X4_50"), ids, cfg.get("min_size_pct", 5), 1) \
            if ids else None

    def detect(self, frame: np.ndarray) -> Detection:
        seen, corners, ids = set(), [], []
        if self.fgm is not None:
            d = self.fgm.detect(frame)
            if d.visible:
                seen.add("fgm")
            corners += list(d.corners)
            ids += list(d.ids)
        if self.aruco is not None:
            d = self.aruco.detect(frame)
            seen.update(str(i) for i in d.ids)
            corners += list(d.corners)
            ids += list(d.ids)
        return Detection(bool(seen), corners, ids, frozenset(seen))


def make_detector(cfg: dict, sectors: dict | None = None):
    """設定の `aruco.marker_type` で検出器を選ぶ（aruco / fgm）。
    セクタータイムを測るとき（sectors）は、ゲートごとのマーカーを見分ける SectorDetector。"""
    gates = sector_gates(sectors)
    if gates:
        return SectorDetector(cfg, gates)
    kind = cfg.get("marker_type", "fgm")
    if kind == "fgm":
        return FgmDetector(cfg.get("fgm_line_step", 4), cfg.get("fgm_min_lines", 3),
                           cfg.get("fgm_min_size_pct", FGM_MIN_SIZE_PCT), cfg.get("fgm_tol", FGM_TOL))
        # ゲートの中心が画面の幅の中央 1/3 にあること（FGM の center）は FGM の既定に任せる（設定は無い）
    return MarkerDetector(cfg.get("dictionary", "DICT_4X4_50"), ARUCO_IDS,
                          cfg.get("min_size_pct", 5), cfg.get("min_markers", 1))


class LapTimer:
    """1ch分のゲート通過判定。

    IDLE → (appear 秒続けて見えた) → SEEN → (見えなくなった) → LOST
    LOST で flicker 秒以内に再び appear 秒続けて見えたら SEEN に戻る。経過したら通過確定。
    appear 秒に満たない検出は誤検出として無視する（LOST の確定は、見えている間だけ待つ）。
    通過時刻は「最後にマーカーが見えたフレームの時刻」。
    """

    IDLE, SEEN, LOST = "IDLE", "SEEN", "LOST"

    def __init__(self, flicker_ms: float = 200, appear_ms: float = 0):
        self.flicker = flicker_ms / 1000.0
        self.appear = appear_ms / 1000.0
        self.reset()

    def reset(self) -> None:
        self.state = self.IDLE
        self.t_last = None        # 最後にマーカーが見えた時刻
        self.t_lost = None        # 見えなくなった時刻
        self.t_appear = None      # SEEN になる前に、続けて見え始めた時刻
        self.last_pass = None     # 前回の通過時刻（None なら次の通過が起点）
        self.start_pass = None    # 起点の通過時刻（トータルのアナウンス用）
        self.lap_count = 0        # 起点からの周回数（アナウンス用）

    def update(self, t: float, visible: bool) -> float | None:
        """フレームごとに呼ぶ。通過が確定したら t_last を返す。"""
        if visible:
            if self.state != self.SEEN:
                if self.t_appear is None:
                    self.t_appear = t
                if t - self.t_appear < self.appear:     # まだ誤検出かもしれない
                    return None
                self.state = self.SEEN
                self.t_appear = None
                self.t_lost = None
            self.t_last = t
            return None
        self.t_appear = None
        if self.state == self.SEEN:
            self.state = self.LOST
            self.t_lost = t
            return None
        if self.state == self.LOST and t - self.t_lost >= self.flicker:
            self.state = self.IDLE
            return self.t_last
        return None

    def check_timeout(self, t: float) -> float | None:
        """映像が途切れたときなど、フレームが来なくても確定させるために呼ぶ。"""
        self.t_appear = None
        if self.state == self.LOST and t - self.t_lost >= self.flicker:
            self.state = self.IDLE
            return self.t_last
        return None

    def on_pass(self, t_pass: float, min_lap: float) -> float | None:
        """通過を受けてラップ（秒）を返す。minLap 以下なら None（無視）。
        最初の通過は 999（起点）を返す。"""
        if self.last_pass is None:
            self.last_pass = self.start_pass = t_pass
            self.lap_count = 0
            return MAX_LAP
        lap = math.floor((t_pass - self.last_pass) * 100) / 100   # 10ms 未満は切り捨て
        if lap > MAX_LAP:
            lap = MAX_LAP
        if lap <= min_lap:
            return None
        self.last_pass = t_pass
        self.lap_count += 1
        return lap

    def total(self, t_pass: float) -> float:
        """起点からのトータル（秒、10ms 未満切り捨て）。"""
        if self.start_pass is None:
            return 0.0
        return math.floor((t_pass - self.start_pass) * 100) / 100


class SectorTracker:
    """1ch 分のセクタータイム。S1・S2・S3 のゲートの通過を LapTimer と同じ方法（見えて→消えて flicker 秒）で決め、
    ラップごとに4つの区間の秒数を出す。S1 = スタート→S1、S2 = S1→S2、S3 = S2→S3、S4 = S3→スタート（次のラップの起点）。
    ゲートを見落としたときは、そのゲートの前後の2区間だけ None にして、両端の通過が分かっている区間は残す
    （例: S1 を見落とすと S1・S2 が None、S3・S4 はそのまま。合算はしない）。
    同じゲートを続けて通った（見え隠れ）ときは最初の通過のまま。後ろのゲートを通った後に前のゲートを通ったとき
    （順番が逆）は、その前のゲートは通らなかったことにする。ラップの起点・確定は ChannelWorker が知らせる。"""

    def __init__(self, gates: list[str], flicker_ms: float = 200, appear_ms: float = 0):
        self.start_key = gates[0]
        self.split_keys = list(gates[1:4])
        self.timers = [LapTimer(flicker_ms, appear_ms) for _ in self.split_keys]
        self.reset()

    def reset(self) -> None:
        """計測をやめた・クリアしたとき。ゲートの見え方も忘れる。"""
        for tm in self.timers:
            tm.reset()
        self.new_lap()

    def new_lap(self) -> None:
        """ラップの起点（スタートの通過）から数え直す。"""
        self.times = [None] * len(self.split_keys)     # このラップで S1〜S3 を通った時刻（通っていなければ None）

    def update(self, t: float, gates_visible, lap_start: float | None) -> list[int]:
        """フレームごとに呼ぶ。gates_visible は見えているマーカー、lap_start はいまのラップの起点（無ければ None）。
        このフレームで記録した S の番号（0〜2。通過の音を鳴らすため）を返す。"""
        out = []
        for k, (key, tm) in enumerate(zip(self.split_keys, self.timers)):
            tp = tm.update(t, key in gates_visible)
            if tp is not None and self._split(k, tp, lap_start):
                out.append(k)
        return out

    def check_timeout(self, t: float, lap_start: float | None) -> list[int]:
        out = []
        for k, tm in enumerate(self.timers):
            tp = tm.check_timeout(t)
            if tp is not None and self._split(k, tp, lap_start):
                out.append(k)
        return out

    def _split(self, k: int, tp: float, lap_start: float | None) -> bool:
        """S の通過を記録したら True。"""
        if lap_start is None or tp <= lap_start or self.times[k] is not None:
            return False                # 起点の前・もう通ったゲート（最初の通過のまま）
        if any(t is not None for t in self.times[k + 1:]):
            return False                # 後ろのゲートを先に通った: 順番が逆なので数えない
        self.times[k] = tp
        return True

    def progress(self, lap_start: float | None):
        """いまのラップで分かっている S1〜S3 の秒数（両端の通過が分かっていなければ None）。
        S を1つも通っていなければ None（S4 はスタートを通るまで分からない）。"""
        if lap_start is None or all(t is None for t in self.times):
            return None
        pts = [lap_start] + self.times
        return tuple(math.floor((b - a) * 100) / 100 if a is not None and b is not None and b > a else None
                     for a, b in zip(pts, pts[1:]))

    def finish(self, t_pass: float, lap_start: float | None):
        """スタートを通ってラップが決まったときに呼ぶ。4つの区間の秒数（10ms 未満切り捨て）を返す。
        両端の通過が分からない区間は None。1つも分からなければ None。次のラップを数え始める。"""
        out = None
        if lap_start is not None:
            pts = [lap_start] + self.times + [t_pass]
            secs = tuple(math.floor((b - a) * 100) / 100 if a is not None and b is not None and b > a else None
                         for a, b in zip(pts, pts[1:]))
            out = secs if any(s is not None for s in secs) else None
        self.new_lap()
        return out
