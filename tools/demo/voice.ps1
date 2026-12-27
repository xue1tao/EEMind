# Local speech synthesis. Run under Windows PowerShell with the zh-CN desktop voice.
$ErrorActionPreference = 'Stop'
$dest = Join-Path $PSScriptRoot '../../artifacts/demo65'
$null = New-Item -ItemType Directory -Force -Path $dest
$story = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'story.json') -Encoding UTF8 -Raw | ConvertFrom-Json
$voice = New-Object -ComObject SAPI.SpVoice
$chosen = $voice.GetVoices('Language=804') | Select-Object -First 1
if (!$chosen) { throw 'Install a zh-CN SAPI desktop voice, or supply the WAV files manually.' }
$voice.Voice = $chosen
$voice.Rate = 1
$voice.Volume = 96
Write-Host $chosen.GetDescription()
foreach ($scene in $story) {
    $output = [System.IO.Path]::GetFullPath((Join-Path $dest ($scene[0] + '.wav')))
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Format.Type = 22
    $stream.Open($output, 3, $false)
    try {
        $voice.AudioOutputStream = $stream
        $line = $scene[2]
        if ($scene.Length -gt 3) { $line = $scene[3] }
        $null = $voice.Speak($line, 16)
    } finally {
        $stream.Close()
    }
    if ((Get-Item -LiteralPath $output).Length -lt 1000) { throw "Empty audio $output" }
}
