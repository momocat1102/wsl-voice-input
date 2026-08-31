$ErrorActionPreference = 'Stop'

$installDirectory = Join-Path $env:LOCALAPPDATA 'WslVoiceInput'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runValue = 'WslVoiceInput'

Get-Process -Name 'WslVoiceInput' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue

Remove-ItemProperty -Path $runKey -Name $runValue -ErrorAction SilentlyContinue
Remove-Item -Path $installDirectory -Recurse -Force -ErrorAction SilentlyContinue

Write-Output 'Windows voice input removed.'
