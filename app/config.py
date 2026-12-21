"""config.yaml と firebase.yaml の読み込みと保存。

Firebase の設定（firebase: の部分）だけは config.yaml と同じフォルダの firebase.yaml に分けて保存する。
どちらも PC ごとのファイルで Git の管理外（ひな形は *.example.yaml）。
"""
from __future__ import annotations

import copy
import os
import re

import yaml

# lap2firebase.py が !trackSetting を初期化するときの値と同じ
DEFAULT_TRACK_SETTING = {
    "minLap": 10,
    "betterLap": 1.07,
    "lapMeterMax": 28,
    "lapMeterPass1": 15,
    "lapMeterPass2": 20,
    "sessionLaps1": 4,
    "sessionTime1": 90,
    "sessionTime2": 0,
    "totalLapAnnounce": True,
}

DEFAULT_CONFIG = {
    "receiver": {
        # 受信器として採用するデバイス名（部分一致、大文字小文字は区別しない、複数可）
        "device_names": ["USB2.0 PC CAMERA", "USB Video"],
        "max_count": 4,
        "auto_scan_sec": 3,    # 待機中に受信器の抜き差しを確認する間隔（秒）。0 で無効
    },
    # HDMI の 4 in 1 受信器（4 ch を 2×2 に並べた映像を HDMI キャプチャで取り込む）。enabled なら USB 受信器の代わりに使う
    "quad": {
        "enabled": False,
        # HDMI キャプチャのデバイス名（部分一致、複数可）。最初に見つかった1台を使う
        "device_names": ["USB Video", "USB3.0 Video", "HDMI", "Capture"],
        # 設定画面の一覧で選んだ HDMI キャプチャ。どちらも空なら device_names で探す
        "device_name": "",     # デバイス名（部分一致）。device_path が見つからないときに使う
        "device_path": "",     # デバイスパス（つないでいる USB ポート）
        # 取り込みの解像度（4 分割の1つが 960×540 になる）。720p だと1画面が 640×360 で、OSD の QR が読めない
        "width": 1920,
        "height": 1080,
        "fps": 30,             # 30 か 60（設定画面・--fps で切り替え）。60 が出ないキャプチャは出せる fps になる
        "fourcc": "MJPG",      # HDMI キャプチャは MJPG でないと 720p 以上で fps が出ないことが多い。空なら指定しない
        # ch1〜ch4 の切り出し位置（映像の幅・高さに対する割合 [x, y, w, h]）。既定は左上・右上・左下・右下の等分
        "tiles": [[0.0, 0.0, 0.5, 0.5], [0.5, 0.0, 0.5, 0.5], [0.0, 0.5, 0.5, 0.5], [0.5, 0.5, 0.5, 0.5]],
    },
    # ランキングのウィンドウに出す2台目のカメラ（コース全体を映す UVC カメラ）。設定画面の「ランキングのカメラ」タブ
    "rank_camera": {
        "enabled": False,
        "device_name": "",     # デバイス名（部分一致）。device_path が見つからないときに使う
        "device_path": "",     # デバイスパス（つないでいる USB ポート）。設定画面で選ぶと入る
        "source": "camera",    # camera（UVC デバイス）/ file（動画ファイルを繰り返し流す）
        "video_file": "",      # source が file のときの動画ファイル（mp4 など）
        "lighten": True,       # 比較明合成（機体の光の軌跡を残す）
        "trail_sec": 3.0,      # 残像が消えるまでの秒数。0 なら消えない（C キーで消す）
        "width": 1280,
        "height": 720,
        "fps": 30,
        "fourcc": "MJPG",      # 空なら指定しない
    },
    # 受信器ごとのバンド（キー: 受信器のデバイスパス = つないでいるUSBポート）。画面から変更すると保存される
    "receiver_bands": {},
    # 上に無い受信器は、ch番号順にこのバンドを使う
    "channels": [
        {"band": "E2"},
        {"band": "E1"},
        {"band": "F3"},
        {"band": "F5"},
    ],
    # api: Windows で UVC 機器（受信器・HDMI キャプチャ・ランキングのカメラ）を読む方式。
    #   mf（Media Foundation、既定）/ dshow（DirectShow）。Media Foundation に出てこない機器（仮想カメラなど）は DirectShow
    "capture": {"width": 640, "height": 480, "fps": 30, "api": "mf"},
    # メイン画面の描画（取り込み・ArUco 検出は間引かない）
    "display": {
        "fps": 30,             # ふだんの描画の上限
        "low_fps": 10,         # どれかの ch の取り込み FPS が fps_threshold を下回ったら、この fps に間引く
        "fps_threshold": 28,
        "theme": "dark",       # 配色。dark（濃い地）/ light（白い地、日光の下で見やすい）/ cyber（発光）。T キーで切り替え
        "ranking_in_main": True,   # ランキングをメイン画面の右の列に出す（1920×1080 向け）。false なら別ウィンドウ
        "ranking_page_sec": 5,    # ランキングの表に入りきらないとき、この秒数ごとに次の人たちを出す。0 なら上から入るだけ
        "list_text_pct": 100,  # タイムの一覧とランキングの文字の大きさ（%、70〜150）。映像の上の文字は変わらない
        "language": "en",      # 設定画面など Tk の画面の言語。en / ja（メイン画面とログは英語のまま）
    },
    "aruco": {
        "marker_type": "fgm",    # fgm（FpvGateMarker。左右2枚、円形ゲートの輪も）/ aruco（ArUco、TinyViewPlus と共通）
        "dictionary": "DICT_4X4_50",
        "min_size_pct": 5,     # ArUco: マーカー一辺の最小サイズ（フレーム高さに対する%）
        "min_markers": 1,      # 同一フレームでこの個数以上見えたときだけ有効（ArUco のみ）
        "fgm_line_step": 4,    # FGM: 何画素おきの横線で探すか
        "fgm_min_lines": 3,    # FGM: この本数の横線で続けて見つかったらマーカーとする
        "fgm_min_size_pct": 4,  # FGM: マーカーの幅の最小サイズ（フレーム高さに対する%。fgm.FGM_MIN_SIZE_PCT と同じ）
        "fgm_tol": 0.35,       # FGM: 縞の間隔のずれの許容（マス。fgm.FGM_TOL と同じ）。小さいほど誤検出が減るが、遠くのマーカーは読みにくい
        "appear_ms": 30,       # この時間続けて見えたら「見えた」とする（誤検出対策。30fps で1フレーム分）。0 ですぐ
        "flicker_ms": 200,     # マーカー消失後、通過を確定するまでの待ち時間
    },
    # セクタータイム。スタート・S1・S2・S3 のゲートのマーカー（fgm / ArUco の ID "0"〜"4"。別々のもの）。
    # 測るときはスタートのゲートだけでラップを数え、メイン画面の一番下に S1〜S4 の順位を出す
    "sectors": {
        "enabled": False,
        "gates": ["fgm", "1", "2", "3"],
    },
    # ドローン起動時に映像へ出る QR コードをパイロット名として読む（ArUco とは別スレッド）
    "qr": {
        "enabled": True,
        "interval_ms": 500,        # QR を探す間隔（短いほど CPU を使う）
        "pilot_timeout_sec": 60,   # この秒数ゲート通過が無ければ次の通過を起点にし、バンド名に戻す。0 でしない
    },
    # 映像が無い（砂嵐、受信器の単色の画面、フレームが来ない）間はマーカーを探さず、続いたらクリアする
    "no_video": {
        "enabled": True,
        "clear_ms": 3000,      # この時間映像が無ければ起点とパイロット名を消してクリアする。0 でしない
    },
    # 通過を LapRF プロトコルで知らせる TCP サーバー（LiveTime などが接続する）。ファイアウォールの確認が出るので既定はオフ
    "laprf": {
        "enabled": False,     # ポートは 5403 に固定（app.laprf.DEFAULT_PORT。設定はしない）
    },
    # firebase.yaml に保存する（config.yaml には書かない）
    "firebase": {
        "credentials": "./serviceAccount.json",
        "database_url": "",    # https://<プロジェクト>-default-rtdb.<リージョン>.firebasedatabase.app/
        "root": "practice",
        "auth_uid": "python-script",
        "timeout_sec": 10,     # 送信をあきらめるまでの秒数（オフラインのとき）。失敗したラップは再送しない
    },
    "track_setting": copy.deepcopy(DEFAULT_TRACK_SETTING),
    # ラップ確定時の音（wav が無ければビープ音）
    "sound": {
        "enabled": True,
        "lap": "./sound/lap.wav",       # ラップ確定時（各chの最初の通過＝起点でも鳴らす）
        "best": "./sound/bestlap.wav",  # ベストラップを更新したラップ確定時（lap の代わり）
        "error": "./sound/errorlap.wav",  # minLap 以下で計測しなかった通過
        "boot": "./sound/boot.wav",       # 待機中から計測中になったとき（lap2firebase の boot.wav）
        "sector": "./sound/sector.wav",   # セクタータイムを測るとき、S1〜S3 のゲートを通ったとき
    },
    # QR でパイロット名を読んだときの読み上げ（Windows の音声合成。lap 音が来たら止めて lap 音を優先）
    "speech": {
        "enabled": True,
        # パイロットの「名前.wav」の置き場（Git の管理外）。ユーザーが VOICEVOX などで作って置く。無い名前は同梱の VOICEVOX CORE（voicevox/）か Windows の声で作る
        "pilot_dir": "./sound/pilot",
        "text": "{name}、エントリー",   # QR を読んだとき。{name} はパイロット名、{band} はバンド名
        "start_text": "{name}、スタート",   # 起点の通過（lap 音の後）。QR を読んでいない ch はバンド名
        "lap_text": "{name}、{time}",      # 周回ラップ（lap 音の後）。{time} は 0.1 秒単位のタイム
        "total_text": "{lap}周、トータル{total}秒",  # 周回ラップの続き（!trackSetting の totalLapAnnounce のとき）
        "clear_text": "{band}、クリア",     # 通過が無く起点をリセットしたとき（wav は「バンド_clear.wav」）
        "best_text": "ベストラップ更新",     # ベストラップを更新したとき、周回ラップの最後（wav は newbest.wav）
        "voice": "",                       # 声の名前の一部（例: Haruka）。空なら日本語の声
        "language": "en",                  # アナウンスの言語。en / ja（en は wav を使わず音声合成だけ）
        # パイロット名の読み（名前: 読み）。日本語のアナウンスだけで、名前.wav を作るときと音声合成で名前の代わりに読む。
        # 設定画面の「Pilot name readings」タブで編集する（変えた名前の名前.wav は作り直す）
        "readings": {},
        # language: en のときの文と声。上の text などは日本語用
        "en": {
            "text": "{name}, entry",
            "start_text": "{name}, start",
            "lap_text": "{name}, {time}",
            "total_text": "lap {lap}, total {total} seconds",
            "clear_text": "{band}, clear",
            "best_text": "new best lap",
            "voice": "",                   # 空なら英語の声
        },
    },
}

OLD_MIN_SIZE_PCT = 5     # 前の版の FGM の最小サイズ（ArUco と共通の min_size_pct）
OLD_FGM_TOL = 0.25       # 前の版の fgm_tol の既定値

HEADER = (
    "# d-practice-cam settings\n"
    "# Saving in the settings dialog (S key) overwrites this file.\n"
    "# Firebase settings are in firebase.yaml in the same folder.\n\n"
)
FIREBASE_HEADER = (
    "# d-practice-cam Firebase settings (not in Git; template: firebase.example.yaml)\n"
    "# Saving in the settings dialog (S key) overwrites this file.\n"
    "# credentials is only the path to the key file (never the key itself).\n\n"
)
FIREBASE_FILE = "firebase.yaml"


def _firebase_built() -> bool:
    """この exe に Firebase の送信を入れたか。tools/build_exe.py の公開用（Firebase なし）は
    app/_build_version.py に FIREBASE = False と書き、firebase-admin も入れない。ソースから動かすときは True。"""
    try:
        from ._build_version import FIREBASE
    except ImportError:
        return True
    return bool(FIREBASE)


# False なら firebase.yaml を置いても読まず・書かず、Firebase には一切つながない
FIREBASE_BUILT = _firebase_built()

# Firebase のキーに使えない文字
_INVALID_KEY_CHARS = re.compile(r"[.$#\[\]/]")


def validate_root(root: str) -> str | None:
    """書き込み先ルート名をチェックし、問題があればエラーメッセージを返す。"""
    if root is None or root.strip() == "":
        return "The root name is empty"
    if _INVALID_KEY_CHARS.search(root):
        return "The root name cannot contain . $ # [ ] /"
    return None


def _merge(base: dict, override: dict) -> dict:
    """既定値に、ファイルの値を重ねる（足りないキーは既定値で補う）。"""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _rename_bar_to_fgm(aruco: dict) -> None:
    """旧名（バーマーカー: marker_type: bar、bar_*）を FGM の名前に読み替える。"""
    if aruco.get("marker_type") == "bar":
        aruco["marker_type"] = "fgm"
    for old, new in (("bar_line_step", "fgm_line_step"), ("bar_min_lines", "fgm_min_lines")):
        if old in aruco:
            aruco.setdefault(new, aruco.pop(old))


def _migrate_fgm_defaults(aruco) -> None:
    """FGM の既定値が変わった（fpv-gate-marker 474fc14。最小サイズ 5 → 4%、縞の許容 0.25 → 0.35）ので、
    前の版の config.yaml（FGM の最小サイズ fgm_min_size_pct がまだ無い）を1回だけ移す。
    前の既定値のままなら新しい既定値に、自分で変えた値はそのまま（最小サイズは ArUco と共通だった値を引き継ぐ）。"""
    if not isinstance(aruco, dict) or "fgm_min_size_pct" in aruco:
        return
    size = aruco.get("min_size_pct", OLD_MIN_SIZE_PCT)
    aruco["fgm_min_size_pct"] = DEFAULT_CONFIG["aruco"]["fgm_min_size_pct"] if size == OLD_MIN_SIZE_PCT else size
    if aruco.get("fgm_tol", OLD_FGM_TOL) == OLD_FGM_TOL:
        aruco["fgm_tol"] = DEFAULT_CONFIG["aruco"]["fgm_tol"]


class Config:
    def __init__(self, path: str):
        self.path = path
        self.firebase_path = os.path.join(os.path.dirname(os.path.abspath(path)), FIREBASE_FILE)
        self.data = copy.deepcopy(DEFAULT_CONFIG)

    def ui_language(self) -> str:
        """設定画面など Tk の画面の言語（en / ja）。"""
        return "ja" if (self.data.get("display") or {}).get("language") == "ja" else "en"

    def has_firebase_file(self) -> bool:
        """firebase.yaml を置いてあり、この exe で Firebase を使えるか（FIREBASE_BUILT）。"""
        return FIREBASE_BUILT and os.path.exists(self.firebase_path)

    def load(self) -> "Config":
        """ファイルを読む。無ければ既定値で新しく作る。"""
        if not os.path.exists(self.path):
            # 初めて起動したとき、日本語音声（sound/voice の wav）か同梱の VOICEVOX CORE（voicevox/。sound/voice を
            # 起動時に作れる）が入っていれば（日本語版の zip）日本語で始める
            base = os.path.dirname(os.path.abspath(self.path))
            voice = os.path.join(base, "sound", "voice")
            from . import voicevox_local
            if (os.path.isdir(voice) and any(fn.lower().endswith(".wav") for fn in os.listdir(voice))) \
                    or voicevox_local.available(os.path.join(base, "voicevox")):
                self.data["speech"]["language"] = "ja"
                self.data["display"]["language"] = "ja"     # 設定画面なども日本語
            if self.has_firebase_file():
                self.data["firebase"] = _merge(DEFAULT_CONFIG["firebase"], self._read(self.firebase_path))
            self.save()
            return self
        loaded = self._read(self.path)
        loaded.pop("firebase", None)        # Firebase の設定は firebase.yaml からだけ読む
        _rename_bar_to_fgm(loaded.get("aruco") or {})
        _migrate_fgm_defaults(loaded.get("aruco"))
        if self.has_firebase_file():
            loaded["firebase"] = self._read(self.firebase_path)
        self.data = _merge(DEFAULT_CONFIG, loaded)
        if "language" not in (loaded.get("display") or {}):
            # 画面の言語が無い前の版の config.yaml は、アナウンスの言語に合わせる
            self.data["display"]["language"] = "ja" if self.data["speech"].get("language") == "ja" else "en"
        # 旧形式の device_names 文字列にも対応
        names = self.data["receiver"].get("device_names")
        if isinstance(names, str):
            self.data["receiver"]["device_names"] = [names]
        if not isinstance(self.data["speech"].get("readings"), dict):
            self.data["speech"]["readings"] = {}
        self.data["speech"].pop("wav_dir", None)      # 廃止した音声パックのフォルダ（sound/voice に固定）
        self.data["laprf"].pop("port", None)           # 廃止した LapRF のポート（5403 に固定）
        self.data["aruco"].pop("ids", None)           # 廃止したマーカーID（0〜3 に固定）
        return self

    @staticmethod
    def _read(path: str) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    @staticmethod
    def _write(path: str, header: str, data: dict) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(header)
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        os.replace(tmp, path)

    def save(self) -> None:
        """config.yaml と firebase.yaml に分けて書く。firebase.yaml は自分で作ったときだけ書き戻し、
        アプリからは作らない（無い = オフラインで動かす、のままにする）。"""
        self._write(self.path, HEADER, {k: v for k, v in self.data.items() if k != "firebase"})
        if self.has_firebase_file():
            self._write(self.firebase_path, FIREBASE_HEADER, self.data["firebase"])

    # よく使う値へのショートカット
    @property
    def receiver(self) -> dict:
        return self.data["receiver"]

    @property
    def quad(self) -> dict:
        return self.data["quad"]

    @property
    def rank_camera(self) -> dict:
        return self.data["rank_camera"]

    @property
    def channels(self) -> list:
        return self.data["channels"]

    @property
    def capture(self) -> dict:
        return self.data["capture"]

    @property
    def aruco(self) -> dict:
        return self.data["aruco"]

    @property
    def sectors(self) -> dict:
        return self.data.setdefault("sectors", {})

    @property
    def qr(self) -> dict:
        return self.data["qr"]

    @property
    def firebase(self) -> dict:
        return self.data["firebase"]

    @property
    def track_setting(self) -> dict:
        return self.data["track_setting"]

    def band_for(self, ch_index: int) -> str:
        if ch_index < len(self.channels):
            return str(self.channels[ch_index].get("band", f"CH{ch_index + 1}"))
        return f"CH{ch_index + 1}"

    def band_for_receiver(self, ch_index: int, path: str = "") -> str:
        """受信器のバンド。その受信器（USBポート）に保存したバンドがあればそれ、無ければ ch 番号順の既定。"""
        bands = self.data.get("receiver_bands") or {}
        if path and path in bands:
            return str(bands[path])
        return self.band_for(ch_index)

    def set_band(self, ch_index: int, band: str, path: str = "") -> None:
        if path:
            self.data.setdefault("receiver_bands", {})[path] = band
        chs = self.data["channels"]
        while len(chs) <= ch_index:
            chs.append({"band": f"CH{len(chs) + 1}"})
        chs[ch_index] = {"band": band}

    def resolve_path(self, p: str) -> str:
        """設定ファイルの場所を基準に相対パスを解決する。"""
        if os.path.isabs(p):
            return p
        return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(self.path)), p))
