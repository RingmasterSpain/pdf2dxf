# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Lanzador de la ventana "PDF a DXF": doble clic (se abre con pythonw, sin consola).
# Si algo falla al arrancar, se guarda el detalle en %APPDATA%\PDF-a-DXF\error_arranque.txt
# y se muestra un mensaje.
# La conversión va en un proceso hijo (multiprocessing 'spawn'): el hijo vuelve a importar este
# archivo, por eso todo va dentro de "if __name__ == '__main__'".
import multiprocessing
import os
import sys
import traceback


def arrancar():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    nombre, carpeta = "PDF a DXF", "PDF-a-DXF"
    try:
        import datos_programa
        nombre, carpeta = datos_programa.NOMBRE, datos_programa.CARPETA_CONFIG
        import pdf2dxf_gui
        return pdf2dxf_gui.main()
    except Exception:
        detalle = traceback.format_exc()
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        ruta = os.path.join(base, carpeta, "error_arranque.txt")
        try:
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            with open(ruta, "w", encoding="utf-8") as fh:
                fh.write(detalle)
        except OSError:
            ruta = "(no se pudo guardar)"
        try:
            import tkinter
            from tkinter import messagebox
            r = tkinter.Tk()
            r.withdraw()
            messagebox.showerror(nombre, "No se pudo abrir el programa.\n\nDetalle guardado en:\n%s\n\n%s"
                                 % (ruta, detalle[-800:]))
            r.destroy()
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(arrancar())
