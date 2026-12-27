# 重新制作中文演示

演示片使用 Windows 便携版的真实离线操作画面。Playwright 按脚本导入工程、比较版本、求解和验证导出，在各步骤截取画面，记录控件坐标。视频合成时添加指针、裁切、平移、中文旁白、字幕及片头片尾示意图。剪辑长度不表示应用响应时间。导出窗口的本机路径已遮挡。页面采集不访问嘉立创客户端。

## 制作环境

在 Windows x64 仓库根目录工作。制作环境与应用运行环境独立，本片使用 Node.js、Playwright 1.62.1、Chrome、Python 3.12、Pillow 13、FFmpeg 7.1、微软雅黑、Consolas，以及 Windows 桌面语音 Huihui。FFmpeg 需要支持 libx264 和 AAC。命令假设 FFmpeg 在 PATH 中，也可以设置 FFMPEG 环境变量指向可执行文件。没有单独指定 EEMIND_CHROME 时，Playwright 使用其 Chromium。

1. 准备[便携版](../../docs/windows.md)。启动离线工作台，保持该终端开启。

```powershell
$env:EEMIND_OUTPUT_DIR = Join-Path $PWD 'artifacts/demo/run'
.\dist\P5.3\EEMind-Windows-x64\EEMind.exe ui --port 8864 --no-browser
```

2. 另开终端执行下列步骤。也可用手工录音覆盖各段 WAV，格式为 22050 Hz、单声道、16 位 PCM。画面和音轨的对应关系由 [story.json](story.json) 指定。

```powershell
node tools/demo/capture.cjs http://127.0.0.1:8864/
powershell.exe -NoProfile -File tools/demo/voice.ps1
python -X utf8 tools/demo/render.py --preview
python -X utf8 tools/demo/render.py
```

3. 检查 `artifacts/demo` 中的预览与遮挡，尤其是系统显示比例、字体或路径长度改变后的导出弹窗。确认未意外展示本机目录和账号。回到工作台终端按 Ctrl+C 停止。
4. 成片、封面和 SRT 输出至 `dist/P5.4`。可用 `ffmpeg -v error -xerror -i dist/P5.4/EEMind.mp4 -f null -` 全片解码检查。评审版本保存在 [docs/demo](../../docs/demo)，构建过程不会自动覆盖评审文件。

## 整理与检查离线评审包

用最新提交的源码和本地便携包生成 ZIP。构建器使用 Git 归档，不包含未提交文件。校验便携包摘要，并逐项对比包内应用代码、网页和示例是否与所选提交一致。压缩包中附有 REVISION.txt，指向对应的 GitHub 提交。

```powershell
python -X utf8 -m tools.contest_bundle
```

默认使用 `dist/P6.2/EEMind-Windows-x64.zip` 及同目录下的摘要文件。用 `--portable` 指定其他路径，或用 `--out` 选择新的输出目录。输出至 `dist/P6.2`，包括 ZIP 和 SHA-256。用全新目录解压后，在含评审入口的目录执行以下验证。最后一项需要开发者具备上述 Playwright 环境，评委可直接用浏览器打开 HTML。

```powershell
python -X utf8 -m tools.judge
python -X utf8 -m tools.judge --exe EEMind-Windows-x64/EEMind.exe
node tools/demo/player_test.cjs
```
