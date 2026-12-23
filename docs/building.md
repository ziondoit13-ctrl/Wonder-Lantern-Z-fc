# 源码构建

本页适用于 `zfc-perf` 非官方分支。电脑端测试环境为 Linux、Python 3.13.5 和 NumPy 2.5.5。固件构建命令沿用上游 PowerShell 示例。当前分支尚未使用原厂镜像完成集成验证，未上机刷写。详见[审查与实测报告](zfc-performance.md)。

## 只在电脑上处理 LUT

此操作不需要原厂固件或 `tables.json`。在仓库根目录执行。单文件转换默认保护已有文件。需要覆盖时显式增加 `--replace`。

```bash
python -m pip install -r requirements.txt
python tools/yf4.py convert input.cube LUT01.YF4 --title "Example"
python tools/yf4.py verify LUT01.YF4
python tools/yf4.py batch --start-slot 3 --jobs 2 --output output/ZFC/LUT day.cube night.cube
```

批量命令按输入顺序生成 `LUT03.YF4`、`LUT04.YF4`。目标须为新目录，全部校验完成后才会出现。槽位范围 1 至 16，每个文件占 64 MiB 加 512 字节。默认用两个进程，低内存环境可传 `--jobs 1`。只支持标准 [0, 1] 输入域的 3D .cube，边长 2 至 65。输出是 YF4 v1。`verify` 检查版本、头长度、负载长度和负载 SHA-256，不为标题或预览块提供内容校验。

## 第 8 标签页和 24 项功能集成构建

准备 Nikon Z fc C 1.81 官方固件 `Z_fc_0181.bin`。文件 SHA-256 为 `e4cd838a215c113659416983b31dbdba8896591caacf7309170d4cc3c60bd1b6`。[Nikon 下载中心](https://downloadcenter.nikonimglib.com/en/download/fw/593.html)

将 zfc-patchkit 的 `tools/tables.json` 复制到本项目的 `src/zfc_extensions/platform/tables.json`。该文件用于本地解码，已由 `.gitignore` 排除。文件 SHA-256 为 `c14bde9fed809d5c90118866fbad8946399d64c45023f5916b582b945d910b1c`。[zfc-patchkit 来源台账](https://github.com/PuzzleFF/zfc-patchkit/blob/main/docs/V2-PROVENANCE.md)

在项目根目录执行以下 PowerShell 命令，按实际位置调整源文件路径。

```powershell
python -m pip install -r requirements.txt
Copy-Item -LiteralPath '..\zfc-patchkit\tools\tables.json' -Destination 'src\zfc_extensions\platform\tables.json'
python patch.py --source 'C:\path\to\Z_fc_0181.bin' --output output\zfc-full-menutab --card --menu-tab full
```

构建器校验官方固件的 SHA-256，然后生成配对的 `EG198581.BIN`、`ZFC/WL.PATCH` 和 JSON 校验报告。请使用空的输出目录。上游 README 和 GitHub 发布页中的下载链接指向上游发行包。新分支的加载器与卡补丁要按同一次构建的报告配对。

只需生成卡补丁时，将已有的 `EG198581.BIN` 和 `EG198581.json` 复制到新的输出目录，使用 `--card --patch-only --menu-tab full` 构建。此方式沿用已有的加载器和身份编号，无法更新原有加载器的启动逻辑。构建器会核对加载器信息，并拒绝覆盖已有的卡补丁和校验报告。

GitHub 发布说明使用[安装模板](release-installation-template.md)，每次发布都附完整的首次安装步骤和已有加载器的更新步骤。

## 源码目录与仿真测试

| 路径 | 内容 |
|---|---|
| `src/zfc_extensions/platform/` | Z fc C 1.81 固件校验、平台地址与界面资源 |
| `src/zfc_extensions/features/` | 加载器、菜单和功能模块 |
| `modules/` | ARM C 载荷源码与链接脚本 |
| `tools/` | C 载荷编译、LUT 转换与基准工具 |
| `tests/` | 构建矩阵、还原检查和 Unicorn 仿真 |

没有原厂镜像时也可以运行独立测试。运行完整固件集成测试前，将本地原厂镜像放到仓库同级的 `firmware/Z_fc_0181.bin`，或设置环境变量 `ZFC_FIRMWARE` 指向该文件。只提供匹配的独立 EG 时，原厂容器对照测试仍需原始容器。若明确提供错误的路径或文件，测试会失败。

```bash
python -B -m unittest discover -s tests -v
python -B tools/benchmark_processing.py --repeat 5 --convert --effects --preview
```

`full` 当前包含 24 项。缺少原厂镜像时跳过两个集成测试类。缺少 ARM 工具链时另跳过临时编译的特效和录像模拟测试。对于 Windows，请将工具链的 `bin` 目录加入 `PATH`，以便测试也能找到编译器和 `objcopy`。

## ARM 载荷

仓库包含已生成的七个模块。改动 `modules/` 下的代码或共享头文件后，使用 ARM GNU Toolchain 14.2.1 的 `arm-none-eabi-gcc`，并确保同目录的 `objcopy`、`readelf`、`nm` 和 `size` 可用。不同编译器版本可能生成不同字节。先用下列命令核对现有载荷，过程只写临时目录。

```bash
python -B tools/compile_payload.py all --check
```

重新生成单个模块可用 `python -B tools/compile_payload.py film_grain`。共用头文件变更后可用 `python -B tools/compile_payload.py all` 重新生成全部模块，随后再次执行 `--check` 和测试。每次构建会比较两个链接地址下的结果并检查重定位，`--check` 还会比较字节、摘要和导出符号。
