param(
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'

$installDirectory = Join-Path $env:LOCALAPPDATA 'WslVoiceInput'
$installedSource = Join-Path $installDirectory 'WslVoiceInput.cs'
$executable = Join-Path $installDirectory 'WslVoiceInput.exe'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runValue = 'WslVoiceInput'

if (-not (Test-Path $compiler)) {
    throw "Windows C# compiler not found: $compiler"
}

Get-Process -Name 'WslVoiceInput' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue

New-Item -ItemType Directory -Path $installDirectory -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'WslVoiceInput.cs') $installedSource -Force

& $compiler /nologo /target:winexe /platform:x64 /optimize+ `
    /codepage:65001 `
    /reference:System.dll `
    /reference:System.Core.dll `
    /reference:System.Drawing.dll `
    /reference:System.Windows.Forms.dll `
    "/out:$executable" `
    $installedSource

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $executable)) {
    throw 'Failed to compile the Windows voice input helper.'
}

New-Item -Path $runKey -Force | Out-Null
New-ItemProperty -Path $runKey -Name $runValue -Value ('"{0}"' -f $executable) `
    -PropertyType String -Force | Out-Null

if (-not $NoStart) {
    Start-Process -FilePath $executable
}

Write-Output 'Windows voice input installed: F1'
Write-Output "Executable: $executable"
