# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Monta la imagen "antes y después" del README: a la izquierda el PDF original, a la derecha el DXF
generado (dibujado con sus colores de capa sobre fondo oscuro, como se ve en un CAD).

    python crear_imagen_antes_despues.py [plano.pdf] [plano.dxf] [salida.png]

Solo hace falta para regenerar la imagen de la documentación (usa Pillow).
"""
import io
import os
import sys

import ezdxf
import pymupdf
from ezdxf.addons.drawing import Frontend, RenderContext, config, layout
from ezdxf.addons.drawing import pymupdf as dpm
from PIL import Image, ImageDraw, ImageFont

AQUI = os.path.dirname(os.path.abspath(__file__))
ANCHO_PANEL = 1500          # píxeles de cada mitad
FONDO_CAD = "#1f2329"


def fuente(tam, negrita=False):
    for nombre in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if negrita else ("arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(nombre, tam)
        except OSError:
            pass
    return ImageFont.load_default()


def imagen_pdf(ruta):
    with pymupdf.open(ruta) as doc:
        pg = doc[0]
        z = ANCHO_PANEL / pg.rect.width
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(z, z))
        ancho, alto = pg.rect.width / 72 * 25.4, pg.rect.height / 72 * 25.4
    return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB"), ancho, alto


def imagen_dxf(ruta, ancho_mm, alto_mm):
    doc = ezdxf.readfile(ruta)
    backend = dpm.PyMuPdfBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.CUSTOM, custom_bg_color=FONDO_CAD,
                               color_policy=config.ColorPolicy.COLOR, lineweight_scaling=0.6)
    Frontend(RenderContext(doc), backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    pagina = layout.Page(ancho_mm, alto_mm, layout.Units.mm, margins=layout.Margins.all(0))
    dpi = ANCHO_PANEL / (ancho_mm / 25.4)
    png = backend.get_pixmap_bytes(pagina, fmt="png", dpi=round(dpi), settings=layout.Settings(fit_page=True))
    im = Image.open(io.BytesIO(png)).convert("RGB")
    capas = sorted({e.dxf.layer for e in doc.modelspace()})
    return im.resize((ANCHO_PANEL, round(im.height * ANCHO_PANEL / im.width))), capas, len(doc.modelspace())


def montar(pdf, dxf, salida):
    izq, ancho_mm, alto_mm = imagen_pdf(pdf)
    der, capas, n = imagen_dxf(dxf, ancho_mm, alto_mm)
    alto = max(izq.height, der.height)
    cab, pie, sep = 90, 70, 24
    lienzo = Image.new("RGB", (ANCHO_PANEL * 2 + sep, cab + alto + pie), "#f3f4f6")
    d = ImageDraw.Draw(lienzo)
    lienzo.paste(izq, (0, cab))
    lienzo.paste(der, (ANCHO_PANEL + sep, cab))
    d.rectangle([0, cab, ANCHO_PANEL - 1, cab + izq.height - 1], outline="#9aa0a6")
    d.text((24, 22), "Antes: plano en PDF", font=fuente(40, True), fill="#111827")
    d.text((ANCHO_PANEL + sep + 24, 22), "Después: DXF a escala real, por capas", font=fuente(40, True), fill="#111827")
    d.text((24, cab + alto + 18), "PDF vectorial con texto real (aquí, 1:50 en A3).", font=fuente(28), fill="#374151")
    d.text((ANCHO_PANEL + sep + 24, cab + alto + 18),
           "%d entidades en mm reales. Capas: %s." % (n, ", ".join(capas)), font=fuente(28), fill="#374151")
    lienzo.save(salida, optimize=True)
    return salida


if __name__ == "__main__":
    a = sys.argv[1:]
    pdf = a[0] if len(a) > 0 else os.path.join(AQUI, "planta_vivienda_ejemplo.pdf")
    dxf = a[1] if len(a) > 1 else os.path.join(AQUI, "planta_vivienda_ejemplo.dxf")
    out = a[2] if len(a) > 2 else os.path.join(AQUI, "antes_y_despues.png")
    print(montar(pdf, dxf, out))
