# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Genera pdf2dxf.ico (hoja de plano con una pieza acotada) en la carpeta del proyecto.
Solo para compilar: usa Pillow, que NO es dependencia del programa.

    python empaquetado\\crear_icono.py
"""
import os
from PIL import Image, ImageDraw

PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(PROYECTO, "pdf2dxf.ico")
TAMANOS = [16, 20, 24, 32, 40, 48, 64, 128, 256]

PAPEL = (250, 250, 247, 255)
BORDE = (90, 98, 110, 255)
DOBLEZ = (215, 220, 226, 255)
PIEZA = (31, 78, 121, 255)      # azul sobrio
COTA = (150, 110, 40, 255)      # ocre apagado


def dibujar(n):
    """Dibuja a n x n píxeles (las proporciones se dan sobre 256)."""
    k = n / 256.0
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def P(x, y):
        return (round(x * k), round(y * k))

    g = max(1, round(6 * k))           # grosor del borde del papel
    gp = max(1, round(10 * k))         # grosor del contorno de la pieza
    gc = max(1, round(4 * k))          # grosor de la cota
    # hoja con la esquina doblada
    hoja = [P(40, 12), P(176, 12), P(220, 56), P(220, 244), P(40, 244)]
    d.polygon(hoja, fill=PAPEL)
    d.line(hoja + [hoja[0]], fill=BORDE, width=g, joint="curve")
    d.polygon([P(176, 12), P(176, 56), P(220, 56)], fill=DOBLEZ)
    d.line([P(176, 12), P(176, 56), P(220, 56)], fill=BORDE, width=g)
    # pieza: placa en L con un agujero
    pieza = [P(70, 96), P(190, 96), P(190, 150), P(130, 150), P(130, 214), P(70, 214)]
    d.line(pieza + [pieza[0]], fill=PIEZA, width=gp, joint="curve")
    r = 18
    d.ellipse([P(100 - r, 124 - r), P(100 + r, 124 + r)], outline=PIEZA, width=max(1, round(8 * k)))
    if n >= 32:
        # cota horizontal sobre la pieza, con flechas
        y = 78
        d.line([P(70, y), P(190, y)], fill=COTA, width=gc)
        a = 10
        d.polygon([P(70, y), P(70 + a * 1.6, y - a), P(70 + a * 1.6, y + a)], fill=COTA)
        d.polygon([P(190, y), P(190 - a * 1.6, y - a), P(190 - a * 1.6, y + a)], fill=COTA)
        d.line([P(70, y - 12), P(70, 92)], fill=COTA, width=max(1, round(3 * k)))
        d.line([P(190, y - 12), P(190, 92)], fill=COTA, width=max(1, round(3 * k)))
    return img


def main():
    grande = dibujar(256)
    imagenes = [dibujar(n) if n < 64 else grande.resize((n, n), Image.LANCZOS) for n in TAMANOS]
    imagenes[-1].save(SALIDA, format="ICO", sizes=[(n, n) for n in TAMANOS],
                      append_images=imagenes[:-1])
    grande.save(os.path.join(PROYECTO, "_build", "icono_256.png")) if os.path.isdir(
        os.path.join(PROYECTO, "_build")) else None
    print("Icono:", SALIDA, os.path.getsize(SALIDA), "bytes")


if __name__ == "__main__":
    main()
