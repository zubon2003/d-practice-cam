"""d-practice-cam: USB受信器の映像からマーカーでラップを計測する（PC だけで動くスタンドアローン）。

Firebase への送信は隠し機能（firebase.yaml と鍵を置いたときだけ動く。docs/firebase.md）。

使い方:
    python main.py                      # 受信器を自動検索して起動
    python main.py --video a.mp4 b.mp4  # 受信器の代わりに動画ファイルで試す
    python main.py --quad --video q.mp4 # HDMI 4 in 1 受信器（2×2 の4分割）の代わりに動画ファイルで試す
    python main.py --quad --fps 60      # HDMI キャプチャを 60fps で取り込む（設定より優先）
    python main.py --bench              # この PC でどこが重いかを測る（取り込みと処理。結果は d-practice-cam_bench.txt にも）
    python main.py --rank-video c.mp4   # ランキングのカメラの代わりに動画ファイルを出す（試す用）
    d-practice-cam.exe --debug        # exe でコンソールを出してログを見る（debug.bat）
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time

import cv2
import numpy as np

from app.capture import ChannelWorker, PassEvent
from app.config import FIREBASE_BUILT, Config
if FIREBASE_BUILT:
    from app.firebase_sync import FirebaseSync
else:       # 公開用の Firebase なしの exe。送信のコード（app/firebase_sync.py）と firebase-admin は入っていない
    from app.localsync import LocalSync as FirebaseSync
from app.laprf import DEFAULT_PORT as LAPRF_PORT, LapRFServer
from app.laptimer import make_detector, sector_gates
from app import ranking as rk
from app import laplog as laplog_mod
from app.i18n import set_language
from app.laplog import LAPS_DIR, LapLog
from app.ranking import render_ranking
from app.sound import SoundPlayer
from app.quad import POSITIONS as QUAD_POSITIONS, QuadSource, tile_rects
from app.pilot_markers import PILOT_FILE, PilotRegistry
from app.rank_camera import RankCamera, find_camera
from app.receivers import (backend_name, capture_target, find_quad, find_receivers, has_device_names, list_devices,
                           prepare_media_foundation, quad_picked, signature)
from app import ui
from app.version import VERSION

APP_NAME = "d-practice-cam"
WIN = APP_NAME
RANK_WIN = "Ranking"
# config.yaml・ログ・sound/ を置く場所。exe（PyInstaller）なら exe のあるフォルダ
BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
log = logging.getLogger(APP_NAME)
LAP_ANNOUNCE_MAX = 60.0    # これ以上のラップはタイムをアナウンスしない
ERROR_SOUND_MIN = 3.0      # minLap 以下の通過でも、これ以下（ゲートの二重検出など）は errorlap の音を鳴らさない
COMBINED_W, COMBINED_H = 1920, 1080   # ランキングをメイン画面の右に出すときのウィンドウの大きさ
RANK_COLUMN_RATIO = 0.25    # そのときのランキングの列の幅（ウィンドウの幅に対する割合。1920 なら 480）
RANK_COLUMN_MIN_W = 300
MAIN_MIN_W = 640            # これより狭くなるならランキングの列を出さない
DELETE_KEYS = (0x2E0000, 8)  # 選んだラップを無効にする/戻すキー（cv2.waitKeyEx の Delete、Backspace）
KEY_CHATTER_SEC = 0.25       # 同じキーがこれより短い間にまた来たらチャタリングとして捨てる
TITLE_BAR_H = 32             # ウィンドウを画面に収めるときのタイトルバーの高さ（目安）


def work_area():
    """画面のタスクバーを除いた所 (x, y, w, h)。Windows 以外・取れないときは None。"""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):     # SPI_GETWORKAREA
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    return None


class App:
    def __init__(self, config: Config, videos: list[str] | None = None, quad: bool = False,
                 fps: int | None = None, rank_video: str | None = None):
        self.config = config
        self.videos = videos or []
        self.force_quad = quad              # --quad: 設定に関係なく 4 分割で使う
        self.force_fps = fps                # --fps: HDMI キャプチャの fps（設定より優先）
        self.quad: QuadSource | None = None     # HDMI 4 in 1 受信器の映像を読んで 4 つに分けるもの
        set_language(config.ui_language())      # 設定画面・バンドの選択（Tk）の言語
        self.fb = FirebaseSync(config)
        self.sound = SoundPlayer(config)
        # ArUco のマーカー2つ（ID 5〜49）で見分けるパイロットの登録（config.yaml と同じフォルダの pilot.yaml）
        self.pilots = PilotRegistry(os.path.join(os.path.dirname(os.path.abspath(config.path)), PILOT_FILE))
        self.laprf = None                   # LapRF で通過を知らせるサーバー（laprf.enabled のときだけ）
        self.workers: list[ChannelWorker] = []
        self.measuring = False
        self.started_at = 0.0
        self.fullscreen = False
        self.key_time = {}          # キーごとの最後に押された時刻（チャタリングを捨てる）
        self.message = None
        self.clicked_ch = None              # マウスでクリックされたタイル
        # 全ラップ（laps/laps.jsonl。日付では分けない）。映像の下のタイムの一覧とランキングはここから作る
        self.laplog = LapLog(laps_folder(config))
        self.ch_scroll: dict[str, int] = {}     # 受信器ごとの表示位置（0 = 最新が一番上）。マウスホイールで動かす
        self.ch_laps_lock = threading.Lock()    # ch_scroll と selected を守る
        self.selected = None                # 一覧でクリックして選んだラップ (受信器のキー, 通過時刻)。Delete で無効にする
        self.mouse_xy = (0, 0)              # メイン画面のマウスの位置（ホイールでどの列か決める）
        self.sb_drag = None                 # スクロールバーのつまみをドラッグ中なら (ch, つまみの上端からつかんだ所までの画素)
        # ランキングの別ウィンドウ（ファイルの全ラップから計算する）
        self.show_ranking = True            # K キーで開く/閉じる
        self.rank_video = rank_video        # --rank-video: ランキングのカメラの代わりの動画ファイル
        self.rank_camera: RankCamera | None = None  # ランキングのウィンドウに出す2台目のカメラ
        self.rank_camera_msg = ""           # カメラが見つからないときの説明（ランキングのウィンドウに出す）
        self.rank_column_state: dict = {}   # メイン画面の右のランキングの列（描いた表のキャッシュ）
        self.win_size = (COMBINED_W, COMBINED_H) if self.ranking_in_main() else (ui.CANVAS_W, ui.CANVAS_H)
        self.current_sig = None             # いま使っている受信器の組み合わせ
        self.rescan_requested = threading.Event()
        self._quit = threading.Event()

    # ---------- 受信器 ----------
    def quad_mode(self) -> bool:
        """HDMI 4 in 1 受信器（2×2 の4分割を HDMI キャプチャで取り込む）を使うか。"""
        return self.force_quad or bool(self.config.quad.get("enabled"))

    def find_devices(self, verbose: bool = True) -> list:
        """いまの設定で使う映像デバイス。4 分割なら HDMI キャプチャ1台、ふだんは USB 受信器を最大4台。
        ランキングのカメラに選んだデバイスは外す（同じ型のカメラを受信器にも使っていることがあるため）。"""
        devices = list_devices()
        cam = self.rank_camera_device(devices)
        if cam is not None:
            devices = [d for d in devices if (d.index, d.path) != (cam.index, cam.path)]
        if self.quad_mode():
            return find_quad(self.config.quad, devices, verbose=verbose)
        rx = self.config.receiver
        return find_receivers(rx.get("device_names", []), int(rx.get("max_count", 4)), devices, verbose=verbose)

    def rank_camera_device(self, devices=None):
        """ランキングのカメラに使うデバイス。オフ・動画ファイルで試すとき・見つからないときは None。"""
        cfg = self.config.rank_camera
        if not cfg.get("enabled") or self.rank_video_path():
            return None
        return find_camera(cfg, devices)

    def rank_video_path(self) -> str:
        """ランキングのカメラの代わりに流す動画ファイル（--rank-video か、設定で「動画ファイル」を選んだとき）。"""
        if self.rank_video:
            return self.rank_video
        cfg = self.config.rank_camera
        if cfg.get("enabled") and cfg.get("source") == "file":
            return str(cfg.get("video_file") or "")
        return ""

    def start_rank_camera(self):
        """ランキングのカメラを（開き直して）読み始める。設定でオフなら止める。"""
        self.stop_rank_camera()
        cfg = self.config.rank_camera
        self.rank_camera_msg = ""
        if not self.rank_camera_enabled():
            return
        video = self.rank_video_path()
        if video:
            if not os.path.isfile(video):
                self.rank_camera_msg = f"Video file not found: {os.path.basename(video)}"
                log.warning("Ranking video file not found: %s", video)
                return
            self.rank_camera = RankCamera(video, None, cfg, os.path.basename(video))
        elif cfg.get("source") == "file":
            self.rank_camera_msg = "Video file not chosen"
            return
        else:
            d = self.rank_camera_device()
            if d is None:
                self.rank_camera_msg = f"Camera not found: {cfg.get('device_name') or cfg.get('device_path')}"
                log.warning("Ranking camera not found (name: %s, path: %s)", cfg.get("device_name"),
                            cfg.get("device_path"))
                return
            idx, backend = capture_target(d, self.capture_api())
            log.info("Ranking camera: %s (%s)", d.name, backend_name(backend))
            self.rank_camera = RankCamera(idx, backend, cfg, d.name)
        self.rank_camera.start()

    def capture_api(self) -> str:
        """UVC 機器を読む方式（capture.api）。mf（Media Foundation、既定）/ dshow（DirectShow）。Windows だけ。"""
        return "dshow" if str(self.config.capture.get("api", "mf")).lower() == "dshow" else "mf"

    def rank_camera_enabled(self) -> bool:
        """ランキングのウィンドウにカメラを出すか（--rank-video なら設定に関係なく出す）。"""
        return bool(self.config.rank_camera.get("enabled") or self.rank_video)

    def stop_rank_camera(self):
        cam, self.rank_camera = self.rank_camera, None
        if cam:
            cam.stop()

    def start_quad(self, src, backend, name: str, key: str) -> list:
        """4 分割の映像を読み始め、ch1〜ch4 の (source, backend, 名前, キー) を返す。
        キーはバンドとタイムの一覧を覚えるためのもの（4 分割の位置ごとに分ける）。"""
        qc = dict(self.config.quad)
        if self.force_fps:
            qc["fps"] = self.force_fps
        self.quad = QuadSource(src, backend, qc, tile_rects(qc))
        self.quad.start()
        log.info("HDMI 4-in-1 receiver: %s (2x2 split, %s fps requested)", name, qc.get("fps", 30))
        return [(self.quad.tile(n), None, f"{name} {QUAD_POSITIONS[n]}", f"{key}#quad{n + 1}") for n in range(4)]

    def scan(self):
        # 検索し直しても、同じ受信器で読んだパイロット名は引き継ぐ
        pilots = {w.path or str(w.source): w.pilot_state() for w in self.workers}
        self.stop_workers()
        aru = self.config.aruco
        flicker = aru.get("flicker_ms", 200)
        sources = []
        if self.videos and self.quad_mode():
            v = self.videos[0]
            sources = self.start_quad(v, None, os.path.basename(v), os.path.basename(v))
        elif self.videos:
            sources = [(v, None, os.path.basename(v), "") for v in self.videos[:4]]
        else:
            found = self.find_devices()
            self.current_sig = signature(found)
            if self.quad_mode():
                names = self.config.quad.get("device_names", [])
                if found:
                    r = found[0]
                    idx, backend = capture_target(r, self.capture_api())
                    log.info("HDMI capture: %s (%s)", r.name, backend_name(backend))
                    sources = self.start_quad(idx, backend, r.name, r.path or f"device{r.index}")
                qc = self.config.quad
                if found:
                    self.message = None
                elif quad_picked(qc):
                    self.message = f"HDMI capture not found: {qc.get('device_name') or qc.get('device_path')}"
                else:
                    self.message = f"No HDMI capture found for the 4-in-1 receiver (device names: {', '.join(names)})"
            else:
                sources = []
                for r in found:
                    idx, backend = capture_target(r, self.capture_api())
                    log.info("Receiver: %s (%s)", r.name, backend_name(backend))
                    sources.append((idx, backend, r.name, r.path))
                self.message = None if found else \
                    f"No receiver found (device names: {', '.join(self.config.receiver.get('device_names', []))})"
        for ch, (src, backend, name, path) in enumerate(sources):
            det = make_detector(aru, self.config.sectors)
            w = ChannelWorker(ch, self.config.band_for_receiver(ch, path), src, backend,
                              self.config.capture, det, flicker, self.on_lap, self.fb.min_lap,
                              name, path, self.on_ignored, self.config.qr, self.on_pilot, self.on_clear,
                              aru.get("appear_ms", 30), self.config.data.get("no_video"), self.pilots,
                              self.config.sectors, self.on_sector)
            if (path or str(src)) in pilots:
                w.restore_pilot(*pilots[path or str(src)])
            w.start()
            self.workers.append(w)
            log.info("CH%d %s <- %s", ch + 1, w.band, name)

    def auto_scan_loop(self):
        """待機中、受信器の抜き差しを一定間隔で確認し、変わっていたら検索し直す。"""
        interval = float(self.config.receiver.get("auto_scan_sec", 3) or 0)
        if interval <= 0 or self.videos:
            return
        named = has_device_names()
        while not self._quit.wait(interval):
            # 名前で列挙できない環境では、デバイスを開いて調べるため使用中は確認しない
            if self.measuring or self.rescan_requested.is_set() or (not named and self.workers):
                continue
            try:
                found = self.find_devices(verbose=False)
            except Exception as e:
                log.debug("Auto scan failed: %s", e)
                continue
            if signature(found) != self.current_sig:
                log.info("Receiver connections changed (%d found). Scanning again", len(found))
                self.rescan_requested.set()

    @staticmethod
    def rx_key(w: ChannelWorker) -> str:
        """受信器（USBポート）を表すキー。検索し直して並びが変わっても、タイムの表示が入れ替わらないように。"""
        return w.path or str(w.source)

    def lap_lists(self) -> list:
        """各 ch の (表示位置からの行, 表示位置, 全部の行数, 選んだラップの通過時刻)。
        画面に入るぶんだけ切り出す（全部はコピーしない）。"""
        n = len(self.workers)
        out = []
        with self.ch_laps_lock:
            for w in self.workers:
                key = self.rx_key(w)
                total = self.laplog.count(key)
                scroll = min(max(0, self.ch_scroll.get(key, 0)), ui.list_max_scroll(total, n))
                self.ch_scroll[key] = scroll
                sel = self.selected[1] if self.selected and self.selected[0] == key else None
                out.append((self.laplog.newest(key, scroll, ui.list_visible_rows(n)), scroll, total, sel))
        return out

    def scroll_laps(self, ch: int, rows: int):
        """ch のタイムの一覧を rows 行スクロールする（正なら古い方へ）。"""
        if ch >= len(self.workers):
            return
        key = self.rx_key(self.workers[ch])
        with self.ch_laps_lock:
            total = self.laplog.count(key)
            self.ch_scroll[key] = min(max(0, self.ch_scroll.get(key, 0) + rows),
                                      ui.list_max_scroll(total, len(self.workers)))

    def _list_state(self, ch: int):
        """ch のタイムの一覧の (受信器のキー, 全部の行数, いまの表示位置)。ch_laps_lock の中で呼ぶ。"""
        key = self.rx_key(self.workers[ch])
        total = self.laplog.count(key)
        scroll = min(max(0, self.ch_scroll.get(key, 0)), ui.list_max_scroll(total, len(self.workers)))
        return key, total, scroll

    def click_scrollbar(self, x: int, y: int) -> bool:
        """スクロールバーの上でボタンを押したら True。つまみならドラッグを始め、上下なら1画面ずつ動かす。"""
        n = len(self.workers)
        ch = ui.list_at(x, y, n)
        if ch is None:
            return False
        with self.ch_laps_lock:
            key, total, scroll = self._list_state(ch)
            hit = ui.scrollbar_hit(ch, x, y, n, total, scroll)
            if hit is None:
                return False
            part, grab = hit
            if part == "thumb":
                self.sb_drag = (ch, grab)
            else:
                page = ui.list_visible_rows(n)
                self.ch_scroll[key] = min(max(0, scroll + (page if part == "below" else -page)),
                                          ui.list_max_scroll(total, n))
        return True

    def set_scroll_from_bar(self, ch: int, y: int, grab: int):
        """つまみをドラッグしている位置 y（つまみの上端から grab 画素の所をつかんでいる）から表示位置を決める。"""
        if ch >= len(self.workers):
            self.sb_drag = None
            return
        with self.ch_laps_lock:
            key, total, _ = self._list_state(ch)
            self.ch_scroll[key] = ui.scroll_from_bar(ch, y - grab, len(self.workers), total)

    def select_lap(self, ch: int, row):
        """一覧の row 行目（表示している中で上から）のラップを選ぶ。選んでいるラップならやめる。起点や空の行ならやめる。"""
        with self.ch_laps_lock:
            key, _, scroll = self._list_state(ch)
            rows = self.laplog.newest(key, scroll + row, 1) if row is not None else []
            if not rows or rows[0][1] >= 999 or self.selected == (key, rows[0][4]):
                self.selected = None
            else:
                self.selected = (key, rows[0][4])

    def void_selected(self):
        """選んだラップの無効と有効を切り替える（ミス計測の取り消し）。ランキングは計算し直す。"""
        with self.ch_laps_lock:
            sel = self.selected
        if not sel:
            return
        lap = self.laplog.toggle_void(*sel)
        if lap is None:             # 見つからない（念のため）
            with self.ch_laps_lock:
                self.selected = None
            return
        log.info("Lap %s: %s %s %.2fs (%s)", "voided" if lap.void else "restored", lap.band, lap.pilot,
                 lap.lap, time.strftime("%H:%M:%S", time.localtime(lap.wall)))

    def stop_workers(self):
        for w in self.workers:
            w.stop()
        self.workers = []
        quad, self.quad = self.quad, None
        if quad:
            quad.stop()

    # ---------- LapRF ----------
    def restart_laprf(self):
        """設定に合わせて LapRF のサーバーを起動し直す。"""
        old, self.laprf = self.laprf, None
        if old:
            old.stop()
        cfg = self.config.data.get("laprf") or {}
        if cfg.get("enabled"):
            server = LapRFServer(LAPRF_PORT, lambda: [w.band for w in self.workers])
            if server.start():
                self.laprf = server

    # ---------- 計測 ----------
    def on_lap(self, ev: PassEvent):
        label = "START" if ev.lap >= 999 else f"{ev.lap:.2f}s"
        log.info("LAP %s %s %s%s%s", ev.band, ev.pilot_name, label,
                 f" (lap {ev.lap_count}, total {ev.total:.2f}s)" if ev.lap < 999 else "",
                 " sectors " + " / ".join("-" if s is None else f"{s:.2f}" for s in ev.sectors)
                 if ev.sectors else "")
        # ラップのファイルに書き、ベストラップを更新したかを音とアナウンスに使う
        workers = self.workers
        key = self.rx_key(workers[ev.ch]) if ev.ch < len(workers) else f"ch{ev.ch + 1}"
        with self.ch_laps_lock:
            new_best = self.laplog.add(key, ev.band, ev.pilot_name, ev.lap, ev.lap_count, ev.total, ev.wall,
                                       ev.sectors)
            if self.ch_scroll.get(key, 0) > 0:     # 古い所を見ている間は、新しい行が来ても表示をずらさない
                self.ch_scroll[key] += 1
        self.sound.play("best" if new_best else "lap")      # 最初の通過（起点）でも lap 音を鳴らす
        if ev.lap >= 999:           # 起点: lap 音の後に「〇〇、スタート」
            self.sound.announce(ev.band, ev.pilot_name, "start_text")
        elif ev.lap < LAP_ANNOUNCE_MAX:     # 周回: lap 音の後に「〇〇、11.0」。60秒以上は lap 音だけ
            # !trackSetting の totalLapAnnounce なら、続けて「3周、トータル35秒」（lap2firebase と同じ）
            # ベストラップを更新したら、最後に「ベストラップ更新」
            with_total = bool(self.fb.track_setting().get("totalLapAnnounce", True))
            self.sound.announce(ev.band, ev.pilot_name, "lap_text", lap=ev.lap,
                                lap_count=ev.lap_count if with_total else None, total=ev.total, best=new_best)
        # 起点（スタートの通過、周回数 0）は Firebase に送らない。閲覧ページは各ラップの sessionStart で
        # セッションを分けるので要らない（手元の記録・一覧・LapRF・アナウンスでは起点も使う）
        if ev.lap_count > 0:
            self.fb.push_lap(ev.pilot_name, ev.lap, ev.wall, ev.session_start, ev.lap_count)
        laprf = self.laprf
        if laprf:                   # 起点も含めて、通過をそのまま知らせる（周回の計算は受け取る側がする）
            laprf.passing(ev.ch, ev.t_pass)

    def on_sector(self, ch: int, band: str, k: int):
        """セクタータイムを測るとき、S1〜S3 のゲートを通った。短い音を鳴らす。"""
        self.sound.play("sector")

    def on_clear(self, ch: int, band: str, name: str):
        """通過が無く起点をリセットした（パイロット名があればバンド名に戻した）。「F1、クリア」"""
        self.sound.announce(band, name, "clear_text")

    def on_pilot(self, ch: int, band: str, name: str):
        """QR で新しいパイロット名を読んだ。名前を読み上げる。"""
        self.sound.announce(band, name, "text")

    def on_ignored(self, ch: int, band: str, lap: float = 0.0):
        """minLap 以下で無視した通過。lap2firebase と同じく errorlap の音を鳴らす。
        ERROR_SOUND_MIN（3秒）以下はゲートの二重検出などなので鳴らさない。"""
        if lap > ERROR_SOUND_MIN:
            self.sound.play("error")

    def toggle_measuring(self):
        if not self.workers:
            return
        self.measuring = not self.measuring
        if self.measuring:
            self.fb.ensure_day_node()        # 日付ノードが無ければ作る
            self.started_at = time.monotonic()
            self.sound.play("boot")
            log.info("Measuring started%s", "" if self.fb.local else f": {self.fb.laps_path}")
        else:
            log.info("Measuring stopped")
        for w in self.workers:
            w.set_measuring(self.measuring)

    # ---------- バンドの手動変更 ----------
    def change_band(self, ch: int):
        """指定chの受信器のバンドを変える（待機中のみ）。受信器（USBポート）ごとに保存する。"""
        if self.measuring or ch >= len(self.workers):
            return
        from app.settings_dialog import ask_band
        w = self.workers[ch]
        try:
            band = ask_band(ch, w.band, w.name)
        except Exception as e:      # tkinter が無い環境など
            log.error("Cannot open the band dialog: %s", e)
            return
        if not band or band == w.band:
            return
        w.band = band
        self.config.set_band(ch, band, w.path)
        self.config.save()
        log.info("CH%d band changed to %s (%s)", ch + 1, band, w.name)

    def on_mouse(self, event, x, y, flags, param):
        if event == cv2.EVENT_MOUSEMOVE:
            self.mouse_xy = (x, y)
        if event == cv2.EVENT_MOUSEWHEEL:   # タイムの一覧を3行ずつスクロール（上へ回すと新しい方へ）。計測中もできる
            # ホイールの座標は環境によって当てにならないので、最後に動かした位置で列を決める
            ch = ui.list_at(*self.mouse_xy, len(self.workers))
            if ch is not None:
                # 回した量は flags の上位16ビット（符号付き）。Python 版には getMouseWheelDelta が無い
                delta = (flags >> 16) & 0xFFFF
                if delta >= 0x8000:
                    delta -= 0x10000
                self.scroll_laps(ch, -3 if delta > 0 else 3)
            return
        # スクロールバー: つまみをドラッグ、つまみの上下をクリックで1画面ずつ。計測中もできる
        if event == cv2.EVENT_MOUSEMOVE and self.sb_drag:
            if flags & cv2.EVENT_FLAG_LBUTTON:
                ch, grab = self.sb_drag
                self.set_scroll_from_bar(ch, y, grab)
            else:
                self.sb_drag = None         # ウィンドウの外で離した
            return
        if event == cv2.EVENT_LBUTTONUP:
            self.sb_drag = None
            return
        if event == cv2.EVENT_LBUTTONDOWN and self.click_scrollbar(x, y):
            return
        if event == cv2.EVENT_LBUTTONDOWN:  # タイムの一覧の行: ラップを選ぶ（Delete で無効に）。計測中もできる
            ch = ui.list_at(x, y, len(self.workers))
            if ch is not None:
                self.select_lap(ch, ui.list_row_at(ch, x, y, len(self.workers)))
                return
        if event == cv2.EVENT_LBUTTONDOWN and not self.measuring:
            for ch, (tx, ty, tw, th) in enumerate(ui.view_tile_rects(len(self.workers))):
                if tx <= x < tx + tw and ty <= y < ty + th:
                    self.clicked_ch = ch    # ダイアログはメインループで開く

    # ---------- 設定 ----------
    def open_settings(self):
        from app.settings_dialog import apply_general, apply_qr_speech, apply_sectors, open_settings
        from app.sound import list_voices
        for w in self.workers:      # いま表示中のバンドを設定画面の初期値にする
            self.config.set_band(w.ch, w.band)
        try:
            res = open_settings(self.config, self.fb.track_setting(), max(4, len(self.workers)),
                                lambda band, name, key, cfg, lap=None, lap_count=None, total=None, best=False:
                                    self.sound.announce(band, name, key, cfg, force=True, lap=lap,
                                                        lap_count=lap_count, total=total, best=best),
                                list_voices())
        except Exception as e:      # tkinter が無い環境など
            log.error("Cannot open the settings dialog: %s", e)
            return
        if not res:
            return
        changed = apply_general(self.config, res["general"])
        qr_changed = apply_qr_speech(self.config, res["qr_speech"])
        sectors_changed = apply_sectors(self.config, res.get("sectors"))
        for w in self.workers:      # 設定画面で変えたバンドを、いまの受信器に結びつけて保存
            band = self.config.band_for(w.ch)
            self.config.set_band(w.ch, band, w.path)
            w.band = band
        if changed["root"]:
            self.fb.ensure_day_node()        # 新しいルートの日付ノードを確認・作成
        if res["track"]:
            self.config.track_setting.update(res["track"])
            self.fb.update_track_setting(res["track"])
        self.config.save()
        log.info("Settings saved: %s", self.config.path)
        if changed["restart"]:
            log.warning("Key file changes take effect after a restart")
        if changed["laprf"]:
            self.restart_laprf()
        ui.set_theme(self.config.data.get("display", {}).get("theme", ui.DEFAULT_THEME))
        if changed.get("rank_camera"):
            self.start_rank_camera()
        ui.set_list_text_scale(float(self.config.data.get("display", {}).get("list_text_pct", 100) or 100) / 100)
        if changed.get("layout") and not self.fullscreen:     # ランキングの出し方を変えたら、ウィンドウの大きさも合わせる
            self.fit_window()
        if changed["receivers"] or changed["aruco"] or qr_changed or sectors_changed or changed.get("rank_camera_device"):
            self.scan()             # QR の設定は受信器を開き直すと反映（パイロット名は引き継ぐ）

    def toggle_theme(self):
        """配色（dark → light → cyber）を切り替えて config.yaml に保存する。"""
        order = ui.THEME_ORDER
        name = order[(order.index(ui.theme().name) + 1) % len(order)] if ui.theme().name in order else order[0]
        ui.set_theme(name)
        self.config.data.setdefault("display", {})["theme"] = name
        self.config.save()
        log.info("Color theme: %s", name)

    def open_main_window(self):
        """メイン画面のウィンドウを開く（×ボタンの後に終了をキャンセルしたときも開き直す）。"""
        cv2.namedWindow(WIN, cv2.WINDOW_NORMAL)
        cv2.setWindowTitle(WIN, f"{APP_NAME} {VERSION}")
        self.fit_window()
        cv2.setMouseCallback(WIN, self.on_mouse)
        if self.fullscreen:
            cv2.setWindowProperty(WIN, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    def confirm_quit(self, ask=None) -> bool:
        """終わる前に確認する（Q キー・×ボタン）。終わるなら True。ダイアログが開けなければ確認せずに終わる。
        ask は (計測中か) → 終わるなら True（テストで差し替える。既定は Tk のダイアログ）。"""
        if ask is None:
            from app.settings_dialog import ask_quit as ask
        try:
            ok = bool(ask(self.measuring))
        except Exception as e:      # tkinter が無い環境など
            log.error("Cannot open the dialog to confirm quitting: %s", e)
            return True
        if not ok:
            log.info("Quit canceled")
        return ok

    def debounce(self, key_ex: int, now: float | None = None) -> int:
        """キーのチャタリング（同じキーが KEY_CHATTER_SEC 以内にまた来たもの）を捨てる（-1 にする）。
        捨てたときも時刻を更新するので、押しっぱなしの繰り返しも続けては効かない。"""
        if key_ex < 0:
            return key_ex
        now = time.monotonic() if now is None else now
        last = self.key_time.get(key_ex)
        self.key_time[key_ex] = now
        if last is not None and now - last < KEY_CHATTER_SEC:
            log.debug("key %d ignored (chatter)", key_ex)
            return -1
        return key_ex

    def window_size(self) -> tuple[int, int]:
        """メイン画面のウィンドウの大きさ。画面（タスクバーとタイトルバーを除いた所）に入らなければ縦横比のまま小さくする
        （画面と同じ大きさだと、全画面を解除しても全画面のままに見える）。"""
        w, h = (COMBINED_W, COMBINED_H) if self.ranking_in_main() else (ui.CANVAS_W, ui.CANVAS_H)
        area = work_area()
        if area:
            k = min(1.0, (area[2] - 16) / w, (area[3] - TITLE_BAR_H - 16) / h)
            w, h = int(w * k), int(h * k)
        return w, h

    def fit_window(self):
        w, h = self.window_size()
        cv2.resizeWindow(WIN, w, h)
        area = work_area()
        if area:
            cv2.moveWindow(WIN, area[0] + (area[2] - w) // 2, area[1] + max(0, (area[3] - h - TITLE_BAR_H) // 2))

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        cv2.setWindowProperty(WIN, cv2.WND_PROP_FULLSCREEN,
                              cv2.WINDOW_FULLSCREEN if self.fullscreen else cv2.WINDOW_NORMAL)
        if not self.fullscreen:
            self.fit_window()
        log.info("Full screen: %s", "on" if self.fullscreen else "off")

    def endurance_sec(self) -> float:
        """耐久の秒数（!trackSetting の sessionTime1、無ければ90）。"""
        try:
            return float(self.fb.track_setting().get("sessionTime1", rk.ENDURANCE_SEC))
        except (TypeError, ValueError):
            return rk.ENDURANCE_SEC

    def ranking_in_main(self) -> bool:
        """ランキングをメイン画面の右の列に出すか（display.ranking_in_main。オフなら別ウィンドウ）。"""
        return bool((self.config.data.get("display") or {}).get("ranking_in_main", True))

    def ranking_image(self, state: dict, w: int, h: int, column: bool) -> np.ndarray:
        """ランキングの画像（w×h）。表はラップが変わったときだけ描き直し（state にとっておく）、
        カメラがオンなら新しいフレームを毎回重ねる。column はメイン画面の右の列（カメラの下も表を縦に4つ）。"""
        camera = self.rank_camera_enabled()
        sec = self.endurance_sec()
        page = self.ranking_page()
        key = (self.laplog.ver, w, h, sec, ui.theme().name, camera, column, page)
        if state.get("key") != key:
            r = self.laplog.ranking(sec)
            state["base"] = render_ranking(r[0], r[1], r[2], sec, w, h, consecutive2=r[5], camera=camera,
                                           column=column, page=page)
            state["key"] = key
        if not camera:
            return state["base"]
        img = state["base"].copy()
        cam = self.rank_camera
        frame = None
        if cam and not cam.no_signal():
            _, frame = cam.latest()
        rk.draw_camera(img, rk.camera_rect(w, h, column), frame, cam.label() if cam else "",
                       self.rank_camera_msg or "NO SIGNAL")
        return img

    def sectors_on(self) -> bool:
        """セクタータイムを測っているか（コースの設定。オフならいつも通りの画面）。"""
        return sector_gates(self.config.sectors) is not None

    def ranking_page(self) -> int:
        """ランキングの表に入りきらないとき、いま出すページの番号（display.ranking_page_sec 秒ごとに1つ進む）。
        0 秒なら切り替えず、上から入るだけ出す。"""
        try:
            sec = float((self.config.data.get("display") or {}).get("ranking_page_sec", 5) or 0)
        except (TypeError, ValueError):
            sec = 0.0
        return int(time.monotonic() // sec) if sec > 0 else 0

    def rank_column_w(self, win_w: int) -> int:
        """メイン画面の右のランキングの列の幅。出さないときは 0。"""
        if not (self.ranking_in_main() and self.show_ranking):
            return 0
        w = max(RANK_COLUMN_MIN_W, round(win_w * RANK_COLUMN_RATIO))
        return w if win_w - w >= MAIN_MIN_W else 0

    def update_ranking_window(self, state: dict):
        """ランキングの別ウィンドウを開く・描き直す（ランキングをメイン画面に出すときは使わない）。
        × で閉じられたら K キーまで開かない。カメラがオンなら上にカメラ、下に表を 2×2。"""
        camera = self.rank_camera_enabled()
        if not self.show_ranking or self.ranking_in_main():
            if state.get("open"):
                cv2.destroyWindow(RANK_WIN)
                state.clear()
            return
        if state.get("open") and cv2.getWindowProperty(RANK_WIN, cv2.WND_PROP_VISIBLE) < 1:
            self.show_ranking = False       # × で閉じた
            state.clear()
            return
        def_w, def_h = (rk.CAM_WIN_W, rk.CAM_WIN_H) if camera else (rk.WIN_W, rk.WIN_H)
        if not state.get("open") or state.get("camera") != camera:
            if not state.get("open"):
                cv2.namedWindow(RANK_WIN, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(RANK_WIN, def_w, def_h)
            state.clear()
            state.update(open=True, camera=camera)
        try:
            _, _, w, h = cv2.getWindowImageRect(RANK_WIN)
        except cv2.error:
            w = h = 0
        if w < 300 or h < 100:
            w, h = def_w, def_h
        cam = self.rank_camera
        mark = (state.get("key"), cam.seq if cam else -1, cam is None or cam.no_signal())
        if state.get("mark") == mark and state.get("size") == (w, h) and \
                state.get("ver") == (self.laplog.ver, ui.theme().name, self.endurance_sec(), self.ranking_page()):
            return                          # 何も変わっていない
        cv2.imshow(RANK_WIN, self.ranking_image(state, w, h, False))
        state.update(mark=(state.get("key"), cam.seq if cam else -1, cam is None or cam.no_signal()), size=(w, h),
                     ver=(self.laplog.ver, ui.theme().name, self.endurance_sec(), self.ranking_page()))

    # ---------- メインループ ----------
    def run(self):
        prepare_media_foundation()           # Media Foundation を初めて開く前に
        self.fb.connect()
        self.fb.ensure_day_node()            # 起動時にも日付ノードを確認
        self.start_rank_camera()
        self.scan()
        self.restart_laprf()
        threading.Thread(target=self.auto_scan_loop, name="auto-scan", daemon=True).start()
        self.open_main_window()
        rank_state = {}
        dc = self.config.data.get("display", {})
        ui.set_theme(dc.get("theme", ui.DEFAULT_THEME))
        ui.set_list_text_scale(float(dc.get("list_text_pct", 100) or 100) / 100)
        pacer = ui.RenderPacer(float(dc.get("fps", 30)), float(dc.get("low_fps", 10)),
                               float(dc.get("fps_threshold", 28)))
        try:
            while True:
                if self.rescan_requested.is_set() and not self.measuring:
                    self.scan()
                    self.rescan_requested.clear()
                # 取り込みが遅れたら描画を間引き、CPU を ArUco 検出に回す（キー操作は間引かない）
                now = time.monotonic()
                if pacer.update(now, [w.fps for w in self.workers if not w.no_signal]):
                    if pacer.low:
                        log.info("Capture FPS fell below %.0f. Limiting drawing to %.0f fps",
                                 pacer.threshold, pacer.low_fps)
                    else:
                        log.info("Capture FPS recovered. Drawing at %.0f fps again", pacer.fps)
                if pacer.due(now):
                    # ウィンドウの大きさで描く（タイムの一覧は文字の大きさを変えず、高さに入るだけの行を出す）
                    try:
                        _, _, win_w, win_h = cv2.getWindowImageRect(WIN)
                    except cv2.error:
                        win_w = win_h = 0
                    if win_w < 320 or win_h < 240:     # 最小化中など
                        win_w, win_h = self.win_size
                    self.win_size = (win_w, win_h)
                    # ランキングをメイン画面に出すときは、右の列をランキングにし、残りの幅でメイン画面を描く
                    col_w = self.rank_column_w(win_w)
                    # セクタータイムを測るときは、ラップの一覧を低くして、一番下に S1〜S4 の順位表を出す
                    strip_h = rk.SECTOR_STRIP_H if self.sectors_on() and self.workers else 0
                    ui.set_view(win_w - col_w, win_h, len(self.workers), strip_h)
                    rank = self.laplog.ranking(self.endurance_sec())
                    img = ui.render(self.workers, self.measuring, self.started_at, self.fb.status,
                                    self.fb.pending, self.config.firebase["root"], self.message, self.fb.local,
                                    pacer.low_fps if pacer.low else None, self.lap_lists(),
                                    rank[3], VERSION, rank[4], rank[6])
                    if strip_h and img.shape[0] > strip_h:
                        img[-strip_h:] = rk.render_sectors(rank[6], img.shape[1], strip_h, self.ranking_page())
                    if col_w:
                        col = self.ranking_image(self.rank_column_state, col_w, img.shape[0], True)
                        img = np.hstack([img, col])
                        cv2.line(img, (win_w - col_w, 0), (win_w - col_w, img.shape[0]), ui.theme().line, 2)
                    cv2.imshow(WIN, img)
                self.update_ranking_window(rank_state)
                key_ex = self.debounce(cv2.waitKeyEx(15))     # Delete は下位8ビットに入らないので waitKeyEx
                key = key_ex & 0xFF
                if key_ex in DELETE_KEYS:           # 選んだラップを無効にする/戻す。計測中もできる
                    self.void_selected()
                if key in (ord("q"), ord("Q")) and self.confirm_quit():     # Esc では終了しない
                    break
                if key == 27 and self.fullscreen:   # Esc は全画面の解除だけ
                    self.toggle_fullscreen()
                if key == 32:
                    self.toggle_measuring()
                elif key in (ord("f"), ord("F")):
                    self.toggle_fullscreen()
                elif key in (ord("t"), ord("T")):     # 配色（日光の下は light）。計測中も切り替えられる
                    self.toggle_theme()
                elif key in (ord("k"), ord("K")):     # ランキングの別ウィンドウを開く/閉じる
                    self.show_ranking = not self.show_ranking
                elif key in (ord("c"), ord("C")) and self.rank_camera:    # ランキングのカメラの残像を消す
                    self.rank_camera.reset_trail()
                elif key in (ord("r"), ord("R")) and not self.measuring:
                    self.scan()
                elif key in (ord("s"), ord("S")) and not self.measuring:
                    self.open_settings()
                elif ord("1") <= key <= ord("4") and not self.measuring:
                    self.change_band(key - ord("1"))
                if self.clicked_ch is not None:
                    ch, self.clicked_ch = self.clicked_ch, None
                    self.change_band(ch)
                if cv2.getWindowProperty(WIN, cv2.WND_PROP_VISIBLE) < 1:
                    # ×ボタン。ウィンドウはもう閉じているので、キャンセルなら開き直す
                    if self.confirm_quit():
                        break
                    self.open_main_window()
        finally:
            self._quit.set()
            if self.laprf:
                self.laprf.stop()
            self.stop_workers()
            self.stop_rank_camera()
            cv2.destroyAllWindows()


# Mac の .app を初めて起動したときに、.app の中から書類フォルダの d-practice-cam にコピーするもの（あれば上書きしない）
MAC_SEED = ("sound", "docs", "pilot.example.yaml", "README.md", "README_jp.md", "LICENSE")


def data_dir() -> str:
    """config.yaml・ログ・ラップ・pilot.yaml などを置くフォルダ。ふつうは exe（main.py）の隣。
    Mac の .app は中を書き換えられない（署名が壊れる・ダウンロードした .app は読み込み専用の場所で動くことがある）ので、
    書類フォルダの d-practice-cam にする。"""
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        d = os.path.join(os.path.expanduser("~"), "Documents", APP_NAME)
        os.makedirs(d, exist_ok=True)
        seed_data_dir(getattr(sys, "_MEIPASS", BASE_DIR), d)
        return d
    return BASE_DIR


def seed_data_dir(src: str, dest: str, names=MAC_SEED) -> None:
    """src にある names を dest にコピーする。dest にすでにあるファイルは残す（ユーザーが変えたものを消さない）。"""
    import shutil
    for name in names:
        s = os.path.join(src, name)
        if os.path.isdir(s):
            for top, _, files in os.walk(s):
                rel = os.path.relpath(top, src)
                os.makedirs(os.path.join(dest, rel), exist_ok=True)
                for fn in files:
                    t = os.path.join(dest, rel, fn)
                    if not os.path.exists(t):
                        shutil.copy2(os.path.join(top, fn), t)
        elif os.path.isfile(s) and not os.path.exists(os.path.join(dest, name)):
            shutil.copy2(s, os.path.join(dest, name))


def main(argv=None):
    base = data_dir()
    if argv is None:        # 古い macOS は Finder から開くと -psn_... を渡してくる
        argv = [a for a in sys.argv[1:] if not a.startswith("-psn_")]
    p = argparse.ArgumentParser(description=APP_NAME)
    p.add_argument("--config", default=os.path.join(base, "config.yaml"))
    p.add_argument("--video", nargs="+", help="video files to use instead of receivers (for testing, up to 4)")
    p.add_argument("--quad", action="store_true",
                   help="use an HDMI 4-in-1 receiver (2x2 split) regardless of the settings; with --video, split the first file")
    p.add_argument("--fps", type=int, choices=(30, 60),
                   help="frame rate of the HDMI capture for the 4-in-1 receiver (overrides the settings)")
    p.add_argument("--rank-video", help="video file to show in the ranking window instead of the ranking camera (for testing)")
    p.add_argument("--bench", nargs="?", type=float, const=8.0, metavar="SECONDS",
                   help="measure capture and processing speed on this PC and exit (capture SECONDS per test, default 8)")
    p.add_argument("--log", default="INFO")
    p.add_argument("--debug", action="store_true", help="open a console and show the log (for the exe; log level DEBUG)")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    args = p.parse_args(argv)

    console = (args.debug or args.bench is not None) and sys.stdout is None and sys.platform.startswith("win")
    if console:
        open_console()
    handlers = [logging.FileHandler(os.path.join(base, f"{APP_NAME}.log"), encoding="utf-8")]
    if sys.stdout is not None:      # コンソールの無い exe では画面には出さない
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.DEBUG if args.debug else getattr(logging, args.log.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
    log.info("%s %s", APP_NAME, VERSION)
    if args.bench is not None:
        run_bench(args, console)
        return
    try:
        run_app(args)
    except Exception:
        log.exception("Exited with an error")
        raise


def open_console():
    """コンソールの無い exe（--debug）でコンソールを開き、print とログを出せるようにする。"""
    import ctypes
    ctypes.windll.kernel32.AllocConsole()
    sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
    sys.stderr = sys.stdout


def run_bench(args, wait_enter: bool = False):
    """--bench: 取り込みと処理の速さを測って、画面と d-practice-cam_bench.txt に出す（アプリの画面は開かない）。"""
    from app import bench
    config = Config(args.config).load()
    folder = os.path.dirname(os.path.abspath(config.path))
    print("Measuring. This takes about a minute. Close d-practice-cam first if it is running.")
    text = bench.run_bench(config, args.video, args.quad, args.fps, max(1.0, args.bench),
                           PilotRegistry(os.path.join(folder, PILOT_FILE)))
    print()
    print(f"Saved to {bench.write_report(text, folder)}")
    if wait_enter:          # exe から開いたコンソールは、終わると消えてしまうので Enter を待つ
        print("Press Enter to close.")
        try:
            sys.stdin = open("CONIN$", encoding="utf-8")
            input()
        except OSError:
            pass


def laps_folder(config) -> str:
    """ラップのファイルを置くフォルダ（config.yaml と同じフォルダの laps/）。"""
    return os.path.join(os.path.dirname(os.path.abspath(config.path)), LAPS_DIR)


def confirm_clear_laps(folder: str, ask=None) -> None:
    """起動時にラップのファイルがあれば、消すかどうかを聞く。OK なら消して空から始める。
    ask は (通過の数, ファイルのパス) → 消すなら True（テストで差し替える。既定は Tk のダイアログ）。"""
    n = laplog_mod.stored_passes(folder)
    if n is None:
        return
    if ask is None:
        from app.settings_dialog import ask_clear_laps as ask
    try:
        ok = ask(n, laplog_mod.laps_path(folder))
    except Exception as e:      # tkinter が無い環境など: 消さずに続ける
        log.error("Cannot open the dialog to delete the lap file: %s", e)
        return
    if ok:
        laplog_mod.delete_file(folder)
    else:
        log.info("Keeping the lap file (%d pass(es))", n)


def make_missing_voice(config, show=None) -> bool:
    """アナウンスが日本語で、同梱の VOICEVOX CORE（voicevox/）があり、sound/voice に無い wav があれば、
    作り終わるまで進み具合のウィンドウを出して待つ（アプリはその後に始める）。
    アプリを始めてよければ True、ユーザーがやめたら False。show はテストで差し替える（既定は Tk のウィンドウ）。"""
    from app import sound, voice_gen, voicevox_local
    if config.data.get("speech", {}).get("language") != "ja":
        return True                         # 英語は sound/voice を使わない
    local = config.resolve_path(sound.VOICEVOX_LOCAL_DIR) if sound.VOICEVOX_LOCAL_DIR else ""
    if not voicevox_local.available(local):
        return True                         # 英語版の zip・voicevox/ を消した: 無い wav は音声合成で読む
    voice_dir = config.resolve_path(sound.VOICE_DIR)
    items = voice_gen.missing_items(voice_dir)
    if not items:
        return True
    log.info("Making %d Japanese voice file(s) with the bundled VOICEVOX CORE", len(items))

    def work(progress, stop):
        made, failed = voice_gen.make_items(voice_dir, local, items, progress, stop)
        log.info("Made %d Japanese voice file(s)%s", made, f", {failed} failed" if failed else "")

    if show is None:
        from app.settings_dialog import show_voice_progress as show
    try:
        ok = show(len(items), work)
    except Exception as e:                  # tkinter が無い環境など: ウィンドウを出さずに作る
        log.error("Cannot open the window for making the Japanese voice: %s", e)
        work(None, None)
        return True
    if not ok:
        log.info("Quit while making the Japanese voice")
    return ok


def run_app(args):
    config = Config(args.config).load()
    if sys.platform == "darwin":
        from app.settings_dialog import prepare_tk_before_opencv
        prepare_tk_before_opencv()          # Mac: OpenCV の画面より先に Tk を作らないと、設定画面で落ちる
    set_language(config.ui_language())      # 起動時の確認から Tk の画面の言語にする
    if not make_missing_voice(config):      # 日本語の声を作り終わるまでは始めない
        return
    confirm_clear_laps(laps_folder(config))
    App(config, args.video, args.quad, args.fps, args.rank_video).run()


if __name__ == "__main__":
    main()
