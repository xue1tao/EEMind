# Render the route walkthrough with a local Chinese desktop voice.
param([Parameter(Mandatory=$true)][string]$Folder)
$ErrorActionPreference='Stop'
$dest=(Resolve-Path -LiteralPath $Folder).Path
$story=Get-Content -Encoding UTF8 (Join-Path $PSScriptRoot 'route-voice.txt')
$voice = New-Object -ComObject SAPI.SpVoice
$chosen = $voice.GetVoices('Language=804') | Select-Object -First 1
if (!$chosen) { throw 'Install a zh-CN SAPI desktop voice, or supply the WAV files manually.' }
$voice.Voice = $chosen
$voice.Rate = 1
$voice.Volume = 96
Write-Host $chosen.GetDescription()
for($i=0;$i -lt $story.Count;$i++){
    $output=Join-Path $dest ("voice-$i.wav")
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Format.Type = 22
    $stream.Open($output, 3, $false)
    try {
        $voice.AudioOutputStream = $stream
        $null = $voice.Speak($story[$i], 16)
    } finally {
        $stream.Close()
    }
    if ((Get-Item -LiteralPath $output).Length -lt 1000) { throw "Empty audio $output" }
}
