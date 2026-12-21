"""Tk の画面（設定画面・バンドの選択・起動時と終了時の確認）の日本語訳。

英語の文をキーにして日本語を引く（訳の無い文は英語のまま出る）。言語は config.yaml の display.language
（en / ja。設定画面の General で選ぶ）。メイン画面とランキング（OpenCV は日本語を描けない）とログは英語のまま。
英語の文を変えたら、ここのキーも直す（tests の test_i18n_covers_dialogs で確かめる）。
"""
from __future__ import annotations

LANGUAGES = ("en", "ja")
_lang = "en"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in LANGUAGES else "en"


def language() -> str:
    return _lang


def tr(s: str, **kw) -> str:
    """s を今の言語にする。kw があれば訳した後に format する（{name} などを残したい文は kw を渡さない）。"""
    if _lang == "ja":
        s = JA.get(s, s)
    return s.format(**kw) if kw else s


JA = {
    # ---------- 起動時の確認 ----------
    "Lap records": "ラップの記録",
    "Lap records from before are in\n{path}\n({passes} passes).\n\n"
    "OK: delete them and start empty\nCancel: keep them and add new laps":
        "前に計測したラップの記録があります。\n{path}\n（通過 {passes} 件）\n\n"
        "OK: 消して空から始める\nキャンセル: 残して続きから記録する",
    # ---------- 起動時に日本語の声を作る ----------
    "Japanese voice": "日本語の声",
    "Making the Japanese announcement voice.\nd-practice-cam starts when this is done.":
        "日本語のアナウンスの声を作っています。\n作り終わると d-practice-cam が起動します。",
    "Quit: stop and close d-practice-cam. The files already made are kept, and the rest are made at the next start.":
        "終了: 作るのをやめて d-practice-cam を閉じます。作った分は残り、残りは次の起動で作ります。",
    "Stopping...": "止めています...",
    # ---------- 終了の確認 ----------
    "Quit": "終了",
    "Quit d-practice-cam?": "d-practice-cam を終了しますか？",
    "Timing is running. Quit d-practice-cam anyway?": "計測中です。d-practice-cam を終了しますか？",
    "The lap records are already saved.": "ラップの記録は保存済みです。",
    # ---------- バンドの選択 ----------
    "CH{n} band": "CH{n} のバンド",
    "Band": "バンド",
    "Cancel": "キャンセル",
    # ---------- 設定画面 ----------
    "d-practice-cam {version} Settings": "d-practice-cam {version} 設定",
    "General": "全般",
    "QR & Announcements": "QR・アナウンス",
    # ---------- パイロット名の読み ----------
    "Pilot name readings": "パイロット名の読み",
    "How to read a pilot name in Japanese announcements (for example CHO! -> ちょー).\n"
    "The name must be exactly as in the QR code. The name WAV is made again with the new reading.\n"
    "Names that already have a WAV in sound\\pilot are listed too. Select one to set its reading.":
        "日本語のアナウンスでパイロット名をどう読むかを決めます（例: CHO! → ちょー）。\n"
        "名前は QR コードの名前と同じにしてください。名前の wav は新しい読みで作り直します。\n"
        "sound\\pilot に wav がある名前も表に出ます。選んで読みを付けられます。",
    "Pilot name": "パイロット名",
    "Reading": "読み",
    "Add / change": "追加・変更",
    "Delete": "削除",
    "Test": "試す",
    "Enter a pilot name and its reading": "パイロット名と読みを入力してください",
    "* Changes take effect when you press Save": "※ 保存を押すと反映します",
    "Course": "コース",
    "Save": "保存",
    "Language of this window": "この画面の言語",
    "Root name (Firebase)": "ルート名（Firebase）",
    "Color theme (T key)": "配色（T キー）",
    "Dark": "ダーク",
    "Light (for sunlight)": "ライト（日光の下向け）",
    "Cyber": "サイバー",
    "Receiver device names (comma separated)": "受信器のデバイス名（カンマ区切り）",
    "Use an HDMI 4-in-1 receiver (2x2 split, through an HDMI capture)":
        "HDMI の 4 in 1 受信器を使う（2×2 の4分割、HDMI キャプチャ経由）",
    "HDMI capture device names (comma separated)": "HDMI キャプチャのデバイス名（カンマ区切り）",
    "HDMI capture device names (comma separated, when Auto)": "HDMI キャプチャのデバイス名（カンマ区切り。自動のとき）",
    "HDMI capture device": "HDMI キャプチャ",
    "Auto (by the device names below)": "自動（下のデバイス名で探す）",
    "HDMI capture frame rate": "HDMI キャプチャの fps",
    "HDMI capture resolution (720p: the OSD QR may not be read)":
        "HDMI キャプチャの解像度（720p は OSD の QR が読めないことがある）",
    "Capture API (how the video is read)": "映像の取り込み方式",
    "Media Foundation (default)": "Media Foundation（既定）",
    "DirectShow": "DirectShow",
    "Text size of the lap lists and the rankings (%, 70-150)": "ログ（ラップの一覧）とランキングの字の大きさ（%、70〜150）",
    "Text size must be from 70 to 150 %": "字の大きさは 70〜150 % にしてください",
    "Ranking camera": "ランキングのカメラ",
    "Show the ranking on the right of the main window (off = separate window)":
        "ランキングをメイン画面の右に出す（オフ = 別ウィンドウ）",
    "Ranking page interval when not all pilots fit (s; 0 = top only)":
        "ランキングに入りきらないとき、次の人たちに切り替える秒数（0 = 上位だけ）",
    "Ranking page interval must be 0 or more": "ランキングを切り替える秒数は 0 以上にしてください",
    "Measure sector times (S1-S4)": "セクタータイム（S1〜S4）を測る",
    "{gate} gate marker": "{gate} のゲートのマーカー",
    "* When on, laps are counted only at the start gate, and the marker type in General is not used.\n"
    "  S1 = start to S1, S2 = S1 to S2, S3 = S2 to S3, S4 = S3 to start. Each gate needs a different marker.":
        "※ オンにすると、ラップはスタートのゲートだけで数え、「全般」のマーカーの種類は使いません。\n"
        "  S1 = スタート→S1、S2 = S1→S2、S3 = S2→S3、S4 = S3→スタート。ゲートごとに別のマーカーにしてください",
    "Use a different marker for each sector gate": "セクターのゲートには、それぞれ別のマーカーを選んでください",
    "Show a camera in the ranking window": "ランキングのウィンドウにカメラを出す",
    "Camera (UVC device)": "カメラ（UVC デバイス）",
    "Lighten composite (keep the light trails of the drones)": "比較明合成（機体の光の軌跡を残す）",
    "Seconds until a trail fades (0 = until the C key)": "残像が消えるまでの秒数（0 = C キーで消すまで）",
    "* The camera you pick is not used as a receiver (it is told apart by its USB port).":
        "※ 選んだカメラは受信器には使いません（つないでいる USB ポートで見分けます）。",
    "Selected: {name}": "選んでいるカメラ: {name}",
    "Not selected": "まだ選んでいません（上の一覧をクリック）",
    "Search again": "探し直す",
    "Source": "映像のもと",
    "Video file (mp4 etc.)": "動画ファイル（mp4 など）",
    "Video files": "動画ファイル",
    "All files": "すべてのファイル",
    "Browse...": "参照...",
    "* A video file plays over and over from the start.": "※ 動画ファイルは最後まで再生したら最初から繰り返します。",
    "Choose the video file for the ranking window": "ランキングに出す動画ファイルを選んでください",
    "Video file not found: {path}": "動画ファイルが見つかりません: {path}",
    "(used as a receiver now)": "（いまは受信器に使用中）",
    "No video device found": "映像デバイスが見つかりません",
    "Choose the camera for the ranking window": "ランキングのカメラを一覧から選んでください",
    "Seconds until a trail fades must be 0 or more": "残像が消えるまでの秒数は 0 以上にしてください",
    "Enter at least one HDMI capture device name": "HDMI キャプチャのデバイス名を1つ以上入れてください",
    "Marker type": "マーカーの種類",
    "Minimum ArUco marker size (%)": "ArUco のマーカーの最小サイズ（%）",
    "Minimum FGM marker size (%)": "FGM のマーカーの最小サイズ（%）",
    "Markers required at once (ArUco)": "同時に必要なマーカーの数（ArUco）",
    "FGM scan line interval (px)": "FGM の走査線の間隔（px）",
    "FGM lines required for a marker": "FGM のマーカーに必要な線の数",
    "FGM stripe tolerance (modules; smaller = fewer false detections)":
        "FGM の縞の許容誤差（モジュール。小さいほど誤検出が減る）",
    "Wait after marker appears (ms; 0 = none)": "マーカーが見えてからの待ち（ms。0 で待たない）",
    "Wait after marker is lost (ms)": "マーカーが消えてからの待ち（ms）",
    "Seconds until the frequency is released (clear; 0 = never)":
        "周波数を空けるまでの秒数（クリア。0 でしない）",
    "Clear when video is lost for (ms; 0 = never)": "映像が無いときにクリアするまで（ms。0 でしない）",
    "Send passes with the LapRF protocol (for LiveTime)": "通過を LapRF プロトコルで送る（LiveTime 用）",
    "Firebase key file path": "Firebase の鍵ファイルのパス",
    "* Key file changes take effect after a restart": "※ 鍵ファイルの変更は、起動し直すと反映します",
    "Read pilot names from QR codes": "QR コードからパイロット名を読む",
    "QR scan interval (ms)": "QR を読む間隔（ms）",
    "Announce pilot names": "アナウンスする",
    "Announce lap count and total (totalLapAnnounce)": "周回数とトータルもアナウンスする（totalLapAnnounce）",
    "Announcement language": "アナウンスの言語",
    "Japanese": "日本語",
    "English": "英語",
    "Speech synthesis reads the text below (English always; Japanese when a WAV is missing)":
        "下の文を音声合成で読みます（英語はいつも。日本語は wav が無いときだけ）",
    "QR read ({name} pilot, {band} band)": "QR を読んだとき（{name} パイロット名、{band} バンド名）",
    "Start pass (after the lap sound)": "スタートの通過（lap 音の後）",
    "Lap (after the lap sound; {time} lap time)": "ラップ（lap 音の後。{time} ラップタイム）",
    "Lap count and total ({lap} laps, {total} sec)": "周回数とトータル（{lap} 周回数、{total} 秒）",
    "New best lap (at the end of the lap)": "ベストラップ更新（ラップの最後）",
    "Clear (frequency released)": "クリア（周波数を空けた）",
    "Speech voice (empty = a voice for the language)": "音声合成の声（空ならその言語の声）",
    "Test name and time (sec)": "試す名前とタイム（秒）",
    "Test QR": "QR を試す",
    "Test start": "スタートを試す",
    "Test lap": "ラップを試す",
    "Test best": "ベストを試す",
    "Test clear": "クリアを試す",
    "* After a QR read (drone restarted), the next pass on that channel is the start. "
    "A lap sound stops any announcement":
        "※ QR を読んだら（機体を起動し直したら）、その ch の次の通過がスタートです。"
        "lap 音が鳴るとアナウンスは止まります",
    "minLap (minimum lap, sec)": "minLap（最小ラップ、秒）",
    "betterLap (multiplier)": "betterLap（倍率）",
    "sessionTime1 (sec)": "sessionTime1（秒）",
    "sessionTime2 (sec)": "sessionTime2（秒）",
    "Saving writes to config.yaml and today's !trackSetting (Firebase)":
        "保存すると config.yaml と今日の !trackSetting（Firebase）に書きます",
    "Saving writes to config.yaml": "保存すると config.yaml に書きます",
    # ---------- 入力エラー ----------
    "Input error": "入力エラー",
    "Please check the values.": "値を確かめてください。",
    "Enter at least one receiver device name": "受信器のデバイス名を1つ以上入れてください",
    "Marker type must be aruco or fgm": "マーカーの種類は aruco か fgm です",
    "FGM line interval and line count must be 1 or more": "FGM の線の間隔と数は 1 以上にしてください",
    "FGM stripe tolerance must be 0 or more": "FGM の縞の許容誤差は 0 以上にしてください",
    "Wait after marker appears must be 0 or more": "マーカーが見えてからの待ちは 0 以上にしてください",
    "Clear when video is lost must be 0 or more": "映像が無いときにクリアするまでは 0 以上にしてください",
    "QR scan interval must be 50 ms or more": "QR を読む間隔は 50 ms 以上にしてください",
    "Seconds until the frequency is released must be 0 or more": "周波数を空けるまでの秒数は 0 以上にしてください",
    "An announcement text is empty": "アナウンスの文が空です",
    "Announcement texts can only use {name} {band} {time} {lap} {total}":
        "アナウンスの文に使えるのは {name} {band} {time} {lap} {total} だけです",
    "The root name is empty": "ルート名が空です",
    "The root name cannot contain . $ # [ ] /": "ルート名に . $ # [ ] / は使えません",
    "Please enter a number": "数を入れてください",
}
