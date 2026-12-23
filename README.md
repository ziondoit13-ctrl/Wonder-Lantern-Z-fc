# Wonder Lantern Z fc

**简体中文** · [English](README.en.md)

## 非官方优化分支 · zfc-perf

基于 [WuYan-JH 的公开源码 94aeca2](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/tree/94aeca23110503e0b3ac9142cc0f17f89687a82f)。[EVF 离眼黑屏排查与测试记录](docs/evf-black-screen.md) · [审查报告与性能实测](docs/zfc-performance.md) · [构建与测试](docs/building.md) · [原始许可](licenses/Wonder-Lantern.txt)

**尚未使用原厂镜像做集成测试，也未上机验证。** 此分支更新了加载器，需配套构建。下方 v2.8 下载和安装说明属于上游发布版。公开源码支持 64 MiB YF4 v1，未包含 v2.8 的 Direct-ISP、NU20、Fn 拨轮分配、机身诊断和桌面应用源码。

可直接在电脑上运行转换工具。安装依赖后，单文件用 `python tools/yf4.py convert input.cube LUT01.YF4`，多文件用 `python tools/yf4.py batch --output output/ZFC/LUT a.cube b.cube`。批量输出目录需要是新目录。每个文件占 64 MiB 加 512 字节。

---

## 上游项目说明

Wonder Lantern Z fc 面向 **Nikon Z fc C 1.81**，通过 SD 卡上的 `ZFC/WL.PATCH` 加载机身扩展功能。扩展菜单位于主菜单第 8 个标签页，Z fc 电子取景器（EVF）已完成适配。

**24 项核心功能：** 自定义 DISP、扩展画幅、照片斑马纹、双页 i 菜单、竖屏界面、M 档 900 秒、磨皮、柔焦、照片 LUT、胶片颗粒、日期水印、NEF 格式菜单、自定义快门声音、3D 跟踪、对焦框颜色、AF-C 跟踪器、对焦范围锁、双击 Fn 切自动 ISO、焦距显示、视频方向、视频码率与慢动作、陀螺仪电子防抖、MTP 加速、5 GHz Wi-Fi。

**当前版本：v2.8。** 在原有 24 项核心功能的基础上，本版新增机身诊断与拍照 Fn 按键分配，扩展照片 LUT（支持 1 KiB 硬件直出与 20 MiB NU20）、示波器和竖屏/横屏取景布局优化，修复已知崩溃与预览问题，并同步发布 **Windows / macOS 离线配套桌面工具**，支持导入本地照片实时预览对比、挑选喜欢的 LUT 与快门声音并一键直写 SD 卡。

>
> ### 💬 Nikan Zfc 固件交流群：`1018857819`
>
> 欢迎交流机身扩展、分享 LUT 和快门声，或反馈问题。

**下载 v2.8：** [完整更新与安装说明](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8) · [首次安装加载器 EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH) · [Windows 离线工具](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS 离线工具](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

## v2.8 更新内容

>
> ### ❗ 重点更新：Windows / macOS 离线配套桌面工具
>
> * **实时预览挑选喜欢的照片 LUT**：内置 34 款预编译胶片风格，支持拖入自定义 `.cube` 文件；可导入自己的本地照片进行**实时分屏对比**，自由切换 100% / 75% / 50% / 25% 四档强度与 **3D LUT 预览 / 1 KiB 硬件模拟**，直观挑出最满意的色彩风格（**3D LUT 预览**对应 NU20 与 64 MiB 模式的成片；**1 KiB 硬件模拟**对应 Direct-ISP 成片及高规格表模式的实时取景）。
>
> * **三种格式按需导出与一键直写 SD 卡**：挑好后直接选择槽位（`LUT01`～`LUT16`）与格式（1 KiB Direct-ISP、20 MiB NU20 或 64 MiB 完整表），插入 SD 卡后自动识别盘符并一键写入 `ZFC/LUT/`，无需手动转换或重命名。
>
> * **可视化定制快门声音**：内置 4 款官方示例，支持导入 MP3、WAV、M4A、OGG、FLAC；支持波形裁剪、自动去静音、归一化、防爆音和 8 kHz 实机音质试听，一键输出 `SHUTTER.WAV` 或 `SHUTTER/1~4.WAV`。
>
> * **零依赖纯离线运行**：原生打包无需安装 Python，支持中英双语、浅色/深色主题及 Z fc / Z30 目录切换。
>
> * 立即下载：[Windows 64 位](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS 通用版](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

### 照片 LUT：三种格式与稳定性修复

* **1 KiB Direct-ISP 硬件直出**：`MP01`、`HS01` 和 `RG01` 将色彩矩阵、曲线、32 扇区 HSL 与增益写入 EXPEED 6 MIPU 硬件寄存器。拍照不需再执行查表，实时取景与成片使用同一套色彩配置。

* **20 MiB NU20 非均匀表**：在中性色和肤色区域保留 `1×1` 精度；相比 64 MiB 完整表，文件缩小约 69%，加载速度约提升 3 倍。

* **64 MiB 完整表**继续支持。三种格式均为 `.YF4`，可在 16 个照片 LUT 槽位中混装。

* **稳定性与实时取景修复**：修复 20 MiB / 64 MiB 照片 LUT 内存与重入异常，以及 `RG01` 硬件直出实时取景预览问题。

### 机身操作、诊断与取景优化

* **拍照 Fn 按键与拨盘**：新增 **Photo Fn assignment** 和 **Photo LUT + dials**，可自定义拍照 Fn 按键，并配合前后拨盘切换 LUT；配置保存到 `A:\WL-FNKEY.CFG`。

* **双击 Fn 切自动 ISO 间隔优化**：两次短按的判定窗口由 1 秒调整为 **0.5 秒（500 ms）**，在保持快捷切换的同时减少误触。

* **Custom DISP 新增示波器**：新增 **Luma Wave**（亮度波形）、**RGB Parade**（分量波形）、**RGB Wave**（叠加波形）与 **RGB Hist**（RGB 直方图）。

* **机身诊断（Body diagnostics）全面改进**：
  * **温度估值**：支持按 OK 或点击该行，在「传感器」「主板」「无线」三项读数间循环切换并完整显示（如 `传感器 25°C (1/3)`）。
  * **视图状态**：将原有的状态代码改为直观的中英文描述（如 `屏幕 拍照`、`取景器 视频 i菜单`）。
  * **新增「LUT格式」行**：在菜单底部显示当前生效的照片 LUT 槽位与格式（`关闭`、`#XX 1K 直出`、`#XX 20M NU20`、`#XX 64M YUV444` 或 `#XX 文件缺失`）。
  * **界面精简**：移除冗余的「导出日志」与「后台日志」两行，保留核心诊断信息。

* **竖屏取景优化**：
  * 分离顶部第 1 行闪光灯图标与 `[S]` 驱动模式图标，避免重叠或裁切。
  * 恢复并下移底部「剩余张数」至直方图下方；对齐底部 ISO 与剩余张数并调整触控区域，解决高位 ISO 碰撞。
  * 将焦距显示（如 `16mm`）向左上方微调，对齐到触控对焦图标正下方。

* **横屏取景对齐**：
  * 将横屏界面的焦距显示（如 `16mm`）向左微调，对齐到触控对焦图标正下方。
  * 将横屏界面的直方图整体下移，使其底部与右侧曝光标尺 `-` 刻度平齐，同时在下方剩余张数上方保留清晰间距（适配原厂单色直方图与自定义 RGB/亮度直方图，无论竖屏界面是否开启均生效）。

* 磨皮、柔焦、黑柔、白柔、柔光、胶片颗粒和自定义快门声音与 Z30 的近期实现保持一致，并修复已知问题。

## 24 项功能一览

| 功能 | 说明与使用方式 |
| ----- | ----- |
| 自定义 DISP | 自定义照片取景的四个 DISP 页面（0–3）。每页独立控制详细信息、直方图和水平仪（关闭、原厂样式或 Type A）；v2.8 新增 Luma Wave（亮度波形）、RGB Parade（分量波形）、RGB Wave（叠加波形）与 RGB Hist（RGB 直方图）。 |
| 扩展画幅 | 从扩展画幅菜单选择 4:3、5:4、2:1、2.35:1、2.39:1 或 65:24 XPAN，也可关闭回到原厂画幅。自定义档使用原厂 16:9 作为工作档位，原厂菜单可能仍显示 16:9。包含 JPEG 构图、RAW 回放适配和 NEF XMP 裁切信息。 |
| 照片斑马纹 | 在照片取景中显示高亮斑马纹，通过扩展菜单独立控制。 |
| 双页 i 菜单 | 照片 i 菜单扩展为两页共 24 个格位，支持通过自定义设定 f1 配置第 2 页。 |
| 竖屏界面 | 竖握时重新布局照片后屏取景信息、竖版 i 菜单和相关触控区域（v2.8 优化闪光灯图标、焦距位置、底部 ISO 与剩余张数布局及触控区域）。EVF 保留横排，功能默认关闭。 |
| M 档 900 秒 | 在 M 曝光模式启用长曝光选项，最长 900 秒。 |
| 磨皮 | 拍摄 JPEG 时应用人像柔肤。扩展菜单可选关闭、低、中、强，默认关闭。 |
| 柔焦 | 拍摄 JPEG 时应用柔焦效果。可选柔焦、黑柔、白柔或柔光风格以及低、中、强档位，默认关闭。 |
| 照片 LUT | 从 SD 卡读取 LUT 用于取景预览和 JPEG 直出，支持 16 个槽位（`ZFC/LUT/LUT01.YF4` 至 `LUT16.YF4`）。支持 1 KiB Direct-ISP 硬件直出、20 MiB NU20 非均匀表和 64 MiB 完整表（拍摄套色优先使用双核），三种格式可混装。 |
| 胶片颗粒 | 为 JPEG 添加 FUJI400 或 HP5 风格胶片颗粒，强度 1–6。可选把颗粒参数写入 NEF 的 XMP 数据。 |
| 日期水印 | 在 JPEG 右下角叠加胶片风格日期，提供 5 种格式和 4 种颜色，可选光晕，并随竖拍转向。 |
| NEF 格式菜单 | 从扩展菜单选择无损压缩、压缩或未压缩 NEF。 |
| 自定义快门声音 | 在静音拍摄流程中使用 SD 卡上的自定义快门声音。菜单提供开关、选槽、预听和重新加载。 |
| 3D 跟踪 | 在自动区域 AF 的人物或动物模式下，用 OK 或半按快门开始 3D 跟踪。 |
| 对焦框颜色 | 使用白色、绿色、红色分别表示普通、合焦与失焦状态，扩展菜单可关闭。 |
| AF-C 跟踪器 | 自动区域 AF-C 下尝试锁定半按时首先合焦的目标，跟踪失败时交回原厂 AF。 |
| 对焦范围锁 | 转动对焦环时显示距离标尺，支持按镜头序列号保存对焦近限与远限，限制自动对焦范围。 |
| 双击 Fn 切自动 ISO | 在拍摄画面两次短按机身 Fn 键即可切换自动 ISO，两次按下的间隔上限为 0.5 秒（500 ms）。支持照片和视频 M 档。 |
| 焦距显示 | 照片取景时为支持的 CPU 镜头显示当前焦距（v2.8 已优化横屏与竖屏对齐位置）。 |
| 视频方向 | 以开始录制时的相机方向为准，写入视频方向元数据。 |
| 视频码率与慢动作 | 机内提供三档码率设置，适用于对应的 4K/1080p 高画质模式，并将慢动作录像时长上限扩展至 25 分钟。 |
| 陀螺仪电子防抖 | 在支持的六轴 IMU 机身上使用陀螺仪电子防抖。启用录像电子减震后可选标准、增强、原厂裁切或关闭，并可单独启用 Gyroflow 数据。只有加速度计的机身会跳过六轴功能。 |
| MTP 加速 | 缩短通过 MTP 查询相机媒体对象属性列表的时间。 |
| 5 GHz Wi-Fi | 通过无线配置路径请求启用 5 GHz。实际可用频段取决于机身、地区和网络配置。 |

## 版本记录

### [v2.8 · 2026-12-14](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8)

❗ **重点新增：发布 Windows / macOS 离线配套桌面工具**，支持导入本地样片实时分屏预览挑选喜欢的照片 LUT、制作自定义快门声音并一键直写 SD 卡。

* 新增 1 KiB Direct-ISP 硬件直出和 20 MiB NU20 照片 LUT，保留 64 MiB 完整表，三种格式可混用，并修复挂载/预览稳定性问题。

* 新增拍照 Fn 按键分配，支持 Fn 配合前后拨盘切换照片 LUT；双击 Fn 切自动 ISO 判定间隔调整为 **0.5 秒**。

* Custom DISP 新增 Luma Wave、RGB Parade、RGB Wave 和 RGB Hist 四种示波器。

* 新增机身诊断页面，支持点击循环切换三路温度估值、直观中文视图状态及实时 **LUT格式** 显示，并精简冗余日志项。

* 优化竖屏与横屏取景界面：修复竖屏闪光灯/驱动图标重叠、恢复剩余张数并优化底部布局；对齐横屏与竖屏焦距显示，以及横屏直方图下移对齐曝光标尺。

### [v2.7 · 2026-12-10](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.7)

* 修复竖屏拍照时 i 菜单无法翻到第二页。

* 照片 LUT 加入双核并行处理；机身日志中的预热后套色中位时间由 2291 毫秒降至 1768 毫秒，约快 1.30 倍。

* 修复照片 LUT 菜单行名重复、错位和初始光标位置问题。

* 双击 Fn 切换自动 ISO 的按键间隔上限由 450 毫秒放宽至 1 秒。

### [v2.6 · 2026-12-09](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.6)

* 首次以单个 `ZFC/WL.PATCH` 集成 24 项扩展功能，扩展菜单位于主菜单第 8 个标签页。

* 提供首次安装所需的常驻加载器，以及 34 款照片 LUT 下载包。

## 下载与 SD 卡文件位置

**加载器只需安装一次。** 固件版本出现 `+WL` 后，日常升级只需在相机关机时替换 SD 卡上的 `ZFC/WL.PATCH`，无需重新刷入 `EG198581.BIN`。

>
> ### 📦 [v2.8 完整发布页](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/tag/v2.8)
>
> [首次安装加载器 EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [v2.8 WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH) · [Windows 离线工具](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS 通用版离线工具](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)
> 本版仅适用于 **Nikon Z fc C 1.81**。首次安装前请备份 SD 卡、充满电；已有 `+WL` 的机身只更新卡补丁。

| 文件 | 放置位置 | 用途 |
| ----- | ----- | ----- |
| `EG198581.BIN` | 首次安装时放在 SD 卡根目录 | 常驻加载器；安装后固件版本显示 `+WL` |
| `ZFC/WL.PATCH` | SD 卡 `ZFC` 目录 | 扩展功能卡补丁；以后升级只需替换此文件 |
| `LUT01.YF4` ～ `LUT16.YF4` | SD 卡 `ZFC/LUT/` 目录 | 照片 LUT，按编号对应机身上的 16 个槽位 |
| `SHUTTER.WAV` | SD 卡根目录 | 单个自定义快门声音 |
| `1.WAV` ～ `4.WAV` | SD 卡 `SHUTTER/` 目录 | 多个快门声音，可在机身上切换 |

## 配套离线桌面工具使用说明

> **推荐使用离线配套桌面工具**：导入自己的本地样片即可实时预览对比 34 款内置风格或自定义 `.cube` 效果，挑好喜欢的 LUT 与快门声后一键直写 SD 卡，省去手动转换和重命名。
> 下载：[Windows 64 位](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-win64.zip) · [macOS 通用版](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WonderLanternZfcTool-macOS-universal.zip)

### 启动方式

* **Windows（64 位）**：解压压缩包后双击 `WonderLanternZfcTool.exe` 即可打开界面（首次运行如遇 SmartScreen 提示，点击「更多信息 → 仍要运行」）。

* **macOS（Apple Silicon / Intel 通用版）**：压缩包内为通用版可执行文件 `WonderLanternZfcTool`（并非 `.app` 应用包）。因未公证，首次运行请在终端进入解压目录执行：

  ```bash
  chmod +x WonderLanternZfcTool && xattr -cr WonderLanternZfcTool && ./WonderLanternZfcTool
  ```

  也可在 Finder 中右键选择「打开」，启动后会自动在浏览器中打开本地操作界面。

### 挑选照片 LUT 并写入 SD 卡

1. 打开工具后，在左侧直接切换内置的 **34 款胶片风格**，或拖入本地 `.cube` 文件。

2. 点击或拖入一张自己的实拍样片，即可通过**实时分屏滑杆**直观对比原图与套色后的效果，并切换 **100% / 75% / 50% / 25%** 强度及 **3D LUT 预览 / 1 KiB 硬件模拟**，挑选出最喜欢的风格。

3. 选择导出格式（**1 KiB 硬件直出**零延迟推荐、**20 MiB NU20** 省空间推荐，或 **64 MiB 完整表**成片最还原）与机身槽位（`LUT01`～`LUT16`）。

4. 将相机 SD 卡插入电脑，点击识别并一键直写即可自动存入 `ZFC/LUT/`（也支持单独导出 `.YF4` 文件到本地）。

### 制作自定义快门声音

1. 切换到「快门声音」页面，可直接试听内置 4 款示例，或拖入 MP3、WAV、M4A、OGG、FLAC 音频。

2. 在波形图上拖动裁剪出想要的快门片段，按需开启自动去静音、归一化与防爆音，并点击 **8 kHz 试听** 确认实机回放听感。

3. 选择写入单音效（`SHUTTER.WAV`）或 1～4 号槽位（`SHUTTER/1~4.WAV`），一键写入 SD 卡即可。

## 安装与使用

本版适用于 **Nikon Z fc C 1.81**。首次安装需准备常驻加载器与卡补丁，已显示 `+WL` 的机身直接替换 `WL.PATCH` 即可：[下载 EG198581.BIN](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.7/EG198581.BIN) · [下载 v2.8 WL.PATCH](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.8/WL.PATCH)

### 第一次安装

1. 在相机的「设定菜单 → 固件版本」确认机身为 **C 1.81**，准备充满电的电池和一张在相机中格式化的 SD 卡。格式化前请先备份卡内文件。

2. 先只把 `EG198581.BIN` 放到 SD 卡根目录。插卡开机，在「设定菜单 → 固件版本」中按屏幕提示执行更新，等更新结束后再关机。

3. 重新开机，确认相机正常启动且固件版本显示 `+WL` 后缀。确认后关机，将 SD 卡插回电脑，移除根目录的 `EG198581.BIN`。在卡根目录创建 `ZFC` 文件夹，将 v2.8 的 `WL.PATCH` 复制进去，确认路径为 `ZFC/WL.PATCH`。

4. 插卡开机，按 **MENU** 打开主菜单，第 8 个标签页即为扩展菜单。

### 已有配套加载器

相机关机后，在电脑上将对应的 `WL.PATCH` 复制到 SD 卡的 `ZFC` 文件夹，插卡开机即可。更新卡补丁时只替换 `WL.PATCH`，保留同目录下的设置文件。

### 手动放置照片 LUT（也可通过离线工具一键写入）

1. 关机后取出 SD 卡，在电脑上打开卡根目录的 `ZFC` 文件夹，在里面新建一个 `LUT` 文件夹。

2. 将兼容的 `.YF4` 文件复制进去，按想使用的槽位命名。例如第 1 槽用 `LUT01.YF4`，第 2 槽用 `LUT02.YF4`，最多可放到第 16 槽 `LUT16.YF4`。只使用一个 LUT 时，放入 `LUT01.YF4` 即可。

3. 插卡开机，在主菜单第 8 个标签页打开「照片 LUT」，选择与文件名对应的槽位。

```text
SD 卡根目录/
└── ZFC/
    ├── WL.PATCH
    └── LUT/
        ├── LUT01.YF4
        └── LUT02.YF4
```

如果偏好直接手动拷贝旧版 64 MiB 完整表，也可下载 Z30 内置的 34 款 LUT 转换包（解压后挑选最多 16 款按 `LUT01.YF4`～`LUT16.YF4` 重命名复制到 `ZFC/LUT/`，压缩包附有中英文风格清单和上游许可）：[下载 34 款 LUT](https://github.com/WuYan-JH/Wonder-Lantern-Z-fc/releases/download/v2.6/zfc-photo-luts-34.zip)

### 手动放置快门音效（也可通过离线工具一键写入）

把单个音效存为 SD 卡根目录下的 `SHUTTER.WAV`。如果想在机身上切换音效，可以在卡根目录新建 `SHUTTER` 文件夹，将文件命名为 `1.WAV` 至 `4.WAV`，例如 `SHUTTER/1.WAV`。

文件使用 **8 kHz、单声道、16 位 PCM WAV**，时长最多约 1.08 秒，使用标准 44 字节 WAV 文件头。插卡开机后，在第 8 标签页的快门声音设置中启用、选择或预听音效。

### 取卡后使用原厂功能

关机并取出装有 `WL.PATCH` 的 SD 卡，重新开机后，相机即可使用原厂菜单和拍摄功能。需要拍摄时，可以换上一张普通 SD 卡。

## 来源与发布

本项目参考 Wonder Lantern Z30 的扩展架构，并结合 zfc-patchkit 对 Z fc 的研究。此仓库维护的是独立的 Z fc 集成版。

* [WonderLantern/wonder-lantern-z30](https://github.com/WonderLantern/wonder-lantern-z30)

* [PuzzleFF/zfc-patchkit](https://github.com/PuzzleFF/zfc-patchkit)

请查看 [第三方说明](THIRD_PARTY_NOTICES.md)。
