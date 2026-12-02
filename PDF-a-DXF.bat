@echo off
rem PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
rem Copyright (C) 2026 David Losada & IA
rem SPDX-License-Identifier: AGPL-3.0-or-later
rem
rem Abre la ventana "PDF a DXF" con pythonw (sin consola). Alternativa a PDF-a-DXF.pyw
rem por si el doble clic en el .pyw no hace nada en este equipo.
where pythonw >nul 2>nul && (start "" pythonw "%~dp0PDF-a-DXF.pyw") || (start "" pyw "%~dp0PDF-a-DXF.pyw")
