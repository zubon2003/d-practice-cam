"""パイロットごとのランキング（ベストラップ、2周連続・3周連続のベスト、90秒の周回数＋タイム）。別ウィンドウに表示する。

90秒の周回数は画面では MOST LAPS IN 90s（旧名 90秒耐久。英語の endurance は数時間のレースなので改名した）。
コードでは旧名の endurance のまま。

ラップのファイルの全ラップ（laplog.LapLog。laps/laps.jsonl）から毎回計算する。無効にしたラップは数えない。
Firebase には送らない。

2周連続・3周連続: 同じセッション（ch の起点から次の起点まで）の続けて飛んだ2周・3周の合計がいちばん短いもの。
起点で直近の周を捨てるので、セッションを跨いだ周は数えない。

90秒耐久: ch の起点（最初の通過 999）から数え、トータルが耐久の秒数（!trackSetting の sessionTime1、既定90）を
過ぎた最初の通過までの周回数とトータル。90秒の時点で走っている周も、ゴールすれば1周に数える。
起点から耐久の秒数を過ぎる前に終わった（リセットされた）ものは記録しない。
1人が何回も飛んだときは、いちばん良い記録（ベストラップと連続は速い方、耐久は周回数の多い方、同じならタイムの短い方）。
"""
from __future__ import annotations

import collections

import cv2
import numpy as np

from .ui import _text, _text_size, list_text_k, theme


WIN_W, WIN_H = 460, 960     # 4つの表を縦に並べるので縦長
CAM_WIN_W, CAM_WIN_H = 960, 960     # カメラを出すとき: 上にカメラ（16:9）、下に表を 2×2
CAM_MAX_H = 0.6             # カメラの段の高さの上限（ウィンドウの高さに対する割合）
CAM_COLUMN_MAX_H = 0.4      # メイン画面の右の列に出すときのカメラの高さの上限
ROW_H = 30
TITLE_H = 36
HEAD_H = 30
FONT = cv2.FONT_HERSHEY_SIMPLEX
SCALE = 0.6
# 配色はメイン画面と同じ（ui.theme()。light / dark）
ENDURANCE_SEC = 90.0     # !trackSetting に sessionTime1 が無いとき
CONSECUTIVE_LAPS = 3     # 連続ラップの周回数
CONSECUTIVE2_LAPS = 2    # もう1つの連続ラップの周回数


def compute(laps_by_rx: dict, endurance_sec: float = ENDURANCE_SEC):
    """全ラップ（laplog.LapLog.laps: 受信器 → 古い順の Lap、起点も入る）からランキングを計算する。

    (ベストラップの順位, 3周連続の順位, 耐久の順位, ベストラップの通過時刻, 印, 2周連続の順位,
    セクタータイムの順位 [S1, S2, S3, S4]) を返す（2周連続・セクターは後から足したので後ろ）。
    セクタータイムの順位は、区間ごとのパイロットのベスト [(パイロット名, 秒)]（区間を測ったラップだけ）。
    順位はどれも [(パイロット名, 値…)]、通過時刻は パイロット名 → そのラップの wall（メイン画面で緑にする）。
    印はメイン画面の一覧で記録のラップが分かるようにするもので、{"consecutive": 3周連続の記録の3周の wall の集合,
    "consecutive2": 2周連続の記録の2周の wall の集合,
    "endurance": 耐久の記録になった通過（周回数とトータルがそのまま記録）の wall の集合}。
    無効にしたラップ（void）は数えない。連続はそこで途切れ、耐久はそのセッションを数えない。
    起点より前のラップ（起点の行が無いセッション）はベストラップだけに数える。
    """
    best = {}           # パイロット名 → (ラップ, wall)
    consecutive = {}    # パイロット名 → (3周の合計, その3周の wall)
    consecutive2 = {}   # パイロット名 → (2周の合計, その2周の wall)
    endurance = {}      # パイロット名 → (周回数, トータル, その通過の wall)
    sector_best = [{} for _ in range(4)]    # 区間ごとに パイロット名 → 秒
    for laps in laps_by_rx.values():
        recent = None   # この受信器の、いまのセッションの直近のラップ（起点を見るまでは None）
        done = True     # このセッションの耐久を数え終えたか
        broken = False  # このセッションに無効にしたラップがあったか（耐久を数えない）
        for lap in laps:
            if lap.is_start:
                recent = collections.deque(maxlen=max(CONSECUTIVE_LAPS, CONSECUTIVE2_LAPS))
                done, broken = False, False
                continue
            if lap.void:
                if recent is not None:
                    recent.clear()
                broken = True
                continue
            if lap.sectors:
                for k, sec in enumerate(lap.sectors[:4]):
                    if sec is None:         # ゲートを見落として測れなかった区間
                        continue
                    s = sector_best[k].get(lap.pilot)
                    if s is None or sec < s:
                        sector_best[k][lap.pilot] = sec
            b = best.get(lap.pilot)
            if b is None or (lap.lap, lap.wall) < b:
                best[lap.pilot] = (lap.lap, lap.wall)
            if recent is not None:
                recent.append(lap)
                for n, table in ((CONSECUTIVE_LAPS, consecutive), (CONSECUTIVE2_LAPS, consecutive2)):
                    if len(recent) < n:
                        continue
                    run = list(recent)[-n:]
                    t = round(sum(r.lap for r in run), 2)
                    c = table.get(lap.pilot)
                    if c is None or t < c[0]:
                        table[lap.pilot] = (t, tuple(r.wall for r in run))
                if endurance_sec > 0 and not done and lap.total >= endurance_sec:
                    done = True
                    e = endurance.get(lap.pilot)
                    if not broken and (e is None or (lap.count, -lap.total) > (e[0], -e[1])):
                        endurance[lap.pilot] = (lap.count, lap.total, lap.wall)
    best_rows = sorted(((p, v[0]) for p, v in best.items()), key=lambda r: (r[1], r[0]))
    cons_rows = sorted(((p, v[0]) for p, v in consecutive.items()), key=lambda r: (r[1], r[0]))
    cons2_rows = sorted(((p, v[0]) for p, v in consecutive2.items()), key=lambda r: (r[1], r[0]))
    end_rows = sorted(((p, v[0], v[1]) for p, v in endurance.items()), key=lambda r: (-r[1], r[2], r[0]))
    marks = {"consecutive": frozenset(w for v in consecutive.values() for w in v[1]),
             "consecutive2": frozenset(w for v in consecutive2.values() for w in v[1]),
             "endurance": frozenset(v[2] for v in endurance.values())}
    sector_rows = [sorted(d.items(), key=lambda r: (r[1], r[0])) for d in sector_best]
    return best_rows, cons_rows, end_rows, {p: v[1] for p, v in best.items()}, marks, cons2_rows, sector_rows


# ---------- 描画 ----------
def _scale() -> float:
    """表の文字の大きさ（設定の display.list_text_pct を掛ける）。"""
    return SCALE * list_text_k()


def _put(img, s, x, y, color, thick=1, right=False, max_w=0):
    """x は左端（right なら右端）。日本語のパイロット名は日本語フォントで描く（ui._text）。
    max_w があれば、それより広いときは文字を小さくして収める（文字を大きくしたときの表の名前）。"""
    scale = _scale()
    w = _text_size(s, scale, thick)[0]
    if max_w and w > max_w:
        scale = round(scale * max_w / w, 3)
        w = _text_size(s, scale, thick)[0]
    if right:
        x -= w
    _text(img, s, (x, y), scale, color, thick, outline=False)


def _fit(s: str, width: int) -> str:
    """幅に収まらなければ末尾を .. にして切る。"""
    if _text_size(s, _scale(), 1)[0] <= width:
        return s
    while s and _text_size(s + "..", _scale(), 1)[0] > width:
        s = s[:-1]
    return s + ".."


def laps_time_str(laps: int, total: float) -> str:
    """周回数とタイムを「10/1:33.50」の形にする（RC カーの結果の書き方）。"""
    cs = int(round(total * 100))            # 59.999… が 0:60.00 にならないよう 1/100 秒の整数にしてから分ける
    m, cs = divmod(cs, 6000)
    return f"{laps}/{m}:{cs // 100:02d}.{cs % 100:02d}"


def _table(img, width, y_top, y_end, title, heads, rows, title_color=None, page: int = 0):
    """y_top〜y_end に1つの表を描く。heads は [(見出し, x, 右寄せか)]。rows は [[文字列…]]（heads と同じ並び）。
    title_color は表の名前の色（メイン画面の一覧で、その記録のラップに付ける印と同じ色）。
    入りきらないときは page 番目のページ（入る行数ずつ。最後まで行ったら最初に戻る）を出し、右上に「2/3」と出す。"""
    t = theme()
    row_thick = 1 if t.name == "dark" else 2     # 明るい配色では日光の下でも読めるよう太字
    img[y_top:y_top + TITLE_H + HEAD_H] = t.panel
    rows_fit = max(0, (y_end - y_top - TITLE_H - HEAD_H) // ROW_H)
    paged = bool(rows_fit) and len(rows) > rows_fit
    _put(img, title, 10, y_top + TITLE_H - 11, title_color or t.text, 2, max_w=width - 20 - (50 if paged else 0))
    for (h, x, right) in heads:
        _put(img, h, x, y_top + TITLE_H + HEAD_H - 9, t.sub, 2, right)
    top = y_top + TITLE_H + HEAD_H
    cv2.line(img, (0, top - 1), (width, top - 1), t.line, 2)
    n = max(0, (y_end - top) // ROW_H)
    pages = max(1, -(-len(rows) // n)) if n else 1
    if pages > 1:
        p = page % pages
        rows = rows[p * n:(p + 1) * n]
        _put(img, f"{p + 1}/{pages}", width - 14, y_top + TITLE_H - 11, t.sub, 1, True)
    for i, r in enumerate(rows[:n]):
        y0 = top + i * ROW_H
        if i % 2 == 0:
            img[y0:y0 + ROW_H] = t.stripe
        base = y0 + ROW_H // 2 + 7
        for k, (s, (_, x, right)) in enumerate(zip(r, heads)):
            color = t.accent if k == 1 else t.text    # パイロット名は目立つ色（ダークではバンド名と同じ黄色）
            _put(img, s, x, base, color, row_thick, right)
    if not rows and n:
        _put(img, "No record yet", 10, top + ROW_H // 2 + 7, t.sub)


def _time_table(img, width, y_top, y_end, title, head, rows, title_color=None, page: int = 0):
    """パイロットと秒数の順位表（ベストラップ、2周連続、3周連続）。"""
    pw = width - 46 - 110                      # パイロット名に使える幅
    _table(img, width, y_top, y_end, title, [("#", 30, True), ("Pilot", 46, False), (head, width - 14, True)],
           [[str(i + 1), _fit(p, pw), f"{t:.2f}"] for i, (p, t) in enumerate(rows)], title_color, page)


def camera_rect(width: int, height: int, column: bool = False) -> tuple[int, int, int, int]:
    """カメラを出すときの映像の段 (x, y, w, h)。幅いっぱいの 16:9、高さはウィンドウの CAM_MAX_H まで
    （column: メイン画面の右の列では CAM_COLUMN_MAX_H まで）。"""
    h = min(width * 9 // 16, int(height * (CAM_COLUMN_MAX_H if column else CAM_MAX_H)))
    return 0, 0, width, h


def draw_camera(img, rect, frame, text: str = "", no_signal_text: str = "NO SIGNAL") -> None:
    """カメラの段に映像を縦横比を保って入れる（余りは地の色）。frame が None なら no_signal_text。
    text は左下に出す説明（比較明合成の状態など）。"""
    x, y, w, h = rect
    t = theme()
    img[y:y + h, x:x + w] = t.bg
    if frame is not None and frame.size:
        fh, fw = frame.shape[:2]
        k = min(w / fw, h / fh)
        dw, dh = max(1, int(fw * k)), max(1, int(fh * k))
        ox, oy = x + (w - dw) // 2, y + (h - dh) // 2
        img[oy:oy + dh, ox:ox + dw] = cv2.resize(frame, (dw, dh), interpolation=cv2.INTER_AREA)
    else:
        _put(img, no_signal_text, x + 12, y + h // 2, t.warn, 2)
    if text:
        _text(img, text, (x + 10, y + h - 10), SCALE, t.text, 1, outline=True)
    cv2.line(img, (x, y + h - 1), (x + w, y + h - 1), t.line, 2)


def _tables(best, consecutive, endurance, endurance_sec, consecutive2, page: int = 0):
    """表の描き方 [(描く関数(img, width, y_top, y_end))]。上（左上）から BEST LAP、2周連続、3周連続、耐久。"""
    t = theme()

    def most(img, width, y0, y1):     # 決まった時間内の周回数。RC カーの結果と同じ「周回数/時間」（10/1:33.50）の1列
        pw = width - 46 - 140
        _table(img, width, y0, y1, f"MOST LAPS IN {endurance_sec:g}s",
               [("#", 30, True), ("Pilot", 46, False), ("Laps/Time", width - 14, True)],
               [[str(i + 1), _fit(p, pw), laps_time_str(n, tt)] for i, (p, n, tt) in enumerate(endurance)],
               t.mark90, page)

    # 表の名前は、メイン画面の一覧でその記録のラップに付ける印と同じ色（緑・mark2・mark3・mark90）
    return [lambda img, w, y0, y1: _time_table(img, w, y0, y1, "BEST LAP", "Lap[s]", best, t.good, page),
            lambda img, w, y0, y1: _time_table(img, w, y0, y1, f"FASTEST {CONSECUTIVE2_LAPS} CONSECUTIVE LAPS",
                                               "Time[s]", consecutive2, t.mark2, page),
            lambda img, w, y0, y1: _time_table(img, w, y0, y1, f"FASTEST {CONSECUTIVE_LAPS} CONSECUTIVE LAPS",
                                               "Time[s]", consecutive, t.mark3, page),
            most]


def render_ranking(best, consecutive, endurance, endurance_sec: float = ENDURANCE_SEC,
                   width: int = WIN_W, height: int = WIN_H, consecutive2=(), camera: bool = False,
                   column: bool = False, page: int = 0) -> np.ndarray:
    """上からベストラップ、2周連続、3周連続、耐久の順位表（高さを4等分）。入りきらない分は出さない。
    camera なら上にカメラの段（camera_rect。中は空けておき、draw_camera で毎フレーム描く）、下に表を 2×2。
    column（メイン画面の右の列）なら、カメラの下でも表を縦に4つ並べる。
    page: 入りきらない表は、この番号のページを出す（App が表示間隔ごとに1つ増やす。0 なら上から）。"""
    img = np.full((height, width, 3), theme().tile, np.uint8)
    tables = _tables(best, consecutive, endurance, endurance_sec, consecutive2, page)
    if not camera or column:
        top = camera_rect(width, height, True)[3] if camera else 0
        ys = [top + (height - top) * k // 4 for k in range(5)]
        for k, draw in enumerate(tables):
            cell = np.full((ys[k + 1] - ys[k], width, 3), theme().tile, np.uint8)
            draw(cell, width, 0, cell.shape[0])
            img[ys[k]:ys[k + 1]] = cell
        for y in ys[1:4]:
            cv2.line(img, (0, y), (width, y), theme().line, 2)
        return img
    top = camera_rect(width, height)[3]
    xs = [0, width // 2, width]
    ys = [top, top + (height - top) // 2, height]
    for k, draw in enumerate(tables):
        c, r = k % 2, k // 2
        cell = np.full((ys[r + 1] - ys[r], xs[c + 1] - xs[c], 3), theme().tile, np.uint8)
        draw(cell, cell.shape[1], 0, cell.shape[0])
        img[ys[r]:ys[r + 1], xs[c]:xs[c + 1]] = cell
    cv2.line(img, (xs[1], top), (xs[1], height), theme().line, 2)
    cv2.line(img, (0, ys[1]), (width, ys[1]), theme().line, 2)
    return img


SECTOR_ROWS = 5         # メイン画面の一番下のセクタータイムの段に出す行数（入りきらない人はページを切り替える）
SECTOR_STRIP_H = TITLE_H + HEAD_H + SECTOR_ROWS * ROW_H


def render_sectors(sector_rows, width: int, height: int = SECTOR_STRIP_H, page: int = 0) -> np.ndarray:
    """メイン画面の一番下に出す、セクタータイム S1〜S4 の順位表（横に4つ）。sector_rows は compute の最後。"""
    t = theme()
    img = np.full((height, width, 3), t.tile, np.uint8)
    xs = [width * k // 4 for k in range(5)]
    for k in range(4):
        rows = sector_rows[k] if k < len(sector_rows) else []
        cell = np.full((height, xs[k + 1] - xs[k], 3), t.tile, np.uint8)
        _time_table(cell, cell.shape[1], 0, height, f"SECTOR {k + 1}", "Time[s]", rows, t.good, page)
        img[:, xs[k]:xs[k + 1]] = cell
    for x in xs[1:4]:
        cv2.line(img, (x, 0), (x, height), t.line, 2)
    cv2.line(img, (0, 0), (width, 0), t.line, 2)
    return img
