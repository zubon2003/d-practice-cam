"""--bench: この PC でどこが重いかを測る（取り込みの速さと、ゲート判定・QR などの1フレームあたりの重さ）。

    d-practice-cam.exe --bench        # 設定どおりの受信器（または HDMI 4 in 1）で測る（約 1 分）
    python main.py --bench 5          # 取り込みを 5 秒ずつ測る
    python main.py --bench --quad --video q.mp4

1. 取り込み: 設定と同じ解像度・fps・FOURCC でデバイスを開き、読むだけの fps と CPU の使用量を測る。
   Windows では DirectShow（ふだん使うもの）に加えて Media Foundation（MSMF）と、MSMF の
   ハードウェア デコード（HW アクセラレーション）も試す。
2. 処理: 取り込んだフレームで、ゲートのマーカー・映像の有無・QR・パイロットのマーカーの重さを1つずつ測る。
   4ch を同時に（アプリと同じく ch ごとのスレッドで）判定したときの1ch あたりの fps も測る。
結果は画面に出し、config.yaml と同じフォルダの d-practice-cam_bench.txt にも書く。
"""
from __future__ import annotations

import logging
import os
import platform
import sys
import threading
import time

import cv2
import numpy as np

from .laptimer import make_detector
from .pilot_markers import PilotMarkerReader
from .qr import QRReader
from .quad import QuadSource, configure_capture, crop, tile_rects
from .receivers import default_backend, find_receivers, list_devices, path_key
from .video_monitor import classify

BENCH_FILE = "d-practice-cam_bench.txt"
SAMPLE_FRAMES = 30          # 処理の重さを測るのに取っておくフレームの数
STAGE_SEC = 2.0             # 処理の重さを1つ測る時間（の目安）
APP_MIN_SEC = 5.0           # 3. を測る最短の時間
APP_WARMUP_SEC = 2.0        # 3. で、開いて fps が数えられるまで待つ時間


def _backend_name(b: int | None) -> str:
    names = {getattr(cv2, n): n[4:] for n in ("CAP_DSHOW", "CAP_MSMF", "CAP_AVFOUNDATION", "CAP_V4L2", "CAP_FFMPEG")
             if hasattr(cv2, n)}
    return names.get(b, str(b))


def _fourcc_str(v: float) -> str:
    n = int(v)
    s = "".join(chr((n >> (8 * k)) & 0xFF) for k in range(4))
    return s if s.isprintable() and s.strip() else f"0x{n:08x}"


class Report:
    def __init__(self, out=print):
        self.lines: list[str] = []
        self.out = out

    def __call__(self, text: str = "") -> None:
        self.lines.append(text)
        if self.out:
            self.out(text)

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# ---- 1. 取り込み ----

def open_capture(index, backend, cfg: dict, hw: bool = False, quad: bool = False):
    """アプリ（app.quad.QuadSource / ChannelWorker）と同じ設定でデバイスを開く。"""
    if hw:
        cap = cv2.VideoCapture(index, backend, [cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY])
    else:
        cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        return cap
    if quad:
        configure_capture(cap, cfg)
        return cap
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.get("width", 1280 if quad else 640))
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.get("height", 720 if quad else 480))
    cap.set(cv2.CAP_PROP_FPS, cfg.get("fps", 30))
    return cap


def read_for(caps: list, seconds: float, keep: list | None = None) -> list[dict]:
    """caps を ch ごとのスレッドで同時に seconds 秒読み、それぞれの fps を返す。全体の CPU 使用量も測る。
    keep を渡すと、1つ目の cap のフレームを SAMPLE_FRAMES 枚まで（間を空けて）入れる。"""
    res = [{"frames": 0, "fails": 0, "shape": None} for _ in caps]
    stop = threading.Event()

    def work(n, cap):
        last_keep = 0.0
        while not stop.is_set():
            ok, frame = cap.read()
            if not ok or frame is None:
                res[n]["fails"] += 1
                if res[n]["fails"] > 30 and res[n]["frames"] == 0:
                    return
                time.sleep(0.005)
                continue
            res[n]["frames"] += 1
            res[n]["shape"] = frame.shape
            now = time.monotonic()
            if keep is not None and n == 0 and len(keep) < SAMPLE_FRAMES and now - last_keep > 0.1:
                keep.append(frame)
                last_keep = now

    for cap in caps:        # 開いた直後の数フレームは遅いことが多いので捨てる
        for _ in range(5):
            cap.read()
    threads = [threading.Thread(target=work, args=(n, c), daemon=True) for n, c in enumerate(caps)]
    cpu0, t0 = time.process_time(), time.perf_counter()
    for th in threads:
        th.start()
    time.sleep(seconds)
    stop.set()
    for th in threads:
        th.join(3)
    wall, cpu = time.perf_counter() - t0, time.process_time() - cpu0
    for r in res:
        r["fps"] = r["frames"] / wall
        r["cpu"] = cpu / wall       # 全体（全スレッド）の CPU。1.0 = 1 コアを使い切り
    return res


def bench_capture(rep: Report, devices: list, cfg: dict, quad: bool, seconds: float, keep: list) -> None:
    """devices（app.receivers.Receiver）を、ふだんの方法と Windows では MSMF でも開いて読む。"""
    want = f"{cfg.get('width')}x{cfg.get('height')} {cfg.get('fps')} fps" + (f" {cfg.get('fourcc', 'MJPG')}" if quad else "")
    rep(f"  Requested: {want}")
    tries = [("default", None, False)]
    if sys.platform.startswith("win"):
        api = str(cfg.get("api") or "mf").lower()
        rep(f"  The app reads with {'DirectShow' if api == 'dshow' else 'MSMF (Media Foundation)'} "
            f"(capture.api: {api}; 'default' below is DirectShow)")
        tries += [("MSMF", cv2.CAP_MSMF, False), ("MSMF + HW decode", cv2.CAP_MSMF, True)]
        # MSMF は既定のままだと開くのに約 1 分かかった（SV7 + Hagibis）。変換の部品（HW transforms）を
        # 使わないようにすると速く開くことが多いので、その設定で測る（MSMF を初めて開く前に決める必要がある）
        os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
        rep(f"  (MSMF with OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS="
            f"{os.environ['OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS']})")
    msmf_devs = None
    for label, backend, hw in tries:
        targets = []
        if backend is None:
            targets = [(d.index, d.backend, d.name) for d in devices]
        else:
            if msmf_devs is None:
                try:
                    msmf_devs = list_devices(cv2.CAP_MSMF)
                except Exception:
                    msmf_devs = []
            for d in devices:       # MSMF はデバイスの番号の付き方が違うので、名前とパスで探す
                m = [x for x in msmf_devs if d.path and path_key(x.path) == path_key(d.path)] or                     [x for x in msmf_devs if x.name == d.name]
                if m:
                    targets.append((m[0].index, cv2.CAP_MSMF, d.name))
        if not targets:
            rep(f"  [{label}] device not found in the {label.split()[0]} device list")
            continue
        t_open = time.perf_counter()
        caps = [open_capture(i, b, cfg, hw, quad) for i, b, _ in targets]
        t_open = time.perf_counter() - t_open
        if not all(c.isOpened() for c in caps):
            rep(f"  [{label}] cannot open ({', '.join(n for (_, _, n), c in zip(targets, caps) if not c.isOpened())})")
            for c in caps:
                c.release()
            continue
        res = read_for(caps, seconds, keep if backend is None else None)
        for (i, b, name), c, r in zip(targets, caps, res):
            got = f"{int(c.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(c.get(cv2.CAP_PROP_FRAME_HEIGHT))} " \
                  f"{c.get(cv2.CAP_PROP_FPS):.0f} fps {_fourcc_str(c.get(cv2.CAP_PROP_FOURCC))}"
            extra = ""
            if hw:
                extra = f", HW acceleration: {int(c.get(cv2.CAP_PROP_HW_ACCELERATION))} (0 = none)"
            rep(f"  [{label}] {name} ({_backend_name(b)} #{i}): {r['fps']:.1f} fps read"
                f" (device says {got}{extra})")
        rep(f"  [{label}] CPU while reading: {res[0]['cpu'] * 100:.0f}% of 1 core, opened in {t_open:.1f} s")
        for c in caps:
            c.release()


def bench_video_file(rep: Report, path: str, keep: list) -> None:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        rep(f"  cannot open {path}")
        return
    n, t0, cpu0, shape = 0, time.perf_counter(), time.process_time(), None
    while n < 300:
        ok, frame = cap.read()
        if not ok:
            break
        n += 1
        shape = frame.shape
        if len(keep) < SAMPLE_FRAMES and n % 3 == 0:
            keep.append(frame)
    wall = time.perf_counter() - t0
    cap.release()
    if n:
        rep(f"  {os.path.basename(path)}: decode {wall / n * 1000:.1f} ms/frame ({n / wall:.0f} fps max), "
            f"{shape[1]}x{shape[0]}, CPU {(time.process_time() - cpu0) / wall * 100:.0f}% of 1 core")


# ---- 2. 処理 ----

def time_per_call(fn, items: list, seconds: float | None = None) -> float:
    """items を順に fn に渡し、1回あたりの ms を返す（seconds 秒か、全部を1回りするまで）。"""
    seconds = STAGE_SEC if seconds is None else seconds
    fn(items[0])
    n, t0 = 0, time.perf_counter()
    while True:
        fn(items[n % len(items)])
        n += 1
        if time.perf_counter() - t0 >= seconds and n >= len(items):
            break
    return (time.perf_counter() - t0) / n * 1000


def parallel_fps(fn, tiles_per_ch: list[list], seconds: float | None = None) -> list[float]:
    """ch ごとのスレッドで同時に fn を回し、1ch あたりの回数/秒を返す（アプリと同じく ch ごとに1スレッド）。"""
    seconds = STAGE_SEC if seconds is None else seconds
    counts = [0] * len(tiles_per_ch)
    stop = threading.Event()

    def work(n, items):
        k = 0
        while not stop.is_set():
            fn(items[k % len(items)])
            k += 1
        counts[n] = k

    threads = [threading.Thread(target=work, args=(n, t), daemon=True) for n, t in enumerate(tiles_per_ch)]
    t0 = time.perf_counter()
    for th in threads:
        th.start()
    time.sleep(seconds)
    stop.set()
    for th in threads:
        th.join(5)
    wall = time.perf_counter() - t0
    return [c / wall for c in counts]


def bench_processing(rep: Report, config, frames: list, quad: bool, pilot_registry) -> None:
    if quad:
        rects = tile_rects(config.quad)
        tiles_per_ch = [[crop(f, r) for f in frames] for r in rects]
        ms = time_per_call(lambda f: [crop(f, r) for r in rects], frames)
        rep(f"  Split into 4 tiles:          {ms:6.2f} ms / frame")
    else:
        tiles_per_ch = [frames]
    tiles = tiles_per_ch[0]
    h, w = tiles[0].shape[:2]
    aru = config.aruco
    kind = aru.get("marker_type", "fgm")
    rep(f"  (1 channel = {w}x{h}, gate marker: {kind}, OpenCV threads: {cv2.getNumThreads()})")
    det = make_detector(aru)
    ms_det = time_per_call(det.detect, tiles)
    rep(f"  Gate marker ({kind}):          {ms_det:6.2f} ms / channel / frame")
    if kind != "fgm":
        rep(f"  (FGM for comparison:         {time_per_call(make_detector({**aru, 'marker_type': 'fgm'}).detect, tiles):6.2f} ms)")
    else:
        rep(f"  (ArUco for comparison:       {time_per_call(make_detector({**aru, 'marker_type': 'aruco'}).detect, tiles):6.2f} ms)")
    pairs = list(zip(tiles, tiles[1:] + tiles[:1]))
    ms_mon = time_per_call(lambda p: classify(*p), pairs)
    rep(f"  Video lost check:            {ms_mon:6.2f} ms / channel (once a second)")
    qr_cfg = config.qr
    if qr_cfg.get("enabled", True):
        qr = QRReader()
        ms_qr = time_per_call(lambda f: qr.read(f), tiles)
        interval = float(qr_cfg.get("interval_ms", 500)) / 1000.0
        rep(f"  QR code:                     {ms_qr:6.2f} ms / channel (every {interval:.1f} s while waiting, "
            f"every 1 s while flying)")
    else:
        rep("  QR code:                     off")
    if pilot_registry is not None and pilot_registry.has_pilots():
        pm = PilotMarkerReader(pilot_registry)
        rep(f"  Pilot markers (pilot.yaml):  {time_per_call(lambda f: pm.read(f), tiles):6.2f} ms / channel (while waiting)")
    else:
        rep("  Pilot markers (pilot.yaml):  no pilots")

    n = len(tiles_per_ch)
    rep("")
    rep(f"Gate marker on {n} channel(s) at the same time (one thread per channel, like the app):")
    for label, threads in (("OpenCV threads default", None), ("OpenCV threads 1", 1)):
        old = cv2.getNumThreads()
        if threads:
            cv2.setNumThreads(threads)
        try:
            fps = parallel_fps(det.detect, tiles_per_ch)
        finally:
            cv2.setNumThreads(old)
        rep(f"  [{label}] {' / '.join(f'{x:.0f}' for x in fps)} fps per channel "
            f"(1 channel alone: {1000 / ms_det:.0f} fps)")


# ---- 3. 全部いっしょに ----

def bench_app(rep: Report, config, sources: list, quad_src, seconds: float, pilot_registry) -> None:
    """アプリと同じ部品（取り込み・ch ごとの判定と QR・画面の描画）を同時に動かして、実際に出る fps を測る。
    sources は ChannelWorker に渡す (source, backend, name)。画面はウィンドウに出さずに描くだけ。"""
    from . import ui
    from .capture import ChannelWorker
    aru = config.aruco
    workers = []
    for ch, (src, backend, name) in enumerate(sources):
        workers.append(ChannelWorker(ch, config.band_for(ch), src, backend, config.capture, make_detector(aru),
                                     aru.get("flicker_ms", 200), lambda e: None, lambda: 3.0, name, "",
                                     None, config.qr, None, None, aru.get("appear_ms", 30),
                                     config.data.get("no_video"), pilot_registry))
    dc = config.data.get("display", {})
    draw_fps = float(dc.get("fps", 30))
    ui.set_theme(dc.get("theme", ui.DEFAULT_THEME))
    ui.set_view(ui.CANVAS_W, ui.CANVAS_H, len(workers))
    app_log = logging.getLogger("app")
    old_level = app_log.level
    app_log.setLevel(logging.WARNING)       # パイロット名の読み取りなどのログで結果が読みにくくならないように
    if quad_src is not None:
        quad_src.start()
    for w in workers:
        w.start()
        w.set_measuring(True)
    try:
        time.sleep(APP_WARMUP_SEC)      # 開くのと、fps が数えられるまで待つ
        draws, draw_ms = 0, 0.0
        seq0 = [w._seq for w in workers]                # 判定まで済んだフレームの数で fps を出す
        quad0 = quad_src.seq if quad_src is not None else 0
        cpu0, t0 = time.process_time(), time.perf_counter()
        next_draw = t0
        while time.perf_counter() - t0 < seconds:
            now = time.perf_counter()
            if now >= next_draw:
                a = time.perf_counter()
                ui.render(workers, True, time.monotonic(), "", 0, "", None, False, None, None, None, None, None)
                draw_ms += (time.perf_counter() - a) * 1000
                draws += 1
                next_draw += 1.0 / draw_fps
            time.sleep(0.005)
        wall, cpu = time.perf_counter() - t0, time.process_time() - cpu0
        ch_fps = [(w._seq - s0) / wall for w, s0 in zip(workers, seq0)]
        quad_fps = (quad_src.seq - quad0) / wall if quad_src is not None else 0.0
    finally:
        for w in workers:
            w.stop()
        if quad_src is not None:
            quad_src.stop()
        app_log.setLevel(old_level)
    if quad_src is not None:
        rep(f"  HDMI capture:    {quad_fps:5.1f} fps")
    rep(f"  Per channel:     {' / '.join(f'{x:.1f}' for x in ch_fps)} fps (what the app shows on each tile)")
    rep(f"  Drawing:         {draw_ms / max(1, draws):5.1f} ms per draw, {draws / wall:.0f} draws/s "
        f"(display fps setting {draw_fps:.0f})")
    rep(f"  CPU:             {cpu / wall * 100:.0f}% of 1 core ({cpu / wall / (os.cpu_count() or 1) * 100:.0f}% of the whole PC)")


# ---- まとめ ----

def run_bench(config, videos: list[str] | None, quad_flag: bool, fps: int | None, seconds: float,
              pilot_registry=None, out=print) -> str:
    rep = Report(out)
    from .version import VERSION
    quad = quad_flag or bool(config.quad.get("enabled"))
    rep(f"d-practice-cam {VERSION} benchmark  {time.strftime('%Y-%m-%d %H:%M:%S')}")
    rep(f"PC: {platform.platform()}, {platform.processor() or platform.machine()}, {os.cpu_count()} logical CPUs")
    rep(f"Python {platform.python_version()}, OpenCV {cv2.__version__}, optimized: {cv2.useOptimized()}")
    rep(f"Mode: {'HDMI 4-in-1 (2x2 split)' if quad else 'USB receivers'}")
    rep("")
    frames: list = []
    devs, cfg = [], {}
    rep("1. Capture (reading only, no processing)")
    if videos:
        bench_video_file(rep, videos[0], frames)
    else:
        if quad:
            cfg = dict(config.quad)
            if fps:
                cfg["fps"] = fps
            devs = find_receivers(config.quad.get("device_names", []), 1, verbose=False)
        else:
            cfg = dict(config.capture)
            rx = config.receiver
            devs = find_receivers(rx.get("device_names", []), int(rx.get("max_count", 4)), verbose=False)
        if not devs:
            rep("  No device found. Close d-practice-cam if it is running, and check the device names in the settings.")
            rep(f"  Devices on this PC: {', '.join(d.name for d in list_devices()) or 'none'}")
        else:
            rep(f"  Device(s): {', '.join(d.name for d in devs)} (default backend {_backend_name(default_backend())})")
            cfg["api"] = config.capture.get("api", "mf")
            bench_capture(rep, devs, cfg, quad, seconds, frames)
    rep("")
    rep("2. Processing (per frame, this PC)")
    if not frames:
        rep("  No frames to test (capture failed). Using a noise test image (heavier than real video for ArUco)")
        w, h = (int(config.quad.get("width", 1280)), int(config.quad.get("height", 720))) if quad else \
            (int(config.capture.get("width", 640)), int(config.capture.get("height", 480)))
        rng = np.random.default_rng(0)
        frames = [np.clip(rng.normal(110, 30, (h, w, 3)), 0, 255).astype(np.uint8) for _ in range(4)]
    bench_processing(rep, config, frames, quad, pilot_registry)
    rep("")
    rep("3. Everything at once, like the app (capture, gate marker, QR, drawing; no window)")
    quad_src, sources = None, []
    if videos and quad:
        quad_src = QuadSource(videos[0], None, dict(config.quad), tile_rects(config.quad))
    elif videos:
        sources = [(v, None, os.path.basename(v)) for v in videos[:4]]
    elif devs and quad:
        quad_src = QuadSource(devs[0].index, devs[0].backend, cfg, tile_rects(config.quad))
    elif devs:
        sources = [(d.index, d.backend, d.name) for d in devs]
    if quad_src is not None:
        sources = [(quad_src.tile(n), None, f"quad {n + 1}") for n in range(4)]
    if sources:
        bench_app(rep, config, sources, quad_src, max(seconds, APP_MIN_SEC), pilot_registry)
    else:
        rep("  skipped (no device)")
    rep("")
    rep("How to read: '1.' is the most the capture can give (USB and decoding). '2.' is how heavy each step is.")
    rep("'3.' is what you actually get. If '3.' is much lower than '1.', the processing or drawing is the limit;")
    rep("if '1.' is already low, the capture is the limit (try a lower fps or resolution, or MSMF).")
    return rep.text()


def write_report(text: str, folder: str) -> str:
    path = os.path.join(folder, BENCH_FILE)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n" if sys.platform.startswith("win") else "\n") as f:
        f.write(text)
    return path
