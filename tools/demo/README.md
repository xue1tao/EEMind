# 重新制作中文演示

## P12 新版工作台录屏

使用 c7ca458 版工作台和下文所列录制环境。先启动 python -X utf8 -m eemind ui --port 18729 --no-browser，另一个终端运行 node tools/demo/route.cjs http://127.0.0.1:18729 artifacts/route-new。输出目录需要是新目录。关闭本次启动的工作台。

录屏脚本核对两个初始错误、电源和地线锁定、四组复验、无解提示、确认解除、下载约束与撤销。导出时隐藏本机路径。保留原始 WebM 和关键截图，FFmpeg 将字幕放在操作区下方。

使用 Windows 中文桌面语音 Huihui，按以下步骤将旁白与录制时间对齐。混音脚本读取同目录字幕，保留原视频速度。将 narrated.mp4 复制到 docs/demo/route.mp4，配套字幕为 route.srt。用第 20 秒的成片帧作封面。

```powershell
& ./tools/demo/route-voice.ps1 artifacts/route-new
python tools/demo/route_mix.py artifacts/route-new
```

重新录制后按实际时间更新评审入口的 data-seek 和时间标签，复核字幕及章节。运行 node tools/demo/player_test.cjs . 验证三个视频。

## P10 补充实操

在仓库根目录启动 python -X utf8 -m eemind ui --port 18697 --no-browser。使用下述 Playwright、Chrome 和带 libass 的 FFmpeg，执行 node tools/demo/pins.cjs http://127.0.0.1:18697 artifacts/pins-new。输出目录须未使用。录制实际本机工作台，自动断言重映射冲突、双锁无解、单锁预览、生成副本和回读结果。后期只添加字幕栏，鼠标位置由录制页圆环标出。检查画面、路径、字幕和时序后，将 pins.mp4 和 pins.srt 放入 docs/demo。首版补片录自 c3b15bc 的源码工作台，无声。关闭本轮启动的工作台。

## P6.4 主视频

演示片使用 Windows 便携版的真实离线操作画面。Playwright 按脚本导入工程、比较版本、求解和验证导出，在各步骤截取画面，记录控件坐标。视频合成时添加指针、裁切、平移、中文旁白、字幕及片头片尾示意图。剪辑长度不表示应用响应时间。导出窗口的本机路径已遮挡。页面采集不访问嘉立创客户端。

## 制作环境

在 Windows x64 仓库根目录工作。制作环境与应用运行环境独立，本片使用 Node.js、Playwright 1.62.1、Chrome、Python 3.12、Pillow 13、FFmpeg 7.1、微软雅黑、Consolas，以及 Windows 桌面语音 Huihui。FFmpeg 需要支持 libx264 和 AAC。命令假设 FFmpeg 在 PATH 中，也可以设置 FFMPEG 环境变量指向可执行文件。没有单独指定 EEMIND_CHROME 时，Playwright 使用其 Chromium。

1. 准备[便携版](../../docs/windows.md)。启动离线工作台，保持该终端开启。

```powershell
python -X utf8 -m tools.release_candidate --out dist/demo-build
Expand-Archive dist/demo-build/EEMind-Windows-x64.zip -DestinationPath dist/demo-build/app
$env:EEMIND_OUTPUT_DIR = Join-Path $PWD 'artifacts/demo65/run'
.\dist\demo-build\app\EEMind-Windows-x64\EEMind.exe ui --port 8864 --no-browser
```

2. 另开终端执行下列步骤。也可用手工录音覆盖各段 WAV，格式为 22050 Hz、单声道、16 位 PCM。画面和音轨的对应关系由 [story.json](story.json) 指定。

```powershell
$report = Get-ChildItem dist/demo-build/verification -Directory -Filter 'judge-*' | Select-Object -First 1
node tools/demo/capture.cjs http://127.0.0.1:8864/ $report.FullName
powershell.exe -NoProfile -File tools/demo/voice.ps1
python -X utf8 tools/demo/render.py --preview
python -X utf8 tools/demo/render.py
```

3. 检查 `artifacts/demo65` 中的预览与遮挡，尤其是系统显示比例、字体或路径长度改变后的导出弹窗。确认未意外展示本机目录和账号。回到工作台终端按 Ctrl+C 停止。
4. 成片、封面和 SRT 输出至 `artifacts/demo65/movie`。可用 `ffmpeg -v error -xerror -i artifacts/demo65/movie/EEMind.mp4 -f null -` 全片解码检查。评审版本保存在 [docs/demo](../../docs/demo)，构建过程不会自动覆盖评审文件。更换旁白后，按实际 SRT 起点更新评审入口的章节秒数和中文 README。视频采用 P6.4 便携版与同次验收报告，工作台的电平和负载下限案例单独演示，不计入七例。

## 整理与检查离线评审包

用最新提交的源码和本地便携包生成 ZIP。构建器使用 Git 归档，不包含未提交文件。校验便携包摘要，并逐项对比包内应用代码、网页和示例是否与所选提交一致。压缩包中附有 REVISION.txt，指向对应的 GitHub 提交。

```powershell
python -X utf8 -m tools.release_candidate --out dist/contest-check
```

选择尚不存在的目录作为输出，生成 ZIP、SHA-256 和验收报告。用全新目录解压完整评审包后，在含评审入口的目录执行以下验证。最后一项需要开发者具备上述 Playwright 环境，评委可直接用浏览器打开 HTML。

```powershell
python -X utf8 -m tools.judge
python -X utf8 -m tools.judge --exe EEMind-Windows-x64/EEMind.exe
node tools/demo/player_test.cjs
```
