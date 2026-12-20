"""Mac で画面まわりが落ちないかを確かめる（GitHub Actions の .github/workflows/mac.yml で使う）。

    python tools/mac_smoke.py            # OpenCV の画面と Tk の設定画面、ソースから起動
    python tools/mac_smoke.py --app      # できた .app（dist/mac/d-practice-cam.app）も起動

Mac では OpenCV の画面（HighGUI）と Tk がどちらも Cocoa を使うので、同じプロセスで両方を出して落ちないかを見る。
起動は、テスト用の動画（--video）で 12 秒動かして、落ちていないこととログにエラーが無いことを見る。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RUN_SEC = 12


def make_video(path: str) -> None:
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 30, (640, 480))
    for i in range(90):
        img = np.full((480, 640, 3), 60 + i, np.uint8)
        cv2.putText(img, f"{i}", (50, 200), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 5)
        vw.write(img)
    vw.release()


def check_highgui_and_tk(tmp: str) -> None:
    """映像の画面を出したまま、本物の設定画面（Tk）を開いて閉じる。"""
    import tkinter as tk
    from app.config import Config
    from app import settings_dialog as sd
    orig = tk.Tk.mainloop

    def auto_close(self, n=0):
        self.after(800, self.destroy)
        orig(self, n)

    sd.prepare_tk_before_opencv()       # アプリの起動（main.run_app）と同じ順にする
    tk.Tk.mainloop = auto_close
    cfg = Config(os.path.join(tmp, "config.yaml")).load()
    img = np.full((360, 640, 3), 80, np.uint8)
    for k in range(3):
        cv2.imshow("smoke", img)
        cv2.waitKey(200)
        res = sd.open_settings(cfg, {}, 4)
        print(f"settings dialog {k + 1}: closed ({'saved' if res else 'cancelled'})")
        cv2.imshow("smoke", img)
        cv2.waitKey(200)
    cv2.destroyAllWindows()
    tk.Tk.mainloop = orig
    print("OK: OpenCV window + Tk settings dialog")


def run_for(cmd: list[str], log_path: str, label: str) -> None:
    """cmd を RUN_SEC 秒動かして、落ちていないこととログにエラーが無いことを見る。"""
    print("run:", " ".join(cmd))
    proc = subprocess.Popen(cmd)
    time.sleep(RUN_SEC)
    alive = proc.poll() is None
    if alive:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
    text = open(log_path, encoding="utf-8", errors="replace").read() if os.path.exists(log_path) else ""
    print(f"--- {label} log ---\n{text[-3000:]}\n---")
    if not alive:
        sys.exit(f"NG: {label} exited by itself (code {proc.returncode})")
    if "Exited with an error" in text or "Traceback" in text:
        sys.exit(f"NG: {label} logged an error")
    if "LAP" not in text and "CH1" not in text:
        sys.exit(f"NG: {label} did not start the channel")
    print(f"OK: {label} ran for {RUN_SEC} s")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--app", action="store_true", help="dist/mac/d-practice-cam.app も起動する")
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        video = os.path.join(tmp, "smoke.avi")
        make_video(video)
        check_highgui_and_tk(tmp)
        # ソースから（ログは main.py の隣に書く）
        log = os.path.join(ROOT, "d-practice-cam.log")
        if os.path.exists(log):
            os.remove(log)
        run_for([sys.executable, os.path.join(ROOT, "main.py"), "--config", os.path.join(tmp, "config.yaml"),
                 "--video", video], log, "source")
        if args.app:
            exe = os.path.join(ROOT, "dist", "mac", "d-practice-cam.app", "Contents", "MacOS", "d-practice-cam")
            data = os.path.join(os.path.expanduser("~"), "Documents", "d-practice-cam")
            log = os.path.join(data, "d-practice-cam.log")
            if os.path.exists(log):
                os.remove(log)
            run_for([exe, "--video", video], log, ".app")
            for fn in ("config.yaml", os.path.join("sound", "lap.wav"), "pilot.example.yaml"):
                if not os.path.exists(os.path.join(data, fn)):
                    sys.exit(f"NG: {fn} was not created in {data}")
            print("OK: data folder", sorted(os.listdir(data)))


if __name__ == "__main__":
    main()
