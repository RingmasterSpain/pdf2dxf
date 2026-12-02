# -*- mode: python ; coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# PyInstaller: "PDF a DXF" en modo carpeta (onedir), sin consola, sin UPX.
#   (lo lanza empaquetado\construir.ps1; rutas relativas a esta carpeta. Antes hay que
#    ejecutar empaquetado\preparar_datos.py, que genera _build\version_info.txt)
import os
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

AQUI = os.path.abspath(SPECPATH)
PROYECTO = os.path.dirname(AQUI)
sys.path.insert(0, PROYECTO)
import datos_programa  # noqa: E402

ICONO = os.path.join(PROYECTO, "pdf2dxf.ico")
NOMBRE = datos_programa.NOMBRE_ARCHIVO          # PDF-a-DXF -> PDF-a-DXF.exe
VERSION_INFO = os.path.join(PROYECTO, "_build", "version_info.txt")

datas = [(ICONO, ".")]
# ezdxf necesita sus recursos (fuentes de reserva, tablas) para la vista previa y los textos
datas += collect_data_files("ezdxf", excludes=["**/*.pyx", "**/*.cpp", "**/*.hpp", "**/*.c"])
hiddenimports = (collect_submodules("ezdxf.addons.drawing")
                 + collect_submodules("ezdxf.fonts")
                 + ["ezdxf.addons.drawing.pymupdf", "pymupdf", "datos_programa"])

# Lo que el programa no usa (reduce tamaño). OJO: tkinter, unittest (lo usa numpy.testing al
# importarse en algunos caminos) y multiprocessing SÍ hacen falta.
excludes = [
    "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "jupyter",
    "pytest", "numpy.tests", "numpy.f2py", "numpy.distutils", "ezdxf.addons.drawing.qtviewer",
    "ezdxf.addons.drawing.pyqt", "ezdxf.addons.drawing.matplotlib", "ezdxf.addons.browser",
    "ezdxf.addons.xqt", "pydoc_data", "lib2to3", "test", "tkinter.test",
]

a = Analysis(
    [os.path.join(PROYECTO, "PDF-a-DXF.pyw")],
    pathex=[PROYECTO],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NOMBRE,
    icon=ICONO,
    version=VERSION_INFO,
    console=False,              # subsistema GUI: ninguna consola
    disable_windowed_traceback=False,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=NOMBRE,
)
