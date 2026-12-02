# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Construye el instalador de "PDF a DXF" de principio a fin.
#
#   powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1 [-Limpio]
#
# Pasos: entorno virtual en _build\venv (requirements-build.txt) -> datos del programa
# (preparar_datos.py) -> icono -> PyInstaller (carpeta, sin consola) -> comprobación de
# subsistema GUI -> Inno Setup -> ZIP con LEEME.txt. Resultado en instalador\. Los intermedios
# quedan en _build\ (no van en el instalador).
# Nombre, versión, autor y dirección se cambian SOLO en datos_programa.py.
param(
    [switch]$Limpio
)
# Continue: los avisos que PyInstaller escribe en stderr no deben parar el script; los errores
# se detectan por el código de salida (Comprobar) y con throw.
$ErrorActionPreference = "Continue"
$Proyecto = Split-Path $PSScriptRoot -Parent
$Build = Join-Path $Proyecto "_build"
$Venv = Join-Path $Build "venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Dist = Join-Path $Build "dist"
$Salida = Join-Path $Proyecto "instalador"

function Paso($texto) { Write-Host "`n=== $texto" -ForegroundColor Cyan }
function Comprobar($que) { if ($LASTEXITCODE -ne 0) { throw "$que ha fallado (código $LASTEXITCODE)" } }

Set-Location $Proyecto
if ($Limpio) {
    Paso "Limpiando _build"
    foreach ($d in @($Venv, $Dist, (Join-Path $Build "work"))) {
        if (Test-Path $d) { Remove-Item -Recurse -Force $d }
    }
}
New-Item -ItemType Directory -Force $Build, $Salida | Out-Null

Paso "Entorno virtual de compilación"
if (-not (Test-Path $Py)) {
    & python -m venv $Venv; Comprobar "python -m venv"
}
& $Py -m pip install --disable-pip-version-check -q -r (Join-Path $Proyecto "requirements-build.txt")
Comprobar "pip install"
& $Py -c "import sys, PyInstaller; print('Python', sys.version.split()[0], '- PyInstaller', PyInstaller.__version__)"

Paso "Datos del programa (datos_programa.py)"
$Datos = & $Py (Join-Path $Proyecto "datos_programa.py") | ConvertFrom-Json
Comprobar "datos_programa.py"
$Nombre = $Datos.NOMBRE_ARCHIVO
$Version = $Datos.VERSION
Write-Host ("{0} {1} - {2}" -f $Datos.NOMBRE, $Version, $Datos.COPYRIGHT)
& $Py (Join-Path $PSScriptRoot "preparar_datos.py"); Comprobar "preparar_datos.py"

Paso "Icono"
& $Py (Join-Path $PSScriptRoot "crear_icono.py"); Comprobar "crear_icono.py"

Paso "PyInstaller (carpeta, sin consola)"
& $Py -m PyInstaller --noconfirm --clean --log-level WARN --distpath $Dist --workpath (Join-Path $Build "work") `
    (Join-Path $PSScriptRoot "PDF-a-DXF.spec")
Comprobar "PyInstaller"
$Exe = Join-Path $Dist "$Nombre\$Nombre.exe"

Paso "Comprobando que el ejecutable es de subsistema GUI (sin consola)"
$b = [IO.File]::ReadAllBytes($Exe)
$pe = [BitConverter]::ToInt32($b, 0x3C)
$sub = [BitConverter]::ToUInt16($b, $pe + 0x5C)
if ($sub -ne 2) { throw "El ejecutable no es de subsistema GUI (subsistema $sub)" }
$tam = (Get-ChildItem (Join-Path $Dist $Nombre) -Recurse | Measure-Object Length -Sum).Sum
Write-Host ("Subsistema GUI (2). Carpeta: {0:N1} MB" -f ($tam / 1MB))

Paso "Inno Setup"
$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) { throw "No se encuentra ISCC.exe (Inno Setup 6)" }
& $Iscc /Q (Join-Path $PSScriptRoot "PDF-a-DXF.iss"); Comprobar "ISCC"
$Setup = Join-Path $Salida "$Nombre-Setup-$Version.exe"

Paso "ZIP"
$Zip = Join-Path $Salida "$Nombre-Setup-$Version.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
Compress-Archive -Path $Setup, (Join-Path $Build "LEEME.txt") -DestinationPath $Zip -CompressionLevel Optimal
Get-Item $Setup, $Zip | ForEach-Object { Write-Host ("{0}  {1:N1} MB" -f $_.Name, ($_.Length / 1MB)) }
Write-Host "`nListo: $Salida" -ForegroundColor Green
