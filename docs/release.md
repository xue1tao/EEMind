# 自动化测试与 Windows 候选包

评委使用现成的完整评审包时，解压后双击「一键验收.cmd」即可。要核对版本，请打开包内的 `REVISION.txt`。开发者可以按下列步骤从 Git 检出的同一提交重新构建。

## 查看自动化结果

在 [EEMind CI](https://github.com/xue1tao/EEMind/actions/workflows/ci.yml) 选择对应提交。向 main 推送、向 main 提交拉取请求或手动运行都会启动源码检查。每个环境按顺序执行单元测试、审查基准、求解基准和七例离线验收。两个环境分别为 Windows Server 2025 搭配 Python 3.12、Ubuntu 24.04 搭配 Python 3.14。

main 分支的推送与手动运行在两组源码检查通过后启动 Windows 构建。任务摘要包含提交号、案例和文件数量、两个压缩包的 SHA-256。默认不保留云端压缩包。若需要临时下载，在 main 上手动运行并选中 `keep_candidate`，成功后可在该次运行的 Artifacts 中取得文件，配置的保留期为 7 天。

[工作流](../.github/workflows/ci.yml)使用只读仓库权限，不打标签、不创建 Release。源码测试使用仓库内脱敏数据，不读取本机 EDA 工程。UI 浏览器测试、真实工程采集和实物验证不在 CI 范围内。

## P10.5 解压后的文件检查

完整评审包内的 BUNDLE.json 记录版本号和其余随包文件的 SHA-256，构建时对照 ZIP 全部文件名。使用一键验收时，先核对清单列出的文件和 REVISION.txt，再执行案例。额外生成的报告不参与比较。若文件缺失或被编辑，请保留修改，将原始 ZIP 解压至另一个空目录复验。源码模式不需要清单。

报告顶部为提交号前 12 位和已核对的随包文件数。完整提交号见 extended.json 的 bundle.commit。文件一致性检查用于发现损坏或混用，未提供发布者签名。外层压缩包的校验值见同目录的 manifest.json 和 .sha256 文件。

## P9.8 交付一致性

候选包在解压运行后，用源码独立重跑 CubeMX 案例。对照两份 cubemx 目录的相对路径与文件 SHA-256，涵盖正常接线、接反、重映射、锁定、应用副本及官方模板。空目录、文件增减或内容差异都会中止构建。manifest.json 的 acceptance.cubemx_matching_files 单列一致文件数，和基础七例的 31 份导出分开统计。

发布前对照[赛事提交要求](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)，使用[视频发布简介](contest.md#视频发布简介)保留完整参赛话题。核对解压目录 REVISION.txt 与目标提交，使用未登录窗口检查仓库和视频是否公开可访问。旧视频覆盖核心流程，新增功能按当前评审报告复验。

## 本机复现

在 Windows x64 的 Git 仓库根目录操作。[构建环境](windows.md)需要 Git、Python 3.12、.NET Framework 编译器和指定版本的嵌入式运行时。首次下载运行时需要联网。使用缓存时也核对摘要。请先确认 `git status --short` 没有待提交的改动。下面的每条命令都应返回 0。

```powershell
python -X utf8 -m unittest discover -s tests
python -X utf8 -m tools.benchmark
python -X utf8 -m tools.solver_benchmark
python -X utf8 -m tools.judge
python -X utf8 -m tools.release_candidate --out dist/candidate
```

请在被 Git 忽略的 `dist` 下指定一个尚不存在的子目录。构建器会拒绝覆盖已有目录，发现构建期间的提交号变化或工作区改动也会停止。通过全部验证后才生成目标目录。

|文件|核对方法|
|---|---|
|`EEMind-Windows-x64.zip`|隔离安装路径，运行 11 组命令检查，覆盖异常输入、资料缺失、冲突、无解及端口占用|
|`EEMind-contest-<提交短号>.zip`|包含上述便携版、已提交源码、说明和视频。解压到含中文与空格的路径，限制 PATH 后实际执行「一键验收.cmd --no-browser」|
|`verification/judge-*/index.html`|在浏览器打开，核对每项结果和日志。脚本复查七例退出码及 31 份实际导出。该目录仅供本机查看|
|`manifest.json`、两个 `.zip.sha256`|记录完整提交号、运行时版本、验收数量、文件名、字节数和摘要|

在文件所在目录运行以下 PowerShell 命令，核对本批次的两个 ZIP。不同批次的编译时间和压缩元数据可能不同，应以对应批次的清单为准。

```powershell
$manifest = Get-Content -Raw .\manifest.json | ConvertFrom-Json
foreach ($file in $manifest.archives) {
    $actual = Get-FileHash -Algorithm SHA256 -LiteralPath $file.filename
    if ($actual.Hash -ne $file.sha256) { throw "校验失败 $($file.filename)" }
    Write-Output "通过 $($file.filename)"
}
```

## 正式发布前

核对目标提交的 CI、摘要、解压后的启动入口、演示视频与已知限制。项目源码许可由项目所有者决定，随包的 Python 许可仅覆盖相应运行时。发布时避免附带本机的验收日志、配置、工程原件或临时交接记录。
