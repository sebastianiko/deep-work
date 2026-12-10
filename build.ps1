# Baut DeepWork.exe, installiert sie nach %LOCALAPPDATA%\Programs\DeepWork
# und legt einen Startmenue-Eintrag "Deep Work" an. Aufruf:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$target = Join-Path $env:LOCALAPPDATA "Programs\DeepWork"
$exe = Join-Path $target "DeepWork.exe"
# Alte Installation unter dem frueheren Namen "Bildschirmsperre"
$oldTarget = Join-Path $env:LOCALAPPDATA "Programs\Bildschirmsperre"
$oldLink = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Bildschirmsperre.lnk"

if (-not (Test-Path icon.ico)) {
    @'
from PIL import Image, ImageDraw
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((32, 32, S - 32, S - 32), radius=200, fill="#14213d")
d.arc((332, 190, 692, 590), 180, 360, fill="#fca311", width=84)
d.rectangle((332, 386, 416, 500), fill="#fca311")
d.rectangle((608, 386, 692, 500), fill="#fca311")
d.rounded_rectangle((246, 470, 778, 836), radius=70, fill="#fca311")
d.ellipse((462, 570, 562, 670), fill="#14213d")
d.rounded_rectangle((490, 620, 534, 750), radius=20, fill="#14213d")
img.save("icon.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
'@ | py -
}

py -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name DeepWork `
    --icon "$PSScriptRoot\icon.ico" --add-data "$PSScriptRoot\icon.ico;." `
    --distpath build\dist --workpath build\work --specpath build DeepWork.pyw
if ($LASTEXITCODE -ne 0) { throw "PyInstaller ist fehlgeschlagen." }

if (Get-Process DeepWork, Bildschirmsperre -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $exe -or $_.Path -like "$oldTarget\*" }) {
    throw "Deep Work (bzw. die alte Bildschirmsperre) laeuft noch. Bitte beenden und das Skript erneut starten."
}
# Kopie im Projektordner (die .exe braucht den Ordner _internal neben sich)
Remove-Item -Recurse -Force _internal -ErrorAction SilentlyContinue
Remove-Item -Force Bildschirmsperre.exe -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force build\dist\DeepWork\* .

New-Item -ItemType Directory -Force $target | Out-Null
Remove-Item -Recurse -Force (Join-Path $target "_internal") -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force build\dist\DeepWork\* $target
if (-not (Test-Path (Join-Path $target "config.json"))) {
    # bisherige Einstellungen uebernehmen: zuerst aus der alten Installation, sonst aus dem Projektordner
    $oldConfig = Join-Path $oldTarget "config.json"
    if (Test-Path $oldConfig) { Copy-Item $oldConfig $target }
    elseif (Test-Path config.json) { Copy-Item config.json $target }
}

# Alte Installation und alten Startmenue-Eintrag entfernen
Remove-Item -Recurse -Force $oldTarget -ErrorAction SilentlyContinue
Remove-Item -Force $oldLink -ErrorAction SilentlyContinue

$link = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Deep Work.lnk"
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $target
$shortcut.Description = "Deep Work: Programme und Webseiten fuer eine festgelegte Zeit sperren"
$shortcut.Save()
Write-Host "Installiert: $exe"
Write-Host "Startmenue:  $link"
