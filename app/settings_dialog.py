"""設定画面（Sキー）。「General」「QR & Announcements」「Pilot name readings」「Course」「Ranking camera」の5タブ。

画面の文字は英語で書き、tr() で display.language（英語 / 日本語）にする（訳は app/i18n.py）。

Firebase は隠し機能なので、firebase.yaml があるときだけルート・鍵の項目を出す。"""
from __future__ import annotations

import sys

from .config import DEFAULT_TRACK_SETTING, validate_root
from .laptimer import GATE_CHOICES, SECTOR_NAMES
from .i18n import tr

# コース設定の項目: (キー, 表示名, 型)
TRACK_FIELDS = [
    ("minLap", "minLap (minimum lap, sec)", float),
    ("betterLap", "betterLap (multiplier)", float),
    ("lapMeterMax", "lapMeterMax", float),
    ("lapMeterPass1", "lapMeterPass1", float),
    ("lapMeterPass2", "lapMeterPass2", float),
    ("sessionLaps1", "sessionLaps1", int),
    ("sessionTime1", "sessionTime1 (sec)", float),
    ("sessionTime2", "sessionTime2 (sec)", float),
]
# !trackSetting の項目だが、アナウンスの設定なので「QR & Announcements」タブに出す
TOTAL_ANNOUNCE = "totalLapAnnounce"

# アナウンスの言語ごとに持つ項目
SPEECH_TEXT_KEYS = ("text", "start_text", "lap_text", "total_text", "clear_text", "best_text")
SPEECH_LANG_KEYS = SPEECH_TEXT_KEYS + ("voice",)

# 5.8GHz の一般的なバンド/ch 名（リストに無い名前も直接入力できる）
BAND_CHOICES = [f"{b}{n}" for b in "RFEAB" for n in range(1, 9)] + [f"L{n}" for n in range(1, 9)]

_mac_tk_root = None


def prepare_tk_before_opencv() -> None:
    """Mac では OpenCV の画面より先に Tk を作り、アプリが終わるまで（隠して）開いておく（ほかの OS では何もしない）。
    OpenCV が先に Cocoa のアプリ（NSApplication）を作ると、後で Tk を開いたときに
    「-[NSApplication macOSVersion]: unrecognized selector」で落ちる。Tk が先なら OpenCV はそれを使う。
    Tk を閉じてしまうと、その後に来る Cocoa のイベントで「Tcl_FindHashEntry on deleted table」で落ちる。
    Tk が1つ開いたままだと、設定画面などを閉じても mainloop が終わらないので、閉じるときに quit() も呼ぶ。"""
    global _mac_tk_root
    import sys
    if sys.platform != "darwin" or _mac_tk_root is not None:
        return
    import tkinter as tk
    _mac_tk_root = tk.Tk()
    _mac_tk_root.withdraw()
    orig_destroy = tk.Tk.destroy

    def destroy(self):
        if self is not _mac_tk_root:
            try:
                self.quit()         # この画面の mainloop を終わらせる（隠した Tk があっても）
            except tk.TclError:
                pass
        orig_destroy(self)

    tk.Tk.destroy = destroy


def ask_clear_laps(passes: int, path: str) -> bool:
    """起動時にラップのファイルがあるとき、消すかどうかを聞く。OK なら True。
    消すと戻せないので、Enter で決まるボタンは Cancel（残す）にする。"""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    _setup_fonts(root)
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return bool(messagebox.askokcancel(
            tr("Lap records"),
            tr("Lap records from before are in\n{path}\n({passes} passes).\n\n"
               "OK: delete them and start empty\nCancel: keep them and add new laps", path=path, passes=passes),
            icon=messagebox.WARNING, default=messagebox.CANCEL, parent=root))
    finally:
        root.destroy()


def show_voice_progress(total: int, work) -> bool:
    """起動時に日本語の声（sound/voice の wav）を作る間の進み具合のウィンドウ。作り終わるまでアプリを始めない。
    work(progress, stop) を別のスレッドで動かす（progress(済んだ数, 全部の数) を呼び、stop が立ったらやめる）。
    作り終わったら True、Quit・×ボタンでやめたら False（アプリを終わる。作った wav は残り、次の起動で続きから作る）。"""
    import threading
    import tkinter as tk
    from tkinter import ttk
    state = {"done": 0, "finished": False, "quit": False}
    stop = threading.Event()

    def progress(done, _total):
        state["done"] = done

    def run():
        try:
            work(progress, stop)
        finally:
            state["finished"] = True

    win = tk.Tk()
    _setup_fonts(win)
    win.title(tr("Japanese voice"))
    win.attributes("-topmost", True)
    win.resizable(False, False)
    frm = ttk.Frame(win, padding=16)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, justify="left", text=tr(
        "Making the Japanese announcement voice.\n"
        "d-practice-cam starts when this is done.")).pack(anchor="w")
    bar = ttk.Progressbar(frm, length=420, maximum=max(1, total), mode="determinate")
    bar.pack(fill="x", pady=(12, 4))
    count = ttk.Label(frm, text=f"0 / {total}")
    count.pack(anchor="e")
    ttk.Label(frm, justify="left", foreground="gray", text=tr(
        "Quit: stop and close d-practice-cam. The files already made are kept, "
        "and the rest are made at the next start.")).pack(anchor="w", pady=(8, 8))

    def quit_():
        state["quit"] = True
        stop.set()
        count.config(text=tr("Stopping..."))

    ttk.Button(frm, text=tr("Quit"), command=quit_).pack(anchor="e")
    win.protocol("WM_DELETE_WINDOW", quit_)
    threading.Thread(target=run, name="voice-gen", daemon=True).start()

    def poll():
        if state["finished"]:
            win.destroy()
            return
        bar["value"] = state["done"]
        if not stop.is_set():
            count.config(text=f"{state['done']} / {total}")
        win.after(200, poll)

    poll()
    win.mainloop()
    return not state["quit"]


def ask_quit(measuring: bool) -> bool:
    """アプリを終わるか聞く（Q キー・×ボタン）。OK なら True。
    うっかり終わらないよう、Enter で決まるボタンは Cancel にする。"""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    _setup_fonts(root)
    root.withdraw()
    root.attributes("-topmost", True)
    msg = tr("Timing is running. Quit d-practice-cam anyway?") if measuring else tr("Quit d-practice-cam?")
    try:
        return bool(messagebox.askokcancel(
            tr("Quit"), msg + "\n\n" + tr("The lap records are already saved."),
            icon=messagebox.WARNING if measuring else messagebox.QUESTION,
            default=messagebox.CANCEL, parent=root))
    finally:
        root.destroy()


def ask_band(ch: int, current: str, device_name: str = ""):
    """1つの受信器のバンドを選ぶ小さな画面。OKなら新しいバンド名、キャンセルなら None。"""
    import tkinter as tk
    from tkinter import ttk

    result = {"value": None}
    win = tk.Tk()
    _setup_fonts(win)
    win.title(tr("CH{n} band", n=ch + 1))
    win.attributes("-topmost", True)
    frm = ttk.Frame(win, padding=12)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text=f"CH{ch + 1}  {device_name}").grid(row=0, column=0, columnspan=2, sticky="w")
    ttk.Label(frm, text=tr("Band")).grid(row=1, column=0, sticky="w", pady=8)
    var = tk.StringVar(value=current)
    box = ttk.Combobox(frm, textvariable=var, values=BAND_CHOICES, width=10)
    box.grid(row=1, column=1, sticky="w", pady=8)
    box.focus_set()
    box.select_range(0, "end")

    def ok(_=None):
        v = var.get().strip().upper()
        if v:
            result["value"] = v
        win.destroy()

    btns = ttk.Frame(frm)
    btns.grid(row=2, column=0, columnspan=2, sticky="e")
    ttk.Button(btns, text=tr("Cancel"), command=win.destroy).pack(side="right", padx=4)
    ttk.Button(btns, text="OK", command=ok).pack(side="right", padx=4)
    win.bind("<Return>", ok)
    win.bind("<Escape>", lambda _: win.destroy())
    win.mainloop()
    return result["value"]


def _setup_fonts(win) -> None:
    """日本語のときは Tk の文字を日本語のフォント（Yu Gothic UI）にする。英語はそのまま。"""
    from .i18n import language
    if language() != "ja":
        return
    from tkinter import font
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        try:
            font.nametofont(name, root=win).configure(family="Yu Gothic UI")
        except Exception:       # フォントが無い環境などは Tk の既定のまま
            pass


def _num(s: str, typ):
    try:
        v = float(s)
    except ValueError:
        raise ValueError(f"{tr('Please enter a number')}: {s}") from None
    if typ is int or (typ is float and v.is_integer()):
        return int(v)
    return v


def open_settings(config, track_setting: dict, n_channels: int = 4, preview_announce=None,
                  voices: list[str] | None = None):
    """設定画面を開く。保存されたら {'general': {...}, 'qr_speech': {...}, 'track': {変更した項目}} を返す。
    キャンセルなら None。preview_announce(band, name, key, speech設定, lap, lap_count, total, best) は「試す」ボタンで呼ぶ。"""
    import tkinter as tk
    from tkinter import messagebox, ttk

    result = {"value": None}
    root_win = tk.Tk()
    _setup_fonts(root_win)
    from .version import VERSION
    root_win.title(tr("d-practice-cam {version} Settings", version=VERSION))
    root_win.attributes("-topmost", True)
    nb = ttk.Notebook(root_win)
    nb.pack(fill="both", expand=True, padx=8, pady=8)

    # ---------- 一般 ----------
    g = ttk.Frame(nb, padding=10)
    nb.add(g, text=tr("General"))
    fb = config.firebase
    ar = config.aruco
    lp = config.data.get("laprf") or {}
    # Firebase は隠し機能。firebase.yaml があるときだけルート・鍵の項目を出す
    # （データベースURLは firebase.yaml に直接書く。設定画面では扱わない）
    has_fb = config.has_firebase_file()
    general_fields = [("language", tr("Language of this window"), config.ui_language())]
    if has_fb:
        general_fields.append(("root", tr("Root name (Firebase)"), fb.get("root", "practice")))
    for i in range(n_channels):
        general_fields.append((f"band{i}", tr("CH{n} band", n=i + 1), config.band_for(i)))
    general_fields += [
        ("theme", tr("Color theme (T key)"), (config.data.get("display") or {}).get("theme", "dark")),
        ("ranking_in_main", tr("Show the ranking on the right of the main window (off = separate window)"),
         (config.data.get("display") or {}).get("ranking_in_main", True)),
        ("ranking_page_sec", tr("Ranking page interval when not all pilots fit (s; 0 = top only)"),
         (config.data.get("display") or {}).get("ranking_page_sec", 5)),
        ("list_text_pct", tr("Text size of the lap lists and the rankings (%, 70-150)"),
         (config.data.get("display") or {}).get("list_text_pct", 100)),
        *([("capture_api", tr("Capture API (how the video is read)"),
            "dshow" if str(config.capture.get("api", "mf")).lower() == "dshow" else "mf")]
          if sys.platform.startswith("win") else []),
        ("device_names", tr("Receiver device names (comma separated)"), ", ".join(config.receiver.get("device_names", []))),
        ("quad_enabled", tr("Use an HDMI 4-in-1 receiver (2x2 split, through an HDMI capture)"),
         (config.data.get("quad") or {}).get("enabled", False)),
        ("quad_device", tr("HDMI capture device"), ""),
        ("quad_device_names", tr("HDMI capture device names (comma separated, when Auto)"),
         ", ".join((config.data.get("quad") or {}).get("device_names", []))),
        ("quad_res", tr("HDMI capture resolution (720p: the OSD QR may not be read)"),
         "720" if int((config.data.get("quad") or {}).get("height", 1080) or 1080) == 720 else "1080"),
        ("quad_fps", tr("HDMI capture frame rate"), str(int((config.data.get("quad") or {}).get("fps", 30)))),
        ("marker_type", tr("Marker type"), ar.get("marker_type", "fgm")),
        ("min_size_pct", tr("Minimum ArUco marker size (%)"), ar.get("min_size_pct", 5)),
        ("min_markers", tr("Markers required at once (ArUco)"), ar.get("min_markers", 1)),
        ("fgm_line_step", tr("FGM scan line interval (px)"), ar.get("fgm_line_step", 4)),
        ("fgm_min_lines", tr("FGM lines required for a marker"), ar.get("fgm_min_lines", 3)),
        ("fgm_min_size_pct", tr("Minimum FGM marker size (%)"), ar.get("fgm_min_size_pct", 4)),
        ("fgm_tol", tr("FGM stripe tolerance (modules; smaller = fewer false detections)"), ar.get("fgm_tol", 0.35)),
        ("appear_ms", tr("Wait after marker appears (ms; 0 = none)"), ar.get("appear_ms", 30)),
        ("flicker_ms", tr("Wait after marker is lost (ms)"), ar.get("flicker_ms", 200)),
        ("pilot_timeout_sec", tr("Seconds until the frequency is released (clear; 0 = never)"),
         config.qr.get("pilot_timeout_sec", 60)),
        ("no_video_clear_ms", tr("Clear when video is lost for (ms; 0 = never)"),
         (config.data.get("no_video") or {}).get("clear_ms", 3000)),
        ("laprf_enabled", tr("Send passes with the LapRF protocol (for LiveTime)"), lp.get("enabled", False)),
    ]
    if has_fb:
        general_fields.append(("credentials", tr("Firebase key file path"), fb.get("credentials", "")))
    gvars = {}
    # HDMI 4 in 1 受信器の HDMI キャプチャ: 一覧から選ぶ（デバイスパス = USB ポートで見分ける）。「自動」はデバイス名で探す
    qc = config.data.get("quad") or {}
    qdev = {"name": str(qc.get("device_name") or ""), "path": str(qc.get("device_path") or ""), "devices": []}
    auto_label = tr("Auto (by the device names below)")

    def quad_choices():
        try:
            from .receivers import list_devices
            qdev["devices"] = list_devices()
        except Exception:       # 列挙できない環境（テストなど）
            qdev["devices"] = []
        labels = [auto_label] + [f"{d.index}: {d.name}" for d in qdev["devices"]]
        current = auto_label
        if qdev["name"] or qdev["path"]:
            current = next((f"{d.index}: {d.name}" for d in qdev["devices"]
                            if (qdev["path"] and d.path == qdev["path"]) or
                            (not qdev["path"] and d.name == qdev["name"])), qdev["name"] or qdev["path"])
            if current not in labels:       # つながっていない: 選んだ名前のまま出す
                labels.append(current)
        return labels, current

    for r, (key, label, value) in enumerate(general_fields):
        ttk.Label(g, text=label).grid(row=r, column=0, sticky="w", pady=2)
        v = tk.StringVar(value=str(value))
        if key == "quad_device":
            labels, current = quad_choices()
            v.set(current)
            qf = ttk.Frame(g)
            qf.grid(row=r, column=1, sticky="we", pady=2)
            combo = ttk.Combobox(qf, textvariable=v, values=labels, state="readonly", width=44)
            combo.pack(side="left", fill="x", expand=True)

            def on_quad_pick(_e=None, combo=combo):
                i = combo.current()
                if i <= 0:
                    if combo.get() == auto_label:
                        qdev["name"] = qdev["path"] = ""
                elif i - 1 < len(qdev["devices"]):
                    d = qdev["devices"][i - 1]
                    qdev["name"], qdev["path"] = d.name, d.path

            def on_quad_refresh(v=v, combo=combo):
                labels, current = quad_choices()
                combo.configure(values=labels)
                v.set(current)

            combo.bind("<<ComboboxSelected>>", on_quad_pick)
            ttk.Button(qf, text=tr("Search again"), command=on_quad_refresh).pack(side="left", padx=(6, 0))
        elif key in ("laprf_enabled", "quad_enabled", "ranking_in_main"):
            v = tk.BooleanVar(value=bool(value))
            ttk.Checkbutton(g, variable=v).grid(row=r, column=1, sticky="w", pady=2)
        elif key in ("marker_type", "theme", "language", "quad_fps", "quad_res", "capture_api"):
            # 言語の名前は、その言語で書く（どちらの言語の画面からでも選べるように）
            choices = {"marker_type": (("FpvGateMarker (FGM)", "fgm"), ("ArUco", "aruco")),
                       "theme": ((tr("Dark"), "dark"), (tr("Light (for sunlight)"), "light"), (tr("Cyber"), "cyber")),
                       "language": (("English", "en"), ("日本語", "ja")),
                       "quad_fps": (("30 fps", "30"), ("60 fps", "60")),
                       "quad_res": (("1920x1080 (1080p)", "1080"), ("1280x720 (720p)", "720")),
                       "capture_api": ((tr("Media Foundation (default)"), "mf"),
                                       (tr("DirectShow"), "dshow"))}[key]
            mf = ttk.Frame(g)
            mf.grid(row=r, column=1, sticky="w", pady=2)
            for text, val in choices:
                ttk.Radiobutton(mf, text=text, variable=v, value=val).pack(side="left", padx=(0, 12))
        else:
            ttk.Entry(g, textvariable=v, width=48).grid(row=r, column=1, sticky="we", pady=2)
        gvars[key] = v
    if has_fb:
        ttk.Label(g, text=tr("* Key file changes take effect after a restart"), foreground="#666").grid(
            row=len(general_fields), column=0, columnspan=2, sticky="w", pady=(8, 0))

    # ---------- QR・アナウンス ----------
    from .sound import DEFAULT_TEXT, DEFAULT_TEXT_EN
    q = ttk.Frame(nb, padding=10)
    nb.add(q, text=tr("QR & Announcements"))
    qr, sp = config.qr, config.data.get("speech", {})
    # 文と声は言語ごとに持ち、画面には選んでいる言語の分を出す
    sp_en = sp.get("en") or {}
    lang_values = {
        "ja": {k: str(sp.get(k, DEFAULT_TEXT.get(k, "")) or "") for k in SPEECH_LANG_KEYS},
        "en": {k: str(sp_en.get(k, DEFAULT_TEXT_EN.get(k, "")) or "") for k in SPEECH_LANG_KEYS},
    }
    shown_lang = {"value": "en" if sp.get("language") == "en" else "ja"}
    qvars = {
        "qr_enabled": tk.BooleanVar(value=bool(qr.get("enabled", True))),
        "interval_ms": tk.StringVar(value=str(qr.get("interval_ms", 500))),
        "speech_enabled": tk.BooleanVar(value=bool(sp.get("enabled", True))),
        "language": tk.StringVar(value=shown_lang["value"]),
        "sample_lap": tk.StringVar(value="12.34"),
        "sample": tk.StringVar(value="CHO!"),
    }
    for k in SPEECH_LANG_KEYS:
        qvars[k] = tk.StringVar(value=lang_values[shown_lang["value"]][k])

    def keep_shown_lang():
        """画面の文と声を、いま出している言語の値として控える。"""
        lang_values[shown_lang["value"]] = {k: qvars[k].get().strip() for k in SPEECH_LANG_KEYS}

    def on_language():
        keep_shown_lang()
        shown_lang["value"] = qvars["language"].get()
        for k in SPEECH_LANG_KEYS:
            qvars[k].set(lang_values[shown_lang["value"]][k])

    def speech_values() -> dict:
        """画面の値を config.yaml の speech の形にする。上の階層が日本語、en の下が英語。"""
        keep_shown_lang()
        return {**lang_values["ja"], "language": qvars["language"].get(), "en": dict(lang_values["en"]),
                "readings": dict(readings)}

    r = 0
    ttk.Label(q, text=tr("Read pilot names from QR codes")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Checkbutton(q, variable=qvars["qr_enabled"]).grid(row=r, column=1, sticky="w", pady=2)
    r += 1
    ttk.Label(q, text=tr("QR scan interval (ms)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["interval_ms"], width=10).grid(row=r, column=1, sticky="w", pady=2)
    r += 1
    ttk.Separator(q).grid(row=r, column=0, columnspan=2, sticky="we", pady=8)
    r += 1
    ttk.Label(q, text=tr("Announce pilot names")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Checkbutton(q, variable=qvars["speech_enabled"]).grid(row=r, column=1, sticky="w", pady=2)
    r += 1
    total_cur = bool(track_setting.get(TOTAL_ANNOUNCE, DEFAULT_TRACK_SETTING[TOTAL_ANNOUNCE]))
    total_var = tk.BooleanVar(value=total_cur)
    ttk.Label(q, text=tr("Announce lap count and total (totalLapAnnounce)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Checkbutton(q, variable=total_var).grid(row=r, column=1, sticky="w", pady=2)
    r += 1
    ttk.Label(q, text=tr("Announcement language")).grid(row=r, column=0, sticky="w", pady=2)
    lf = ttk.Frame(q)
    lf.grid(row=r, column=1, sticky="w", pady=2)
    for text, val in ((tr("Japanese"), "ja"), (tr("English"), "en")):
        ttk.Radiobutton(lf, text=text, variable=qvars["language"], value=val, command=on_language) \
            .pack(side="left", padx=(0, 12))
    r += 1
    ttk.Label(q, text=tr("Speech synthesis reads the text below (English always; Japanese when a WAV is missing)"),
              foreground="#666").grid(row=r, column=0, columnspan=2, sticky="w")
    r += 1
    ttk.Label(q, text=tr("QR read ({name} pilot, {band} band)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("Start pass (after the lap sound)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["start_text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("Lap (after the lap sound; {time} lap time)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["lap_text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("Lap count and total ({lap} laps, {total} sec)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["total_text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("New best lap (at the end of the lap)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["best_text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("Clear (frequency released)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Entry(q, textvariable=qvars["clear_text"], width=36).grid(row=r, column=1, sticky="we", pady=2)
    r += 1
    ttk.Label(q, text=tr("Speech voice (empty = a voice for the language)")).grid(row=r, column=0, sticky="w", pady=2)
    ttk.Combobox(q, textvariable=qvars["voice"], values=[""] + list(voices or []), width=34) \
        .grid(row=r, column=1, sticky="we", pady=2)
    r += 1

    def preview(key, best=False):
        cfg = speech_values()
        cfg.update(pilot_dir=sp.get("pilot_dir", ""))   # 画面に無いものは config.yaml の値
        try:
            lap = float(qvars["sample_lap"].get())
        except ValueError:
            lap = 12.34
        if preview_announce:    # ラップは「3周、トータル35秒」まで試す（best なら「ベストラップ更新」も）
            preview_announce("F1", qvars["sample"].get().strip() or "CHO!", key, cfg, lap, 3, 35.0, best)

    ttk.Label(q, text=tr("Test name and time (sec)")).grid(row=r, column=0, sticky="w", pady=2)
    pf = ttk.Frame(q)
    pf.grid(row=r, column=1, sticky="w", pady=2)
    ttk.Entry(pf, textvariable=qvars["sample"], width=16).pack(side="left")
    ttk.Entry(pf, textvariable=qvars["sample_lap"], width=8).pack(side="left", padx=(6, 0))
    r += 1
    bf = ttk.Frame(q)
    bf.grid(row=r, column=1, sticky="w", pady=2)
    for label, key, best in (("Test QR", "text", False), ("Test start", "start_text", False),
                             ("Test lap", "lap_text", False), ("Test best", "lap_text", True),
                             ("Test clear", "clear_text", False)):
        ttk.Button(bf, text=tr(label), command=lambda k=key, b=best: preview(k, b),
                   state="normal" if preview_announce else "disabled").pack(side="left", padx=(0, 6))
    r += 1
    ttk.Label(q, text=tr("* After a QR read (drone restarted), the next pass on that channel is the start. "
                         "A lap sound stops any announcement"),
              foreground="#666").grid(row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))

    # ---------- パイロット名の読み ----------
    # 名前 → 読み。日本語のアナウンスだけで使う（名前.wav を作るときと、日本語の音声合成で名前を読むとき）
    readings = {str(k): str(v) for k, v in (sp.get("readings") or {}).items() if str(v).strip()}
    # sound/pilot にある名前.wav の名前も表に出す（読みが無ければ空欄。選んで読みを付けられる）
    wav_names = pilot_wav_names(config.resolve_path(sp["pilot_dir"]) if sp.get("pilot_dir") else "")
    rd = ttk.Frame(nb, padding=10)
    nb.add(rd, text=tr("Pilot name readings"))
    ttk.Label(rd, justify="left", foreground="#666", text=tr(
        "How to read a pilot name in Japanese announcements (for example CHO! -> ちょー).\n"
        "The name must be exactly as in the QR code. The name WAV is made again with the new reading.\n"
        "Names that already have a WAV in sound\\pilot are listed too. Select one to set its reading.")) \
        .grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
    tree = ttk.Treeview(rd, columns=("name", "reading"), show="headings", height=10, selectmode="browse")
    tree.heading("name", text=tr("Pilot name"))
    tree.heading("reading", text=tr("Reading"))
    tree.column("name", width=180)
    tree.column("reading", width=260)
    tree.grid(row=1, column=0, columnspan=4, sticky="nsew")
    sb = ttk.Scrollbar(rd, orient="vertical", command=tree.yview)
    sb.grid(row=1, column=4, sticky="ns")
    tree.configure(yscrollcommand=sb.set)
    rd_name, rd_reading = tk.StringVar(), tk.StringVar()

    def refresh_readings(select=None):
        tree.delete(*tree.get_children())
        for n in sorted(set(readings) | set(wav_names), key=str.lower):
            tree.insert("", "end", iid=n, values=(n, readings.get(n, "")))
        if select in readings or select in wav_names:
            tree.selection_set(select)
            tree.see(select)

    def on_pick(_=None):
        sel = tree.selection()
        if sel:
            rd_name.set(sel[0])
            rd_reading.set(readings.get(sel[0], ""))

    def set_reading():
        n, v = rd_name.get().strip(), rd_reading.get().strip()
        if not n or not v:
            messagebox.showerror(tr("Input error"), tr("Enter a pilot name and its reading"), parent=root_win)
            return
        readings[n] = v
        refresh_readings(n)

    def remove_reading():
        n = rd_name.get().strip()
        if n in readings:
            del readings[n]
            refresh_readings(n)
            rd_reading.set("")

    def test_reading():
        n, v = rd_name.get().strip(), rd_reading.get().strip()
        if not n or not preview_announce:
            return
        import tempfile
        cfg = speech_values()
        # 日本語で試す。名前.wav は一時フォルダに作る（保存するまで sound/pilot の wav は変えない）
        cfg.update(language="ja", readings={**readings, n: v} if v else dict(readings),
                   pilot_dir=tempfile.mkdtemp(prefix="d-practice-reading-"))
        preview_announce("F1", n, "text", cfg)

    tree.bind("<<TreeviewSelect>>", on_pick)
    ttk.Label(rd, text=tr("Pilot name")).grid(row=2, column=0, sticky="w", pady=(8, 2))
    ttk.Entry(rd, textvariable=rd_name, width=20).grid(row=2, column=1, sticky="w", pady=(8, 2))
    ttk.Label(rd, text=tr("Reading")).grid(row=2, column=2, sticky="w", padx=(12, 0), pady=(8, 2))
    ttk.Entry(rd, textvariable=rd_reading, width=28).grid(row=2, column=3, sticky="we", pady=(8, 2))
    rbf = ttk.Frame(rd)
    rbf.grid(row=3, column=0, columnspan=4, sticky="w", pady=4)
    ttk.Button(rbf, text=tr("Add / change"), command=set_reading).pack(side="left", padx=(0, 6))
    ttk.Button(rbf, text=tr("Delete"), command=remove_reading).pack(side="left", padx=(0, 6))
    ttk.Button(rbf, text=tr("Test"), command=test_reading,
               state="normal" if preview_announce else "disabled").pack(side="left", padx=(0, 6))
    ttk.Label(rd, text=tr("* Changes take effect when you press Save"), foreground="#666") \
        .grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 0))
    refresh_readings()

    # ---------- コース設定 ----------
    t = ttk.Frame(nb, padding=10)
    nb.add(t, text=tr("Course"))
    tvars = {}
    for r, (key, label, typ) in enumerate(TRACK_FIELDS):
        ttk.Label(t, text=tr(label)).grid(row=r, column=0, sticky="w", pady=2)
        cur = track_setting.get(key, DEFAULT_TRACK_SETTING[key])
        if typ is bool:
            v = tk.BooleanVar(value=bool(cur))
            ttk.Checkbutton(t, variable=v).grid(row=r, column=1, sticky="w", pady=2)
        else:
            v = tk.StringVar(value=str(cur))
            ttk.Entry(t, textvariable=v, width=16).grid(row=r, column=1, sticky="w", pady=2)
        tvars[key] = (v, typ, cur)
    ttk.Label(t, text=tr("Saving writes to config.yaml and today's !trackSetting (Firebase)")
              if has_fb else tr("Saving writes to config.yaml"), foreground="#666").grid(row=len(TRACK_FIELDS), column=0, columnspan=2, sticky="w", pady=(8, 0))
    # セクタータイム: スタート・S1・S2・S3 のゲートのマーカー（FGM / ArUco 0〜4）
    sc = config.data.get("sectors") or {}
    row0 = len(TRACK_FIELDS) + 1
    ttk.Separator(t).grid(row=row0, column=0, columnspan=2, sticky="we", pady=(12, 6))
    svars = {"enabled": tk.BooleanVar(value=bool(sc.get("enabled", False)))}
    ttk.Label(t, text=tr("Measure sector times (S1-S4)")).grid(row=row0 + 1, column=0, sticky="w", pady=2)
    ttk.Checkbutton(t, variable=svars["enabled"]).grid(row=row0 + 1, column=1, sticky="w", pady=2)
    gate_labels = [("FGM" if g == "fgm" else f"ArUco {g}", g) for g in GATE_CHOICES]
    default_gates = ["fgm", "1", "2", "3"]
    saved = list(sc.get("gates") or [])[:4]
    cur_gates = saved + default_gates[len(saved):]
    for k, name in enumerate(SECTOR_NAMES):
        ttk.Label(t, text=tr("{gate} gate marker", gate=name)).grid(row=row0 + 2 + k, column=0, sticky="w", pady=2)
        cur = str(cur_gates[k]).lower()
        v = tk.StringVar(value=dict((g, lab) for lab, g in gate_labels).get(cur, "FGM"))
        ttk.Combobox(t, textvariable=v, values=[lab for lab, _ in gate_labels], state="readonly", width=12) \
            .grid(row=row0 + 2 + k, column=1, sticky="w", pady=2)
        svars[k] = v
    ttk.Label(t, text=tr("* When on, laps are counted only at the start gate, and the marker type in General is not used.\n"
                         "  S1 = start to S1, S2 = S1 to S2, S3 = S2 to S3, S4 = S3 to start. Each gate needs a different marker."),
              foreground="#666").grid(row=row0 + 6, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def sector_values() -> dict:
        lab2g = {lab: g for lab, g in gate_labels}
        return {"enabled": bool(svars["enabled"].get()),
                "gates": [lab2g.get(svars[k].get(), "fgm") for k in range(len(SECTOR_NAMES))]}

    # ---------- ランキングのカメラ ----------
    # ランキングのウィンドウの上に出す2台目のカメラ。比較明合成で機体の光の軌跡を残せる（app/rank_camera.py）
    rc = config.data.get("rank_camera") or {}
    c = ttk.Frame(nb, padding=10)
    nb.add(c, text=tr("Ranking camera"))
    cvars = {"enabled": tk.BooleanVar(value=bool(rc.get("enabled", False))),
             "lighten": tk.BooleanVar(value=bool(rc.get("lighten", True))),
             "trail_sec": tk.StringVar(value=str(rc.get("trail_sec", 3.0))),
             "source": tk.StringVar(value="file" if rc.get("source") == "file" else "camera"),
             "video_file": tk.StringVar(value=str(rc.get("video_file", "")))}
    cam = {"devices": [], "name": str(rc.get("device_name", "")), "path": str(rc.get("device_path", ""))}
    ttk.Label(c, text=tr("Show a camera in the ranking window")).grid(row=0, column=0, sticky="w", pady=2)
    ttk.Checkbutton(c, variable=cvars["enabled"]).grid(row=0, column=1, sticky="w", pady=2)
    ttk.Label(c, text=tr("Source")).grid(row=1, column=0, sticky="w", pady=2)
    srcf = ttk.Frame(c)
    srcf.grid(row=1, column=1, sticky="w", pady=2)
    ttk.Radiobutton(srcf, text=tr("Camera (UVC device)"), value="camera", variable=cvars["source"]).pack(side="left")
    ttk.Radiobutton(srcf, text=tr("Video file (mp4 etc.)"), value="file", variable=cvars["source"]).pack(
        side="left", padx=(16, 0))
    ttk.Label(c, text=tr("Camera (UVC device)")).grid(row=2, column=0, sticky="nw", pady=2)
    lf = ttk.Frame(c)
    lf.grid(row=2, column=1, sticky="we", pady=2)
    cam_list = tk.Listbox(lf, height=7, width=60, exportselection=False, activestyle="none")
    cam_list.pack(side="left", fill="both", expand=True)
    sb = ttk.Scrollbar(lf, orient="vertical", command=cam_list.yview)
    sb.pack(side="left", fill="y")
    cam_list.configure(yscrollcommand=sb.set)
    cam_sel = ttk.Label(c, foreground="#666")
    cam_sel.grid(row=3, column=1, sticky="w")

    def show_selected():
        cam_sel.configure(text=tr("Selected: {name}", name=cam["name"]) if cam["name"] else tr("Not selected"))

    def refresh_cameras():
        """つないでいる映像デバイスを並べる。受信器・HDMI キャプチャに使うものには印を付ける。"""
        try:
            from .receivers import find_receivers, list_devices
            devices = list_devices()
            used = find_receivers(config.receiver.get("device_names", []), int(config.receiver.get("max_count", 4)),
                                  devices, verbose=False)
            if (config.data.get("quad") or {}).get("enabled"):
                used = find_receivers((config.data.get("quad") or {}).get("device_names", []), 1, devices,
                                      verbose=False)
        except Exception:       # 列挙できない環境（テストなど）
            devices, used = [], []
        cam["devices"] = devices
        cam_list.delete(0, "end")
        for d in devices:
            mark = ""
            if any((u.index, u.path) == (d.index, d.path) for u in used):
                mark = "   " + tr("(used as a receiver now)")
            cam_list.insert("end", f"{d.index}: {d.name}{mark}")
            if (cam["path"] and d.path == cam["path"]) or (not cam["path"] and cam["name"] and d.name == cam["name"]):
                cam_list.selection_set("end")
                cam_list.see("end")
        if not devices:
            cam_list.insert("end", tr("No video device found"))
        show_selected()

    def on_pick(_event=None):
        sel = cam_list.curselection()
        if sel and sel[0] < len(cam["devices"]):
            d = cam["devices"][sel[0]]
            cam["name"], cam["path"] = d.name, d.path
            show_selected()

    cam_list.bind("<<ListboxSelect>>", on_pick)
    ttk.Button(c, text=tr("Search again"), command=refresh_cameras).grid(row=4, column=1, sticky="w", pady=(2, 6))

    def browse_video():
        import os
        from tkinter import filedialog
        cur = cvars["video_file"].get().strip()
        path = filedialog.askopenfilename(
            parent=root_win, title=tr("Video file (mp4 etc.)"),
            initialdir=os.path.dirname(cur) if cur else None,
            filetypes=[(tr("Video files"), "*.mp4 *.mov *.avi *.mkv *.m4v *.wmv"), (tr("All files"), "*.*")])
        if path:
            cvars["video_file"].set(os.path.normpath(path))
            cvars["source"].set("file")

    ttk.Label(c, text=tr("Video file (mp4 etc.)")).grid(row=5, column=0, sticky="w", pady=2)
    vf = ttk.Frame(c)
    vf.grid(row=5, column=1, sticky="we", pady=2)
    ttk.Entry(vf, textvariable=cvars["video_file"], width=52).pack(side="left", fill="x", expand=True)
    ttk.Button(vf, text=tr("Browse..."), command=browse_video).pack(side="left", padx=(4, 0))
    ttk.Label(c, text=tr("Lighten composite (keep the light trails of the drones)")).grid(
        row=6, column=0, sticky="w", pady=(8, 2))
    ttk.Checkbutton(c, variable=cvars["lighten"]).grid(row=6, column=1, sticky="w", pady=(8, 2))
    ttk.Label(c, text=tr("Seconds until a trail fades (0 = until the C key)")).grid(row=7, column=0, sticky="w", pady=2)
    ttk.Entry(c, textvariable=cvars["trail_sec"], width=16).grid(row=7, column=1, sticky="w", pady=2)
    ttk.Label(c, text=tr("* The camera you pick is not used as a receiver (it is told apart by its USB port)."),
              foreground="#666").grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 0))
    ttk.Label(c, text=tr("* A video file plays over and over from the start."),
              foreground="#666").grid(row=9, column=0, columnspan=2, sticky="w")
    refresh_cameras()

    def rank_camera_values():
        return {"enabled": bool(cvars["enabled"].get()),
                "device_name": cam["name"],
                "device_path": cam["path"],
                "lighten": bool(cvars["lighten"].get()),
                "trail_sec": _num(cvars["trail_sec"].get(), float),
                "source": cvars["source"].get(),
                "video_file": cvars["video_file"].get().strip()}

    # ---------- 保存 / キャンセル ----------
    def on_save():
        try:
            root = gvars["root"].get().strip() if has_fb else fb.get("root", "practice")
            err = validate_root(root) if has_fb else None
            if err:
                raise ValueError(tr(err))
            general = {
                "root": root,
                "bands": [gvars[f"band{i}"].get().strip() or f"CH{i + 1}" for i in range(n_channels)],
                "device_names": [s.strip() for s in gvars["device_names"].get().split(",") if s.strip()],
                "quad_enabled": bool(gvars["quad_enabled"].get()),
                "quad_device_names": [s.strip() for s in gvars["quad_device_names"].get().split(",") if s.strip()],
                "quad_device_name": qdev["name"],
                "quad_device_path": qdev["path"],
                "quad_fps": 60 if gvars["quad_fps"].get() == "60" else 30,
                "quad_height": 720 if gvars["quad_res"].get() == "720" else 1080,
                "list_text_pct": _num(gvars["list_text_pct"].get(), float),
                "marker_type": gvars["marker_type"].get().strip().lower(),
                "min_size_pct": _num(gvars["min_size_pct"].get(), float),
                "min_markers": int(_num(gvars["min_markers"].get(), int)),
                "fgm_line_step": int(_num(gvars["fgm_line_step"].get(), int)),
                "fgm_min_lines": int(_num(gvars["fgm_min_lines"].get(), int)),
                "fgm_min_size_pct": _num(gvars["fgm_min_size_pct"].get(), float),
                "fgm_tol": _num(gvars["fgm_tol"].get(), float),
                "appear_ms": _num(gvars["appear_ms"].get(), float),
                "flicker_ms": _num(gvars["flicker_ms"].get(), float),
                "credentials": gvars["credentials"].get().strip() if has_fb else fb.get("credentials", ""),
                "no_video_clear_ms": _num(gvars["no_video_clear_ms"].get(), float),
                "laprf_enabled": bool(gvars["laprf_enabled"].get()),
                "theme": gvars["theme"].get() if gvars["theme"].get() in ("light", "cyber") else "dark",
                "language": "ja" if gvars["language"].get() == "ja" else "en",
                "rank_camera": rank_camera_values(),
                "ranking_in_main": bool(gvars["ranking_in_main"].get()),
                "ranking_page_sec": _num(gvars["ranking_page_sec"].get(), float),
            }
            import os
            rcv = general["rank_camera"]
            if rcv["enabled"] and rcv["source"] == "file":
                if not rcv["video_file"]:
                    raise ValueError(tr("Choose the video file for the ranking window"))
                if not os.path.isfile(rcv["video_file"]):
                    raise ValueError(tr("Video file not found: {path}", path=rcv["video_file"]))
            elif rcv["enabled"] and not rcv["device_name"]:
                raise ValueError(tr("Choose the camera for the ranking window"))
            if "capture_api" in gvars:
                general["capture_api"] = "dshow" if gvars["capture_api"].get() == "dshow" else "mf"
            if not 70 <= general["list_text_pct"] <= 150:
                raise ValueError(tr("Text size must be from 70 to 150 %"))
            if general["ranking_page_sec"] < 0:
                raise ValueError(tr("Ranking page interval must be 0 or more"))
            if general["rank_camera"]["trail_sec"] < 0:
                raise ValueError(tr("Seconds until a trail fades must be 0 or more"))
            if not general["device_names"]:
                raise ValueError(tr("Enter at least one receiver device name"))
            picked = general["quad_device_name"] or general["quad_device_path"]
            if general["quad_enabled"] and not picked and not general["quad_device_names"]:
                raise ValueError(tr("Enter at least one HDMI capture device name"))
            if general["marker_type"] not in ("aruco", "fgm"):
                raise ValueError(tr("Marker type must be aruco or fgm"))
            if general["fgm_line_step"] < 1 or general["fgm_min_lines"] < 1:
                raise ValueError(tr("FGM line interval and line count must be 1 or more"))
            if general["fgm_tol"] < 0:
                raise ValueError(tr("FGM stripe tolerance must be 0 or more"))
            if general["appear_ms"] < 0:
                raise ValueError(tr("Wait after marker appears must be 0 or more"))
            if general["no_video_clear_ms"] < 0:
                raise ValueError(tr("Clear when video is lost must be 0 or more"))
            qr_speech = {
                "qr": {
                    "enabled": bool(qvars["qr_enabled"].get()),
                    "interval_ms": int(_num(qvars["interval_ms"].get(), int)),
                    "pilot_timeout_sec": _num(gvars["pilot_timeout_sec"].get(), float),    # 「General」タブにある
                },
                "speech": {"enabled": bool(qvars["speech_enabled"].get()), **speech_values()},
            }
            if qr_speech["qr"]["interval_ms"] < 50:
                raise ValueError(tr("QR scan interval must be 50 ms or more"))
            if qr_speech["qr"]["pilot_timeout_sec"] < 0:
                raise ValueError(tr("Seconds until the frequency is released must be 0 or more"))
            for values in lang_values.values():
                for key in SPEECH_TEXT_KEYS:
                    if not values[key]:
                        raise ValueError(tr("An announcement text is empty"))
                    try:
                        values[key].format(name="x", band="x", time="x", lap="x", total="x")
                    except (KeyError, IndexError, ValueError):
                        raise ValueError(tr("Announcement texts can only use {name} {band} {time} {lap} {total}"))
            changes = {}
            for key, (v, typ, cur) in tvars.items():
                new = bool(v.get()) if typ is bool else _num(v.get(), typ)
                if new != cur:
                    changes[key] = new
            if bool(total_var.get()) != total_cur:
                changes[TOTAL_ANNOUNCE] = bool(total_var.get())
            sectors = sector_values()
            if sectors["enabled"] and len(set(sectors["gates"])) != len(sectors["gates"]):
                raise ValueError(tr("Use a different marker for each sector gate"))
        except ValueError as e:
            messagebox.showerror(tr("Input error"), f"{tr('Please check the values.')}\n{e}", parent=root_win)
            return
        result["value"] = {"general": general, "qr_speech": qr_speech, "track": changes, "sectors": sectors}
        root_win.destroy()

    btns = ttk.Frame(root_win, padding=(8, 0, 8, 8))
    btns.pack(fill="x")
    ttk.Button(btns, text=tr("Cancel"), command=root_win.destroy).pack(side="right", padx=4)
    ttk.Button(btns, text=tr("Save"), command=on_save).pack(side="right", padx=4)
    root_win.protocol("WM_DELETE_WINDOW", root_win.destroy)
    root_win.mainloop()
    return result["value"]


def apply_general(config, general: dict) -> dict:
    """設定画面の「General」を config に反映する。変わった区分を返す。"""
    changed = {"root": False, "receivers": False, "aruco": False, "restart": False, "laprf": False}
    fb, ar, rx = config.firebase, config.aruco, config.receiver
    lp = config.data.setdefault("laprf", {})
    if lp.get("enabled") != general["laprf_enabled"]:
        lp["enabled"] = general["laprf_enabled"]
        changed["laprf"] = True
    if "ranking_in_main" in general and \
            bool((config.data.get("display") or {}).get("ranking_in_main", True)) != general["ranking_in_main"]:
        config.data.setdefault("display", {})["ranking_in_main"] = general["ranking_in_main"]
        changed["layout"] = True    # ランキングの出し方。ウィンドウの大きさを合わせる
    if "ranking_page_sec" in general:     # 描くときに読むので、開き直しなどは要らない
        config.data.setdefault("display", {})["ranking_page_sec"] = general["ranking_page_sec"]
    if "list_text_pct" in general:  # 描くときに読むので、開き直しなどは要らない
        config.data.setdefault("display", {})["list_text_pct"] = general["list_text_pct"]
    if "capture_api" in general and             str(config.data.setdefault("capture", {}).get("api", "mf")).lower() != general["capture_api"]:
        config.data["capture"]["api"] = general["capture_api"]     # 受信器もランキングのカメラも開き直す
        changed["receivers"] = True
        changed["rank_camera"] = True
    if "theme" in general:          # 配色は描くときに読むので、開き直しなどは要らない
        config.data.setdefault("display", {})["theme"] = general["theme"]
    if "language" in general:       # Tk の画面の言語。次に開いた画面から
        config.data.setdefault("display", {})["language"] = general["language"]
        from .i18n import set_language
        set_language(general["language"])
    nv = config.data.setdefault("no_video", {})
    if nv.get("clear_ms") != general["no_video_clear_ms"]:
        nv["clear_ms"] = general["no_video_clear_ms"]
        changed["aruco"] = True     # 受信器を開き直すと反映する
    if fb.get("root") != general["root"]:
        fb["root"] = general["root"]
        changed["root"] = True
    if fb.get("credentials") != general["credentials"]:
        fb["credentials"] = general["credentials"]
        changed["restart"] = True
    bands = general["bands"]
    old_bands = [config.band_for(i) for i in range(len(bands))]
    if bands != old_bands or rx.get("device_names") != general["device_names"]:
        config.data["channels"] = [{"band": b} for b in bands]
        rx["device_names"] = general["device_names"]
        changed["receivers"] = True
    quad = config.data.setdefault("quad", {})
    for key, new in (("enabled", general.get("quad_enabled")), ("device_names", general.get("quad_device_names")),
                     ("device_name", general.get("quad_device_name")), ("device_path", general.get("quad_device_path")),
                     ("fps", general.get("quad_fps")), ("height", general.get("quad_height")),
                     ("width", {720: 1280, 1080: 1920}.get(general.get("quad_height")))):
        if new is not None and quad.get(key) != new:     # HDMI 4 in 1 受信器。変わったら受信器を探し直す
            quad[key] = new
            changed["receivers"] = True
    cam = config.data.setdefault("rank_camera", {})
    for key, new in (general.get("rank_camera") or {}).items():
        if cam.get(key) != new:         # ランキングのカメラ。開き直す。使うデバイスが変われば受信器も探し直す
            cam[key] = new
            changed["rank_camera"] = True
            if key in ("enabled", "device_name", "device_path", "source"):
                changed["rank_camera_device"] = True
    for k in ("marker_type", "min_size_pct", "min_markers", "fgm_line_step", "fgm_min_lines",
              "fgm_min_size_pct", "fgm_tol", "appear_ms", "flicker_ms"):
        if ar.get(k) != general[k]:
            ar[k] = general[k]
            changed["aruco"] = True
    return changed


def pilot_wav_names(pilot_dir: str) -> list:
    """pilot_dir にある名前.wav の名前（読みの表に出す）。作りかけの .tmp.wav は除く。"""
    import os
    if not pilot_dir or not os.path.isdir(pilot_dir):
        return []
    return sorted((fn[:-4] for fn in os.listdir(pilot_dir)
                   if fn.lower().endswith(".wav") and not fn.lower().endswith(".tmp.wav")), key=str.lower)


def apply_sectors(config, sectors: dict | None) -> bool:
    """コースの設定のセクタータイムを config に反映する。変わったら True（受信器を開き直すと反映する）。"""
    if not sectors:
        return False
    cur = config.data.setdefault("sectors", {})
    new = {"enabled": bool(sectors.get("enabled")), "gates": [str(g) for g in sectors.get("gates") or []]}
    if {"enabled": bool(cur.get("enabled")), "gates": [str(g) for g in cur.get("gates") or []]} == new:
        return False
    cur.update(new)
    return True


def apply_qr_speech(config, qr_speech: dict) -> bool:
    """設定画面の「QR & Announcements」と「Pilot name readings」を config に反映する。
    読みを足した・変えた・消した名前の名前.wav（speech.pilot_dir）は消し、次のアナウンスで新しい読みで作り直す。
    QR の設定が変わったら True（受信器を開き直す）。"""
    import os
    from .sound import name_ok
    qr_changed = config.qr != {**config.qr, **qr_speech["qr"]}
    config.qr.update(qr_speech["qr"])
    sp = config.data.setdefault("speech", {})
    old = dict(sp.get("readings") or {})
    sp.update(qr_speech["speech"])
    new = sp.get("readings") or {}
    pilot_dir = config.resolve_path(sp["pilot_dir"]) if sp.get("pilot_dir") else ""
    for name in set(old) | set(new):
        if old.get(name) != new.get(name) and pilot_dir and name_ok(name):
            path = os.path.join(pilot_dir, f"{name}.wav")
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError:
                continue            # 使用中など。古い読みのまま鳴る
    return qr_changed
