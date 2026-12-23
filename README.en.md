# Wonder Lantern Z fc

[简体中文](README.md) · **English**

## Unofficial performance branch · zfc-perf

Based on [WuYan-JH’s public source at 94aeca2](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/tree/94aeca23110503e0b3ac9142cc0f17f89687a82f). See the [audit and benchmarks in Chinese](docs/zfc-performance.md), [build notes](docs/building.md) and [license](licenses/Wonder-Lantern.txt).

**Stock image integration and camera testing are pending.** This branch changes the resident loader. Build a matched pair. The v2.8 downloads and instructions below describe the upstream release. The public code implements 64 MiB YF4 v1. It lacks the v2.8 Direct-ISP, NU20, Fn dial assignment, camera diagnostics and desktop app sources.

After installing the Python requirements, use `python tools/yf4.py convert input.cube LUT01.YF4` for one file or `python tools/yf4.py batch --output output/ZFC/LUT a.cube b.cube` for a new directory of verified slots. Each file uses 64 MiB plus 512 bytes.

---

## Upstream project notes

Wonder Lantern Z fc extends the **Nikon Z fc running firmware C 1.81**. Its features load from `ZFC/WL.PATCH` on an SD card, and the extension menu appears as tab 8 in the camera menu. Z fc electronic viewfinder (EVF) support is included.

**24 core features:** Custom DISP, aspect profiles, photo zebra, two-page i menu, portrait UI, M900, skin softening, soft focus, Photo LUT, film grain, date stamp, NEF format menu, custom shutter sound, 3D tracking, AF frame color, AF-C tracker, focus limit, double-Fn Auto ISO, focal length display, video orientation, video bitrate and slow motion, gyro electronic stabilization, faster MTP, 5 GHz Wi-Fi.

**Current version: v2.8.** This release adds Body diagnostics and Photo Fn assignment, expands Photo LUTs with 1 KiB Direct-ISP and 20 MiB NU20 formats, adds scopes and refines portrait and landscape Live View. It also fixes known crash and preview issues. Offline Windows and macOS tools let you compare looks on a local photo, create shutter sounds and write files directly to an SD card.

> [!NOTE]
>
> ### 💬 QQ community: `1018857819`
>
> Discuss camera features, share LUTs and sounds, or report bugs in the Nikan Zfc firmware group.

**Download v2.8:** [Full release and installation notes](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8) · [First-time loader EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH) · [Windows offline tool](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS offline tool](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

## What's new in v2.8

> [!IMPORTANT]
>
> ### ❗ Offline Windows and macOS companion tools
>
> * **Choose a LUT with live preview:** 34 built-in film looks plus custom `.cube` import. Load a local photo for a split before/after view, choose 100% / 75% / 50% / 25% strength, and switch between **3D LUT preview** (NU20 and 64 MiB final photos) and **1 KiB hardware simulation** (Direct-ISP final photos and Live View in larger-table modes).
>
> * **Export or write to SD:** Choose slot `LUT01`–`LUT16` and 1 KiB Direct-ISP, 20 MiB NU20 or 64 MiB full-table `.YF4`. The tool detects the card and writes to `ZFC/LUT/` without manual conversion or renaming.
>
> * **Prepare shutter sounds:** Four built-in examples; import MP3, WAV, M4A, OGG or FLAC, trim the waveform, remove silence, normalize, apply clipping protection and preview at 8 kHz. Export `SHUTTER.WAV` or `SHUTTER/1~4.WAV`.
>
> * **Offline operation:** Native packaging requires no Python. The UI supports Chinese/English, light/dark themes and Z fc/Z30 directory selection.
>
> * Download: [Windows x64](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS Universal](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

### Photo LUT formats and stability

* **1 KiB Direct-ISP:** `MP01`, `HS01` and `RG01` program the color matrix, tone curves, 32-sector HSL and gains in EXPEED 6 MIPU registers. Capture needs no post-capture lookup; Live View uses the same color configuration as the final photo.
* **20 MiB NU20:** Keeps `1×1` precision around neutral and skin tones, with a file about 69% smaller and loading about 3× faster than the 64 MiB full table.
* **64 MiB full tables** remain supported. All three `.YF4` formats can share the 16 Photo LUT slots.
* **Stability and preview fixes:** Addresses memory and re-entry faults with 20 MiB / 64 MiB LUTs and an `RG01` Direct-ISP Live View preview issue.

### Controls, diagnostics and Live View

* **Photo Fn and dials:** Photo Fn assignment and Photo LUT + dials allow custom Fn behavior and LUT switching with the front/rear dials. Settings are stored in `A:\WL-FNKEY.CFG`.
* **Double-Fn Auto ISO:** The detection window changes from 1 second to **0.5 seconds (500 ms)** to reduce accidental triggers.
* **Custom DISP:** Adds Luma Wave, RGB Parade, RGB Wave and RGB Hist scopes.
* **Body diagnostics:** Press OK or tap the temperature row to cycle through sensor, mainboard and wireless estimates. View/phase codes now appear as readable Chinese or English descriptions. A new LUT-format row shows the active slot and format, or a missing file. Redundant export-log and background-log rows were removed.
* **Portrait Live View:** Separates the flash and `[S]` drive icons, restores the remaining-shot count below the histogram, aligns ISO and shot count, adjusts touch regions, and refines focal-length placement.
* **Landscape Live View:** Moves focal length below the touch-focus icon and lowers the histogram to align with the exposure scale, leaving space above the remaining-shot count. This applies to stock and custom histograms whether portrait UI is enabled or not.
* Skin softening, Soft Focus, Black Mist, White Mist, Soft Light, film grain and custom shutter sounds follow recent Z30 behavior; other known issues were fixed.

## 24 features in detail

| Feature | What it does |
|---|---|
| `custom-disp` | Customize four photo Live View DISP pages with shooting information, a histogram and a stock or Type A virtual horizon; v2.8 adds Luma Wave, RGB Parade, RGB Wave and RGB Hist. |
| `aspect-profiles` | Select 4:3, 5:4, 2:1, 2.35:1, 2.39:1, or 65:24 XPAN. Includes JPEG framing, RAW playback support, and NEF XMP crop metadata. The camera's standard image-area menu may show 16:9 while a custom ratio is active. |
| `photo-zebra` | Toggle highlight zebra stripes in photo live view from the extension menu. |
| `imenu-page2` | Adds a second page to the photo i menu, for 24 slots in total. Use Custom Setting f1 to configure the second page. |
| `portrait-ui` | Rearranges photo Live View, the i menu and touch controls in portrait orientation. v2.8 refines flash, focal-length, ISO and shot-count placement. The EVF stays in landscape. Off by default. |
| `m900` | Enables exposures of up to 900 seconds in manual exposure mode. |
| `skin-soften` | Applies JPEG skin softening with Low, Medium, and Strong levels. Off by default. |
| `soft-focus` | Offers adjustable Soft Focus, Black Mist, White Mist and Soft Light effects for JPEGs. Off by default. |
| `photo-lut` | Uses SD-card LUTs for Live View and JPEGs, with 16 slots. Supports 1 KiB Direct-ISP, 20 MiB NU20 and 64 MiB full tables; large-table capture uses both cores when available. |
| `film-grain` | Adds FUJI400 or HP5-style grain to JPEGs with six strength levels. Can also write grain parameters to NEF XMP metadata. |
| `date-stamp` | Adds a film-style date stamp to JPEGs with five formats, four colors, optional glow, and portrait-aware placement. |
| `nef-menu` | Select lossless compressed, compressed, or uncompressed NEF. |
| `shutter-sound` | Uses a custom shutter sound from the SD card in silent shooting. The menu can enable, select, preview, and reload sounds. |
| `3d-tracking` | Starts 3D tracking with **OK** or a half-press in Auto-area AF (people or animals). |
| `af-frame-colour` | Shows white, green, or red focus frames for normal, in-focus, or out-of-focus states. Can be turned off in the extension menu. |
| `af-tracker` | In Auto-area AF-C, tries to track the first subject acquired on a half-press, with a fallback to the camera's standard AF. |
| `focus-lock` | Displays a focus-distance scale when the focus ring is turned. Near and far AF limits can be saved by lens serial number. |
| `iso-double-click` | On the shooting screen, press **Fn** twice within 0.5 seconds (500 ms) to toggle Auto ISO for photos and manual-exposure video. |
| `focal-length` | Displays focal length for supported CPU lenses in photo Live View, with refined placement in v2.8. |
| `video-rot` | Writes video orientation metadata based on the camera's position when recording starts. |
| `bitrate-slowmo-uncap` | Provides three bitrate settings for supported 4K and 1080p high-quality modes and extends slow-motion recording to 25 minutes. |
| `gyro-evr` | Adds gyro-assisted electronic stabilization on bodies with a supported six-axis IMU. Choose Standard, Enhanced, Stock Crop, or Off. Gyroflow data can be enabled separately. Cameras with only an accelerometer skip six-axis features. |
| `mtp-fast` | Speeds up MTP queries for media object properties. |
| `wifi-5ghz` | Requests 5 GHz Wi-Fi. Availability depends on the camera, region, and network configuration. |

## Version history

### [v2.8 · December 14, 2026](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8)

* ❗ Released offline Windows and macOS tools for comparing LUTs on local photos, creating shutter sounds and writing files directly to SD cards.
* Added 1 KiB Direct-ISP and 20 MiB NU20 Photo LUTs alongside the 64 MiB full table, with memory and preview stability fixes.
* Added Photo Fn assignment and Fn-plus-dial LUT selection; reduced the double-Fn Auto ISO interval to **0.5 seconds**.
* Added Luma Wave, RGB Parade, RGB Wave and RGB Hist scopes to Custom DISP.
* Expanded Body diagnostics with three temperature readings, readable view status and a live LUT-format row while removing redundant log controls.
* Refined portrait and landscape Live View icons, focal-length placement, ISO/shot-count layout, touch regions and histogram alignment.

### [v2.7 · December 10, 2026](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.7)

- Fixed access to the second i-menu page in portrait photo orientation.
- Added dual-core Photo LUT processing. The post-warm-up median LUT time in the camera log fell from 2291 ms to 1768 ms, about 1.30× faster.
- Fixed duplicated and misaligned Photo LUT menu rows and the initial cursor position.
- Increased the double-Fn Auto ISO shortcut interval from 450 ms to 1 second.

### [v2.6 · December 9, 2026](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.6)

- First integrated 24 extensions in one `ZFC/WL.PATCH`, with the extension menu on tab 8.
- Included the resident loader for first-time setup and a pack of 34 Photo LUTs.

## Downloads and SD card file locations

**Install the resident loader once.** After the firmware version shows `+WL`, update by replacing `ZFC/WL.PATCH` on the SD card while the camera is off. You do not need to flash `EG198581.BIN` again.

> [!TIP]
> ### 📦 [v2.8 downloads and setup](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8)
> [First-time loader EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [v2.8 WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH) · [Windows offline tool](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS universal offline tool](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)
>
> The macOS ZIP currently contains a universal executable, not an `.app` bundle; see the release notes for launch instructions.

> [!IMPORTANT]
> This build is for **Nikon Z fc C 1.81 only**. Back up the SD card and fully charge the battery before first-time setup. Cameras already showing `+WL` only need the card patch update.

| File | Put it here | Purpose |
| --- | --- | --- |
| `EG198581.BIN` | SD card root during first-time setup | Resident loader; the firmware version shows `+WL` after installation |
| `ZFC/WL.PATCH` | SD card `ZFC` folder | Extension patch; replace this file for later updates |
| `LUT01.YF4` through `LUT16.YF4` | SD card `ZFC/LUT/` folder | Photo LUT files numbered to match the 16 camera slots |
| `SHUTTER.WAV` | SD card root | One custom shutter sound |
| `1.WAV` through `4.WAV` | SD card `SHUTTER/` folder | Multiple shutter sounds selectable on the camera |

## Using the offline companion tools

> [!IMPORTANT]
> Import a local photo to compare the 34 built-in looks or a custom `.cube`, then write your chosen LUT and shutter sound directly to the SD card.
>
> Download: [Windows x64](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS Universal](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

### Launching

* **Windows x64:** Extract the ZIP and run `WonderLanternZfcTool.exe`. Windows SmartScreen may ask for confirmation on first launch.
* **macOS Apple Silicon / Intel:** The ZIP contains a universal executable named `WonderLanternZfcTool`, not an `.app` bundle. Open Terminal in the extracted folder and run:

  ```bash
  chmod +x WonderLanternZfcTool && xattr -cr WonderLanternZfcTool && ./WonderLanternZfcTool
  ```

  The tool opens its local interface in a browser.

### Choosing and writing a Photo LUT

1. Switch among the 34 built-in film looks or import a local `.cube` file.
2. Import a local photo and compare original and processed views with the split slider. Choose 100% / 75% / 50% / 25% strength and either 3D LUT preview or 1 KiB hardware simulation.
3. Choose 1 KiB Direct-ISP, 20 MiB NU20 or 64 MiB full-table output and a slot from `LUT01` to `LUT16`.
4. Insert the camera SD card and write to `ZFC/LUT/`. You can also export the `.YF4` file locally.

### Creating shutter sounds

1. Open the Shutter Sound page to preview four built-in examples or import MP3, WAV, M4A, OGG or FLAC.
2. Trim the waveform and optionally remove silence, normalize and apply clipping protection. Preview the 8 kHz output.
3. Write a single `SHUTTER.WAV` or select a slot from `SHUTTER/1~4.WAV`.

## Installation

For first-time setup, get the resident loader `EG198581.BIN` from v2.7 and the current card patch from v2.8. If the camera already shows `+WL`, update only `WL.PATCH`. [Download EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [Download v2.8 WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH)

### First-time installation

1. On the camera, open **Setup Menu → Firmware version** and confirm that it shows **C 1.81**. Use a fully charged battery and an SD card formatted in the camera. Back up the card before formatting.
2. Copy only `EG198581.BIN` to the root of the SD card for this first step. Insert the card, turn the camera on, and follow the update prompts under **Setup Menu → Firmware version**. Wait for the update to finish before turning the camera off.
3. Turn the camera back on and verify that it starts normally and that the firmware version shows a `+WL` suffix. Turn the camera off, put the card back in your computer, and remove `EG198581.BIN` from the root. Create a `ZFC` folder on the card and copy the v2.8 `WL.PATCH` into it at `ZFC/WL.PATCH`.
4. Reinsert the card, turn on the camera, and press **MENU**. The extension menu is the eighth tab.

### Updating the card patch

If the camera already has the matching resident loader, turn it off and replace `ZFC/WL.PATCH` on the card. Keep the existing settings files in the same folder.

### Placing Photo LUTs manually (or use the offline tool)

Create a `LUT` folder inside `ZFC` on the SD card. Name compatible `.YF4` files by slot, from `LUT01.YF4` through `LUT16.YF4`. For one LUT, use `ZFC/LUT/LUT01.YF4`. Select the matching slot under **Photo LUT** in menu tab 8. The [v2.8 offline tool](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8) can convert `.cube` files and write 1 KiB, 20 MiB NU20 or 64 MiB `.YF4` files directly to the card.

```text
SD card root/
└── ZFC/
    ├── WL.PATCH
    └── LUT/
        ├── LUT01.YF4
        └── LUT02.YF4
```

For manual copying of older 64 MiB tables, the [34-look download pack](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.6/zfc-photo-luts-34.zip) contains `.YF4` files in one `LUT` folder. Pick up to 16, rename them for the slots you want and copy them to `ZFC/LUT/`. The pack includes a bilingual look list and upstream licenses.

### Placing shutter sounds manually (or use the offline tool)

For a single sound, put `SHUTTER.WAV` in the SD card root. To choose between sounds on the camera, create a `SHUTTER` folder in the card root and name the files `1.WAV` through `4.WAV`, for example `SHUTTER/1.WAV`.

Use **8 kHz, mono, 16-bit PCM WAV** files with a standard 44-byte WAV header and a duration of up to approximately 1.08 seconds. In the eighth menu tab, open the shutter sound settings to enable, select, or preview a sound.

### Using the standard camera menus and shooting functions

Turn the camera off, remove the SD card containing `WL.PATCH`, and turn the camera back on. To keep shooting, insert a regular SD card.

## Source and credits

This independent Z fc port draws on the Wonder Lantern Z30 extension architecture and zfc-patchkit's Z fc research. [Wonder Lantern Z30](https://github.com/WonderLantern/wonder-lantern-z30) · [zfc-patchkit](https://github.com/PuzzleFF/zfc-patchkit)

See the [third-party notices](THIRD_PARTY_NOTICES.md).

