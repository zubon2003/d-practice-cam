"""全ラップ（通過）をファイルに残す。ラップの一覧とランキングはここから作る。

ファイルは laps/laps.jsonl（config.yaml と同じフォルダの laps/）の1つだけで、日付では分けない。通過のたびに1行（JSON）
書き足すだけなので、アプリが途中で落ちても、それまでの分は残る。起動し直すとファイルを読んで続きから。
起動時にファイルがあれば、消すかどうかを聞く（main.run_app。OK なら delete_file で消して空から始める）。

1行の中身:
    通過: {"wall": 通過時刻(time.time()), "rx": 受信器(USBポート), "band": "F1", "pilot": "TARO",
           "lap": 秒(999 は起点), "count": 起点からの周回数, "total": 起点からのトータル(秒)}
    取り消し: {"void": true/false, "rx": 受信器, "wall": そのラップの通過時刻}
        ミス計測のラップを無効にする（false で戻す）。元の行は書き換えない。

無効にしたラップは一覧で灰色にし、ランキングから外す（ランキングは毎回全ラップから計算し直す。ranking.compute）。
Firebase と LapRF には送ったままで、取り消さない。
"""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass

from . import ranking as rk

log = logging.getLogger(__name__)

LAPS_DIR = "laps"
LAPS_FILE = "laps.jsonl"


def laps_path(folder: str) -> str:
    return os.path.join(folder, LAPS_FILE)


def stored_passes(folder: str):
    """ファイルにある通過（起点を含む）の数。ファイルが無いか空なら None（起動時に消すか聞くかの判定）。"""
    path = laps_path(folder)
    try:
        if os.path.getsize(path) == 0:
            return None
        with open(path, encoding="utf-8", errors="replace") as f:
            return sum(1 for line in f if '"lap"' in line)
    except OSError:
        return None


def delete_file(folder: str) -> bool:
    """ラップのファイルを消す。消せたら True。"""
    try:
        os.remove(laps_path(folder))
        log.info("Deleted the lap file %s", laps_path(folder))
        return True
    except FileNotFoundError:
        return True
    except OSError as e:
        log.warning("Cannot delete the lap file: %s", e)
        return False


@dataclass
class Lap:
    rx: str             # 受信器（USBポート）。セッションはこの中で起点から次の起点まで
    band: str
    pilot: str
    lap: float          # 秒。999 は起点
    count: int          # 起点からの周回数
    total: float        # 起点からのトータル（秒）
    wall: float         # 通過時刻（time.time()）
    void: bool = False  # ミス計測として無効にした
    sectors: tuple | None = None    # セクタータイム（S1〜S4 の秒数。測れなかった区間は None）。測っていないラップは None

    @property
    def is_start(self) -> bool:
        return self.lap >= 999

    def row(self) -> tuple:
        """メイン画面の一覧の1行 (pilot, lap, lap_count, total, wall, void, sectors)。"""
        return self.pilot, self.lap, self.count, self.total, self.wall, self.void, self.sectors


class LapLog:
    def __init__(self, folder: str):
        self.folder = folder
        self.lock = threading.Lock()
        self.ver = 0                 # 変わったら増やす（ランキングの描き直しの判定用）
        self.laps: dict[str, list[Lap]] = {}     # 受信器 → 古い順のラップ（起点も入れる）
        self._rank = None            # (ver, 耐久の秒数, 計算したランキング)
        self._load()

    @property
    def path(self) -> str:
        return laps_path(self.folder)

    # ---------- 記録 ----------
    def add(self, rx: str, band: str, pilot: str, lap: float, count: int, total: float, wall: float,
            sectors=None) -> bool:
        """ラップ確定（main.App.on_lap）ごとに呼ぶ。lap が 999 なら起点。
        そのパイロットのベストラップ（ファイルの全ラップの中で）を更新したら True（最初のラップも更新。lap2firebase と同じ）。"""
        with self.lock:
            sec = tuple(None if x is None else round(float(x), 2) for x in sectors) if sectors else None
            new = Lap(rx, band, pilot, round(float(lap), 2), int(count), round(float(total), 2), float(wall),
                      sectors=sec)
            new_best = False
            if not new.is_start:
                prev = rk.compute(self.laps, 0)[0]
                b = dict(prev).get(pilot)
                new_best = b is None or new.lap < b
            self.laps.setdefault(rx, []).append(new)
            rec = {"wall": new.wall, "rx": rx, "band": band, "pilot": pilot, "lap": new.lap,
                   "count": new.count, "total": new.total}
            if sec:
                rec["sectors"] = list(sec)
            self._write(rec)
            self.ver += 1
            return new_best

    def toggle_void(self, rx: str, wall: float):
        """そのラップの無効と有効を切り替える。切り替えたらラップ（Lap のコピー）、見つからない・起点なら None。"""
        with self.lock:
            lap = self._find(rx, wall)
            if lap is None or lap.is_start:
                return None
            lap.void = not lap.void
            self._write({"void": lap.void, "rx": rx, "wall": wall})
            self.ver += 1
            return Lap(**lap.__dict__)

    # ---------- 読み出し ----------
    def count(self, rx: str) -> int:
        with self.lock:
            return len(self.laps.get(rx, ()))

    def newest(self, rx: str, start: int, n: int) -> list:
        """新しい方から start 行目から n 行の (pilot, lap, lap_count, total, wall, void, sectors)。"""
        with self.lock:
            laps = self.laps.get(rx, [])
            end = len(laps) - start
            return [laps[i].row() for i in range(end - 1, max(0, end - n) - 1, -1)]

    def ranking(self, endurance_sec: float = rk.ENDURANCE_SEC):
        """(ベストラップの順位, 3周連続の順位, 耐久の順位, ベストラップの通過時刻, 印, 2周連続の順位,
        セクタータイムの順位 [S1, S2, S3, S4])。ranking.compute を参照。"""
        with self.lock:
            if not self._rank or self._rank[:2] != (self.ver, endurance_sec):
                self._rank = (self.ver, endurance_sec, rk.compute(self.laps, endurance_sec))
            return self._rank[2]

    def best_walls(self) -> dict:
        """パイロット名 → BEST LAP のラップの通過時刻。メイン画面でそのラップを緑にするため。"""
        return self.ranking(self._rank[1] if self._rank else rk.ENDURANCE_SEC)[3]

    # ---------- 内部 ----------
    def _find(self, rx: str, wall: float):
        for lap in reversed(self.laps.get(rx, [])):
            if lap.wall == wall:
                return lap
        return None

    def _write(self, rec: dict) -> None:
        try:
            os.makedirs(self.folder, exist_ok=True)
            line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
            with open(self.path, "ab+") as f:
                f.seek(0, os.SEEK_END)
                if f.tell():                # 落ちたときの書きかけの行に続けて書かないよう、改行で終わっていなければ改行
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        line = b"\n" + line
                f.write(line)
        except OSError as e:
            log.warning("Cannot write the lap file: %s", e)

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        bad = 0
        try:
            with open(self.path, encoding="utf-8") as f:
                lines = f.readlines()
        except OSError as e:
            log.warning("Cannot read the lap file (starting fresh): %s", e)
            return
        for line in lines:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if "lap" in rec:
                    sec = rec.get("sectors")
                    sec = tuple(None if x is None else float(x) for x in sec) \
                        if isinstance(sec, list) and len(sec) == 4 else None
                    self.laps.setdefault(str(rec["rx"]), []).append(Lap(
                        str(rec["rx"]), str(rec.get("band", "")), str(rec.get("pilot", "")), float(rec["lap"]),
                        int(rec.get("count", 0)), float(rec.get("total", 0.0)), float(rec["wall"]),
                        sectors=sec))
                elif "void" in rec:
                    lap = self._find(str(rec["rx"]), float(rec["wall"]))
                    if lap is not None:
                        lap.void = bool(rec["void"])
            except (ValueError, KeyError, TypeError):
                bad += 1            # 落ちたときの書きかけの行など
        if bad:
            log.warning("Skipped %d broken line(s) in the lap file %s", bad, self.path)
        n = sum(len(v) for v in self.laps.values())
        log.info("Loaded %d pass(es) from %s", n, self.path)
