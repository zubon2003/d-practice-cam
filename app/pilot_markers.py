"""ArUco のマーカー2つでパイロットを見分ける（pilot.yaml に登録）。

ゲートのマーカー（ラップを数える）は ID 0〜4（laptimer.GATE_IDS）。ID 5〜49（PILOT_IDS）はパイロット用で、
pilot.yaml に「番号・名前・マーカー2つ」を登録しておく（同じ ID を2つでもよい。MADSYSTEM の割り振りは
No.1 = 5/5、No.2 = 5/6 … No.45 = 5/49、No.46 = 6/6 … のように a ≦ b の組を順に並べたもの）。待機中（計測していない、またはその ch がまだスタートしていない）に、
登録した2つの ID が同じフレームに両方見えたら、その ch のパイロット名にする（QR と同じ扱い）。

pilot.yaml（config.yaml と同じフォルダ。書き換えたら次に読むときに読み直す）:

    pilots:
      - no: 198
        name: zubon2003
        markers: [9, 32]
"""
from __future__ import annotations

import logging
import os
from collections import Counter

import cv2
import numpy as np
import yaml

log = logging.getLogger(__name__)

PILOT_FILE = "pilot.yaml"
PILOT_IDS = range(5, 50)        # パイロット用の ID（DICT_4X4_50 の 5〜49）
DICTIONARY = "DICT_4X4_50"


def parse_pilots(data) -> dict:
    """pilot.yaml の中身から {(id1, id2)（小さい順）: (no, name)} を作る。おかしな行は飛ばしてログに書く。"""
    out = {}
    rows = (data or {}).get("pilots") if isinstance(data, dict) else None
    for i, row in enumerate(rows or []):
        try:
            name = str(row.get("name") or "").strip()
            ids = [int(x) for x in row.get("markers") or []]
            # YAML 1.1 では「no:」のキーが False になる（PyYAML）。どちらで書かれていても番号として読む
            no = row.get("no", row.get(False, row.get("No", "")))
        except (AttributeError, TypeError, ValueError):
            log.warning("pilot.yaml: entry %d is not valid. Skipped", i + 1)
            continue
        if not name or len(ids) != 2 or any(x not in PILOT_IDS for x in ids):
            log.warning("pilot.yaml: entry %d (%s) needs a name and two markers from 5 to 49. Skipped",
                        i + 1, name or "?")
            continue
        key = tuple(sorted(ids))
        if key in out:
            log.warning("pilot.yaml: markers %s are used twice (%s, %s). Using the first", sorted(ids),
                        out[key][1], name)
            continue
        out[key] = (no, name)
    return out


class PilotRegistry:
    """pilot.yaml の登録。ファイルが変われば読み直す（全 ch で1つを共有する）。"""

    def __init__(self, path: str):
        self.path = path
        self._mtime = None
        self.pilots: dict = {}

    def _reload(self):
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            mtime = None
        if mtime == self._mtime:
            return
        self._mtime = mtime
        if mtime is None:
            self.pilots = {}
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                self.pilots = parse_pilots(yaml.safe_load(f))
            log.info("pilot.yaml: %d pilots", len(self.pilots))
        except (OSError, yaml.YAMLError) as e:
            log.warning("pilot.yaml: cannot read (%s)", e)
            self.pilots = {}

    def lookup(self, ids) -> tuple | None:
        """見えた ID（同じ ID が2つ見えたら2回入れる）から、登録したパイロット (no, name, (id1, id2)) を探す。
        同じ ID の組（5/5 など）はその ID が2つ見えたときだけ。2組以上なら None（見分けられない）。"""
        self._reload()
        seen = Counter(int(i) for i in ids if int(i) in PILOT_IDS)
        hits = [(v[0], v[1], k) for k, v in self.pilots.items() if not (Counter(k) - seen)]
        return hits[0] if len(hits) == 1 else None

    def has_pilots(self) -> bool:
        self._reload()
        return bool(self.pilots)


class PilotMarkerReader:
    """1ch 分。フレームから ID 5〜49 のマーカーを探して、登録したパイロットを返す。"""

    def __init__(self, registry: PilotRegistry):
        self.registry = registry
        self.detector = cv2.aruco.ArucoDetector(
            cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, DICTIONARY)), cv2.aruco.DetectorParameters())

    def read(self, frame: np.ndarray) -> tuple[str, str, np.ndarray | None]:
        """(名前, 番号, 2つのマーカーを囲む四隅)。見つからなければ ("", "", None)。"""
        if not self.registry.has_pilots():
            return "", "", None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        corners, ids, _ = self.detector.detectMarkers(gray)
        if ids is None:
            return "", "", None
        ids = [int(i) for i in ids.flatten()]
        hit = self.registry.lookup(ids)
        if hit is None:
            return "", "", None
        no, name, pair = hit
        pts = np.concatenate([c.reshape(4, 2) for c, i in zip(corners, ids) if i in pair])
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        box = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
        return name, str(no), box
