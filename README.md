# d-practice-cam

[日本語](README_jp.md)

A lap timer for FPV drones. It watches the video from USB video receivers (5.8 GHz, up to 4) for markers on the gate, times each lap, and announces the pilot name and lap time.

This app is made for practice sessions. It has no race features, and none are planned.

For Windows 10/11.

There are two downloads on the [Releases](https://github.com/chibaron/d-practice-cam/releases/latest) page:

- `d-practice-cam_en_<date>.zip` (English): Announcements use Windows speech synthesis.
- `d-practice-cam_ja_<date>.zip` (Japanese): The English version plus the VOICEVOX parts that make the Japanese announcement voice (VOICEVOX, Shikoku Metan). Announcements start in Japanese. **The voice is made at the first start, so the app takes some time to start the first time** (see below).

## What's in the folder

```
d-practice-cam\
  d-practice-cam.exe    Start the app
  debug.bat            Start the app and show the log (for troubleshooting)
  bench.bat            Measure what is slow on this PC (when the fps is low)
  config.yaml          Settings (created at startup if missing)
  README_jp.md         This guide in Japanese
  docs\images\         Images for this guide
  sound\               Lap, error, and start sounds (sound\voice\ is the Japanese voice, made at the first start of the Japanese version)
  voicevox\            VOICEVOX parts that make the Japanese voice (Japanese version only)
  _internal\           The app itself (do not touch)
```

Put the whole folder anywhere you like. Keep `_internal\` and `sound\` in the same folder as the exe.

## Getting started

1. **Connect the receivers**: Connect up to 4 USB video receivers. Several receivers on one USB hub may not show video, so use one USB port per receiver if you can.
2. **Put up the markers**: The app uses **FpvGateMarker (FGM)** by default. For the marker images and how to make and mount them (left and right posts, or a ring for a round gate), see [FpvGateMarker](https://github.com/chibaron/fpv-gate-marker). Ready-to-print images (left and right posts, and a ring for a 600 mm round gate) are in its [print/](https://github.com/chibaron/fpv-gate-marker/tree/main/print) folder.
   - **ArUco markers (the same as TinyViewPlus) also work.** Select ArUco under `Marker type` in the settings (S key). Gates already marked for TinyViewPlus work as they are. Only IDs 0 to 4 of `DICT_4X4_50` count as gates (IDs 5 to 49 are for [pilot markers](#pilot-markers-two-aruco-markers)).
3. Start `d-practice-cam.exe`.

If your receiver's device name does not contain `USB2.0 PC CAMERA` or `USB Video`, enter it under `Receiver device names` in the settings (S key).

### Using an HDMI 4-in-1 receiver

You can also use a receiver that outputs 4 channels on HDMI as a 2x2 split screen. Bring its HDMI into the PC with a USB HDMI capture.
The app splits the one video into top-left = CH1, top-right = CH2, bottom-left = CH3 and bottom-right = CH4, and times each one like a separate receiver.

1. Connect the receiver's HDMI output to the HDMI capture, and the capture to a USB port of the PC
2. In the settings (S key), General tab, turn on `Use an HDMI 4-in-1 receiver` and save
3. If the capture is not found, enter its device name (listed in the log of debug.bat) under `HDMI capture device names`

- Set each channel's band on the receiver. The bands in the app (keys 1 to 4) are for the display and the announcements (remembered for each position of the split)
- By default the capture is read at 1920x1080, 30 fps, MJPG (each quarter is 960x540). At 1280x720 a quarter is only 640x360 and the QR code in the drone's OSD is too small to read. Choose 60 fps with `HDMI capture frame rate` in the settings (or start with `--fps 60`; a capture that cannot do 60 fps runs at its maximum). You can also choose 1280x720 with `HDMI capture resolution` in the settings
- If the receiver draws a frame or text at the edges and the split is off, set where each channel is cut out with `tiles` under `quad` in `config.yaml` (`[x, y, w, h]` as fractions of the video width and height)
- Unlike 4 USB receivers there is only one video, so each channel's fps is the capture's fps
- Each quarter is the receiver's 4:3 video stretched to 16:9, so the app shows it back at 4:3

## On a Mac

The Mac version (`d-practice-cam_mac_YYYYMMDD.zip`) is built on GitHub Actions (`.github/workflows/mac.yml`, `tools/build_mac.py`).

1. Unzip it and put `d-practice-cam.app` in Applications or anywhere you like.
2. The first time, right-click it and choose **Open** (it is not notarized by Apple). Allow camera access when asked.
3. Settings, the log, laps and `pilot.yaml` go in the `d-practice-cam` folder in Documents (the app itself is never
   changed). The first launch copies the sounds and READMEs there.

- Announcements and pilot names use the Mac speech synthesizer (the `say` command). The bundled VOICEVOX CORE and
  the Japanese voice wavs are not included.
- Receivers are found by device name as on Windows. Names on a Mac can differ, so check the receiver device names in
  the settings.

## How to use

### 1. Start the app (standby)

![Standby screen](docs/images/main-standby.jpg)

At startup the app finds the receivers, shows their video, and goes into **standby**. Laps are not timed in standby ("PRESS SPACE TO START" appears in the center of the screen). Receivers are detected automatically when you plug them in or remove them.

If there are lap records from before, the app **asks whether to delete them** before the video appears. OK deletes them and starts empty; Cancel keeps them and continues from before (see lap records in [step 2](#2-press-space-to-start-timing)).

- **Set the bands**: The top left of each video shows that channel's band (F1, F4, etc.). If it is wrong, press 1-4 or click the video and choose again (standby only). Bands are remembered for each USB port a receiver is connected to, so they do not get swapped when you unplug and reconnect receivers.
- **Check the gate**: A green frame appears when a marker is visible, which helps you check the gate position. A marker outlined in yellow was found but does not count as a gate yet (for FGM: for example, only one side is visible; for ArUco: fewer markers than required), so passing it is not timed.

### 2. Press Space to start timing

**Press Space to start timing.** Press it again to return to standby. Channels are shown side by side, and each channel's laps are listed below its video.

![Screen while timing](docs/images/main-running.jpg)

| No. | What it shows |
| --- | --- |
| 1 | The state (`STANDBY` or `RUNNING`) and the time since timing started |
| 2 | Top left of the video: the pilot name (read from a QR code or markers, see [Pilot names](#pilot-names-qr-codes)), or the band if none was read |
| 3 | Top right of the video: the capture frame rate. Green is normal (see [Troubleshooting](#troubleshooting)) |
| 4 | While a marker is visible, a green frame is drawn around the video and the marker |
| 5 | Top of the video, between the pilot name and the fps: a stopwatch that counts up from the last pass and goes back to 0 at each pass (`--.--` before the start) |
| 6 | Laps, newest first: pilot name, lap time, and `[lap count] total time` since the start |
| 7 | A green lap is that pilot's best lap (the one shown as BEST LAP in the ranking window) |
| 8 | `----HH:MM:SS----` is the time of a start, so it separates sessions |
| 9 | The 3 laps with a light blue line are that pilot's best 3 consecutive laps (the FASTEST 3 CONSECUTIVE LAPS record in the ranking window). The 2 laps with an orange line to the right of it are the best 2 consecutive laps (the FASTEST 2 CONSECUTIVE LAPS record) |
| 10 | A pink `[lap count] total time` is that pilot's most-laps-in-90-seconds record (the same numbers as MOST LAPS IN 90s in the ranking window) |

- The first pass on each channel is the start. Every pass after that times a lap. A pass at or below `minLap` (the minimum lap time) plays an error sound and is not counted (no sound if it is 3 seconds or less after the last counted pass, such as the same gate seen twice).
- 60 seconds after the last pass (the default; you can change it on the General tab in the settings), the channel's frequency is released and it is "cleared". The next pass is a new start.
- While there is no video (static, or the receiver's blue or black screen), the app does not look for markers. Video is checked on every frame, so marker search stops from the first frame of static (static makes marker detection slow and lowers the fps) and starts again as soon as the video is back (a new pilot's QR code is read too). If the loss lasts 3 seconds after it is noticed (the default; 0 = never), the channel is cleared, up to about 4 seconds after the video is lost. A shorter loss of video does not end the session.
- **Seeing older laps**: The text size of the list stays the same (set it with `Text size of the lap lists and the rankings` in the settings); a larger window (or full screen) shows more rows. To see older laps that do not fit, turn the mouse wheel over that channel's list, or use the scroll bar at its right edge (drag the bar, or click above or below it to move one page). While you are looking at older laps, new laps do not move the list; scroll back up to go to the newest.
- **Lap records**: Every pass is added to `laps/laps.jsonl` next to the exe (one file, not split by date). When the app starts and this file exists, it asks whether to delete it. **OK** deletes it and starts empty; **Cancel** keeps it and goes on recording after it (the lap list and ranking continue too). A deleted file cannot be brought back.

### 3. See the ranking (K key)

![Ranking window](docs/images/ranking.png)

The right column of the main window shows four tables, from top to bottom (the window opens at 1920×1080 and the column is a quarter of its width). Press K to show or hide it. Turn off **Show the ranking on the right of the main window** on the General tab of the settings to show it in a separate window as before. A channel with no pilot name is listed under its band (`F4` in the example above). The color of each table name (green, orange, light blue, pink) is the color used to mark that record's laps in the lap list on the main screen.

| Table | What it shows |
| --- | --- |
| BEST LAP | Each pilot's best lap (fastest first) |
| FASTEST 2 CONSECUTIVE LAPS | The best 2 consecutive laps (fastest total first), counted the same way as 3 consecutive laps below |
| FASTEST 3 CONSECUTIVE LAPS | The best 3 consecutive laps (fastest total first). The 3 laps must be in the same session, from a start until the channel is reset or timing stops; laps from different sessions do not count together |
| MOST LAPS IN 90s | Most laps in 90 seconds, shown as laps/time: `5/1:39.26` is 5 laps in 1 minute 39.26 seconds. Most laps first, and for equal laps, shortest time first. It counts laps and time up to the first pass after 90 seconds from the start (a lap in progress at 90 seconds counts if it is finished) |

The ranking is worked out from all laps in the lap records (`laps/laps.jsonl`). If you keep the records when the app starts, it continues from before.

#### Ranking camera (lighten composite)

A second camera (a UVC camera that sees the whole course) can be shown at the top of the ranking window. Set it up on the **Ranking camera** tab of the settings.

| Setting | What it does |
| --- | --- |
| Show a camera in the ranking window | The camera (16:9) goes at the top of the ranking column, with the four tables below it (in a separate window the tables are 2 by 2, 960×960 by default) |
| Source | **Camera (UVC device)** or **Video file (mp4 etc.)** |
| Video file (mp4 etc.) | Pick it with **Browse...**. It plays over and over from the start (the lighten composite works on it too) |
| Camera (UVC device) | Click it in the list of connected video devices (devices used as receivers are marked; press **Search again** after plugging one in). The camera you pick is not used as a receiver (even a camera of the same model as the receivers is told apart by its USB port) |
| Lighten composite | Keeps the brighter of each pixel, so the lights of the drones leave trails (for night or LED practice) |
| Seconds until a trail fades | How long a full-white trail takes to fade (3 by default). With 0 the trails stay until you press **C** |

The lower left of the video shows the state (`LIGHTEN 3s`, or `LIVE` when the lighten composite is off). If the camera is not found, `Camera not found` is shown instead of the video.

### 4. Remove a wrong lap

![A lap marked as wrong](docs/images/lap-void.png)

If a lap was timed wrongly (a false pass or a missed pass), you can leave it out of the ranking.

1. Click that row in the lap list to select it (an orange frame)
2. Press Delete (or Backspace)

The lap stays in the list, grayed out and crossed through, and is left out of the ranking (the next best record moves up). For 2 and 3 consecutive laps, the run stops at the removed lap, so laps across it do not count. For most laps in 90 seconds, removing a lap before 90 seconds is reached drops the record of that flight. Press Delete again to bring it back. This works while timing too. The lap count and total of the other rows are not changed. A false pass (a pass detected when the drone did not go through the gate) splits one lap into two, so **remove both of them** (if you remove only one, the short lap left over can become the best lap). If short false laps happen often, raise `minLap`.

### Keys

| Key | Action |
| --- | --- |
| Space | Start / stop timing (a sound plays at the start) |
| 1-4 / click a video | Change that channel's band (E1, F4, etc.; standby only) |
| S | Settings (standby only) |
| K | Show / hide the ranking (right column of the main window, or a separate window) |
| C | Clear the light trails of the ranking camera (lighten composite) |
| Click a lap, then Delete | Mark that lap as wrong / bring it back (works while timing too) |
| T | Switch the colors: dark (the default) → light (easy to read in sunlight) → cyber → dark |
| F | Full screen (Esc to exit; the window then fits the screen) |
| R | Search for receivers again (standby only; normally automatic) |
| Q | Quit (asks first; the window's close button asks too. Esc does not quit) |

## Pilot names (QR codes)

Show the pilot name as a QR code on the Betaflight startup screen to time laps for each pilot. To create the QR code, see [QR Boot Logo Maker](https://chibaron.github.io/qr-boot-logo-maker/).

The app reads the QR code that appears in the video when a drone starts up and uses it as that channel's pilot name. The band at the top left of the video changes to the pilot name, like `CHO!`.

- When a QR code is read, the app announces the entry, and the next pass is the start. If you restart the drone, it enters again right away, even with the same name.
- A channel with no QR code read, or one that was cleared because no one passed, uses the band name (F1, etc.).

### Pilot markers (two ArUco markers)

Instead of a QR code, a pair of ArUco markers (`DICT_4X4_50`, IDs 5 to 49) can identify a pilot.

1. Put `pilot.yaml` next to the exe (the folder of `config.yaml`) with a number, a name and two markers for each pilot (template: `pilot.example.yaml`). Changes are used without restarting.

   ```yaml
   pilots:
     - no: 198
       name: zubon2003
       markers: [9, 32]
   ```

2. While waiting (not measuring, or the channel has not started yet), show both markers to the drone's camera together. The channel takes that pilot name (announced like a QR code; the next pass is the start).

- While flying (measuring and started), the markers do not change the name.
- Use a different pair for each pilot (the order does not matter; the same ID twice is fine). IDs 0 to 4 are for gates.
- MADSYSTEM assigns the markers by MSID in this order: No.1 = 5/5, No.2 = 5/6 … No.45 = 5/49, No.46 = 6/6 … No.89 = 6/49, No.90 = 7/7 … (pairs with the smaller ID first, in order).
- Works with FGM or ArUco gates, and even with QR reading turned off as long as `pilot.yaml` has entries.

## Sounds and announcements

| When | What you hear |
| --- | --- |
| Timing starts | Start sound |
| QR code read | "CHO!, entry" |
| Start (first pass) | Lap sound, then "CHO!, start" |
| Lap | Lap sound, then "CHO!, 11.0, lap 3, total 35 seconds" (laps of 60 seconds or more play the sound only) |
| Lap that sets a new best lap | A different lap sound, and "new best lap" at the end of the lap announcement |
| Pass at or below `minLap` | Error sound (none at 3 seconds or less) |
| S1-S3 gate passed while timing sectors | A short beep (sector sound) |
| No pass until the release time (default 60 seconds), or video lost (default 3 seconds) | "F1, clear" |

- If someone passes during an announcement, the announcement stops and the lap sound plays first.
- The English version announces in English with Windows speech synthesis. An English voice must be installed.
- The Japanese version announces in Japanese with the voice in `sound\voice\`. You can switch the language under `Announcement language` on the QR & Announcements tab. Without `sound\voice\`, Japanese uses Windows speech synthesis (a Japanese voice must be installed in Windows).
- **The Japanese voice (Japanese version) is made at the first start**: The app makes the wav files for set phrases (lap times, lap counts, entry, and so on; about 1350 files) in the Shikoku Metan voice with the bundled VOICEVOX parts (`voicevox\`), and puts them in `sound\voice\`. A window shows the progress, and the app does not start until it is done. If you press Quit, the files already made are kept, and the rest are made at the next start. If wav files go missing from `sound\voice\` later (for example, you delete them), they are made again at the next start. Pilot names go in `sound\pilot\`.
- **Pilot names are not included** (only `CHO!`, `GORI`, and `KUMACHAN` are in `sound\pilot\` of the Japanese version). In the Japanese version, the app makes `sound\pilot\<name>.wav` in the VOICEVOX voice (Shikoku Metan, the same as `sound\voice\`) for a name that has no wav. The Japanese version includes the VOICEVOX speech synthesis parts (`voicevox\`), so this works even on a PC without VOICEVOX (see below).
- `Announce lap count and total` on the QR & Announcements tab sets whether the lap count and total time are read.
- To turn off all sounds, set `enabled` to `false` under `sound` in `config.yaml`.

### Reading pilot names in the VOICEVOX voice

This is for Japanese announcements only (English announcements do not use wav files and are read with Windows speech synthesis).

**It is made for you.** The first time a name with no wav is announced, the app makes `sound\pilot\<name>.wav` in the VOICEVOX voice (四国めたん / Shikoku Metan, ノーマル / Normal, speed 1.2). The `voicevox\` folder next to the exe of the Japanese version has the VOICEVOX speech synthesis parts (VOICEVOX CORE), so you do not need to install [VOICEVOX](https://voicevox.hiroshiba.jp/).

- Making one name takes 1 to 3 seconds. The announcement for that name waits; timing and lap sounds do not stop.
- If the `voicevox\` folder is missing (deleted), the wav is made in the Windows speech voice.
- A wav is made only once. To change a name made in the Windows voice to the VOICEVOX voice, delete that wav in `sound\pilot\`. It is made again at the next announcement.
- If the name is read wrongly, set its reading on the Pilot name readings tab of the settings (see below). You can also make the wav yourself as follows.

**Making the wav yourself:**

1. Install and start [VOICEVOX](https://voicevox.hiroshiba.jp/), and choose **四国めたん (Shikoku Metan), ノーマル (Normal)**. The voice in `sound\voice\` uses a speed of 1.2.
2. Type the pilot name, and export it as a wav. Keep the default output settings (mono, 24 kHz). With other settings, the name and the following words may not join smoothly.
3. Name the file exactly as the name in the QR code, like `CHO!.wav`, and put it in `sound\pilot\` next to the exe. If a wav made with the Windows voice is already there, overwrite it.

## LapRF output (LiveTime, etc.)

The app can send gate passes with a LapRF-compatible protocol to software that supports LapRF, such as LiveTime. This is off by default.

1. Turn on `Send passes with the LapRF protocol` on the General tab in the settings. Windows may ask you to allow network access.
2. In the other software, add a LapRF timer with this PC's IP address and port 5403.
3. Press Space to start timing. Passes are sent only while timing. A pass at or below `minLap` is not sent, so set `minLap` no higher than the minimum lap time in the other software.

Channels use the bands set in this app. Changing frequencies from the other software has no effect here.

## Settings

Change everyday settings in the **settings dialog (S key)**, available in standby. Settings are saved in `config.yaml` next to the exe.

The settings dialog can be shown in English or Japanese (`Language of this window` on the General tab). A change applies from the next time a dialog opens. The main screen and the ranking are always in English.

### General

![General tab of the settings](docs/images/settings-general.png)

| Item | Default | Description |
| --- | --- | --- |
| `Language of this window` | English | Language of the settings dialog and other dialogs (English / Japanese) |
| `CH1 band` to `CH4 band` | | Band of each channel (you can also change it with keys 1-4 or by clicking the video) |
| `Color theme (T key)` | Dark | Color theme. Light uses a white background that is easier to read in sunlight. Cyber looks like a computer screen in a TV drama (see below) |
| `Text size of the lap lists and the rankings (%)` | 100 | Text size of the lap lists and the ranking tables (70-150 %, every color theme). The text on the videos does not change |
| `Capture API` | Media Foundation | Windows only. How the receivers, the HDMI capture and the ranking camera are read: Media Foundation (the default) or DirectShow. Devices that Media Foundation does not list (virtual cameras, for example) are read with DirectShow |
| `Receiver device names` | | Names of video devices to use as receivers (comma separated; part of the name is enough) |
| `Use an HDMI 4-in-1 receiver` | Off | Read a 2x2 split video through an HDMI capture and split it into 4 channels ([Using an HDMI 4-in-1 receiver](#using-an-hdmi-4-in-1-receiver)) |
| `HDMI capture device names` | USB Video, USB3.0 Video, HDMI, Capture | Names of the HDMI capture that reads the 4-in-1 receiver (comma separated; part of the name is enough). The first one found is used |
| `HDMI capture resolution` | 1920x1080 | Resolution for reading the 4-in-1 receiver (1920x1080 / 1280x720). At 1280x720 a quarter is 640x360 and the QR code in the OSD may not be read |
| `HDMI capture frame rate` | 30 fps | Frame rate for reading the 4-in-1 receiver (30 / 60). 60 gives finer pass times but nearly doubles the PC load |
| `Marker type` | FGM | Marker type (FGM / ArUco) |
| `Minimum ArUco marker size (%)` | 5 | Minimum ArUco marker size relative to the video height. Smaller markers are ignored (avoids reacting to distant gates) |
| `Markers required at once` | 1 | Number of ArUco markers that must be visible at once (ArUco only) |
| `FGM scan line interval (px)` | 4 | Spacing of the horizontal lines used to search for FGM |
| `FGM lines required for a marker` | 3 | An FGM is found when it is seen on this many consecutive lines |
| `Minimum FGM marker size (%)` | 4 | Minimum FGM marker width relative to the video height. Smaller markers are ignored |
| `FGM stripe tolerance` | 0.35 | How far the FGM stripe spacing may be off. Smaller rejects more false detections but makes distant markers harder to read |
| `Wait after marker appears (ms)` | 30 | A marker counts as visible after it is seen this long (ignores false detections). 0 = immediately |
| `Wait after marker is lost (ms)` | 200 | Time after the marker disappears before the pass is confirmed |
| `Seconds until the frequency is released` | 60 | If no pass for this many seconds, the channel is cleared and returns to the band name. 0 = never |
| `Clear when video is lost for (ms)` | 3000 | Clear the channel when there is no video for this long. 0 = never |
| `Send passes with the LapRF protocol` | Off | Send passes with a LapRF-compatible protocol on TCP port 5403 (see [LapRF output](#laprf-output-livetime-etc)) |

### QR & Announcements

![QR & Announcements tab of the settings](docs/images/settings-qr.png)

| Item | Default | Description |
| --- | --- | --- |
| `Read pilot names from QR codes` | On | Read pilot names from QR codes |
| `QR scan interval (ms)` | 500 | How often to look for QR codes (shorter uses more CPU) |
| `Announce pilot names` | On | Make announcements |
| `Announce lap count and total` | On | Add the lap count and total time to lap announcements |
| `Announcement language` | English | Announcement language (English / Japanese) |
| `QR read` / `Start pass` / `Lap` / `Lap count and total` / `New best lap` / `Clear` | | Text read by speech synthesis. `{name}` pilot name, `{band}` band, `{time}` lap time, `{lap}` lap count, `{total}` total seconds |
| `Speech voice` | Empty | Part of the speech voice name (empty = a voice for the language) |
| `Test name and time (sec)` | | Name and time used by the `Test ...` buttons |

### Pilot name readings

![Pilot name readings tab of the settings](docs/images/settings-readings.png)

Sets how a pilot name is read in Japanese announcements (for example `CHO!` -> `ちょー`). English announcements do not use it.

- Type the name exactly as in the QR code (including upper and lower case).
- Names that already have a wav in `sound\pilot\` are listed even without a reading (the reading is empty). Select one, type its reading, and press `Add / change`; its wav is made again with the new reading.
- `Add / change` adds or changes a row. Select a row and press `Delete` to remove it. `Test` plays "name, entry" with that reading.
- When you press `Save`, the app deletes `sound\pilot\<name>.wav` of each name whose reading changed, and makes it again with the new reading at the next announcement (a wav you made yourself is deleted too).

### Course

![Course tab of the settings](docs/images/settings-course.png)

| Item | Default | Description |
| --- | --- | --- |
| `minLap` | 10 | Laps at or below this (seconds) are not counted |
| `sessionTime1` | 90 | Seconds for MOST LAPS IN 90s in the ranking |

Other items (`betterLap`, `lapMeterMax`, and so on) are not used by this app.

#### Sector times

Put S1, S2 and S3 gates on the course to time each sector.

- Turn on `Measure sector times (S1-S4)` and choose the marker of the start, S1, S2 and S3 gates from **FGM / ArUco 0-4** (a different marker for each gate)
- S1 = start to S1, S2 = S1 to S2, S3 = S2 to S3, S4 = S3 to start. Laps are counted only at the start gate
- When a gate is missed, only the two sectors next to it are not recorded (e.g. missing S1 leaves out S1 and S2, but S3 and S4 are recorded). Sectors are never added together. The lap is counted as usual
- `minLap` applies only to laps, not to sector times (a sector shorter than `minLap` is recorded as it is)
- The main window makes the lap lists shorter and shows the ranking of the best time of each of S1-S4 at the bottom (headed `SECTOR 1` to `SECTOR 4`). When it does not fit, it pages every `Ranking page interval` seconds
- Each channel shows its sector times in one line at the bottom of the video (`S1 3.12  S2 2.85  S3 -  S4 -`). Each sector is added as soon as its gate is passed, and the previous lap's sectors stay until the next S1
- A sector that matches or beats the best of all pilots (first place in the SECTOR 1-4 tables) is purple, one that matches or beats the pilot's own best is green, and the rest are white. The color changes as soon as a record is broken, even mid-lap
- While it is on, the marker type in General is not used. Turn it off to go back to the usual window and timing
- Sector times are saved as `sectors` in the lap lines of `laps/laps.jsonl` (and logged as `sectors 3.10 / 2.85 / ...`)

### Cyber theme

- Text uses Orbitron (the stopwatch uses the 7-segment DSEG7), and glows cyan. The text on the videos is a little smaller than in dark (the lap lists and the rankings use `Text size of the lap lists and the rankings`)
- The pilot names at the top left of the videos are red, green, blue and yellow from the left (red and green for 2 pilots)
- The fps at the top right of each video is white (yellow or red when it is slow)
- Press T or change the color theme in the settings to go back to dark or light at any time

## Troubleshooting

- **Version**: The version is the build date (for example `20261110`). It appears in the window title, at the bottom right of the standby banner, and at the top of the log. Please include it when you report a problem.
- **Log**: Written to `d-practice-cam.log` next to the exe.
- **debug.bat**: Starts the app with a console window showing a detailed log. Closing that window also closes the app.
- **bench.bat** (`--bench`): Measures what is slow on this PC when the fps is low (about a minute; close the app first). The result is shown and written to `d-practice-cam_bench.txt`:
  1. Capture: the fps of just reading the receivers (HDMI capture) at the configured size and fps. On Windows it also tries Media Foundation (MSMF) and its hardware decoding
  2. Processing: how heavy the gate marker, video-lost check, QR and pilot markers are, and the fps per channel when 4 channels are checked at once
  3. Everything at once: capture, gate marker, QR and drawing running together like the app, with the real fps per channel and the CPU use

  If 3 is much lower than 1, the processing or drawing is the limit; if 1 is low, the capture (USB, decoding) is. `bench.bat 15` measures the capture for 15 s
- **No video from a receiver (NO SIGNAL)**: Check that no other app (OBS, or a second copy of d-practice-cam) is using the receiver. Connecting directly instead of through a USB hub may help.
- **Receiver not found**: Start with debug.bat and the log lists the video devices found. Enter the name under `Receiver device names` in the settings.
- **Some passes are not detected**: Check the fps at the top right of each video. It should be close to the receiver's frame rate (about 30 or 60). It is green at 28 or more and red at 20 or less. If it is lower, the PC is not fast enough. Try using fewer receivers (channels).

## License and credits

- This app is released under the MIT License (see `LICENSE`).
- This app uses open source software such as OpenCV, Python, and numpy. Their licenses are in `THIRD_PARTY_LICENSES\`.
- Japanese announcement voice (`sound\voice\` and the pilot name wav files that the Japanese version makes): VOICEVOX:四国めたん
- `voicevox\` of the Japanese version has the VOICEVOX speech synthesis parts ([VOICEVOX CORE](https://github.com/VOICEVOX/voicevox_core) is under the MIT License). The terms of VOICEVOX ONNX Runtime and the VOICEVOX voice model are in `voicevox\onnxruntime\TERMS.txt` and `voicevox\models\TERMS.txt` (Japanese), and the license of the Open JTalk dictionary is in `voicevox\dict\open_jtalk_dic_utf_8-1.11\COPYING`. Credit "VOICEVOX:四国めたん" when you use the voice made with them.
- Sound effects (`sound\lap.wav`, `bestlap.wav`, `errorlap.wav`, `boot.wav`, `sector.wav`): Made for this app and can be used on the same terms as the app.
- Fonts for the cyber theme (`_internal\fonts\` next to the exe): [Orbitron](https://github.com/theleagueof/orbitron) (The Orbitron Project Authors) and [DSEG](https://github.com/keshikan/DSEG) (keshikan), both under the SIL Open Font License 1.1 (`fonts\Orbitron-OFL.txt`, `fonts\DSEG-LICENSE.txt`).

## For developers

How to run from source and build the exe. The specification is in [docs/spec.md](docs/spec.md) (Japanese).

```
pip install -r requirements.txt
python main.py                      # Run from source (--video a.mp4 lets you try it without receivers)
python main.py --quad --video q.mp4 # Try a 2x2 split video in place of an HDMI 4-in-1 receiver
python main.py --quad --fps 60      # Read the HDMI capture at 60 fps (overrides the settings; also works with the exe)
python tests/test_app.py            # Check operation with synthetic video
python tools/make_voice.py          # Make the Japanese voice (sound\voice\) with VOICEVOX (start VOICEVOX first)
python tools/get_voicevox.py        # Get the VOICEVOX CORE parts for the Japanese version into voicevox\ (you agree to the terms)
pip install pyinstaller
python tools/build_exe.py           # Build the exe in dist\d-practice-cam\ (about 300 MB)
python tools/build_exe.py --public  # Build the public zips (dist\d-practice-cam_en_<date>.zip and dist\d-practice-cam_ja_<date>.zip)
```

`tools/build_exe.py` places `sound\` (including `sound\voice\`), `voicevox\` (if present), `config.yaml` (if present), `debug.bat`, `README.md`, and `README_jp.md` next to the exe. The public build (`--public`) leaves out `config.yaml` and `sound\voice\` (`sound\` has only the sound effects), and only the Japanese zip has `voicevox\`. When `config.yaml` does not exist yet and `sound\voice\` has wav files or `voicevox\` exists, the app starts with Japanese announcements.

The Japanese voice wav files are not in this repository or in the public zips. With `voicevox\`, the app makes them when it starts. You can also make all the wav files in `sound\voice\` by starting [VOICEVOX](https://voicevox.hiroshiba.jp/) and running `python tools/make_voice.py` (Shikoku Metan, Normal, speed 1.2). Credit "VOICEVOX:四国めたん" when you distribute them.
`sound\voice\` (voice wav files, about 71 MB), `voicevox\` (about 170 MB), and `config.yaml` are not in Git.
