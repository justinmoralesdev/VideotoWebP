# FrameConvert

Convert MP4 videos into **animated WebP** files or **numbered JPEG sequences**, ready for the web.

FrameConvert is a desktop app for macOS and Windows built with Python and PySide6. All decoding,
frame selection, scaling and color conversion is done by FFmpeg. The interface stays responsive
because every conversion runs on a background thread.

## Features

- Drag-and-drop or browse for MP4 files (`.mp4`, `.m4v`, `.mov`; H.264, H.265/HEVC and anything else your FFmpeg decodes)
- Video details: duration, resolution, frame rate (including variable-rate detection), file size, codec, audio
- Two modes: **MP4 → animated WebP** and **MP4 → JPEG sequence**
- Frame rate from 1 to 30 FPS: slider, presets (5, 10, 15, 20, 24, 30) and a custom value. Frames are never duplicated.
- Output width: Original, 480, 720, 800, 1080 px or custom. The aspect ratio is always kept.
- WebP quality (0–100), compression effort (0–6), looping (infinite, play once, custom count)
- JPEG quality (1–100), sequential names (`frame_0001.jpg`, …) in a dedicated folder per conversion
- Start/end times, typed in or set from the built-in player
- Before converting: estimated frame count, output dimensions and an estimated file size, measured by encoding a short sample
- During conversion: percentage, status, frames processed vs. expected, elapsed time, speed, and Cancel
- After converting: animated WebP preview with frame stepping, a JPEG thumbnail gallery with a frame inspector,
  a side-by-side **original vs. converted** comparison, file size, conversion time and frame count
- Never overwrites without asking (*Replace* moves the old output to the Trash/Recycle Bin, or choose *Keep both*)
- Cancelled or failed conversions leave nothing behind

## Requirements

- Python **3.12+**
- **FFmpeg and FFprobe** (any recent version, 5.1 or newer recommended)
- Python packages from `requirements.txt` (PySide6, Pillow)

### Installing FFmpeg

**macOS (Homebrew)**

```bash
brew install ffmpeg
```

**Windows (any one of these)**

```powershell
winget install Gyan.FFmpeg
# or
choco install ffmpeg
# or
scoop install ffmpeg
```

You can also download a build from <https://www.gyan.dev/ffmpeg/builds/>, unzip it (for example to
`C:\ffmpeg`), and either add `C:\ffmpeg\bin` to your `PATH` or select that folder in
**Settings → FFmpeg → Folder**.

Check the installation in a new terminal:

```bash
ffmpeg -version
ffprobe -version
```

FrameConvert looks for FFmpeg in this order: the folder set in Settings, then the
`FRAMECONVERT_FFMPEG_DIR` environment variable, then your `PATH`, then common install locations
(`/opt/homebrew/bin`, `/usr/local/bin`, `C:\ffmpeg\bin`, WinGet, Chocolatey and Scoop folders). If
nothing is found, the app shows a message explaining what to install.

#### About WebP support in FFmpeg

Animated WebP is encoded by **libwebp** in one of two ways:

1. **FFmpeg's `libwebp_anim` encoder**, used whenever your FFmpeg build includes it (Windows builds
   from gyan.dev and most Linux packages do).
2. **Pillow's bundled libwebp**: some FFmpeg builds, including **current Homebrew builds**, ship
   without libwebp. FFmpeg then still decodes, selects, scales and color-converts the frames, and
   streams them one at a time through a pipe into Pillow's libwebp encoder, so the whole video is
   never held in memory.

Both paths use the same libwebp settings and produce the same kind of file. **Settings → Animated WebP
encoder** shows which one is active and lets you force one. To check your FFmpeg build:
`ffmpeg -hide_banner -encoders | grep webp` (Windows: `findstr webp`).

## Setup

```bash
git clone https://github.com/justinmoralesdev/VideotoWebP.git
cd VideotoWebP

# macOS
python3.12 -m venv .venv
source .venv/bin/activate

# Windows (PowerShell)
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

## Running

```bash
python main.py
# or open a file right away:
python main.py "/path/to/my video.mp4"
```

Shortcuts: **Space** plays or pauses the source video, **Ctrl/Cmd+O** opens a file, and
**Ctrl/Cmd+Enter** starts the conversion. In the frame inspector, **← / →** step through frames.

## Conversion settings explained

### Frame rate (1–30 FPS)

Sets how many frames are taken from each second of video. The output never exceeds **30 FPS**.

- Frames are chosen by timestamp. Time is divided into slots of `1 / FPS` seconds, and the first real
  video frame in each slot is kept. Frames are **never duplicated** to reach a rate.
- If the source has a lower frame rate than you selected (for example 12 FPS when you chose 24), the
  source rate is used and the app tells you so.
- For variable-frame-rate videos (phone and screen recordings), frames are still picked by their
  real timestamps. Pauses in the video stay pauses in the animation, and no frames are invented.
- Kept frames are re-timed to the start of their slot, so the animation plays evenly.

Lower rates give smaller files: 10–15 FPS works well for most web animations, and 24–30 FPS suits
smooth motion.

### Output width

Original, 480, 720, 800, 1080 px, or a custom width. Height follows from the source aspect ratio,
including rotation metadata from phones and non-square pixels. Presets never upscale: if the video
is narrower than the preset, its original width is kept. A custom width may upscale, and the app
warns that this adds file size without adding detail. Scaling uses Lanczos filtering.

### Time range

Start and end times accept `m:ss.mmm`, `h:mm:ss.mmm` or plain seconds (e.g. `12.5`). Use
**Set start / Set end** under the player to take the current playback position, and **Full video**
to reset.

### Animated WebP

| Setting | Range | Default | Meaning |
|---|---|---|---|
| Quality | 0–100 | 80 | Lossy quality. 75–85 is a good web balance; above 90 files grow quickly. |
| Compression effort | 0–6 | 6 | libwebp "method". Higher means smaller files but slower encoding. Level 6 can take many times longer than level 4 for only a few percent of savings. Use 4 for long or large clips. |
| Looping | Infinite / Play once / Custom | Infinite | Custom sets how many times the animation plays. |

Audio is always removed, as WebP has no audio.

### JPEG sequence

| Setting | Range | Default | Meaning |
|---|---|---|---|
| Quality | 1–100 | 90 | Mapped to FFmpeg's MJPEG quality scale (100 ≈ best, 90 ≈ very high). |

Frames are written to a new folder named after the video (`<video>_frames`) as `frame_0001.jpg`,
`frame_0002.jpg`, and so on. More digits are added automatically for very long sequences. You can
change the `frame_` prefix in Settings.

### Color accuracy

Colors are not graded, sharpened or saturated. FrameConvert reads the source's color matrix and
range (BT.709 for HD, BT.601 for SD, limited or full range) and converts precisely to what each
format stores: BT.601 limited-range YUV for lossy WebP and BT.601 full-range YUV for JPEG. Skipping
this step is the usual cause of the "colors look slightly off" problem with converted video.

HDR videos (PQ/HLG) are converted without tone mapping, so highlights may look flat. The app shows
a notice for such files.

### Estimated file size

After you change settings, FrameConvert encodes a short sample (about 12 frames) from the middle of
your range and scales the result to the full frame count. It is an estimate: scenes with more motion
or detail than the sample will come out larger.

## Project structure

```
main.py                    App entry point
requirements.txt
ui/
  main_window.py           Window layout and app flow
  upload_widget.py         Drag-and-drop area and video details
  settings_widget.py       Mode, FPS, range, size, WebP/JPEG and output settings
  preview_widget.py        Player, WebP preview, JPEG gallery, comparison, summary tiles
  progress_widget.py       Progress display and cancel
  settings_dialog.py       App preferences (save location, FFmpeg, encoder)
  theme.py / widgets.py    Dark theme and shared widgets
core/
  ffmpeg_manager.py        Finding FFmpeg/FFprobe, cancellable subprocesses
  video_info.py            FFprobe metadata and single-frame decoding
  filters.py               Frame selection, scaling and color-conversion filters
  converter_base.py        Shared command building, progress and cancellation
  webp_converter.py        Animated WebP (FFmpeg libwebp_anim or Pillow libwebp)
  jpeg_converter.py        JPEG sequences
  options.py               Settings data classes and helpers
workers/
  conversion_worker.py     QThread conversion worker, thread-pool tasks, size estimates
utils/
  file_utils.py            Naming, collision handling, safe replacement, formatting
  validators.py            File, time and range validation
  webp_info.py             Reads frame count, durations and loop count from WebP files
assets/icons/              SVG icons
tests/                     End-to-end tests on generated MP4 files
```

## Tests

The tests generate real H.264 MP4 files with FFmpeg (1080p with audio, 12 FPS, variable frame
rate, and a solid color clip). They then convert them and check frame counts, file names,
dimensions, frame timing, loop counts, colors, cancellation cleanup and overwrite protection.

```bash
python -m unittest discover -s tests -v
```

## Troubleshooting

- **"FFmpeg could not be found"**: install FFmpeg (see above). If it is installed somewhere unusual,
  set its folder in **Settings → FFmpeg**. On macOS, apps opened from Finder don't see your shell
  `PATH`, which is why FrameConvert also checks the Homebrew folders directly.
- **"This FFmpeg build has no libwebp encoder"**: you forced the FFmpeg encoder in Settings. Switch
  back to **Automatic** to use Pillow's libwebp, or install an FFmpeg build that includes libwebp.
- **The source video doesn't play in the preview**: in-app playback uses Qt Multimedia, which may
  not support every codec. Conversion uses FFmpeg directly and still works.
- **WebP encoding is slow**: lower *Compression effort* to 4. Files are usually only a few percent
  larger and encoding is many times faster.
