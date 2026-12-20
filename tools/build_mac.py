"""Mac 用の .app を作る（PyInstaller。Mac の上で動かす。GitHub Actions の .github/workflows/mac.yml でも使う）。

    pip install pyinstaller
    python tools/build_mac.py            # Firebase なし
    python tools/build_mac.py --firebase # Firebase あり

dist/mac/d-practice-cam.app と、配る zip（dist/mac/d-practice-cam_mac_YYYYMMDD.zip）ができる。
zip には .app と THIRD_PARTY_LICENSES/（同梱したソフトウェアのライセンス文）を入れる。

.app は中を書き換えないので、設定（config.yaml）・ログ・ラップ・pilot.yaml は書類フォルダの d-practice-cam/ に置く
（main.data_dir）。初めて起動したときに、.app の中の効果音・README などをそこへコピーする（main.MAC_SEED）。
PC ごとの設定（config.yaml・firebase.yaml・pilot.yaml）・鍵・日本語音声（sound/voice）・VOICEVOX CORE は入れない
（Mac のアナウンスと名前の読み上げは say コマンド）。
カメラを使うので Info.plist に NSCameraUsageDescription を書く（無いと macOS がカメラを使わせない）。
書き換えたら ad-hoc 署名をし直す（Apple Silicon は署名の無いアプリを起動しない）。
配るときに Apple の公証はしていないので、初めて開くときは右クリック →「開く」が要る。
"""
from __future__ import annotations

import argparse
import datetime
import glob
import os
import plistlib
import shutil
import subprocess
import sys

import PyInstaller.__main__

import fgm

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_exe as bx      # noqa: E402  ライセンス文を集める処理などを使う

ROOT = bx.ROOT
NAME = bx.NAME
DIST = os.path.join(ROOT, "dist", "mac")
WORK = os.path.join(ROOT, "build", "mac")
VERSION = f"{datetime.date.today():%Y%m%d}"
BUNDLE_ID = "io.github.d-practice-cam"
CAMERA_USAGE = "Reads the FPV receivers and the course camera (video capture devices) to time laps."
# .app に入れるもの（初めて起動したときに書類フォルダへコピーする。main.MAC_SEED と合わせる）
DATA = [(os.path.join("sound", fn), "sound") for fn in bx.PUBLIC_SOUNDS] + [
    ("README.md", "."), ("README_jp.md", "."), ("LICENSE", "."), ("pilot.example.yaml", "."), ("fonts", "fonts"),
    (os.path.join("docs", "images"), os.path.join("docs", "images")),
]
MAC_TOP_PACKAGES = ["opencv-contrib-python", "numpy", "PyYAML", "firebase-admin", "cv2-enumerate-cameras",
                    "pyobjc-framework-AVFoundation", "Pillow", "fpv-gate-marker"]
LICENSE_README = """d-practice-cam（Mac 版）に同梱しているソフトウェアのライセンス
=========================================================

この .app には、次のソフトウェアが含まれています。各フォルダにライセンス文があります。

{table}

補足
----
- Python 本体（Python Software Foundation License）: python/LICENSE.txt。Tcl/Tk: python/tcl-tk-license.terms（あれば）
- OpenCV（Apache License 2.0）に付属の FFmpeg は LGPL 2.1 です。FFmpeg の表記とソースの入手先は
  opencv-contrib-python/LICENSE-3RD-PARTY.txt を見てください（FFmpeg のソース: https://ffmpeg.org/ ）。
- PyInstaller の起動部分は GPL ですが、例外条項により、PyInstaller で作ったアプリは自由なライセンスで配れます
  （pyinstaller/COPYING.txt の「Bootloader Exception」）。
- 効果音（sound/lap.wav・bestlap.wav・errorlap.wav・boot.wav・sector.wav）は、このアプリのために tools/make_sounds.py で作った音です。
- 同梱のフォント（cyber の配色で使う。.app の中）は SIL Open Font License 1.1 です: Orbitron（fonts/Orbitron-OFL.txt）、DSEG7（fonts/DSEG-LICENSE.txt）。
"""


def write_licenses(dest: str, firebase: bool) -> None:
    """同梱したパッケージのライセンス文を dest に集める（build_exe と同じ集め方。Python 本体の場所だけ Mac に合わせる）。"""
    old = bx.TOP_PACKAGES
    bx.TOP_PACKAGES = MAC_TOP_PACKAGES
    try:
        dists = bx.collect_distributions(firebase)
    finally:
        bx.TOP_PACKAGES = old
    os.makedirs(dest, exist_ok=True)
    rows = []
    for d in dists:
        name, ver = d.metadata["Name"], d.version
        files = [f for f in d.files or [] if bx._LICENSE_FILE.search(str(f).replace("\\", "/"))]
        sub = os.path.join(dest, name)
        for f in files:
            src = d.locate_file(f)
            if os.path.isfile(src):
                os.makedirs(sub, exist_ok=True)
                shutil.copy2(src, os.path.join(sub, os.path.basename(str(f))))
        rows.append(f"  {name:32s} {ver:12s} {bx.license_name(d)}")
    py = os.path.join(dest, "python")
    os.makedirs(py, exist_ok=True)
    for cand in [os.path.join(sys.base_prefix, "LICENSE.txt")] + \
            glob.glob(os.path.join(sys.base_prefix, "lib", "python3*", "LICENSE.txt")):
        if os.path.isfile(cand):
            shutil.copy2(cand, os.path.join(py, "LICENSE.txt"))
            break
    for lic in glob.glob(os.path.join(sys.base_prefix, "lib", "tcl*", "license.terms"))[:1]:
        shutil.copy2(lic, os.path.join(py, "tcl-tk-license.terms"))
    rows.insert(0, f"  {'Python':32s} {sys.version.split()[0]:12s} PSF License")
    with open(os.path.join(dest, "README.txt"), "w", encoding="utf-8") as f:
        f.write(LICENSE_README.format(table="\n".join(rows)))


def fix_plist(app: str) -> None:
    """カメラの利用目的などを Info.plist に書いて、ad-hoc 署名をし直す。"""
    path = os.path.join(app, "Contents", "Info.plist")
    with open(path, "rb") as f:
        info = plistlib.load(f)
    info.update({
        "NSCameraUsageDescription": CAMERA_USAGE,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
    })
    with open(path, "wb") as f:
        plistlib.dump(info, f)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)


def build(firebase: bool) -> str:
    if sys.platform != "darwin":
        sys.exit("Mac 版は Mac の上で作ってください（GitHub Actions の macOS でも作れます）")
    with open(bx.BUILD_VERSION_PY, "w", encoding="utf-8") as f:
        f.write(f'# tools/build_mac.py が .app を作るときだけ書く（Git の管理外）\nVERSION = "{VERSION}"\n'
                f"FIREBASE = {firebase}\n")
    try:
        args = [
            os.path.join(ROOT, "main.py"),
            "--name", NAME,
            "--onedir",
            "--windowed",                   # .app を作る
            "--osx-bundle-identifier", BUNDLE_ID,
            "--noconfirm",
            "--clean",
            "--distpath", DIST,
            "--workpath", WORK,
            "--specpath", WORK,
            "--collect-submodules", "cv2_enumerate_cameras",
            "--hidden-import", "AVFoundation",
            "--hidden-import", "app._build_version",
            "--paths", os.path.dirname(os.path.dirname(os.path.abspath(fgm.__file__))),
            "--hidden-import", "fgm",
            "--exclude-module", "voicevox_core",
            "--exclude-module", "comtypes",
        ]
        for src, dest in DATA:
            args += ["--add-data", f"{os.path.join(ROOT, src)}{os.pathsep}{dest}"]
        if not firebase:
            args += ["--exclude-module", "firebase_admin", "--exclude-module", "app.firebase_sync"]
        PyInstaller.__main__.run(args)
    finally:
        os.remove(bx.BUILD_VERSION_PY)
    app = os.path.join(DIST, f"{NAME}.app")
    fix_plist(app)
    # 配る zip（.app のシンボリックリンクと実行権を保つため ditto で作る）
    stage = os.path.join(WORK, "zip_stage")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    shutil.copytree(app, os.path.join(stage, f"{NAME}.app"), symlinks=True)
    write_licenses(os.path.join(stage, "THIRD_PARTY_LICENSES"), firebase)
    for fn in os.listdir(stage):        # 配ってはいけないものが入っていないか
        if fn.lower() in ("config.yaml", "firebase.yaml", "pilot.yaml") or fn.lower().startswith("serviceaccount"):
            sys.exit(f"配ってはいけないファイルがあります: {fn}")
    for top, _, files in os.walk(stage):
        for fn in files:
            if fn.lower() == "pilot.yaml" or fn.lower().startswith("serviceaccount"):
                sys.exit(f"配ってはいけないファイルがあります: {os.path.join(top, fn)}")
    zip_path = os.path.join(DIST, f"{NAME}_mac{'_firebase' if firebase else ''}_{VERSION}.zip")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", stage, zip_path], check=True)
    print("完成:", app)
    print("zip:", zip_path)
    return app


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--firebase", action="store_true", help="Firebase に送れる版を作る")
    build(p.parse_args().firebase)


if __name__ == "__main__":
    main()
