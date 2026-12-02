# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Genera el plano de ejemplo: planta de una vivienda INVENTADA, acotada en milímetros,
a escala 1:50 en una hoja A3, como PDF vectorial con texto real (igual que lo trazaría un CAD).

    python crear_plano_ejemplo.py [salida.pdf]

El plano es inventado para servir de demostración y se cede al dominio público (CC0).
"""
import math
import os
import sys

import pymupdf

ESCALA = 50.0            # 1:50
MM = 72.0 / 25.4         # puntos PDF por milímetro de papel
ANCHO, ALTO = 420.0, 297.0   # A3 apaisado
OX, OY = 95.0, 82.0      # esquina inferior izquierda de la casa, en mm de papel desde abajo-izquierda

GRUESO = 0.50 * MM       # muros
MEDIO = 0.35 * MM        # marco
FINO = 0.25 * MM         # cotas, carpinterías
NEGRO = (0, 0, 0)
FUENTE = "helv"
ALTO_TEXTO = 9.0         # pt


def P(x, y):
    """mm reales de la vivienda -> punto de la página PDF."""
    return pymupdf.Point((OX + x / ESCALA) * MM, (ALTO - (OY + y / ESCALA)) * MM)


def Q(xp, yp):
    """mm de papel (desde abajo-izquierda) -> punto de la página PDF."""
    return pymupdf.Point(xp * MM, (ALTO - yp) * MM)


def papel(mm_papel):
    """mm de papel -> mm reales."""
    return mm_papel * ESCALA


class Plano:
    def __init__(self, page):
        self.page = page

    # ------------------------------------------------------------ primitivas
    def linea(self, a, b, ancho=FINO, trazos=None):
        s = self.page.new_shape()
        s.draw_line(P(*a), P(*b))
        s.finish(width=ancho, color=NEGRO, dashes=trazos, closePath=False)
        s.commit()

    def poligono(self, pts, ancho=GRUESO):
        s = self.page.new_shape()
        s.draw_polyline([P(*p) for p in pts] + [P(*pts[0])])
        s.finish(width=ancho, color=NEGRO, closePath=False)
        s.commit()

    def muro(self, x0, y0, x1, y1):
        self.poligono([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

    def arco(self, c, r, a0, a1, ancho=FINO):
        """Arco de a0 a a1 (grados, antihorario) como Bézier cúbica estándar."""
        t0, t1 = math.radians(a0), math.radians(a1)
        k = 4.0 / 3.0 * math.tan((t1 - t0) / 4.0)
        p0 = (c[0] + r * math.cos(t0), c[1] + r * math.sin(t0))
        p3 = (c[0] + r * math.cos(t1), c[1] + r * math.sin(t1))
        p1 = (p0[0] - k * r * math.sin(t0), p0[1] + k * r * math.cos(t0))
        p2 = (p3[0] + k * r * math.sin(t1), p3[1] - k * r * math.cos(t1))
        s = self.page.new_shape()
        s.draw_bezier(P(*p0), P(*p1), P(*p2), P(*p3))
        s.finish(width=ancho, color=NEGRO, closePath=False)
        s.commit()

    def flecha(self, punta, direccion):
        """Punta de flecha rellena en 'punta', apuntando hacia 'direccion' (vector unitario real)."""
        largo, medio = papel(2.5), papel(0.42)
        dx, dy = direccion
        base = (punta[0] - dx * largo, punta[1] - dy * largo)
        a = (base[0] - dy * medio, base[1] + dx * medio)
        b = (base[0] + dy * medio, base[1] - dx * medio)
        s = self.page.new_shape()
        s.draw_polyline([P(*punta), P(*a), P(*b), P(*punta)])
        s.finish(width=0, color=None, fill=NEGRO, closePath=True)
        s.commit()

    def texto(self, pos, txt, alto=ALTO_TEXTO, centrado=True, vertical=False):
        ancho = pymupdf.get_text_length(txt, fontname=FUENTE, fontsize=alto)
        p = P(*pos)
        if vertical:
            if centrado:
                p = pymupdf.Point(p.x, p.y + ancho / 2.0)
            self.page.insert_text(p, txt, fontname=FUENTE, fontsize=alto, rotate=90, color=NEGRO)
        else:
            if centrado:
                p = pymupdf.Point(p.x - ancho / 2.0, p.y)
            self.page.insert_text(p, txt, fontname=FUENTE, fontsize=alto, color=NEGRO)

    # ------------------------------------------------------------ cotas
    def cota_h(self, x0, x1, y_obj, y_linea):
        """Cota horizontal de x0 a x1; líneas de referencia desde y_obj hasta la línea de cota."""
        s = 1.0 if y_linea > y_obj else -1.0
        for x in (x0, x1):
            self.linea((x, y_obj + s * papel(1.5)), (x, y_linea + s * papel(1.5)))
        self.linea((x0, y_linea), (x1, y_linea))
        self.flecha((x0, y_linea), (-1.0, 0.0))
        self.flecha((x1, y_linea), (1.0, 0.0))
        self.texto(((x0 + x1) / 2.0, y_linea + papel(1.0)), "%d" % round(x1 - x0))

    def cota_v(self, y0, y1, x_obj, x_linea):
        """Cota vertical de y0 a y1; el texto se lee de abajo arriba, a la izquierda de la línea."""
        s = 1.0 if x_linea > x_obj else -1.0
        for y in (y0, y1):
            self.linea((x_obj + s * papel(1.5), y), (x_linea + s * papel(1.5), y))
        self.linea((x_linea, y0), (x_linea, y1))
        self.flecha((x_linea, y0), (0.0, -1.0))
        self.flecha((x_linea, y1), (0.0, 1.0))
        self.texto((x_linea - papel(1.0), (y0 + y1) / 2.0), "%d" % round(y1 - y0), vertical=True)

    # ------------------------------------------------------------ carpinterías
    def ventana_h(self, x0, x1, y0, y1):
        """Ventana en un muro horizontal (hueco de x0 a x1, muro de y0 a y1)."""
        ym = (y0 + y1) / 2.0
        for y in (y0, ym, y1):
            self.linea((x0, y), (x1, y))

    def ventana_v(self, y0, y1, x0, x1):
        xm = (x0 + x1) / 2.0
        for x in (x0, xm, x1):
            self.linea((x, y0), (x, y1))

    def puerta(self, bisagra, a_hoja, a_cierre, ancho):
        """Hoja abierta (línea) y arco de barrido, con centro en la bisagra. Ángulos en grados."""
        t = math.radians(a_hoja)
        fin = (bisagra[0] + ancho * math.cos(t), bisagra[1] + ancho * math.sin(t))
        self.linea(bisagra, fin, ancho=MEDIO)
        a0, a1 = sorted((a_hoja, a_cierre))
        self.arco(bisagra, ancho, a0, a1)


def dibujar(ruta):
    doc = pymupdf.open()
    page = doc.new_page(width=ANCHO * MM, height=ALTO * MM)
    pl = Plano(page)
    L, F = 12000.0, 8000.0      # largo y fondo exteriores
    E, T = 300.0, 100.0         # espesor de muro exterior y de tabique

    # --- muros exteriores (cada tramo entre huecos es un rectángulo cerrado)
    for x0, x1 in ((0, 3200), (4200, 8500), (10300, L)):            # fachada sur: puerta y ventana
        pl.muro(x0, 0, x1, E)
    for x0, x1 in ((0, 1200), (1800, 4200), (6000, 8500), (10300, L)):   # fachada norte: 3 ventanas
        pl.muro(x0, F - E, x1, F)
    for y0, y1 in ((E, 1500), (3500, F - E)):                        # fachada oeste: ventana
        pl.muro(0, y0, E, y1)
    pl.muro(L - E, E, L, F - E)                                      # fachada este
    # --- tabiques
    for y0, y1 in ((E, 2000), (2800, 5200), (6000, F - E)):          # entre salón y dormitorios
        pl.muro(7000, y0, 7000 + T, y1)
    pl.muro(7000 + T, 4500, L - E, 4500 + T)                         # entre dormitorios
    pl.muro(E, 5500, 2900, 5500 + T)                                 # baño
    for y0, y1 in ((5500 + T, 6300), (7100, F - E)):
        pl.muro(2800, y0, 2800 + T, y1)

    # --- ventanas
    pl.ventana_h(8500, 10300, 0, E)
    for x0, x1 in ((1200, 1800), (4200, 6000), (8500, 10300)):
        pl.ventana_h(x0, x1, F - E, F)
    pl.ventana_v(1500, 3500, 0, E)
    # --- puertas (bisagra, ángulo de la hoja abierta, ángulo de cierre, ancho)
    pl.puerta((3200, E), 90, 0, 1000)            # entrada
    pl.puerta((7000 + T, 2000), 0, 90, 800)      # dormitorio 1
    pl.puerta((7000 + T, 6000), 0, -90, 800)     # dormitorio 2
    pl.puerta((2800, 6300), 180, 90, 800)        # baño

    # --- cotas exteriores (mm)
    sur = [0, 3200, 4200, 8500, 10300, L]
    for a, b in zip(sur, sur[1:]):
        pl.cota_h(a, b, 0, -papel(11))
    pl.cota_h(0, L, 0, -papel(21))
    norte = [0, 1200, 1800, 4200, 6000, 8500, 10300, L]
    for a, b in zip(norte, norte[1:]):
        pl.cota_h(a, b, F, F + papel(11))
    pl.cota_h(0, L, F, F + papel(21))
    oeste = [0, 1500, 3500, F]
    for a, b in zip(oeste, oeste[1:]):
        pl.cota_v(a, b, 0, -papel(11))
    pl.cota_v(0, F, 0, -papel(21))
    for a, b in ((0, 4500), (4500, F)):
        pl.cota_v(a, b, L, L + papel(11))
    # --- cotas interiores
    pl.cota_h(7000 + T, L - E, 1200, 1200)       # ancho de los dormitorios
    pl.cota_h(E, 7000, 4200, 4200)               # ancho del salón
    pl.cota_h(E, 2800, 6000, 6000)               # ancho del baño

    # --- nombres y superficies
    for (x, y), nombre, sup in (((3650, 2700), "SALÓN - COCINA", "43,86 m²"), ((9400, 2600), "DORMITORIO 1", "19,32 m²"),
                                ((9400, 6300), "DORMITORIO 2", "14,26 m²"), ((1550, 7000), "BAÑO", "5,25 m²")):
        pl.texto((x, y), nombre, alto=11)
        pl.texto((x, y - papel(5)), sup, alto=9)

    # --- marco y cajetín (en mm de papel)
    def rect_papel(x0, y0, x1, y1, ancho):
        s = page.new_shape()
        s.draw_polyline([Q(x0, y0), Q(x1, y0), Q(x1, y1), Q(x0, y1), Q(x0, y0)])
        s.finish(width=ancho, color=NEGRO, closePath=False)
        s.commit()

    def linea_papel(a, b, ancho=FINO):
        s = page.new_shape()
        s.draw_line(Q(*a), Q(*b))
        s.finish(width=ancho, color=NEGRO)
        s.commit()

    def texto_papel(x, y, txt, alto):
        page.insert_text(Q(x, y), txt, fontname=FUENTE, fontsize=alto, color=NEGRO)

    rect_papel(10, 10, ANCHO - 10, ALTO - 10, MEDIO)
    cx0, cy0, cx1, cy1 = ANCHO - 150, 10, ANCHO - 10, 46
    rect_papel(cx0, cy0, cx1, cy1, MEDIO)
    linea_papel((cx0, 34), (cx1, 34))
    linea_papel((cx0, 22), (cx1, 22))
    linea_papel((cx0 + 70, 10), (cx0 + 70, 34))
    texto_papel(cx0 + 3, 38, "VIVIENDA UNIFAMILIAR - PLANTA BAJA", 13)
    texto_papel(cx0 + 3, 26, "Plano de ejemplo (vivienda inventada)", 9)
    texto_papel(cx0 + 73, 26, "Escala 1:50   Cotas en mm", 9)
    texto_papel(cx0 + 3, 14, "Formato A3", 9)
    texto_papel(cx0 + 73, 14, "Dominio público (CC0)", 9)

    doc.set_metadata({"title": "Vivienda unifamiliar - planta baja (plano de ejemplo inventado)",
                      "author": "Proyecto pdf2dxf", "subject": "Plano de ejemplo, dominio público (CC0)",
                      "creator": "crear_plano_ejemplo.py"})
    doc.save(ruta, garbage=3, deflate=True)
    doc.close()
    return ruta


if __name__ == "__main__":
    destino = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "planta_vivienda_ejemplo.pdf")
    print(dibujar(destino))
