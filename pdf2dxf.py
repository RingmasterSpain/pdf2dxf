# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
pdf2dxf.py - Convierte un plano PDF vectorial a DXF (AutoCAD R2010)
a escala real 1:1 en milímetros.

Uso:
    python pdf2dxf.py ENTRADA.pdf [-o SALIDA.dxf] [--pagina N]
                      [--escala auto|NUMERO] [--sin-marco] [--sin-preview]
                      [--dwg] [--accoreconsole RUTA]

Dependencias: pymupdf, ezdxf, numpy (ver requirements.txt).
Prototipo: ver README.md para limitaciones conocidas.
"""
import argparse
import glob
import heapq
import math
import os
import re
import subprocess
import sys
import time
import warnings
from collections import Counter, defaultdict

# ---------------------------------------------------------------------------
# Dependencias (mensaje claro en español si falta alguna)
# ---------------------------------------------------------------------------
_faltan = []
try:
    import numpy as np
except ImportError:
    _faltan.append("numpy")
try:
    import pymupdf          # PyMuPDF (versión fijada en requirements.txt); no se usa el antiguo 'fitz'
except ImportError:
    _faltan.append("pymupdf (PyMuPDF)")
try:
    import ezdxf
    from ezdxf.math import Bezier4P, Vec3, bezier_to_bspline
except ImportError:
    _faltan.append("ezdxf")

def filtrar_avisos_conocidos():
    """Oculta UN aviso concreto y conocido: ezdxf 1.4.4 hace 'm.shape = (3, 3)' en
    ezdxf/math/_matrix44.py y NumPy 2.5 lo marca como obsoleto (DeprecationWarning). Es código de
    ezdxf y hoy no afecta al resultado; con una NumPy futura podría fallar (ver README). Los demás
    avisos no se tocan. Se llama al importar y en main() (unittest reinicia los filtros)."""
    warnings.filterwarnings("ignore", message=r"Setting the shape on a NumPy array has been deprecated",
                            category=DeprecationWarning, module=r"ezdxf\.math\._matrix44")


filtrar_avisos_conocidos()

if _faltan:
    sys.stderr.write(
        "ERROR: faltan dependencias de Python: %s\n"
        "Instálalas con:  python -m pip install -r requirements.txt\n" % ", ".join(_faltan))
    sys.exit(2)

PT_MM = 25.4 / 72.0          # 1 punto PDF = 0,3528 mm de papel
ESCALAS_NORMALIZADAS = [1, 2, 2.5, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 125, 150,
                        200, 250, 300, 400, 500, 750, 1000, 1250, 1500, 2000, 2500, 5000]

CAPAS = {  # nombre: (color ACI, grosor de línea en 1/100 mm)
    "0": (7, 50),
    "cota": (3, 18),
    "cota_no_ajustada": (30, 18),   # naranja: textos de cota que la geometría NO garantiza
    "Ejes": (1, 18),
    "FINA": (8, 18),
    "TEXTO": (2, 25),
    "MARCO": (8, 25),
    "AVISOS": (6, 70),   # magenta: zonas que NO están a tamaño real
}


# ---------------------------------------------------------------------------
# Utilidades geométricas (todo en "puntos de papel", eje Y hacia ARRIBA)
# ---------------------------------------------------------------------------
def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(v):
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n) if n > 1e-12 else (0.0, 0.0)


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def dist_punto_segmento(p, a, b):
    ab = sub(b, a)
    L2 = dot(ab, ab)
    if L2 < 1e-12:
        return dist(p, a)
    t = max(0.0, min(1.0, dot(sub(p, a), ab) / L2))
    return dist(p, (a[0] + t * ab[0], a[1] + t * ab[1]))


class Rejilla:
    """Índice espacial sencillo por celdas."""

    def __init__(self, celda):
        self.c = float(celda)
        self.d = defaultdict(list)

    def _k(self, x, y):
        return (int(math.floor(x / self.c)), int(math.floor(y / self.c)))

    def add(self, x, y, obj):
        self.d[self._k(x, y)].append((x, y, obj))

    def cerca(self, x, y, r):
        k0 = self._k(x - r, y - r)
        k1 = self._k(x + r, y + r)
        for i in range(k0[0], k1[0] + 1):
            for j in range(k0[1], k1[1] + 1):
                for px, py, o in self.d.get((i, j), ()):
                    if (px - x) ** 2 + (py - y) ** 2 <= r * r:
                        yield px, py, o


def bezier_muestras(p, n=9):
    t = np.linspace(0.0, 1.0, n)[:, None]
    p = np.asarray(p, float)
    return ((1 - t) ** 3) * p[0] + 3 * ((1 - t) ** 2) * t * p[1] + 3 * (1 - t) * t * t * p[2] + (t ** 3) * p[3]


def ajustar_circulo(pts):
    """Ajuste algebraico (Kasa) por mínimos cuadrados. Devuelve (cx, cy, r, resid_max)."""
    pts = np.asarray(pts, float)
    x, y = pts[:, 0], pts[:, 1]
    mx, my = x.mean(), y.mean()          # centrar para estabilidad numérica
    xc, yc = x - mx, y - my
    A = np.column_stack([2 * xc, 2 * yc, np.ones_like(xc)])
    b = xc * xc + yc * yc
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = sol[0], sol[1]
    r2 = sol[2] + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    res = np.abs(np.hypot(xc - cx, yc - cy) - r).max()
    return (cx + mx, cy + my, r, float(res))


def angulo(c, p):
    return math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0


def tol_arco(r):
    """Tolerancia (pt de papel) para aceptar que una curva es un arco de radio r.
    0,05 pt cubre la cuantización de coordenadas del PDF (~0,04 pt) y 4e-4*r el error
    propio de aproximar un arco de 90° con una Bézier cúbica (2,7e-4*r)."""
    return 0.05 + 4e-4 * r


# ---------------------------------------------------------------------------
# Clasificación por capas
# ---------------------------------------------------------------------------
def capa_por_ocg(nombre):
    """Traduce el nombre de capa PDF (OCG, p. ej. las de Inventor) a capa DXF.
    Devuelve None si no se reconoce (se clasificará por grosor)."""
    n = (nombre or "").lower()
    if not n or n == "0":
        return None
    if any(k in n for k in ("cota", "dimension", "bemaß", "bemass")):
        return "cota"
    if any(k in n for k in ("fina", "thin", "dünn", "duenn")):
        return "FINA"
    if any(k in n for k in ("ocult", "hidden", "verdeckt", "eje", "axis", "center", "centre",
                            "centro", "mittel", "sección", "seccion", "section", "schnitt")):
        return "Ejes"
    if "detalle" in n or "detail" in n:
        return "FINA"
    if any(k in n for k in ("visible", "sichtbar", "contorno", "outline", "kontur")):
        return "0"
    if any(k in n for k in ("boceto", "sketch", "skizz", "sombreado", "hatch", "schraff",
                            "plano de trabajo", "work", "símbolo", "simbolo", "symbol")):
        return "FINA"
    return None


# ---------------------------------------------------------------------------
# Extracción del PDF
# ---------------------------------------------------------------------------
class Pagina:
    pass


def extraer(page):
    """Lee trazos, rellenos y textos de la página. Coordenadas resultantes en pt de
    papel con el eje Y hacia arriba, ya con la rotación de página aplicada."""
    pg = Pagina()
    M = page.rotation_matrix
    H = page.rect.height  # rect ya rotado
    pg.ancho, pg.alto = page.rect.width, page.rect.height

    def T(p):
        q = pymupdf.Point(p) * M
        return (q.x, H - q.y)

    def Tv(v):  # vector (sin traslación)
        q = pymupdf.Point(v) * M - pymupdf.Point(0, 0) * M
        return unit((q.x, -q.y))

    segs, bezs, rellenos = [], [], []
    descartados = Counter()
    for pid, g in enumerate(page.get_drawings()):
        typ = g.get("type", "s")
        w = g.get("width") or 0.0
        dashes = g.get("dashes") or ""
        dashed = bool(re.match(r"\[\s*[\d.]", dashes))
        layer = g.get("layer") or ""
        items = []
        for it in g["items"]:
            op = it[0]
            if op == "l":
                items.append(("l", T(it[1]), T(it[2])))
            elif op == "c":
                items.append(("c", T(it[1]), T(it[2]), T(it[3]), T(it[4])))
            elif op == "re":
                r = pymupdf.Rect(it[1])
                q = [T(r.tl), T(r.tr), T(r.br), T(r.bl)]
                items += [("l", q[i], q[(i + 1) % 4]) for i in range(4)]
            elif op == "qu":
                qd = it[1]
                q = [T(qd.ul), T(qd.ur), T(qd.lr), T(qd.ll)]
                items += [("l", q[i], q[(i + 1) % 4]) for i in range(4)]
        if not items:
            continue
        xs = [p[0] for it in items for p in it[1:]]
        ys = [p[1] for it in items for p in it[1:]]
        if max(xs) < 0 or min(xs) > pg.ancho or max(ys) < 0 or min(ys) > pg.alto:
            descartados["trazo fuera de la página (invisible en el PDF) omitido"] += 1
            continue
        if g.get("closePath"):
            a, b = items[-1][-1], items[0][1]
            if dist(a, b) > 1e-6:
                items.append(("l", a, b))
        if typ in ("f", "fs"):
            fill = g.get("fill")
            if fill is not None and min(fill) > 0.9:   # relleno blanco (máscara)
                descartados["relleno blanco (máscara) omitido"] += 1
                continue
            poli = []
            for it in items:
                if it[0] == "l":
                    if not poli or dist(poli[-1], it[1]) > 1e-6:
                        poli.append(it[1])
                    poli.append(it[2])
                else:
                    s = bezier_muestras(it[1:], 9)
                    if not poli:
                        poli.append(tuple(s[0]))
                    poli += [tuple(x) for x in s[1:]]
            if len(poli) > 1 and dist(poli[0], poli[-1]) < 1e-6:
                poli = poli[:-1]
            rellenos.append(dict(pts=poli, layer=layer, w=w, capa=None))
            continue
        for k, it in enumerate(items):
            base = dict(layer=layer, w=round(w, 2), dashed=dashed, pid=pid, idx=k, capa=None)
            if it[0] == "l":
                if dist(it[1], it[2]) < 1e-6:
                    continue
                base.update(p0=it[1], p1=it[2])
                segs.append(base)
            else:
                base.update(pts=list(it[1:]))
                bezs.append(base)
    pg.segs, pg.bezs, pg.rellenos, pg.descartados = segs, bezs, rellenos, descartados

    # ---- textos ----
    piezas = []
    raw = page.get_text("rawdict")
    for b in raw["blocks"]:
        if b.get("type") != 0:
            continue
        for l in b["lines"]:
            d = Tv(l["dir"])
            actual = []

            def cerrar():
                if actual and "".join(s["txt"] for s in actual).strip():
                    piezas.append(_pieza(actual, d))
                actual.clear()

            for s in l["spans"]:
                chars = s.get("chars", [])
                txt = "".join(c["c"] for c in chars)
                if not txt.strip():        # espacio sintetizado: separa piezas
                    cerrar()
                    continue
                font = s.get("font", "")
                asc = s.get("ascender", 0.7) or 0.7
                # avance del último carácter (deducido de su bbox, válido también si está girado)
                cb = chars[-1]["bbox"]
                c_, s_ = abs(l["dir"][0]), abs(l["dir"][1])
                hg = ((s.get("ascender", 0.8) or 0.8) - (s.get("descender", -0.2) or -0.2)) * s["size"]
                adv = ((cb[2] - cb[0]) - hg * s_) / c_ if c_ >= s_ else ((cb[3] - cb[1]) - hg * c_) / s_
                actual.append(dict(txt=_normalizar(txt, font), size=s["size"], asc=asc, adv=max(adv, 0.0),
                                   o_first=T(chars[0]["origin"]), o_last=T(chars[-1]["origin"]),
                                   bbox=[T((s["bbox"][0], s["bbox"][1])), T((s["bbox"][2], s["bbox"][3]))],
                                   font=font))
            cerrar()
    pg.textos = _agrupar_textos(piezas)
    return pg


def _normalizar(txt, font):
    f = font.lower()
    if "gdt" in f:   # fuente de símbolos AIGDT/GDT de Autodesk
        txt = txt.replace("n", "%%c").replace("`", "%%p")
    txt = (txt.replace("Ø", "%%c").replace("ø", "%%c").replace("⌀", "%%c")
           .replace("±", "%%p").replace("°", "%%d"))
    return txt


def _pieza(spans, d):
    size = max(s["size"] for s in spans)
    asc = spans[0]["asc"]
    xs = [p[0] for s in spans for p in s["bbox"]]
    ys = [p[1] for s in spans for p in s["bbox"]]
    return dict(txt="".join(s["txt"] for s in spans), size=size,
                asc=asc if 0.5 <= asc <= 0.9 else 0.7, d=d,
                o=spans[0]["o_first"], o_last=spans[-1]["o_last"], adv=spans[-1]["adv"],
                bbox=(min(xs), min(ys), max(xs), max(ys)), font=spans[0]["font"])


def _agrupar_textos(piezas):
    """Une piezas de texto alineadas en la misma línea base y contiguas (p. ej. 'R' + '7820' + '±3')."""
    n = len(piezas)
    usado = [False] * n
    for p in piezas:
        nrm = (-p["d"][1], p["d"][0])
        p["al"], p["pe"] = dot(p["o"], p["d"]), dot(p["o"], nrm)
        p["al_last"] = dot(p["o_last"], p["d"])
    orden = sorted(range(n), key=lambda i: piezas[i]["al"])
    grupos = []
    for i in orden:
        if usado[i]:
            continue
        usado[i] = True
        g = [piezas[i]]
        while True:
            ult = g[-1]
            mejor, mj = None, None
            for j in orden:
                if usado[j]:
                    continue
                q = piezas[j]
                if dot(q["d"], ult["d"]) < 0.999:
                    continue
                nrm = (-ult["d"][1], ult["d"][0])
                if abs(dot(q["o"], nrm) - dot(ult["o"], nrm)) > 0.3 * ult["size"]:
                    continue
                # hueco entre el final de la pieza anterior y el inicio de esta. Las piezas de un
                # mismo texto ('R'+'7820'+'±3') se tocan (hueco <= 0,05·altura); cotas encadenadas
                # distintas ('500' '300') quedan separadas >= 0,08·altura.
                gap = dot(q["o"], ult["d"]) - (dot(ult["o_last"], ult["d"]) + ult["adv"])
                if -0.3 * ult["size"] < gap <= 0.06 * ult["size"] and (mejor is None or gap < mejor):
                    mejor, mj = gap, j
            if mj is None:
                break
            usado[mj] = True
            g.append(piezas[mj])
        txt = "".join(p["txt"] for p in g)
        xs = [p["bbox"][0] for p in g] + [p["bbox"][2] for p in g]
        ys = [p["bbox"][1] for p in g] + [p["bbox"][3] for p in g]
        size = max(p["size"] for p in g)
        d = g[0]["d"]
        nrm = (-d[1], d[0])
        largo = dot(g[-1]["o_last"], d) - dot(g[0]["o"], d) + g[-1]["adv"]
        cap = size * g[0]["asc"]
        centro = (g[0]["o"][0] + d[0] * largo / 2 + nrm[0] * cap / 2,
                  g[0]["o"][1] + d[1] * largo / 2 + nrm[1] * cap / 2)
        grupos.append(dict(txt=txt.strip(), o=g[0]["o"], d=d, size=size, cap=cap,
                           bbox=(min(xs), min(ys), max(xs), max(ys)), centro=centro,
                           font=g[0]["font"], capa=None))
    return grupos


# ---------------------------------------------------------------------------
# Puntas de flecha
# ---------------------------------------------------------------------------
def detectar_flecha(pts):
    """Triángulo relleno pequeño -> (punta, dirección unitaria hacia la punta)."""
    v = []
    for p in pts:
        if not v or dist(v[-1], p) > 1e-3:
            v.append(p)
    if len(v) > 3 and dist(v[0], v[-1]) < 1e-3:
        v = v[:-1]
    if len(v) != 3:
        return None
    lados = [dist(v[1], v[2]), dist(v[0], v[2]), dist(v[0], v[1])]  # lado opuesto a cada vértice
    if max(lados) > 25 or max(lados) < 0.5:
        return None
    i = int(np.argmin(lados))
    if lados[i] / max(lados) > 0.75:      # casi equilátero: no es punta de flecha
        return None
    tip = v[i]
    a, b = [v[k] for k in range(3) if k != i]
    base = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return tip, unit(sub(tip, base))


# ---------------------------------------------------------------------------
# Conversión de curvas
# ---------------------------------------------------------------------------
def convertir_curvas(bezs, stats):
    """Clasifica cada Bézier en recta, arco o spline. Fusiona arcos del mismo círculo."""
    arcos, rectas, splines = [], [], []
    for b in bezs:
        p = b["pts"]
        cuerda = dist(p[0], p[3])
        dmax = max(dist_punto_segmento(p[1], p[0], p[3]), dist_punto_segmento(p[2], p[0], p[3]))
        if dmax < 0.02:
            if cuerda > 1e-6:
                rectas.append(dict(p0=p[0], p1=p[3], layer=b["layer"], w=b["w"], dashed=b["dashed"],
                                   capa=b["capa"], pid=b["pid"], idx=b["idx"]))
            stats["bezier_a_linea"] += 1
            continue
        s = bezier_muestras(p, 13)
        fit = ajustar_circulo(s)
        if fit and fit[2] < 1e5 and fit[3] <= tol_arco(fit[2]):
            cx, cy, r, res = fit
            c = (cx, cy)
            area = sum(cross(sub(s[k], c), sub(s[k + 1], c)) for k in range(len(s) - 1))
            st, en = (p[0], p[3]) if area >= 0 else (p[3], p[0])   # orden antihorario
            a_ini, a_fin = angulo(c, st), angulo(c, en)
            sw = (a_fin - a_ini) % 360.0
            t0 = sub(p[1], p[0]) if dist(p[1], p[0]) > 1e-6 else sub(p[2], p[0])
            t3 = sub(p[3], p[2]) if dist(p[3], p[2]) > 1e-6 else sub(p[3], p[1])
            tg = [(tuple(p[0]), unit(t0)), (tuple(p[3]), unit(t3))]
            arcos.append(dict(c=c, r=r, a0=a_ini, sw=sw, mues=s, capa=b["capa"], ext=(st, en), tg=tg,
                              res=res, n=1))
            stats["bezier_a_arco"] += 1
        else:
            b["res"] = fit[3] if fit else None
            splines.append(b)
            stats["bezier_a_spline"] += 1

    # --- fusión de arcos contiguos del mismo círculo (unión-búsqueda) ---
    padre = list(range(len(arcos)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    rj = Rejilla(1.0)
    for i, a in enumerate(arcos):
        for e in a["ext"]:
            rj.add(e[0], e[1], i)
    for i, a in enumerate(arcos):
        for e in a["ext"]:
            for _, _, j in rj.cerca(e[0], e[1], 0.15):
                if j <= i or arcos[j]["capa"] != a["capa"]:
                    continue
                b = arcos[j]
                t = 0.02 * max(a["r"], b["r"]) + 0.15
                if abs(a["r"] - b["r"]) < t and dist(a["c"], b["c"]) < t:
                    padre[raiz(j)] = raiz(i)
    grupos = defaultdict(list)
    for i in range(len(arcos)):
        grupos[raiz(i)].append(arcos[i])

    finales = []
    for g in grupos.values():
        if len(g) == 1:
            finales.append(_arco_final(g[0]["c"], g[0]["r"], [(g[0]["a0"], g[0]["sw"]) + g[0]["ext"]], g, g[0]["res"]))
            continue
        fit = ajustar_circulo(np.vstack([a["mues"] for a in g]))
        if not fit or fit[3] > tol_arco(fit[2]):
            stats["grupos_arco_no_fusionados"] += 1
            for a in g:
                finales.append(_arco_final(a["c"], a["r"], [(a["a0"], a["sw"]) + a["ext"]], [a], a["res"]))
            continue
        c = (fit[0], fit[1])
        ivs = []
        for a in g:  # recalcular ángulos con el centro común (ext ya está en orden antihorario)
            a0 = angulo(c, a["ext"][0])
            ivs.append((a0, (angulo(c, a["ext"][1]) - a0) % 360.0) + a["ext"])
        finales.append(_arco_final(c, fit[2], ivs, g, fit[3]))
    stats["arcos_fusionados_grupos"] = sum(1 for g in grupos.values() if len(g) > 1)
    return finales, rectas, splines


def _arco_final(c, r, intervalos, miembros, res):
    """Une los intervalos angulares (a0, barrido, punto_inicial, punto_final) de los tramos.
    Devuelve un dict ARC/CIRCLE (o MULTI si quedan varios arcos). Cada ARC conserva los
    extremos ORIGINALES de su cadena de Bézier (p_ini, p_fin) para poder emitirlo exacto."""
    eps = max(0.05, math.degrees(0.2 / max(r, 1e-6)))
    ivs = sorted([(a % 360.0, a % 360.0 + s, pi, pf) for a, s, pi, pf in intervalos])
    m = []
    for s, e, pi, pf in ivs:
        if m and s <= m[-1][1] + eps:
            if e > m[-1][1]:
                m[-1][1], m[-1][3] = e, pf
        else:
            m.append([s, e, pi, pf])
    if len(m) > 1 and m[-1][1] + eps >= m[0][0] + 360.0:
        prim = m.pop(0)
        if prim[1] + 360.0 > m[-1][1]:
            m[-1][1], m[-1][3] = prim[1] + 360.0, prim[3]
    capa = miembros[0]["capa"]
    mues = np.vstack([a["mues"] for a in miembros])
    tg = [x for a in miembros for x in a["tg"]]
    out = []
    for s, e, pi, pf in m:
        if e - s >= 360.0 - eps:
            out.append(dict(tipo="CIRCLE", c=c, r=r, a0=0.0, sw=360.0, capa=capa, n=len(miembros), res=res,
                            mues=mues, tg=tg))
        else:
            out.append(dict(tipo="ARC", c=c, r=r, a0=s % 360.0, sw=e - s, capa=capa, n=len(miembros), res=res,
                            mues=mues, tg=tg, p_ini=pi, p_fin=pf))
    return out[0] if len(out) == 1 else dict(tipo="MULTI", partes=out)


def centro_normales(tg):
    """Centro = punto que minimiza la suma de distancias² a las normales trazadas en los
    extremos de las Bézier (perpendiculares a la tangente). En la construcción estándar de un
    arco con Bézier, extremos y tangentes son exactos, así que este centro es mucho mejor que
    el ajuste a puntos intermedios. None si las tangentes son casi paralelas (arco muy corto)."""
    A = np.zeros((2, 2))
    b = np.zeros(2)
    for p, t in tg:
        tt = np.array(t)
        M = np.outer(tt, tt)
        A += M
        b += M @ np.array(p)
    ev = np.linalg.eigvalsh(A)
    if ev[0] < 1e-3 * max(ev[1], 1e-12) or ev[0] < 1e-4:
        return None
    c = np.linalg.solve(A, b)
    return (float(c[0]), float(c[1]))


def ajustar_a_extremos(arcos, stats):
    """Hace que cada ARC empiece y acabe EXACTAMENTE en los extremos originales de su cadena
    de Bézier: el centro ajustado se proyecta sobre la mediatriz de esos dos extremos y el
    radio pasa a ser la distancia del nuevo centro a ellos. Además del cierre exacto, esto
    mejora el radio: en una Bézier que aproxima un arco los extremos están sobre el círculo
    exacto, mientras que los puntos intermedios se abomban ~2,7e-4·r hacia fuera."""
    n = 0
    for a in arcos:
        if a["tipo"] != "ARC" or "p_ini" not in a:   # los CIRCLE no tienen extremos: se dejan
            continue
        if "conj" not in a and a.get("tg"):
            c = centro_normales(a["tg"])
            if c is not None and dist(c, a["c"]) < 3 * tol_arco(a["r"]):
                a["c"] = c
        P0, P1 = a["p_ini"], a["p_fin"]
        cuerda = dist(P0, P1)
        if cuerda < 1e-3:
            continue
        M = ((P0[0] + P1[0]) / 2, (P0[1] + P1[1]) / 2)
        u = unit(sub(P1, P0))
        nrm = (-u[1], u[0])
        t = dot(sub(a["c"], M), nrm)
        c = (M[0] + nrm[0] * t, M[1] + nrm[1] * t)
        r = dist(c, P0)
        a0 = angulo(c, P0)
        sw = (angulo(c, P1) - a0) % 360.0
        if abs(sw - a["sw"]) > 5.0:   # algo raro (arco casi completo): no tocar
            continue
        a["c"], a["r"], a["a0"], a["sw"] = c, r, a0, sw
        n += 1
    stats["arcos_ajustados_a_extremos"] = n


def ajuste_conjunto(arcos, stats):
    """Arcos NO contiguos que pertenecen al mismo círculo (p. ej. un radio interrumpido por
    ranuras) se reajustan juntos: un arco corto de radio grande, ajustado solo, tiene un radio
    muy incierto; ajustando todos los tramos a la vez el radio y el centro salen mucho mejor."""
    idx = sorted(range(len(arcos)), key=lambda i: arcos[i]["r"])
    padre = list(range(len(arcos)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    # Pares (A, B) con B después de A en el orden por radio, B["r"] - A["r"] <= t(B), misma capa y
    # centros a menos de 2·t(B), con t(B) = 0,02·r(B) + 0,3. Antes se recorrían seguidos todos los
    # B hasta el primero que se pasaba de radio (cuadrático si hay miles de arcos de radio
    # parecido); ahora ese corte se busca por bisección (la condición crece con el radio) y los
    # candidatos por cercanía del centro en una rejilla. Las componentes conexas (los grupos)
    # no dependen del orden de las uniones, así que el resultado es el mismo.
    radios = [arcos[i]["r"] for i in idx]
    pos = [0] * len(arcos)
    for a_, i in enumerate(idx):
        pos[i] = a_
    rj_c = Rejilla(4.0)
    for i, A in enumerate(arcos):
        rj_c.add(A["c"][0], A["c"][1], i)

    def se_pasa(b, rA):
        rB = radios[b]
        return rB - rA > 0.02 * rB + 0.3

    for a_, i in enumerate(idx):
        A = arcos[i]
        rA = A["r"]
        lo, hi = a_ + 1, len(idx)        # primer b > a_ con se_pasa(b): bisección
        while lo < hi:
            mid = (lo + hi) // 2
            if se_pasa(mid, rA):
                hi = mid
            else:
                lo = mid + 1
        corte = lo
        if corte <= a_ + 1:
            continue
        r_max = radios[corte - 1]
        alcance = 2 * (0.02 * r_max + 0.3) + 1e-9
        for _, _, j in rj_c.cerca(A["c"][0], A["c"][1], alcance):
            if not (a_ < pos[j] < corte):
                continue
            B = arcos[j]
            t = 0.02 * B["r"] + 0.3
            if A["capa"] == B["capa"] and dist(A["c"], B["c"]) < 2 * t:
                padre[raiz(j)] = raiz(i)
    grupos = defaultdict(list)
    for i in range(len(arcos)):
        grupos[raiz(i)].append(arcos[i])
    n_grupos = 0

    def refinar(g, prof=0):
        nonlocal n_grupos
        if len(g) < 2 or prof > 4:
            return
        actual = list(g)
        for _ in range(4):
            fit = ajustar_circulo(np.vstack([a["mues"] for a in actual]))
            if not fit:
                return
            c, r = (fit[0], fit[1]), fit[2]
            buenos = [a for a in actual
                      if np.abs(np.hypot(a["mues"][:, 0] - c[0], a["mues"][:, 1] - c[1]) - r).max() <= tol_arco(r)]
            if len(buenos) == len(actual):
                break
            actual = buenos
            if len(actual) < 2:
                break
        if len(actual) >= 2 and fit:
            cn = centro_normales([x for a in actual for x in a.get("tg", [])])
            if cn is not None and dist(cn, c) < tol_arco(r):
                c = cn
                r = float(np.mean([dist(c, p) for a in actual for p, _ in a["tg"]]))
            ids = set(id(a) for a in actual)
            for a in actual:
                if a["tipo"] == "ARC":   # extremos originales -> ángulos respecto al centro común
                    p0, p1 = a["p_ini"], a["p_fin"]
                    a0 = angulo(c, p0)
                    a["a0"], a["sw"] = a0, (angulo(c, p1) - a0) % 360.0
                a["c"], a["r"], a["conj"] = c, r, len(actual)
            n_grupos += 1
            resto = [a for a in g if id(a) not in ids]
        else:
            resto = g[1:]
        refinar(resto, prof + 1)

    for g in grupos.values():
        if len(g) > 1:
            refinar(g)
    stats["grupos_ajuste_conjunto"] = n_grupos


def aplanar_arcos(lista):
    out = []
    for a in lista:
        if a["tipo"] == "MULTI":
            out += a["partes"]
        else:
            out.append(a)
    return out


def fusionar_colineales(segs, extremos_otros):
    """Fusiona segmentos colineales contiguos de la misma capa/estilo cuando el punto
    de unión solo lo tocan esas dos entidades (seguro)."""
    tol = 0.05
    nodos = Rejilla(1.0)
    nodo_pos = []

    def nodo(p):
        for _, _, k in nodos.cerca(p[0], p[1], tol):
            return k
        k = len(nodo_pos)
        nodo_pos.append(p)
        nodos.add(p[0], p[1], k)
        return k

    grado = Counter()
    for capa, p in extremos_otros:  # extremos de arcos/splines: bloquean la fusión
        grado[(capa, nodo(p))] += 1
    vivos = {}
    inc = defaultdict(set)
    for i, s in enumerate(segs):
        s["n0"], s["n1"] = nodo(s["p0"]), nodo(s["p1"])
        if s["n0"] == s["n1"]:
            continue
        vivos[i] = s
        for n in (s["n0"], s["n1"]):
            inc[(s["capa"], n)].add(i)
    fusiones = 0
    # máximo de las claves de 'vivos' sin recorrerlas todas en cada fusión (montículo con
    # borrado perezoso; da exactamente el mismo valor que max(vivos.keys()))
    monticulo = [-i for i in vivos]
    heapq.heapify(monticulo)

    def max_vivos():
        while monticulo and -monticulo[0] not in vivos:
            heapq.heappop(monticulo)
        return -monticulo[0] if monticulo else 0

    pend = list(inc.keys())
    while pend:
        key = pend.pop()
        ids = inc.get(key)
        if not ids or len(ids) != 2 or grado[key] > 0:
            continue
        i, j = tuple(ids)
        a, b = vivos[i], vivos[j]
        if a["dashed"] or b["dashed"] or a["layer"] != b["layer"] or a["w"] != b["w"]:
            continue
        n = key[1]
        oa = a["n1"] if a["n0"] == n else a["n0"]
        ob = b["n1"] if b["n0"] == n else b["n0"]
        if oa == ob:
            continue
        P, Q, C = nodo_pos[oa], nodo_pos[ob], nodo_pos[n]
        da, db = unit(sub(C, P)), unit(sub(Q, C))
        if dot(da, db) < math.cos(math.radians(0.05)) or dist_punto_segmento(C, P, Q) > 0.02:
            continue
        nuevo = dict(a)
        nuevo.update(p0=P, p1=Q, n0=oa, n1=ob)
        del vivos[i], vivos[j]
        inc[key].clear()
        inc[(a["capa"], oa)].discard(i)
        inc[(a["capa"], ob)].discard(j)
        k = max(len(segs), max_vivos() + 1) + fusiones
        vivos[k] = nuevo
        heapq.heappush(monticulo, -k)
        inc[(a["capa"], oa)].add(k)
        inc[(a["capa"], ob)].add(k)
        pend += [(a["capa"], oa), (a["capa"], ob)]
        fusiones += 1
    return list(vivos.values()), fusiones


# ---------------------------------------------------------------------------
# Marco y cajetín
# ---------------------------------------------------------------------------
def detectar_marco(pg, segs):
    """Devuelve (rect_interior, [regiones de cajetín]) o (None, []) si no se detecta marco."""
    W, H = pg.ancho, pg.alto
    hor = [s for s in segs if abs(s["p0"][1] - s["p1"][1]) < 0.1 and abs(s["p0"][0] - s["p1"][0]) > 0.6 * W]
    ver = [s for s in segs if abs(s["p0"][0] - s["p1"][0]) < 0.1 and abs(s["p0"][1] - s["p1"][1]) > 0.6 * H]
    if len(hor) < 2 or len(ver) < 2:
        return None, []
    # una línea de marco recorre (casi) todo el rectángulo exterior; así no se confunde con
    # una tabla grande (p. ej. una tabla de medidas que ocupa el 65 % del ancho)
    ox0, ox1 = min(s["p0"][0] for s in ver), max(s["p0"][0] for s in ver)
    oy0, oy1 = min(s["p0"][1] for s in hor), max(s["p0"][1] for s in hor)
    hor = [s for s in hor if abs(s["p0"][0] - s["p1"][0]) >= 0.9 * (ox1 - ox0)]
    ver = [s for s in ver if abs(s["p0"][1] - s["p1"][1]) >= 0.9 * (oy1 - oy0)]
    if len(hor) < 2 or len(ver) < 2:
        return None, []
    ys = [s["p0"][1] for s in hor]
    xs = [s["p0"][0] for s in ver]
    abajo = [y for y in ys if y < H / 2]
    arriba = [y for y in ys if y > H / 2]
    izq = [x for x in xs if x < W / 2]
    der = [x for x in xs if x > W / 2]
    if not (abajo and arriba and izq and der):
        return None, []
    interior = (max(izq), max(abajo), min(der), min(arriba))
    marco_ids = set(id(s) for s in hor + ver)

    # cajetín: componentes de rectas conectadas (extremo sobre otra recta) que tocan el marco
    rectas = [s for s in segs if id(s) not in marco_ids]
    rj = Rejilla(20.0)
    for k, s in enumerate(rectas):
        L = dist(s["p0"], s["p1"])
        nstep = max(1, int(L / 10))
        for t in range(nstep + 1):
            x = s["p0"][0] + (s["p1"][0] - s["p0"][0]) * t / nstep
            y = s["p0"][1] + (s["p1"][1] - s["p0"][1]) * t / nstep
            rj.add(x, y, k)

    def sobre_marco(p):
        x0, y0, x1, y1 = interior
        dentro = x0 - 0.75 <= p[0] <= x1 + 0.75 and y0 - 0.75 <= p[1] <= y1 + 0.75
        return dentro and (min(abs(p[0] - x0), abs(p[0] - x1)) < 0.75 or min(abs(p[1] - y0), abs(p[1] - y1)) < 0.75)

    def en_interior(s):
        x0, y0, x1, y1 = interior
        return all(x0 - 0.75 <= p[0] <= x1 + 0.75 and y0 - 0.75 <= p[1] <= y1 + 0.75 for p in (s["p0"], s["p1"]))

    semillas = [k for k, s in enumerate(rectas) if en_interior(s) and (sobre_marco(s["p0"]) or sobre_marco(s["p1"]))]
    visto = set(semillas)
    cola = list(semillas)
    while cola:
        k = cola.pop()
        s = rectas[k]
        for p in (s["p0"], s["p1"]):
            for _, _, j in rj.cerca(p[0], p[1], 12):
                if j in visto or not en_interior(rectas[j]):
                    continue
                if dist_punto_segmento(p, rectas[j]["p0"], rectas[j]["p1"]) < 0.75:
                    visto.add(j)
                    cola.append(j)
        # también rectas cuyos extremos caen sobre s
        L = dist(s["p0"], s["p1"])
        nstep = max(1, int(L / 10))
        for t in range(nstep + 1):
            x = s["p0"][0] + (s["p1"][0] - s["p0"][0]) * t / nstep
            y = s["p0"][1] + (s["p1"][1] - s["p0"][1]) * t / nstep
            for _, _, j in rj.cerca(x, y, 12):
                if j in visto or not en_interior(rectas[j]):
                    continue
                q = rectas[j]
                if min(dist_punto_segmento(q["p0"], s["p0"], s["p1"]),
                       dist_punto_segmento(q["p1"], s["p0"], s["p1"])) < 0.75:
                    visto.add(j)
                    cola.append(j)
    # componentes conexas del conjunto visto -> regiones
    regiones = []
    restantes = set(visto)
    area_int = (interior[2] - interior[0]) * (interior[3] - interior[1])
    while restantes:
        k = restantes.pop()
        comp = [k]
        cola = [k]
        while cola:
            a = rectas[cola.pop()]
            for j in list(restantes):
                b = rectas[j]
                if min(dist_punto_segmento(b["p0"], a["p0"], a["p1"]), dist_punto_segmento(b["p1"], a["p0"], a["p1"]),
                       dist_punto_segmento(a["p0"], b["p0"], b["p1"]), dist_punto_segmento(a["p1"], b["p0"], b["p1"])) < 0.75:
                    restantes.discard(j)
                    comp.append(j)
                    cola.append(j)
        xs = [p[0] for j in comp for p in (rectas[j]["p0"], rectas[j]["p1"])]
        ys = [p[1] for j in comp for p in (rectas[j]["p0"], rectas[j]["p1"])]
        bb = (min(xs), min(ys), max(xs), max(ys))
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        if len(comp) >= 4 and area > 0 and area < 0.35 * area_int:
            regiones.append(bb)
    return interior, regiones


def es_marco(bbox, interior, regiones):
    if interior is None:
        return False
    x0, y0, x1, y1 = bbox
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ix0, iy0, ix1, iy1 = interior
    if not (ix0 - 0.5 <= cx <= ix1 + 0.5 and iy0 - 0.5 <= cy <= iy1 + 0.5):
        return True
    if (abs(x0 - x1) > 0.5 * (ix1 - ix0) and abs(y0 - y1) < 1) or (abs(y0 - y1) > 0.5 * (iy1 - iy0) and abs(x0 - x1) < 1):
        return True  # línea del propio marco
    for r in regiones:
        if r[0] - 1 <= x0 and x1 <= r[2] + 1 and r[1] - 1 <= y0 and y1 <= r[3] + 1:
            return True
    return False


def bbox_pts(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------------------
# Cotas: emparejado texto <-> flechas, escala y medidas
# ---------------------------------------------------------------------------
RE_LINEAL = re.compile(r"^(\d+(?:[.,]\d+)?)(?:\s*(?:%%p|\+|-)\s*\d+(?:[.,]\d+)?)?$")
RE_RADIAL = re.compile(r"^(R|%%c)\s*(\d+(?:[.,]\d+)?)(?:\s*(?:%%p|\+|-)\s*\d*(?:[.,]\d+)?)?$")
RE_COTA = re.compile(r"^(?:%%c|%%p|%%d|R|M|[xX×]|[\d.,+\-()\s])+$")


def valor(txt):
    return float(txt.replace(",", "."))


def indexar_segmentos(segs, paso=5.0):
    """Rejilla con puntos muestreados a lo largo de cada segmento (para buscar rectas largas)."""
    rj = Rejilla(10.0)
    for s in segs:
        L = dist(s["p0"], s["p1"])
        n = max(1, int(math.ceil(L / paso)))
        for k in range(n + 1):
            rj.add(s["p0"][0] + (s["p1"][0] - s["p0"][0]) * k / n,
                   s["p0"][1] + (s["p1"][1] - s["p0"][1]) * k / n, s)
    return rj


def hay_linea(rj, p, w, tol=0.3):
    """¿Hay un segmento paralelo a w que pase por p?"""
    for _, _, s in rj.cerca(p[0], p[1], 4.0):
        d = unit(sub(s["p1"], s["p0"]))
        if abs(cross(d, w)) < 0.02 and dist_punto_segmento(p, s["p0"], s["p1"]) < tol:
            return True
    return False


def emparejar_lineales(textos, flechas, rj_cota):
    """Para cada texto numérico busca el par de flechas colineales y opuestas que lo acota.
    Solo se aceptan pares unidos por una línea de cota real (segmento de capa cota que pasa
    por el punto medio entre las dos puntas)."""
    if len(flechas) < 2:
        return []
    T = np.array([f[0] for f in flechas])
    D = np.array([f[1] for f in flechas])
    # Las puntas de flecha pequeñas tienen la dirección poco precisa (coordenadas cuantizadas:
    # desviaciones de ~0,5°), así que la dirección de la cota se toma de la recta entre puntas
    # y a las flechas solo se les exige ser paralelas a ella con ±2°.
    pares = []
    wpar = {}
    for i in range(len(flechas)):
        dd = D @ D[i]
        rel = T - T[i]
        L = np.hypot(rel[:, 0], rel[:, 1])
        Ls = np.where(L > 1e-9, L, 1.0)
        sin_i = np.abs(rel[:, 0] * D[i][1] - rel[:, 1] * D[i][0]) / Ls
        sin_j = np.abs(rel[:, 0] * D[:, 1] - rel[:, 1] * D[:, 0]) / Ls
        for j in np.nonzero((dd < -0.997) & (sin_i < 0.035) & (sin_j < 0.035) & (L > 0.5))[0]:
            if j > i:
                w = unit(tuple(T[j] - T[i]))
                mid = tuple((T[i] + T[j]) / 2)
                if hay_linea(rj_cota, mid, w):
                    pares.append((i, int(j)))
                    wpar[(i, int(j))] = w
    res = []
    for t in textos:
        if t["capa"] != "cota":
            continue
        m = RE_LINEAL.match(t["txt"].replace(" ", ""))
        if not m:
            continue
        v = valor(m.group(1))
        if v <= 0:
            continue
        u, c, sz = t["d"], t["centro"], t["size"]
        nt = (-u[1], u[0])   # normal "hacia arriba" del texto
        mejor = None
        for i, j in pares:
            w = wpar[(i, j)]
            if abs(cross(u, w)) > 0.03:
                continue
            ti, tj = tuple(T[i]), tuple(T[j])
            # posición de la línea base del texto respecto a la línea de cota: el texto va
            # encima (ISO, ~0,1-0,4·altura) o centrado en un hueco de la línea (~ -0,32·altura)
            s_base = dot(sub(t["o"], ti), nt)
            if not (-0.5 * sz <= s_base <= 0.9 * sz):
                continue
            pe = abs(s_base - 0.2 * sz)
            a = dot(sub(c, ti), w)
            b = dot(sub(tj, ti), w)
            lo, hi = min(0, b), max(0, b)
            dentro = lo <= a <= hi
            fuera = 0 if dentro else min(abs(a - lo), abs(a - hi))
            if fuera > 4 * t["size"]:
                continue
            clave = (round(pe / (0.4 * sz)), 0 if dentro else 1, abs(b) if dentro else fuera)
            if mejor is None or clave < mejor[0]:
                mejor = (clave, i, j, abs(b), pe)
        if mejor:
            res.append(dict(texto=t, valor=v, i=mejor[1], j=mejor[2], L_pt=mejor[3], perp=mejor[4],
                            w=wpar[(mejor[1], mejor[2])]))
    # un par de flechas solo puede acotar un texto: quedarse con el más cercano
    por_par = {}
    for r in res:
        k = (r["i"], r["j"])
        if k not in por_par or r["perp"] < por_par[k]["perp"]:
            por_par[k] = r
    return list(por_par.values())


def escala_consenso(emp):
    """Escala (denominador) por consenso robusto: grupo más numeroso dentro de ±2 %."""
    ratios = sorted(r["valor"] / (r["L_pt"] * PT_MM) for r in emp if r["L_pt"] > 1)
    if not ratios:
        return None, None, []
    mejor = (0, None)
    for k, x in enumerate(ratios):
        cnt = sum(1 for y in ratios if abs(y / x - 1) < 0.02)
        if cnt > mejor[0]:
            mejor = (cnt, x)
    grupo = [y for y in ratios if abs(y / mejor[1] - 1) < 0.02]
    med = float(np.median(grupo))
    norm = min(ESCALAS_NORMALIZADAS, key=lambda s: abs(s / med - 1))
    if abs(norm / med - 1) < 0.003:
        return med, norm, ratios
    if med >= 2 and abs(round(med) / med - 1) < 0.002:   # escala entera no normalizada (p. ej. 1:95)
        return med, float(round(med)), ratios
    return med, None, ratios


def puntos_clave(lineas, arcos, splines, capa="0"):
    """Puntos notables de la geometría de pieza: extremos, centros y cuadrantes de arcos."""
    pts = []
    for s in lineas:
        if s["capa"] == capa:
            pts += [s["p0"], s["p1"]]
    for a in arcos:
        if a["capa"] != capa:
            continue
        c, r = a["c"], a["r"]
        pts.append(c)
        angs = [0, 90, 180, 270]
        if a["tipo"] == "ARC":
            angs = [a["a0"], a["a0"] + a["sw"]] + [q for q in (0, 90, 180, 270, 360, 450, 540, 630)
                                                    if a["a0"] <= q <= a["a0"] + a["sw"]]
        pts += [(c[0] + r * math.cos(math.radians(q)), c[1] + r * math.sin(math.radians(q))) for q in angs]
    for b in splines:
        if b["capa"] == capa:
            pts += [b["pts"][0], b["pts"][-1]]
    return np.array(pts, float).reshape(-1, 2)


def medir_en_geometria(tip, w, ext_lines, pts0, alcance=200.0):
    """Sigue la línea de referencia que pasa por la punta hasta el primer punto notable de la
    geometría de pieza (capa 0) situado sobre su eje (±0,35 pt), hasta 'alcance' pt más allá."""
    if len(pts0) == 0:
        return None
    n = (-w[1], w[0])
    alc = {1: 0.0, -1: 0.0}   # hasta dónde llega la línea de referencia a cada lado de la punta
    hay_ext = False
    for _, _, s in ext_lines.cerca(tip[0], tip[1], 4.0):
        d = unit(sub(s["p1"], s["p0"]))
        if abs(dot(d, w)) > 0.02 or dist_punto_segmento(tip, s["p0"], s["p1"]) > 0.3:
            continue
        hay_ext = True
        for p in (s["p0"], s["p1"]):
            v = dot(sub(p, tip), n)
            sg = 1 if v > 0 else -1
            alc[sg] = max(alc[sg], abs(v))
    rel = pts0 - np.array(tip)
    pw = rel @ np.array(w)
    if hay_ext:
        mejor = None
        for sg in (1, -1):
            if alc[sg] < 1.0:
                continue
            s_ = sg * (rel @ np.array(n))
            m = (np.abs(pw) < 0.35) & (s_ >= alc[sg] - 1.0) & (s_ <= alc[sg] + alcance)
            if m.any():
                k = np.nonzero(m)[0][np.argmin(s_[m])]
                hueco = s_[k] - alc[sg]
                if mejor is None or hueco < mejor[0]:
                    mejor = (hueco, tuple(pts0[k]))
        if mejor:
            return mejor[1]
    # sin línea de referencia: la punta toca directamente la geometría
    dd = np.hypot(rel[:, 0], rel[:, 1])
    m = (np.abs(pw) < 0.35) & (dd < 1.0)
    if m.any():
        k = np.nonzero(m)[0][np.argmin(dd[m])]
        return tuple(pts0[k])
    return None


def emparejar_radiales(textos, flechas, arcos):
    arcos0 = [a for a in arcos if a["capa"] == "0"]
    rj = Rejilla(20.0)
    for k, f in enumerate(flechas):
        rj.add(f[0][0], f[0][1], k)
    res = []
    for t in textos:
        if t["capa"] != "cota":
            continue
        m = RE_RADIAL.match(t["txt"].replace(" ", ""))
        if not m:
            continue
        tipo, v = ("R" if m.group(1) == "R" else "%%c"), valor(m.group(2))
        c = t["centro"]
        mejor = None
        for x, y, k in rj.cerca(c[0], c[1], 200):
            tip, d = flechas[k]
            if abs(cross(d, sub(c, tip))) > 1.3 * t["size"]:
                continue
            for a in arcos0:
                dc = dist(tip, a["c"])
                if abs(dc - a["r"]) > 0.6 or dc < 1e-6:
                    continue
                if abs(cross(d, unit(sub(tip, a["c"])))) > 0.2:
                    continue
                if a["tipo"] == "ARC":
                    ang = angulo(a["c"], tip)
                    if (ang - a["a0"]) % 360.0 > a["sw"] + 1.0:
                        continue
                clave = (dist(tip, c), abs(dc - a["r"]))
                if mejor is None or clave < mejor[0]:
                    mejor = (clave, a, tip)
        if mejor:
            res.append(dict(texto=t, tipo=tipo, valor=v, arco=mejor[1], tip=mejor[2]))
    return res


# ---------------------------------------------------------------------------
# Programa principal de conversión de una página
# ---------------------------------------------------------------------------
def analizar(page, escala_arg="auto", tol_cierre=0.1, ajustar_extremos=True):
    """Analiza una página: clasifica, convierte curvas, deduce la escala y empareja cotas.
    Devuelve un diccionario de contexto (coordenadas en pt de papel, Y hacia arriba)."""
    pg = extraer(page)
    stats = Counter()
    stats["bezier_total"] = len(pg.bezs)

    # --- grosor de contorno (para lo que no tenga capa PDF reconocible) ---
    long_w = Counter()
    for s in pg.segs:
        long_w[s["w"]] += dist(s["p0"], s["p1"])
    for b in pg.bezs:
        long_w[b["w"]] += dist(b["pts"][0], b["pts"][3])
    total = sum(long_w.values()) or 1
    sig = sorted(w for w, L in long_w.items() if L / total >= 0.03 and w > 0)
    if sig:
        fina = sig[0]
        gruesos = [w for w in sig if w >= 1.3 * fina]
        w_grueso = max(gruesos, key=lambda w: long_w[w]) if gruesos else fina
    else:
        w_grueso = 0.0
    ocgs = Counter(s["layer"] for s in pg.segs + pg.bezs if s["layer"])

    # --- puntas de flecha ---
    flechas = []
    for f in pg.rellenos:
        fl = detectar_flecha(f["pts"])
        f["flecha"] = fl
        c = capa_por_ocg(f["layer"])
        bb = bbox_pts(f["pts"])
        pequeno = max(bb[2] - bb[0], bb[3] - bb[1]) < 20
        f["capa"] = c if c else ("cota" if (fl or pequeno) else "FINA")
        if fl and f["capa"] == "cota":
            flechas.append(fl)
    rj_tips = Rejilla(5.0)
    for k, (tip, d) in enumerate(flechas):
        rj_tips.add(tip[0], tip[1], k)

    # --- capas de trazos ---
    for s in pg.segs + pg.bezs:
        c = capa_por_ocg(s["layer"])
        if c is None:
            if s["dashed"]:
                c = "Ejes"
            elif w_grueso and s["w"] >= 0.85 * w_grueso:
                c = "0"
            else:
                c = "FINA"
                if "p0" in s:  # recta fina que pasa por una punta de flecha -> cota
                    mx = (s["p0"][0] + s["p1"][0]) / 2
                    my = (s["p0"][1] + s["p1"][1]) / 2
                    r = dist(s["p0"], s["p1"]) / 2 + 0.5
                    for x, y, _ in rj_tips.cerca(mx, my, r):
                        if dist_punto_segmento((x, y), s["p0"], s["p1"]) < 0.3:
                            c = "cota"
                            break
                s["fb"] = True   # clasificada por grosor (sin capa PDF reconocida)
        s["capa"] = c

    # una línea de cota partida en varios tramos (p. ej. hueco para el texto): los tramos finos
    # sin capa reconocida, colineales y unidos por un extremo a un tramo de cota, son cota también
    rj_c = Rejilla(2.0)
    for s in pg.segs:
        if s["capa"] == "cota":
            for p in (s["p0"], s["p1"]):
                rj_c.add(p[0], p[1], s)
    pend = [s for s in pg.segs if s.get("fb") and s["capa"] == "FINA"]
    cambio = True
    while cambio:
        cambio = False
        resto = []
        for s in pend:
            d = unit(sub(s["p1"], s["p0"]))
            unida = False
            for p in (s["p0"], s["p1"]):
                for _, _, q in rj_c.cerca(p[0], p[1], 0.05):
                    if abs(cross(d, unit(sub(q["p1"], q["p0"])))) < 0.01:
                        unida = True
                        break
                if unida:
                    break
            if unida:
                s["capa"] = "cota"
                for p in (s["p0"], s["p1"]):
                    rj_c.add(p[0], p[1], s)
                cambio = True
            else:
                resto.append(s)
        pend = resto

    # --- marco / cajetín ---
    interior, regiones = detectar_marco(pg, pg.segs)
    for s in pg.segs:
        if es_marco(bbox_pts([s["p0"], s["p1"]]), interior, regiones):
            s["capa"] = "MARCO"
    for b in pg.bezs:
        if es_marco(bbox_pts(b["pts"]), interior, regiones):
            b["capa"] = "MARCO"
    for f in pg.rellenos:
        if es_marco(bbox_pts(f["pts"]), interior, regiones):
            f["capa"] = "MARCO"

    # --- curvas -> arcos / splines ---
    arcos_l, rectas_bz, splines = convertir_curvas(pg.bezs, stats)
    arcos = aplanar_arcos(arcos_l)
    ajuste_conjunto(arcos, stats)
    if ajustar_extremos:
        ajustar_a_extremos(arcos, stats)
    segs = pg.segs + rectas_bz

    # --- textos: capa ---
    circulos = [a for a in arcos if a["tipo"] == "CIRCLE"]
    for t in pg.textos:
        if es_marco(t["bbox"], interior, regiones):
            t["capa"] = "MARCO"
            continue
        txt = t["txt"].replace(" ", "")
        globo = False
        if re.fullmatch(r"\d{1,3}", txt):
            for a in circulos:
                if dist(a["c"], t["centro"]) < 0.5 * a["r"] and 0.4 * t["size"] < a["r"] < 3 * t["size"]:
                    globo = True
                    break
        t["capa"] = "TEXTO" if (globo or not RE_COTA.match(txt) or not re.search(r"[\d+]", txt)) else "cota"

    # --- fusión de colineales ---
    extremos_otros = []
    for a in arcos:
        if a["tipo"] == "ARC":
            for q in (a["a0"], a["a0"] + a["sw"]):
                extremos_otros.append((a["capa"], (a["c"][0] + a["r"] * math.cos(math.radians(q)),
                                                   a["c"][1] + a["r"] * math.sin(math.radians(q)))))
    for b in splines:
        extremos_otros += [(b["capa"], b["pts"][0]), (b["capa"], b["pts"][3])]
    n_seg_antes = len(segs)
    segs, n_fus = fusionar_colineales(segs, extremos_otros)

    # --- cierre de contornos (capa 0) ---
    sueltos_antes = extremos_sueltos(segs, arcos, splines)
    n_cerrados = cerrar_huecos(segs, arcos, splines, tol_cierre) if tol_cierre > 0 else 0
    sueltos_despues = extremos_sueltos(segs, arcos, splines)

    # --- escala ---
    rj_cota = indexar_segmentos([s for s in segs if s["capa"] == "cota"])
    emp = emparejar_lineales(pg.textos, flechas, rj_cota)
    med, norm, ratios = escala_consenso(emp)
    if escala_arg.lower() == "auto":
        if med is None:
            escala = 1.0
            nota = "NO se pudo deducir la escala (no hay cotas emparejadas): se usa 1:1 sobre el papel."
        elif norm:
            escala = float(norm)
            nota = "1:%g (mediana del consenso %.3f, redondeada)" % (norm, med)
        else:
            escala = med
            nota = "1:%.3f (mediana del consenso; no es una escala entera ni normalizada)" % med
    else:
        escala = float(escala_arg.replace("1:", "").replace(",", "."))
        nota = "1:%g (indicada por el usuario)%s" % (
            escala, "" if med is None else "; el consenso automático habría dado 1:%.3f" % med)

    return dict(sueltos_antes=sueltos_antes, sueltos_despues=sueltos_despues, n_cerrados=n_cerrados,
                tol_cierre=tol_cierre,
                pg=pg, page=page, stats=stats, w_grueso=w_grueso, ocgs=ocgs, flechas=flechas,
                interior=interior, regiones=regiones, arcos=arcos, segs=segs, splines=splines,
                n_seg_antes=n_seg_antes, n_fus=n_fus, rj_cota=rj_cota, emp=emp, med=med,
                ratios=ratios, escala=escala, nota_escala=nota, f=escala * PT_MM)


def escribir_dxf(ctx, ruta_dxf, sin_marco=False):
    pg, f = ctx["pg"], ctx["f"]
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LUNITS"] = 2
    for nombre, (color, lw) in CAPAS.items():
        if nombre in doc.layers:
            ly = doc.layers.get(nombre)
            ly.color, ly.dxf.lineweight = color, lw
        else:
            doc.layers.add(nombre, color=color, lineweight=lw)
    if "ISOCPEUR" not in doc.styles:
        doc.styles.add("ISOCPEUR", font="isocpeur.ttf")
    msp = doc.modelspace()

    def X(p):
        return (p[0] * f, p[1] * f)

    def fuera(capa):
        return sin_marco and capa == "MARCO"

    for s in ctx["segs"]:
        if not fuera(s["capa"]):
            msp.add_line(X(s["p0"]), X(s["p1"]), dxfattribs={"layer": s["capa"]})
    for a in ctx["arcos"]:
        if fuera(a["capa"]):
            continue
        if a["tipo"] == "CIRCLE":
            msp.add_circle(X(a["c"]), a["r"] * f, dxfattribs={"layer": a["capa"]})
        else:
            msp.add_arc(X(a["c"]), a["r"] * f, a["a0"], (a["a0"] + a["sw"]) % 360.0,
                        dxfattribs={"layer": a["capa"]})
    # splines: encadenar Bézier consecutivas del mismo trazado
    spl = sorted(ctx["splines"], key=lambda b: (b["pid"], b["idx"]))
    cadenas = []
    for b in spl:
        u = cadenas[-1][-1] if cadenas else None
        if (u and u["pid"] == b["pid"] and u["idx"] == b["idx"] - 1 and u["capa"] == b["capa"]
                and dist(u["pts"][3], b["pts"][0]) < 1e-6):
            cadenas[-1].append(b)
        else:
            cadenas.append([b])
    for cad in cadenas:
        if fuera(cad[0]["capa"]):
            continue
        # Bezier4P exige puntos Vec2/Vec3 de ezdxf (con tuplas lanza TypeError)
        bs = bezier_to_bspline([Bezier4P([Vec3(p[0] * f, p[1] * f, 0.0) for p in b["pts"]]) for b in cad])
        sp = msp.add_spline(dxfattribs={"layer": cad[0]["capa"]})
        sp.apply_construction_tool(bs)
    ctx["stats"]["entidades_spline"] = len(cadenas)
    for fl in pg.rellenos:
        if fuera(fl["capa"]):
            continue
        if fl["flecha"]:
            v = []
            for p in fl["pts"]:
                if not v or dist(v[-1], p) > 1e-3:
                    v.append(p)
            msp.add_solid([X(v[0]), X(v[1]), X(v[2]), X(v[2])], dxfattribs={"layer": fl["capa"]})
        elif len(fl["pts"]) >= 3:
            h = msp.add_hatch(color=256, dxfattribs={"layer": fl["capa"]})
            h.paths.add_polyline_path([X(p) for p in fl["pts"]], is_closed=True)
    for t in pg.textos:
        if fuera(t["capa"]):
            continue
        rot = math.degrees(math.atan2(t["d"][1], t["d"][0]))
        capa_t = t["capa"]
        if capa_t == "cota" and ctx.get("ajuste") and not t.get("ajustada"):
            capa_t = "cota_no_ajustada"
        msp.add_text(t["txt"], height=t["cap"] * f, rotation=rot,
                     dxfattribs={"layer": capa_t, "style": "ISOCPEUR", "insert": X(t["o"])})
    # --- avisos de zonas que no están a tamaño real (capa AVISOS, siempre se emiten) ---
    for z in ctx.get("zonas", []):
        x0, y0, x1, y1 = z["bbox"]
        msp.add_lwpolyline([X((x0, y0)), X((x1, y0)), X((x1, y1)), X((x0, y1))], close=True,
                           dxfattribs={"layer": "AVISOS"})
        h = 6.0 / PT_MM  # 6 mm de papel
        msp.add_text(z["texto"], height=h * f, dxfattribs={"layer": "AVISOS", "style": "ISOCPEUR",
                                                           "insert": X((x0, y1 + 0.4 * h))})
    for d in ctx.get("detalles_sin_verificar", []):
        x0, y0, x1, y1 = d["bbox"]
        msp.add_lwpolyline([X((x0, y0)), X((x1, y0)), X((x1, y1)), X((x0, y1))], close=True,
                           dxfattribs={"layer": "AVISOS"})
        h = 4.0 / PT_MM
        largo = 0.8 * h * len(d["texto"])
        msp.add_text(d["texto"], height=h * f, dxfattribs={"layer": "AVISOS", "style": "ISOCPEUR",
                                                           "insert": X((x0 - largo - h, (y0 + y1) / 2 - h / 2))})
    doc.saveas(ruta_dxf)
    return doc


def coherente(medido, nominal):
    """Criterio para separar cotas mal emparejadas o de otra escala: error > 2 % del valor
    Y además > 5 mm. (Solo con el 2 % se excluirían cotas pequeñas por puro redondeo.)"""
    return abs(medido - nominal) <= max(0.02 * nominal, 5.0)


def medir_cotas(ctx):
    """Compara cada cota emparejada con la distancia medida en la geometría convertida."""
    f, escala, flechas = ctx["f"], ctx["escala"], ctx["flechas"]
    segs, arcos, splines = ctx["segs"], ctx["arcos"], ctx["splines"]
    ext_lines = indexar_segmentos([s for s in segs if s["capa"] == "cota"])
    pts0 = puntos_clave(segs, arcos, splines)
    filas = []
    for e in ctx["emp"]:
        ti, tj = flechas[e["i"]][0], flechas[e["j"]][0]
        P1 = medir_en_geometria(ti, e["w"], ext_lines, pts0)
        P2 = medir_en_geometria(tj, e["w"], ext_lines, pts0)
        m_geo = abs(dot(sub(P2, P1), e["w"])) * f if (P1 and P2) else None
        loc = e["valor"] / (e["L_pt"] * PT_MM) if e["L_pt"] > 0 else 0
        c = e["texto"]["centro"]
        filas.append(dict(txt=e["texto"]["txt"], v=e["valor"], m_fl=e["L_pt"] * f, m_geo=m_geo, loc=loc,
                          pos=(c[0] * f, c[1] * f), ok=coherente(e["L_pt"] * f, e["valor"]),
                          P=(P1, P2), tips=(ti, tj), w=e["w"], texto=e["texto"]))
    filas.sort(key=lambda r: (-round(r["pos"][1], -2), r["pos"][0]))
    filas_r = []
    for e in emparejar_radiales(ctx["pg"].textos, flechas, arcos):
        rr = e["arco"]["r"] * f
        c = e["texto"]["centro"]
        filas_r.append(dict(txt=e["texto"]["txt"], v=e["valor"], m=rr if e["tipo"] == "R" else 2 * rr,
                            pos=(c[0] * f, c[1] * f), n=e["arco"]["n"] if "conj" not in e["arco"] else -e["arco"]["conj"],
                            tipo=e["arco"]["tipo"],
                            centro=(e["arco"]["c"][0] * f, e["arco"]["c"][1] * f),
                            arco=e["arco"], texto=e["texto"]))
        r_ = filas_r[-1]
        r_["ok"] = coherente(r_["m"], r_["v"])
    filas_r.sort(key=lambda r: (-round(r["pos"][1], -2), r["pos"][0]))
    return filas, filas_r


def informe(ctx, doc, nombre_pdf, npag, npags, sin_marco=False):
    L = []
    log = L.append
    pg, stats, f, escala = ctx["pg"], ctx["stats"], ctx["f"], ctx["escala"]
    page = ctx["page"]
    msp = doc.modelspace()
    log("=" * 100)
    log("INFORME pdf2dxf  -  %s  (página %d de %d)" % (nombre_pdf, npag + 1, npags))
    log("=" * 100)
    log("Página: %.1f x %.1f mm de papel, rotación %d°" % (pg.ancho * PT_MM, pg.alto * PT_MM, page.rotation))
    log("Capas PDF (OCG): %s" % (", ".join("%s(%d)" % kv for kv in ctx["ocgs"].most_common()) or "ninguna"))
    log("Grosor tomado como contorno (para trazos sin capa PDF reconocida): %.2f pt" % ctx["w_grueso"])
    log("Marco detectado: %s; regiones de cajetín/tablas pegadas al marco: %d"
        % ("sí" if ctx["interior"] else "NO", len(ctx["regiones"])))
    log("")
    log("ESCALA: %s" % ctx["nota_escala"])
    log("  Cotas lineales emparejadas con un par de flechas: %d" % len(ctx["emp"]))
    if ctx["ratios"]:
        r = np.array(ctx["ratios"])
        dentro = r[np.abs(r / escala - 1) < 0.02]
        log("  Escalas individuales: mín %.2f  p25 %.2f  mediana %.3f  p75 %.2f  máx %.2f"
            % (r.min(), np.percentile(r, 25), np.median(r), np.percentile(r, 75), r.max()))
        if len(dentro):
            log("  Dentro de ±2 %% de la escala: %d cotas, mediana %.3f, desv. típica %.3f"
                % (len(dentro), np.median(dentro), dentro.std()))
    log("  Factor aplicado: 1 pt de PDF = %.4f mm reales (1 mm de papel = %.3f mm reales)" % (f, escala))
    log("")
    cnt = Counter((e.dxf.layer, e.dxftype()) for e in msp)
    log("ENTIDADES EN EL DXF (capa / tipo / número):")
    for (ly, tp), n in sorted(cnt.items()):
        log("  %-8s %-8s %6d" % (ly, tp, n))
    log("  TOTAL %d" % sum(cnt.values()))
    if sin_marco:
        log("  (--sin-marco: omitidas las entidades del marco y cajetín)")
    log("")
    log("CURVAS BÉZIER: %d en total" % stats["bezier_total"])
    log("  convertidas en arco/círculo: %d  -> %d entidades ARC/CIRCLE (%d grupos de varias Bézier fusionados)"
        % (stats["bezier_a_arco"], len(ctx["arcos"]), stats["arcos_fusionados_grupos"]))
    log("  casi rectas -> LINE:         %d" % stats["bezier_a_linea"])
    log("  no circulares -> SPLINE:     %d  -> %d entidades SPLINE"
        % (stats["bezier_a_spline"], stats["entidades_spline"]))
    log("  arcos no contiguos del mismo círculo reajustados juntos: %d grupos" % stats["grupos_ajuste_conjunto"])
    if stats["grupos_arco_no_fusionados"]:
        log("  grupos de arcos que no pasaron el reajuste común (se dejan sueltos): %d"
            % stats["grupos_arco_no_fusionados"])
    log("Segmentos rectos: %d -> %d tras fusionar %d uniones colineales"
        % (ctx["n_seg_antes"], len(ctx["segs"]), ctx["n_fus"]))
    for k, v in pg.descartados.items():
        log("  %s: %d" % (k, v))
    log("")

    filas, filas_r = ctx["filas"], ctx["filas_r"]
    log("COTAS LINEALES (nominal = texto del plano; medido = distancia en el DXF convertido, mm reales)")
    log("  'flechas'   = distancia entre las puntas de flecha de la línea de cota")
    log("  'geometría' = distancia, en la dirección de la cota, entre los puntos de la capa 0 a los que")
    log("                llegan las líneas de referencia ('-' = no se encontró el punto de pieza)")
    log("  esc.loc = escala que implica esa cota sola; '*' = error entre flechas > 2 % del valor y > 5 mm")
    log("            (otra escala, p. ej. un detalle, o emparejado texto-flechas erróneo): se lista pero")
    log("            no entra en el resumen")
    log("  %-16s %9s %10s %8s %10s %8s %8s  %s" % ("texto", "nominal", "flechas", "err", "geometría", "err",
                                                  "esc.loc", "posición X,Y del texto (mm)"))
    for r in filas:
        g = ("%10.1f %8.1f" % (r["m_geo"], r["m_geo"] - r["v"])) if r["m_geo"] is not None else "%10s %8s" % ("-", "-")
        log("  %-16s %9.1f %10.1f %8.1f %s %8.2f%s %9.0f, %.0f" % (
            r["txt"][:16], r["v"], r["m_fl"], r["m_fl"] - r["v"], g, r["loc"], " " if r["ok"] else "*",
            r["pos"][0], r["pos"][1]))
    log("")
    log("RADIOS Y DIÁMETROS (medido = radio o diámetro del ARC/CIRCLE de capa 0 sobre el que apoya la flecha)")
    log("  nBéz = nº de Bézier fusionadas en esa entidad; 'cN' = radio reajustado junto con otros N-1 tramos")
    log("  no contiguos del mismo círculo; '*' = error > 2 % y > 5 mm (otra escala o emparejado erróneo)")
    log("  %-16s %9s %10s %8s %8s %6s %7s  %s" % ("texto", "nominal", "medido", "err", "err %", "nBéz", "entidad",
                                                 "posición X,Y del texto (mm)"))
    for r in filas_r:
        nb = ("c%d" % -r["n"]) if r["n"] < 0 else str(r["n"])
        log("  %-16s %9.1f %10.1f %8.1f %8.2f%s %6s %7s %9.0f, %.0f" % (
            r["txt"][:16], r["v"], r["m"], r["m"] - r["v"], 100 * (r["m"] - r["v"]) / r["v"],
            " " if r["ok"] else "*", nb, r["tipo"], r["pos"][0], r["pos"][1]))
    log("")

    def resumen(nombre, errs):
        if not errs:
            log("  %-44s sin datos" % nombre)
            return
        a = np.abs(np.array(errs))
        log("  %-44s n=%4d  mediana %7.2f  p95 %7.2f  máx %8.2f mm" % (
            nombre, len(a), np.median(a), np.percentile(a, 95), a.max()))

    if ctx.get("ajuste"):
        informe_ajuste(ctx, log)
    ok = [r for r in filas if r["ok"]]
    log("RESUMEN DE ERRORES |medido - nominal| en mm reales%s"
        % (" (DESPUÉS del ajuste a cotas)" if ctx.get("ajuste") else ""))
    log("  Cotas lineales emparejadas: %d; coherentes (error <= máx(2 %%, 5 mm)): %d; excluidas (*): %d"
        % (len(filas), len(ok), len(filas) - len(ok)))
    resumen("lineales, entre puntas de flecha", [r["m_fl"] - r["v"] for r in ok])
    resumen("lineales, sobre geometría de pieza (capa 0)", [r["m_geo"] - r["v"] for r in ok if r["m_geo"] is not None])
    okr = [r for r in filas_r if r["ok"]]
    log("  Radios/diámetros emparejados: %d; coherentes: %d; excluidos (*): %d"
        % (len(filas_r), len(okr), len(filas_r) - len(okr)))
    resumen("radios R (arco ajustado)", [r["m"] - r["v"] for r in okr if r["txt"].startswith("R")])
    resumen("diámetros Ø (círculo ajustado)", [r["m"] - r["v"] for r in okr if r["txt"].startswith("%%c")])
    log("  Referencia: la resolución de coordenadas del PDF es ~0,04 pt = %.1f mm reales a esta escala."
        % (0.04 * f))
    excl = [r for r in filas if not r["ok"]]
    if excl:
        log("")
        log("COTAS LINEALES EXCLUIDAS, AGRUPADAS POR ESCALA LOCAL (zona a otra escala o emparejado erróneo):")
        # agrupar escalas locales parecidas (±3 %)
        grupos = []
        for r in sorted(excl, key=lambda r: r["loc"]):
            if grupos and r["loc"] > 0 and r["loc"] <= grupos[-1][0]["loc"] * 1.03:
                grupos[-1].append(r)
            else:
                grupos.append([r])
        for rs in sorted(grupos, key=lambda g: -len(g)):
            xs = [r["pos"][0] for r in rs]
            ys = [r["pos"][1] for r in rs]
            k = float(np.median([r["loc"] for r in rs]))
            log("  esc. local ≈ 1:%-8.4g %3d cota(s)  zona X %.0f..%.0f  Y %.0f..%.0f mm   [%s]" % (
                k, len(rs), min(xs), max(xs), min(ys), max(ys), " ".join(r["txt"] for r in rs[:8])))
        log("  Un grupo numeroso con la misma escala local indica una zona dibujada a otra escala; las")
        log("  cotas sueltas suelen ser emparejados texto-flechas erróneos. Las zonas a otra escala NO se")
        log("  reescalan en este prototipo: su geometría queda a la escala general (no a mm reales).")
    log("")
    log("ZONAS A OTRA ESCALA MARCADAS EN EL DXF (capa AVISOS: rectángulo + texto):")
    if not ctx.get("zonas") and not ctx.get("detalles_sin_verificar"):
        log("  ninguna")
    for z in ctx.get("zonas", []):
        x0, y0, x1, y1 = [v * f for v in z["bbox"]]
        log("  %s  [%d cotas; zona X %.0f..%.0f  Y %.0f..%.0f mm]" % (z["texto"], z["n"], x0, x1, y0, y1))
    for d in ctx.get("detalles_sin_verificar", []):
        x0, y0, x1, y1 = [v * f for v in d["bbox"]]
        log("  %s  [marco alrededor del título, X %.0f..%.0f  Y %.0f..%.0f mm; no se pudo medir la escala"
            " de esa vista]" % (d["texto"], x0, x1, y0, y1))
    log("")
    sa, sd = ctx["sueltos_antes"], ctx["sueltos_despues"]
    log("EXTREMOS SUELTOS EN LA CAPA 0 (extremo que no coincide con el de otra entidad):")
    log("  antes del cierre: %d   cerrados (tolerancia %.3g pt de papel = %.2f mm reales): %d   después: %d"
        % (len(sa), ctx["tol_cierre"], ctx["tol_cierre"] * f, ctx["n_cerrados"], len(sd)))
    t_ = sum(1 for p, d1, d2 in sd if d2 < 1e-3)
    log("  de los que quedan, %d son uniones en T (el extremo cae sobre otra entidad) y %d no tocan nada"
        % (t_, len(sd) - t_))
    log("  %-28s %16s %18s" % ("posición X, Y (mm)", "al extremo más", "a la entidad más"))
    log("  %-28s %16s %18s" % ("", "cercano (mm)", "cercana (mm)"))
    for p, d1, d2 in sorted(sd, key=lambda s: (-s[0][1], s[0][0])):
        log("  %12.1f, %-13.1f %16s %18s" % (p[0] * f, p[1] * f,
                                            "%.2f" % (d1 * f) if d1 < 1e9 else "-",
                                            "%.2f" % (d2 * f) if d2 < 1e9 else "-"))
    log("")
    return L


def _extremos_capa(segs, arcos, splines, capa):
    """[(punto, entidad, clave, movible)] de las entidades de una capa."""
    ex = []
    for s in segs:
        if s["capa"] == capa:
            ex += [(s["p0"], s, "p0", True), (s["p1"], s, "p1", True)]
    for a in arcos:
        if a["capa"] == capa and a["tipo"] == "ARC":
            for k, q in (("ini", a["a0"]), ("fin", a["a0"] + a["sw"])):
                ex.append(((a["c"][0] + a["r"] * math.cos(math.radians(q)),
                            a["c"][1] + a["r"] * math.sin(math.radians(q))), a, k, False))
    for b in splines:
        if b["capa"] == capa:
            ex += [(b["pts"][0], b, "s0", False), (b["pts"][3], b, "s3", False)]
    return ex


def extremos_sueltos(segs, arcos, splines, capa="0", tol=1e-4):
    """Extremos que no coinciden (±1e-4 pt) con el extremo de otra entidad de la capa.
    Devuelve [(punto, distancia al extremo ajeno más cercano, distancia a la entidad más
    cercana)] en pt de papel. Si la segunda distancia es ~0 es una unión en T, no un hueco."""
    # (Optimizado para planos densos: mismos resultados que la versión directa, que buscaba en
    # un radio fijo de 50 pt y recorría TODOS los arcos por cada extremo suelto.)
    ex = _extremos_capa(segs, arcos, splines, capa)
    rj = Rejilla(2.0)
    for k, (p, e, _, _) in enumerate(ex):
        rj.add(p[0], p[1], k)
    rj_seg = indexar_segmentos([s for s in segs if s["capa"] == capa])
    arcs = [a for a in arcos if a["capa"] == capa]
    rj_arc = _IndiceArcos(arcs)
    out = []
    for k, (p, e, _, _) in enumerate(ex):
        # extremo ajeno más cercano dentro de 50 pt: se busca en radios crecientes; si dentro de
        # un radio r hay alguno a distancia m < r, el más cercano de todos está también dentro
        # de r, así que el mínimo es el mismo que buscando directamente en 50 pt
        dmin = float("inf")
        for r in (0.25, 2.0, 8.0, 50.0):
            cerca = [math.hypot(x - p[0], y - p[1]) for x, y, j in rj.cerca(p[0], p[1], r) if ex[j][1] is not e]
            if cerca:
                dmin = min(cerca)
                if dmin < r * 0.999 or r == 50.0:
                    break
                dmin = float("inf")
        if dmin <= tol:
            continue
        dent = float("inf")
        vistos = set()     # cada recta sale varias veces (está muestreada cada 5 pt): una basta
        for _, _, s in rj_seg.cerca(p[0], p[1], 6.0):
            if s is not e and id(s) not in vistos:
                vistos.add(id(s))
                dent = min(dent, dist_punto_segmento(p, s["p0"], s["p1"]))
        dent = rj_arc.minimo(p, e, dent)
        out.append((p, dmin, dent))
    return out


class _IndiceArcos:
    """Índice por celdas de los arcos/círculos de una capa, para calcular, para un punto p,
        min(dent, min |dist(p, c) - r|) sobre los arcos que cubren el ángulo de p
    exactamente igual que recorriéndolos todos. |dist(p, c) - r| (si el ángulo de p cae en el
    arco) es la distancia de p a un punto del arco; cada arco se apunta en las celdas por las que
    pasa, y basta mirar los arcos con alguna celda a menos de R del punto si el resultado sale
    <= R. Si no, se amplía R; como último recurso se recorren todos (como antes)."""

    CELDA = 8.0

    def __init__(self, arcs):
        self.arcs = arcs
        self.d = defaultdict(list)
        c_ = self.CELDA
        for i, a in enumerate(arcs):
            if a["tipo"] == "CIRCLE":
                a0, sw = 0.0, 360.0
            else:
                a0, sw = a["a0"], a["sw"]
            r = a["r"]
            n = max(1, int(math.ceil(math.radians(sw) * r / (c_ / 4))))
            celdas = set()
            # margen: flecha de cada cuerda entre muestras (<= c_/4 de arco) + redondeos
            m = (c_ / 4) ** 2 / (8 * r) if r > 0 else 0.0
            m += 1e-6
            for k in range(n + 1):
                q = math.radians(a0 + sw * k / n)
                x, y = a["c"][0] + r * math.cos(q), a["c"][1] + r * math.sin(q)
                for xx in (x - m - c_ / 4, x + m + c_ / 4):
                    for yy in (y - m - c_ / 4, y + m + c_ / 4):
                        celdas.add((int(math.floor(xx / c_)), int(math.floor(yy / c_))))
                celdas.add((int(math.floor(x / c_)), int(math.floor(y / c_))))
            for kk in celdas:
                self.d[kk].append(i)

    @staticmethod
    def _valor(p, a):
        dc = dist(p, a["c"])
        if a["tipo"] == "CIRCLE" or (angulo(a["c"], p) - a["a0"]) % 360.0 <= a["sw"] + 1e-6:
            return abs(dc - a["r"])
        return None

    def minimo(self, p, e, dent):
        c_ = self.CELDA
        vistos = set()
        R = 6.0
        mejor = dent
        while R <= 400.0:
            i0, j0 = int(math.floor((p[0] - R) / c_)), int(math.floor((p[1] - R) / c_))
            i1, j1 = int(math.floor((p[0] + R) / c_)), int(math.floor((p[1] + R) / c_))
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    for k in self.d.get((i, j), ()):
                        if k in vistos:
                            continue
                        vistos.add(k)
                        a = self.arcs[k]
                        if a is e:
                            continue
                        v = self._valor(p, a)
                        if v is not None and v < mejor:
                            mejor = v
            if mejor <= R:
                return mejor
            R *= 4.0
        for k, a in enumerate(self.arcs):     # nada cerca: como la versión original, todos
            if k in vistos or a is e:
                continue
            v = self._valor(p, a)
            if v is not None and v < mejor:
                mejor = v
        return mejor


def cerrar_huecos(segs, arcos, splines, tol, capa="0"):
    """Cierra huecos pequeños (<= tol pt de papel) moviendo el extremo de una LÍNEA al extremo
    ajeno más cercano. Los extremos de arcos y splines no se mueven. Nada por encima de tol."""
    ex = _extremos_capa(segs, arcos, splines, capa)
    rj = Rejilla(1.0)
    for k, (p, e, _, _) in enumerate(ex):
        rj.add(p[0], p[1], k)
    n = 0
    for k, (p, e, clave, movible) in enumerate(ex):
        if not movible:
            continue
        p = e[clave]   # posición actual (puede haber cambiado)
        cand = []
        for x, y, j in rj.cerca(p[0], p[1], tol + 1e-6):
            q, e2, c2, mov2 = ex[j]
            if e2 is e:
                continue
            if mov2:
                q = e2[c2]
            d = math.hypot(q[0] - p[0], q[1] - p[1])
            if d <= tol:
                cand.append((d, 1 if mov2 else 0, q))
        if not cand or min(c[0] for c in cand) <= 1e-9:
            continue   # nada cerca, o ya coincide con algo
        cand.sort(key=lambda c: (c[1], c[0]))   # preferir extremos fijos (arcos/splines)
        q = cand[0][2]
        otro = e["p1"] if clave == "p0" else e["p0"]
        if dist(q, otro) < 1e-6:
            continue
        e[clave] = (q[0], q[1])
        n += 1
    return n


def _componentes_capa0(ctx, tol=0.15):
    """Componentes conexas de la geometría de capa 0 (líneas y arcos unidos por extremos).
    Devuelve (lista de bbox por componente, rejilla de puntos -> nº de componente)."""
    ents = [s for s in ctx["segs"] if s["capa"] == "0"] + \
           [a for a in ctx["arcos"] if a["capa"] == "0" and a["tipo"] == "ARC"]
    pts = []
    for k, e in enumerate(ents):
        if "p0" in e:
            pts += [(e["p0"], k), (e["p1"], k)]
        else:
            for q in (e["a0"], e["a0"] + e["sw"]):
                pts.append(((e["c"][0] + e["r"] * math.cos(math.radians(q)),
                             e["c"][1] + e["r"] * math.sin(math.radians(q))), k))
    padre = list(range(len(ents)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    rj = Rejilla(1.0)
    for p, k in pts:
        for _, _, j in rj.cerca(p[0], p[1], tol):
            padre[raiz(j)] = raiz(k)
        rj.add(p[0], p[1], k)
    bb = {}
    for p, k in pts:
        r_ = raiz(k)
        b = bb.get(r_, (p[0], p[1], p[0], p[1]))
        bb[r_] = (min(b[0], p[0]), min(b[1], p[1]), max(b[2], p[0]), max(b[3], p[1]))
    for k, e in enumerate(ents):   # los arcos pueden sobresalir de sus extremos
        if "c" in e:
            r_ = raiz(k)
            for q in (0, 90, 180, 270, 360, 450, 540, 630):
                if e["a0"] <= q <= e["a0"] + e["sw"]:
                    x = e["c"][0] + e["r"] * math.cos(math.radians(q))
                    y = e["c"][1] + e["r"] * math.sin(math.radians(q))
                    b = bb[r_]
                    bb[r_] = (min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y))
    rp = Rejilla(2.0)
    for p, k in pts:
        rp.add(p[0], p[1], raiz(k))
    return bb, rp


def _zona(bbox, loc, n, esc):
    loc_txt = ("%d" % round(loc)) if abs(loc - round(loc)) < 0.15 else ("%.1f" % loc).replace(".", ",")
    fac = esc / loc
    return dict(bbox=bbox, loc=loc, n=n, factor=fac,
                texto="ZONA A ESCALA 1:%s - NO ESTÁ A TAMAÑO REAL (factor %s)"
                      % (loc_txt, ("%.3f" % fac).replace(".", ",")))


def detectar_zonas(ctx):
    """Zonas dibujadas a otra escala: >= 3 cotas excluidas con la misma escala local (±3 %)
    y próximas entre sí. Devuelve también los títulos de DETALLE sin escala verificada."""
    f, esc = ctx["f"], ctx["escala"]
    excl = [r for r in ctx["filas"] if not r["ok"] and r["loc"] > 0]
    grupos = []
    for r in sorted(excl, key=lambda r: r["loc"]):
        if grupos and r["loc"] <= grupos[-1][-1]["loc"] * 1.03:   # encadenado (±3 % con el anterior)
            grupos[-1].append(r)
        else:
            grupos.append([r])
    zonas = []
    comp_bb = comp_rj = None
    for g in grupos:
        if len(g) < 3:
            continue
        pts = [(r["pos"][0] / f, r["pos"][1] / f) for r in g]
        comp = list(range(len(g)))

        def raiz(i):
            while comp[i] != i:
                i = comp[i]
            return i

        for i in range(len(g)):   # enlace simple: 150 pt de papel entre textos de cota
            for j in range(i + 1, len(g)):
                if dist(pts[i], pts[j]) < 150.0:
                    comp[raiz(j)] = raiz(i)
        clus = defaultdict(list)
        for i in range(len(g)):
            clus[raiz(i)].append(g[i])
        for rs in clus.values():
            # si esa escala está confirmada por muchas cotas (>= 8), basta con 2 por zona
            if len(rs) < (2 if len(g) >= 8 else 3):
                continue
            xy = []
            for r in rs:
                xy.append((r["pos"][0] / f, r["pos"][1] / f))
                xy += list(r["tips"])
                xy += [p for p in r["P"] if p]
            # ampliar al contorno completo de las piezas a las que llegan esas cotas
            if comp_bb is None:
                comp_bb, comp_rj = _componentes_capa0(ctx)
            vistos = set()
            for r in rs:
                for P in r["P"]:
                    if P:
                        for _, _, cid in comp_rj.cerca(P[0], P[1], 0.5):
                            vistos.add(cid)
            for cid in vistos:
                b = comp_bb[cid]
                xy += [(b[0], b[1]), (b[2], b[3])]
            xs = [p[0] for p in xy]
            ys = [p[1] for p in xy]
            m = 12.0
            loc = float(np.median([r["loc"] for r in rs]))
            zonas.append(_zona((min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m), loc, len(rs), esc))
    fusion = True
    while fusion:
        fusion = False
        for i in range(len(zonas)):
            for j in range(i + 1, len(zonas)):
                a, b = zonas[i], zonas[j]
                if (abs(a["loc"] / b["loc"] - 1) < 0.03 and a["bbox"][0] <= b["bbox"][2] and
                        b["bbox"][0] <= a["bbox"][2] and a["bbox"][1] <= b["bbox"][3] and b["bbox"][1] <= a["bbox"][3]):
                    n = a["n"] + b["n"]
                    loc = (a["loc"] * a["n"] + b["loc"] * b["n"]) / n
                    bb = (min(a["bbox"][0], b["bbox"][0]), min(a["bbox"][1], b["bbox"][1]),
                          max(a["bbox"][2], b["bbox"][2]), max(a["bbox"][3], b["bbox"][3]))
                    zonas[i] = _zona(bb, loc, n, esc)
                    del zonas[j]
                    fusion = True
                    break
            if fusion:
                break
    detalles = []
    for t in ctx["pg"].textos:
        if not (re.search(r"\bDETALLE\b|\bDETAIL\b", t["txt"], re.I) and len(t["txt"]) < 20):
            continue
        c = t["centro"]
        if any(z["bbox"][0] <= c[0] <= z["bbox"][2] and z["bbox"][1] <= c[1] <= z["bbox"][3] for z in zonas):
            continue
        m = 2 * t["cap"]
        bb = t["bbox"]
        detalles.append(dict(bbox=(bb[0] - m, bb[1] - m, bb[2] + m, bb[3] + m), titulo=t["txt"].strip(),
                             texto="%s: ESCALA NO VERIFICADA" % t["txt"].strip()))
    return zonas, detalles


# ---------------------------------------------------------------------------
# Ajuste de la geometría a los valores nominales de las cotas
# ---------------------------------------------------------------------------
def _pto_arco(a, ang):
    return (a["c"][0] + a["r"] * math.cos(math.radians(ang)), a["c"][1] + a["r"] * math.sin(math.radians(ang)))


def _niveles(vals, tol):
    """Agrupa coordenadas casi iguales (hueco <= tol, extensión <= 2·tol). -> (nivel por índice, n)"""
    orden = sorted(range(len(vals)), key=lambda i: vals[i])
    lev = [0] * len(vals)
    n = -1
    ini = prev = None
    for i in orden:
        v = vals[i]
        if prev is None or v - prev > tol or v - ini > 2 * tol:
            n += 1
            ini = v
        lev[i] = n
        prev = v
    return lev, n + 1


# Red de seguridad del ajuste a cotas en planos muy densos. _resolver_eje repite un mínimos
# cuadrados denso (restricciones x niveles) quitando una restricción por vuelta: el coste total
# crece como n · m³ (n niveles, m restricciones). Medido en este PC:
#   3473 · 210³ = 3,2e10 (2 ejes)  ->  42 s      1313 · 531³ = 2,0e11  ->  70 s
#   1260 · 870³ = 8,3e11 (+ otro eje) -> 334 s (la página pasaría de 6 minutos)
# Por encima de PRESUPUESTO_AJUSTE (suma de n·m³ de las piezas y ejes ya resueltos) no se ajustan
# las piezas restantes, con un AVISO. Y si aun así el ajuste de una página pasa de
# LIMITE_AJUSTE_S segundos, se deja sin ajustar la pieza/eje en curso y las siguientes.
# Los planos de referencia están muy lejos (máximo 356 · 37³ = 1,8e7, milisegundos).
PRESUPUESTO_AJUSTE = 2.5e11
LIMITE_AJUSTE_S = 150.0


def _resolver_eje(L0, coord, lev_v, cons, tope, descartes, eje, avisos, limite=None):
    """Mínimo desplazamiento de los niveles L0 sujeto a L[b]-L[a] = d (exacto).
    cons: dicts con a, b, d, prio, fila (None si es una restricción interna de arco).
    Si hay contradicción o se supera el tope se descarta una restricción, empezando por las
    de menor prioridad, y se repite. Devuelve L y las restricciones usadas.
    limite: instante (time.perf_counter) a partir del cual se abandona: devuelve (None, cons)."""
    cons = list(cons)
    n = len(L0)
    L0 = np.array(L0, float)

    def quitar(k, motivo):
        c = cons[k]
        if c.get("fila") is not None:
            descartes.append((c["fila"], motivo))
        else:
            avisos.append(("restricción interna de arco descartada (%s)" % motivo, c["arco"]["c"]))
        del cons[k]

    while True:
        if not cons:
            return L0.copy(), cons
        if limite is not None and time.perf_counter() > limite:
            return None, cons
        A = np.zeros((len(cons), n))
        dv = np.array([c["d"] for c in cons])
        for k, c in enumerate(cons):
            A[k, c["b"]] += 1.0
            A[k, c["a"]] -= 1.0
        x, *_ = np.linalg.lstsq(A, dv, rcond=None)
        res = A @ x - dv
        if np.abs(res).max() > 1e-7:          # cadena de cotas que no suma
            malos = [k for k in range(len(cons)) if abs(res[k]) > 1e-7]
            k = min(malos, key=lambda k: (cons[k]["prio"], -abs(res[k])))
            quitar(k, "contradictoria con otras cotas (la cadena no suma; residuo %.2f pt)" % abs(res[k]))
            continue
        L = L0 + A.T @ (np.linalg.pinv(A @ A.T) @ (dv - A @ L0))
        desp = np.abs(L[lev_v] - coord)
        if desp.max() > tope + 1e-9:
            malos = set(int(lev_v[i]) for i in np.nonzero(desp > tope + 1e-9)[0])
            cand = [k for k, c in enumerate(cons) if c["a"] in malos or c["b"] in malos] or list(range(len(cons)))
            k = min(cand, key=lambda k: (cons[k]["prio"],
                                         -abs(cons[k]["d"] - (L0[cons[k]["b"]] - L0[cons[k]["a"]]))))
            quitar(k, "exige mover un vértice %.3f pt (> tope %.3f pt) en %s" % (desp.max(), tope, eje))
            continue
        return L, cons


def ajustar_a_cotas(ctx, tope=0.15, tol_nivel=0.07):
    """Mueve la geometría de capa 0 lo mínimo para que las cotas horizontales/verticales
    fiables midan exactamente su valor nominal, y pone el R/Ø nominal en arcos y círculos.
    Todo en pt de papel. Ver README."""
    f = ctx["f"]
    zonas = [z["bbox"] for z in ctx.get("zonas", [])] + [d["bbox"] for d in ctx.get("detalles_sin_verificar", [])]
    segs = [s for s in ctx["segs"] if s["capa"] == "0"]
    arcs = [a for a in ctx["arcos"] if a["capa"] == "0" and a["tipo"] == "ARC"]
    circs = [a for a in ctx["arcos"] if a["capa"] == "0" and a["tipo"] == "CIRCLE"]
    spls = [b for b in ctx["splines"] if b["capa"] == "0"]

    # vértices: extremos de líneas, arcos y splines, y centros de círculo
    V, rj = [], Rejilla(1.0)

    def vid(p):
        for _, _, k in rj.cerca(p[0], p[1], 1e-5):
            return k
        V.append((float(p[0]), float(p[1])))
        rj.add(p[0], p[1], len(V) - 1)
        return len(V) - 1

    ent_v = []
    for s in segs:
        ent_v.append((s, "L", [vid(s["p0"]), vid(s["p1"])]))
    for a in arcs:
        ent_v.append((a, "A", [vid(_pto_arco(a, a["a0"])), vid(_pto_arco(a, a["a0"] + a["sw"])), vid(a["c"])]))
    for c in circs:
        ent_v.append((c, "C", [vid(c["c"])]))
    for b in spls:
        ent_v.append((b, "S", [vid(b["pts"][0]), vid(b["pts"][3])]))
    nV = len(V)
    reales = set()   # vértices de verdad (no centros de arco), para la estadística
    for e, t, vs_ in ent_v:
        reales |= set(vs_[:2]) if t == "A" else set(vs_)

    # grupos (vistas/piezas): vértices unidos por entidades + cajas que se solapan
    padre = list(range(nV))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    for e, t, vs in ent_v:
        for v in vs[1:]:
            padre[raiz(v)] = raiz(vs[0])
    bb = {}

    def ampliar(k, x, y):
        b = bb.get(k, (x, y, x, y))
        bb[k] = (min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y))

    for e, t, vs in ent_v:
        k = raiz(vs[0])
        for v in (vs[:2] if t == "A" else vs):
            ampliar(k, *V[v])
        if t in ("A", "C"):
            for q in (0, 90, 180, 270, 360, 450, 540, 630):
                if t == "C" or e["a0"] <= q <= e["a0"] + e["sw"]:
                    ampliar(k, *_pto_arco(e, q))
    # Fusionar componentes cuyas cajas se solapan (pieza + sus agujeros/recortes). Se recorren
    # por x0: el primer par (i, j) que se solapa se une (j dentro de i) y se vuelve a empezar.
    # Antes se reordenaba y se empezaba desde el principio tras cada unión (cuadrático en
    # planos con miles de piezas); ahora se sigue desde el primer i que puede haber cambiado:
    # solo cambia la caja de ki, que no se mueve en el orden (su x0 no cambia), así que antes de
    # i solo puede aparecer un solape nuevo con ki. Mismas uniones, en el mismo orden.
    claves = [k for k in bb.keys() if raiz(k) == k]
    claves.sort(key=lambda k: bb[k][0])
    i = 0
    while i < len(claves):
        ki = claves[i]
        a = bb[ki]
        hit = None
        for jpos in range(i + 1, len(claves)):
            b = bb[claves[jpos]]
            if b[0] > a[2] + 0.5:
                break
            if b[1] <= a[3] + 0.5 and a[1] <= b[3] + 0.5:
                hit = jpos
                break
        if hit is None:
            i += 1
            continue
        kj = claves[hit]
        b = bb[kj]
        padre[kj] = ki
        bb[ki] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
        del claves[hit]
        a = bb[ki]
        nuevo_i = i
        for ip in range(i):
            c = bb[claves[ip]]
            if a[0] <= c[2] + 0.5 and a[1] <= c[3] + 0.5 and c[1] <= a[3] + 0.5:
                nuevo_i = ip
                break
        i = nuevo_i
    grupo = [raiz(v) for v in range(nV)]

    def en_zona(g):
        b = bb[g]
        return any(b[0] <= z[2] and z[0] <= b[2] and b[1] <= z[3] and z[1] <= b[3] for z in zonas)

    rj_v = Rejilla(5.0)
    for v in range(nV):
        rj_v.add(V[v][0], V[v][1], v)

    def grupo_de(P):
        """Pieza a la que pertenece un punto: la del vértice más cercano (<= 2 pt) cuya caja lo contiene."""
        mejor = None
        for x, y, v in rj_v.cerca(P[0], P[1], 2.0):
            g = grupo[v]
            b = bb[g]
            if b[0] - 1 <= P[0] <= b[2] + 1 and b[1] - 1 <= P[1] <= b[3] + 1:
                d = math.hypot(x - P[0], y - P[1])
                if mejor is None or d < mejor[0]:
                    mejor = (d, g)
        if mejor is None:   # p. ej. el cuadrante de un círculo grande: caja que lo contenga
            for g, b in bb.items():
                if raiz(g) == g and b[0] - 0.5 <= P[0] <= b[2] + 0.5 and b[1] - 0.5 <= P[1] <= b[3] + 0.5:
                    return g
            return None
        return mejor[1]

    def buscar(P):
        if P is None:
            return None
        for _, _, k in rj.cerca(P[0], P[1], 1e-5):
            return k
        return None

    # --- restricciones lineales candidatas ---
    descartes, cand = [], []
    for r in ctx["filas"]:
        w = r["w"]
        if not r["ok"]:
            descartes.append((r, "emparejado dudoso o zona a otra escala (error entre flechas > 2 % y > 5 mm)"))
            continue
        if r["m_geo"] is None:
            descartes.append((r, "no se encontró el punto de pieza al que llegan las líneas de referencia"))
            continue
        if abs(w[0]) > 1e-3 and abs(w[1]) > 1e-3:
            descartes.append((r, "cota inclinada/alineada (fuera de alcance en esta versión)"))
            continue
        if abs(r["m_geo"] - r["v"]) > tope * f:
            descartes.append((r, "error previo %.2f mm > tolerancia del PDF (%.2f mm = tope)" % (r["m_geo"] - r["v"], tope * f)))
            continue
        ga, gb = grupo_de(r["P"][0]), grupo_de(r["P"][1])
        if ga is None or gb is None:
            descartes.append((r, "el punto medido no pertenece a ninguna pieza de capa 0"))
            continue
        if ga != gb:
            descartes.append((r, "une dos piezas/vistas distintas"))
            continue
        if en_zona(ga):
            descartes.append((r, "pieza dentro de una zona marcada en AVISOS"))
            continue
        eje = 0 if abs(w[1]) <= 1e-3 else 1
        cand.append(dict(fila=r, pa=r["P"][0][eje], pb=r["P"][1][eje], eje=eje, g=ga, v=r["v"] / f))

    # --- radios/diámetros candidatos ---
    rad = {}
    for r in ctx["filas_r"]:
        a = r["arco"]
        es_d = r["txt"].startswith("%%c")
        if not r["ok"]:
            descartes.append((r, "emparejado dudoso (error > 2 % y > 5 mm)"))
            continue
        if a["capa"] != "0":
            descartes.append((r, "el arco no es de capa 0"))
            continue
        lim = (2 if es_d else 1) * tope * f
        if abs(r["m"] - r["v"]) > lim:
            descartes.append((r, "error previo %.2f mm > tolerancia (%.2f mm)" % (r["m"] - r["v"], lim)))
            continue
        kv = buscar(a["c"]) if a["tipo"] == "CIRCLE" else buscar(_pto_arco(a, a["a0"]))
        if kv is not None and en_zona(grupo[kv]):
            descartes.append((r, "pieza dentro de una zona marcada en AVISOS"))
            continue
        r_obj = (r["v"] / 2 if es_d else r["v"]) / f
        if id(a) in rad and abs(rad[id(a)][0] - r_obj) > 1e-9:
            descartes.append((r, "contradice otra cota del mismo arco"))
            continue
        rad[id(a)] = (r_obj, r, kv)
    por_circulo = list(rad.items())
    arco_por_id = {}                 # (antes se buscaba recorriendo 'arcs' cada vez: cuadrático)
    for x in arcs:
        arco_por_id.setdefault(id(x), x)
    for a in arcs:
        if id(a) in rad:
            continue
        for k, (r_obj, r, kv) in por_circulo:
            b = arco_por_id.get(k)
            if b is not None and dist(a["c"], b["c"]) < tol_arco(b["r"]) and abs(a["r"] - b["r"]) < tol_arco(b["r"]):
                rad[id(a)] = (r_obj, r, buscar(_pto_arco(a, a["a0"])))
                break

    grupos_aj = set(c["g"] for c in cand) | set(grupo[kv] for _, _, kv in rad.values() if kv is not None)

    # --- resolver por grupo y eje ---
    avisos_arco = []
    omitidos, gastado = [], [0.0]     # red de seguridad (ver PRESUPUESTO_AJUSTE)
    limite_ajuste = time.perf_counter() + LIMITE_AJUSTE_S
    fijos = set()
    nuevo = list(V)
    aplicadas = []
    for g in grupos_aj:
        vs = [v for v in range(nV) if grupo[v] == g]
        loc = {v: i for i, v in enumerate(vs)}
        Lr = {}
        L0s = {}
        fijados_por_cota = {}
        for eje in (0, 1):
            coord = np.array([V[v][eje] for v in vs])
            lev, nl = _niveles(list(coord), tol_nivel)
            lev = np.array(lev)
            L0 = np.array([coord[lev == k].mean() for k in range(nl)])
            L0s[eje] = L0
            cons = []
            for c in cand:
                if c["g"] != g or c["eje"] != eje:
                    continue
                la = int(np.argmin(np.abs(L0 - c["pa"])))
                lb = int(np.argmin(np.abs(L0 - c["pb"])))
                if abs(L0[la] - c["pa"]) > tol_nivel or abs(L0[lb] - c["pb"]) > tol_nivel:
                    descartes.append((c["fila"], "el punto medido no está alineado con ningún vértice de la pieza "
                                                 "(p. ej. tangente lateral de un arco)"))
                    continue
                if la == lb:
                    descartes.append((c["fila"], "sus dos puntos caen en el mismo nivel de coordenada"))
                    continue
                s = 1.0 if L0[lb] >= L0[la] else -1.0
                cons.append(dict(a=la, b=lb, d=s * c["v"], fila=c["fila"], c=c, prio=1))
            otro = 1 - eje
            for e, t, vv in ent_v:
                if t != "A" or grupo[vv[0]] != g:
                    continue
                ci = vv[2]
                r_t, prio = (rad[id(e)][0], 1) if id(e) in rad else (e["r"], 0)
                for ve in vv[:2]:
                    if abs(V[ve][otro] - V[ci][otro]) < tol_nivel:
                        la, lb = int(lev[loc[ci]]), int(lev[loc[ve]])
                        if la == lb:
                            continue
                        s = 1.0 if V[ve][eje] >= V[ci][eje] else -1.0
                        cons.append(dict(a=la, b=lb, d=s * r_t, fila=None, arco=e, prio=prio))
            # tope por eje = tope/√2 para garantizar el tope total por vértice
            coste = float(len(L0)) * float(len(cons)) ** 3
            L = None
            if gastado[0] + coste <= PRESUPUESTO_AJUSTE and time.perf_counter() < limite_ajuste:
                gastado[0] += coste
                L, usadas = _resolver_eje(L0, coord, lev, cons, tope / math.sqrt(2), descartes, "XY"[eje],
                                          avisos_arco, limite=limite_ajuste)
            else:
                usadas = cons
            if L is None:
                # plano muy denso: no se ajusta esta pieza en este eje (se queda como en el PDF)
                omitidos.append((len(L0), len(cons)))
                for c in usadas:
                    if c.get("fila") is not None:
                        descartes.append((c["fila"], "plano muy denso: se ha omitido el ajuste de esta pieza"))
                L, usadas = L0.copy(), []
            tocados = set()
            for c in usadas:
                tocados |= {c["a"], c["b"]}
                if c.get("fila") is not None:
                    c["c"]["la"], c["c"]["lb"] = c["a"], c["b"]
            Lr[eje] = (L, lev, tocados)
            fijados_por_cota[eje] = set()
            for c in usadas:
                if c.get("fila") is not None:
                    fijados_por_cota[eje] |= {c["a"], c["b"]}
            aplicadas += [c["c"] for c in usadas if c.get("fila") is not None]
        # Niveles fijados por alguna cota: sus vértices van exactamente al valor ajustado.
        # Resto de vértices: desplazamiento interpolado linealmente entre los niveles fijados
        # vecinos (deformación suave), para no alterar las distancias cortas no acotadas
        # (p. ej. un escalón de 80 junto a una base que se ha movido).
        interp = {}
        for eje in (0, 1):
            L, lev, tocados = Lr[eje]
            if tocados:
                ks = sorted(tocados, key=lambda k: L0s[eje][k])
                interp[eje] = (np.array([L0s[eje][k] for k in ks]), np.array([L[k] - L0s[eje][k] for k in ks]))
        for v in vs:
            i = loc[v]
            xy = list(V[v])
            for eje in (0, 1):
                L, lev, tocados = Lr[eje]
                if int(lev[i]) in tocados:
                    xy[eje] = float(L[lev[i]])
                    if int(lev[i]) in fijados_por_cota[eje]:
                        fijos.add(v)
                elif eje in interp:
                    xy[eje] = xy[eje] + float(np.interp(xy[eje], *interp[eje]))
            nuevo[v] = (xy[0], xy[1])
        for c in aplicadas:
            if c["g"] == g and "Lval" not in c:
                L, lev, _ = Lr[c["eje"]]
                c["Lval"] = (float(L[c["la"]]), float(L[c["lb"]]))

    # --- arcos con radio nominal: extremos sobre el círculo (centro ajustado, R nominal) ---
    for e, t, vv in ent_v:
        if t != "A" or id(e) not in rad or grupo[vv[0]] not in grupos_aj:
            continue
        Cn, r_t = nuevo[vv[2]], rad[id(e)][0]
        for ve in vv[:2]:
            P = nuevo[ve]
            dd = dist(Cn, P)
            if abs(dd - r_t) <= 1e-7 or dd < 1e-9:
                continue
            Q = (Cn[0] + (P[0] - Cn[0]) * r_t / dd, Cn[1] + (P[1] - Cn[1]) * r_t / dd)
            if ve in fijos or dist(Q, V[ve]) > tope:
                continue
            nuevo[ve] = Q

    # --- aplicar a las entidades ---
    rad_aplicadas = []
    for e, t, vs in ent_v:
        if grupo[vs[0]] not in grupos_aj:
            continue
        if t == "L":
            e["p0"], e["p1"] = nuevo[vs[0]], nuevo[vs[1]]
        elif t == "S":
            d0 = sub(nuevo[vs[0]], V[vs[0]])
            d3 = sub(nuevo[vs[1]], V[vs[1]])
            p = [tuple(q) for q in e["pts"]]
            e["pts"] = [nuevo[vs[0]], (p[1][0] + d0[0], p[1][1] + d0[1]),
                        (p[2][0] + d3[0], p[2][1] + d3[1]), nuevo[vs[1]]]
        elif t == "C":
            e["c"] = nuevo[vs[0]]
            if id(e) in rad:
                e["r"] = rad[id(e)][0]
                rad_aplicadas.append(rad[id(e)][1])
        else:  # arco: pasa por sus dos extremos nuevos; radio nominal si lo hay
            P0, P1 = nuevo[vs[0]], nuevo[vs[1]]
            if id(e) not in rad and P0 == V[vs[0]] and P1 == V[vs[1]]:
                continue
            Cn = nuevo[vs[2]]
            r_t = rad[id(e)][0] if id(e) in rad else None
            rr = r_t if r_t is not None else (dist(Cn, P0) + dist(Cn, P1)) / 2
            if abs(dist(Cn, P0) - rr) < 1e-7 and abs(dist(Cn, P1) - rr) < 1e-7:
                a0 = angulo(Cn, P0)
                sw = (angulo(Cn, P1) - a0) % 360.0
                if abs(sw - e["sw"]) <= 2.0:
                    e["c"], e["r"], e["a0"], e["sw"] = Cn, rr, a0, sw
                    if r_t is not None:
                        rad_aplicadas.append(rad[id(e)][1])
                    continue
            c_old, r_old, sw_old = e["c"], e["r"], e["sw"]
            mid_old = _pto_arco(e, e["a0"] + e["sw"] / 2)

            def arco_por(r):
                h2 = r * r - (dist(P0, P1) / 2) ** 2
                if h2 < 0:
                    return None
                M = ((P0[0] + P1[0]) / 2, (P0[1] + P1[1]) / 2)
                u = unit(sub(P1, P0))
                nn = (-u[1], u[0])
                h = math.sqrt(h2)
                cs = [(M[0] + nn[0] * h, M[1] + nn[1] * h), (M[0] - nn[0] * h, M[1] - nn[1] * h)]
                c = min(cs, key=lambda q: dist(q, c_old))
                a0 = angulo(c, P0)
                sw = (angulo(c, P1) - a0) % 360.0
                mid = (c[0] + r * math.cos(math.radians(a0 + sw / 2)), c[1] + r * math.sin(math.radians(a0 + sw / 2)))
                return c, a0, sw, dist(mid, mid_old)

            sol = None
            if id(e) in rad:
                sol = arco_por(rad[id(e)][0])
                if sol is None or sol[3] > tope or abs(sol[2] - sw_old) > 2.0:
                    descartes.append((rad[id(e)][1], "el radio nominal no cabe entre los extremos o exige mover el "
                                                     "arco > tope"))
                    sol = None
                else:
                    e["r"] = rad[id(e)][0]
                    rad_aplicadas.append(rad[id(e)][1])
            if sol is None:
                sol = arco_por(r_old)
                if sol is None:   # la cuerda creció por encima del diámetro: semicírculo mínimo
                    sol = arco_por(dist(P0, P1) / 2 * (1 + 1e-12))
                    avisos_arco.append(("cuerda > diámetro", c_old))
                if sol and abs(sol[2] - sw_old) > 2.0:
                    avisos_arco.append(("barrido cambia %.1f°" % (sol[2] - sw_old), c_old))
            if sol:
                e["c"], e["a0"], e["sw"] = sol[0], sol[1], sol[2]
                # extremos exactos: el arco se emite por centro/radio/ángulos; las líneas usan P0/P1
    # --- desplazamientos ---
    vs_aj = [v for v in range(nV) if grupo[v] in grupos_aj and v in reales]
    desp = np.array([dist(nuevo[v], V[v]) for v in vs_aj]) if vs_aj else np.zeros(0)

    # --- comprobación exacta de las cotas aplicadas ---
    comprob = []
    for c in aplicadas:
        la, lb = c["Lval"]
        comprob.append((c["fila"], abs(lb - la) * f))
        c["fila"]["texto"]["ajustada"] = True
    for r in rad_aplicadas:
        r["texto"]["ajustada"] = True
        a = r["arco"]
        comprob.append((r, (2 * a["r"] if r["txt"].startswith("%%c") else a["r"]) * f))
    return dict(tope=tope, n_cand=len(cand), aplicadas=aplicadas, rad_aplicadas=rad_aplicadas,
                descartes=descartes, desp=desp, n_vert=len(vs_aj), grupos=len(grupos_aj),
                avisos_arco=avisos_arco, comprob=comprob, omitidos=omitidos)


def informe_ajuste(ctx, log):
    aj, f = ctx["ajuste"], ctx["f"]
    log("AJUSTE DE LA GEOMETRÍA (capa 0) A LOS VALORES NOMINALES DE LAS COTAS")
    log("  Tope de desplazamiento por vértice: %.3f pt de papel = %.2f mm reales" % (aj["tope"], aj["tope"] * f))
    log("  Piezas/vistas ajustadas: %d  (vértices en ellas: %d)" % (aj["grupos"], aj["n_vert"]))
    n_rad = len(set(id(r) for r in aj["rad_aplicadas"]))
    log("  Cotas lineales aplicadas: %d   cotas R/Ø aplicadas: %d (en %d arcos/círculos; un radio con"
        " ranuras se aplica a todos sus tramos)   descartadas: %d"
        % (len(aj["aplicadas"]), n_rad, len(aj["rad_aplicadas"]), len(aj["descartes"])))
    d = aj["desp"]
    if len(d):
        mov = d[d > 1e-9]
        log("  Desplazamiento de vértices (todos los de piezas ajustadas, n=%d; se mueven %d):" % (len(d), len(mov)))
        log("    mediana %.4f pt = %.2f mm   p95 %.4f pt = %.2f mm   máx %.4f pt = %.2f mm" % (
            np.median(d), np.median(d) * f, np.percentile(d, 95), np.percentile(d, 95) * f, d.max(), d.max() * f))
    errs = [abs(m - r["v"]) for r, m in aj["comprob"]]
    if errs:
        nl = len(aj["aplicadas"])
        el, er = errs[:nl], errs[nl:]
        log("  Comprobación sobre la geometría ajustada (error < 0,01 mm): cotas lineales %d de %d (máx %.1e mm);"
            " arcos/círculos con R/Ø nominal %d de %d (máx %.1e mm)"
            % (sum(1 for e in el if e < 0.01), len(el), max(el) if el else 0,
               sum(1 for e in er if e < 0.01), len(er), max(er) if er else 0))
    sa, sd = ctx.get("sueltos_antes_ajuste", []), ctx.get("sueltos_despues_ajuste", [])
    log("  Extremos sueltos en capa 0: antes del ajuste %d, después %d" % (len(sa), len(sd)))
    for motivo, c in aj["avisos_arco"]:
        log("  AVISO arco con centro (%.0f, %.0f) mm: %s" % (c[0] * f, c[1] * f, motivo))
    fa = [r for r in ctx["filas_antes"] if r["ok"]]
    fd = [r for r in ctx["filas"] if r["ok"]]
    ra = [r for r in ctx["filas_r_antes"] if r["ok"]]
    rd = [r for r in ctx["filas_r"] if r["ok"]]

    def est(errs):
        if not errs:
            return "sin datos"
        a = np.abs(np.array(errs))
        return "n=%4d  mediana %6.2f  p95 %6.2f  máx %7.2f" % (len(a), np.median(a), np.percentile(a, 95), a.max())

    log("  Errores |medido - nominal| (mm), ANTES -> DESPUÉS del ajuste:")
    for nombre, A, D in (
            ("lineales sobre geometría", [r["m_geo"] - r["v"] for r in fa if r["m_geo"] is not None],
             [r["m_geo"] - r["v"] for r in fd if r["m_geo"] is not None]),
            ("radios R", [r["m"] - r["v"] for r in ra if r["txt"].startswith("R")],
             [r["m"] - r["v"] for r in rd if r["txt"].startswith("R")]),
            ("diámetros Ø", [r["m"] - r["v"] for r in ra if r["txt"].startswith("%%c")],
             [r["m"] - r["v"] for r in rd if r["txt"].startswith("%%c")])):
        log("    %-26s antes:   %s" % (nombre, est(A)))
        log("    %-26s después: %s" % ("", est(D)))
    raras = [r for r in ctx["filas"] if r["texto"].get("ajustada") and r["m_geo"] is not None
             and abs(r["m_geo"] - r["v"]) >= 0.01]
    log("  (las cotas 'entre flechas' no cambian: las líneas de cota no se mueven)")
    log("  'Después' se vuelve a medir buscando de nuevo el punto de pieza. En %d cotas aplicadas ese punto"
        % len(raras))
    log("  no es el usado en el ajuste (p. ej. el centro de un arco que no se pudo fijar) y la medida difiere:")
    for r in raras:
        log("    %-10s nominal %9.1f  re-medida %10.2f  en X %7.0f, Y %7.0f mm"
            % (r["txt"][:10], r["v"], r["m_geo"], r["pos"][0], r["pos"][1]))
    log("  COTAS DESCARTADAS PARA EL AJUSTE (su texto va a la capa cota_no_ajustada):")
    for r, motivo in sorted(aj["descartes"], key=lambda x: (-x[0]["pos"][1], x[0]["pos"][0])):
        log("    %-16s %9.1f  en X %7.0f, Y %7.0f mm: %s" % (r["txt"][:16], r["v"], r["pos"][0], r["pos"][1], motivo))
    log("")


def convertir_pagina(doc_pdf, npag, ruta_dxf, args):
    ctx = analizar(doc_pdf[npag], args.escala, tol_cierre=args.tol_cierre)
    ctx["filas"], ctx["filas_r"] = medir_cotas(ctx)
    ctx["zonas"], ctx["detalles_sin_verificar"] = detectar_zonas(ctx)
    if not args.sin_ajuste:
        ctx["filas_antes"], ctx["filas_r_antes"] = ctx["filas"], ctx["filas_r"]
        ctx["sueltos_antes_ajuste"] = extremos_sueltos(ctx["segs"], ctx["arcos"], ctx["splines"])
        ctx["ajuste"] = ajustar_a_cotas(ctx, args.tope_ajuste)
        ctx["sueltos_despues_ajuste"] = extremos_sueltos(ctx["segs"], ctx["arcos"], ctx["splines"])
        ctx["filas"], ctx["filas_r"] = medir_cotas(ctx)
    doc = escribir_dxf(ctx, ruta_dxf, args.sin_marco)
    L = informe(ctx, doc, os.path.basename(doc_pdf.name), npag, len(doc_pdf), args.sin_marco)
    omitidos = (ctx.get("ajuste") or {}).get("omitidos")
    if omitidos:   # red de seguridad del ajuste a cotas (ver PRESUPUESTO_AJUSTE)
        L.append("AVISO: plano muy denso: se omite el ajuste a cotas de %d pieza(s)/eje(s) (el mayor: %d "
                 "niveles y %d restricciones); esa geometría queda como en el PDF."
                 % (len(omitidos), max(o[0] for o in omitidos), max(o[1] for o in omitidos)))
    print("\n".join(L))
    return L, doc, ctx


# ---------------------------------------------------------------------------
# Fuentes de la vista previa
# ---------------------------------------------------------------------------
# ezdxf guarda en ~/.cache/ezdxf/font_manager_cache.json la lista de fuentes del sistema. Si una
# fuente desaparece después (p. ej. isocpeur.ttf al desinstalar AutoCAD), la caché la sigue
# dando por buena, ezdxf no puede abrirla y dibuja los textos como recuadros vacíos. Antes de la
# vista previa se comprueba que las fuentes que se van a usar existen de verdad; si no, se
# reconstruye la caché (una vez por proceso, ~0,5-2 s) y ezdxf cae a una fuente del sistema
# (Arial u otra de su lista). No toca el DXF.
_CACHE_FUENTES_RECONSTRUIDA = False


def _fuentes_del_documento(doc):
    """Nombres de archivo de fuente de los estilos de texto que usan los textos del modelo."""
    from ezdxf.fonts import fonts
    estilos = {e.dxf.get("style", "Standard") for e in doc.modelspace().query("TEXT MTEXT")}
    nombres = set()
    for nombre in estilos:
        try:
            est = doc.styles.get(nombre)
        except Exception:
            est = None
        fuente = (est.dxf.get("font", "") if est is not None else "") or "txt"
        nombres.add(fonts.map_shx_to_ttf(fuente) if fonts.is_shx_font_name(fuente) else fuente)
    return nombres


def _fuentes_rotas(nombres):
    """(rotas, ausentes): fuentes que la caché de ezdxf da por instaladas pero cuyo archivo ya no
    existe, y fuentes que la caché no conoce. Incluye la fuente de reserva de ezdxf."""
    from ezdxf.fonts import fonts
    fm = fonts.font_manager
    cache = getattr(fm, "_font_cache", None)
    rotas, ausentes = [], []
    todas = set(nombres)
    try:
        todas.add(fm.fallback_font_name())
    except Exception:
        pass
    for n in sorted(todas):
        if not n.lower().endswith((".ttf", ".ttc", ".otf")):
            continue
        if cache is None or not fm.has_font(n):
            ausentes.append(n)
            continue
        try:
            ruta = cache[n].file_path
        except Exception:
            continue
        if not os.path.isfile(str(ruta)):
            rotas.append(n)
    return rotas, ausentes


def _cache_fuentes_anticuada():
    """True si alguna carpeta de fuentes de Windows ha cambiado después de escribir la caché
    (se ha instalado o quitado alguna fuente)."""
    from ezdxf.fonts import fonts, font_manager as fmod
    try:
        t_cache = os.path.getmtime(str(fonts._get_font_manager_path()))
    except (OSError, AttributeError):
        return True
    for d in fmod.FONT_DIRECTORIES.get(fmod.platform.system(), []):
        try:
            if os.path.getmtime(os.path.expanduser(d)) > t_cache:
                return True
        except OSError:
            pass
    return False


def preparar_fuentes(doc):
    """Asegura que la vista previa dibuja los textos con fuentes que existen. Devuelve una lista
    de textos para el informe (vacía si no ha hecho falta nada)."""
    global _CACHE_FUENTES_RECONSTRUIDA
    from ezdxf.fonts import fonts
    notas = []
    nombres = _fuentes_del_documento(doc)
    rotas, ausentes = _fuentes_rotas(nombres)
    hace_falta = bool(rotas) or (bool(ausentes) and _cache_fuentes_anticuada())
    if hace_falta and not _CACHE_FUENTES_RECONSTRUIDA:
        _CACHE_FUENTES_RECONSTRUIDA = True
        t0 = time.perf_counter()
        try:
            fonts.build_system_font_cache()          # reescribe la caché con lo que hay de verdad
        except Exception as ex:                      # p. ej. carpeta de caché sin permiso
            try:
                fonts.font_manager.clear()
                fonts.font_manager.build()           # al menos en memoria
            except Exception:
                notas.append("AVISO: no se pudo reconstruir la caché de fuentes de ezdxf (%s)" % ex)
        try:
            fonts.font_manager.add_synonyms(fonts.FONT_SYNONYMS, reverse=True)
        except Exception:
            pass
        # olvidar lo que ezdxf hubiera resuelto con la caché vieja
        getattr(fonts.font_manager, "_match_cache", {}).clear()
        getattr(fonts._CachedFont, "_glyph_caches", {}).clear()
        notas.append("Caché de fuentes de ezdxf reconstruida (%s; %.1f s)"
                     % ("fuentes que ya no existen: " + ", ".join(rotas) if rotas else
                        "fuentes del sistema cambiadas", time.perf_counter() - t0))
        rotas, ausentes = _fuentes_rotas(nombres)
    # Las fuentes que no están (lo normal con isocpeur.ttf, que es de AutoCAD) se sustituyen por
    # la de reserva de ezdxf. Solo es un problema si tampoco hay fuente de reserva utilizable.
    if ausentes or rotas:
        try:
            reserva = fonts.font_manager.fallback_font_name()
            r_rotas, r_ausentes = _fuentes_rotas({reserva})
            ok = reserva not in r_rotas and reserva not in r_ausentes
        except Exception:
            ok = False
        if not ok:
            notas.append("AVISO: vista previa sin fuentes TrueType utilizables: los textos pueden "
                         "salir como recuadros (el DXF no se ve afectado)")
    return notas


def generar_preview(doc, ruta_png, ancho_mm, alto_mm):
    """Dibuja el DXF en un PNG. Devuelve las notas de preparar_fuentes (para el informe)."""
    from ezdxf.addons.drawing import Frontend, RenderContext, layout, config
    from ezdxf.addons.drawing import pymupdf as dpm
    notas = preparar_fuentes(doc)
    ctx = RenderContext(doc)
    backend = dpm.PyMuPdfBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE,
                               color_policy=config.ColorPolicy.BLACK,
                               lineweight_scaling=0.5)
    Frontend(ctx, backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    pagina = layout.Page(ancho_mm, alto_mm, layout.Units.mm, margins=layout.Margins.all(5))
    # PyMuPDF acumula el contenido de la página con 'shape.totalcont += ...' (una copia completa
    # del texto por cada línea dibujada: cuadrático; 6 min en un plano de 140 000 líneas). Mientras
    # se genera la vista previa se acumula en una lista: mismos bytes, mismo PNG.
    init_original, commit_original = pymupdf.Shape.__init__, pymupdf.Shape.commit

    def init_acumulado(self, *a, **k):
        init_original(self, *a, **k)
        self.totalcont = _TextoAcumulado()

    def commit_acumulado(self, *a, **k):
        commit_original(self, *a, **k)       # deja totalcont = "" para reutilizar la forma
        self.totalcont = _TextoAcumulado()

    pymupdf.Shape.__init__, pymupdf.Shape.commit = init_acumulado, commit_acumulado
    try:
        png = backend.get_pixmap_bytes(pagina, fmt="png", dpi=150,
                                       settings=layout.Settings(fit_page=True))
    finally:
        pymupdf.Shape.__init__, pymupdf.Shape.commit = init_original, commit_original
    with open(ruta_png, "wb") as fh:
        fh.write(png)
    return notas


class _TextoAcumulado:
    """Sustituto de str para Shape.totalcont de PyMuPDF: '+=' añade a una lista sin copiar."""

    def __init__(self, partes=None):
        self.partes = partes or []

    def __iadd__(self, s):
        self.partes.append(s)
        return self

    def __add__(self, s):
        return _TextoAcumulado(self.partes + [s])

    def __str__(self):
        return "".join(self.partes)

    def encode(self, *a, **k):
        return str(self).encode(*a, **k)

    def __bool__(self):
        return any(self.partes)

    def __len__(self):
        return sum(len(p) for p in self.partes)


# ---------------------------------------------------------------------------
# Exportación opcional a DWG con la consola de AutoCAD
# ---------------------------------------------------------------------------
def buscar_accoreconsole(ruta_arg):
    if ruta_arg:
        return ruta_arg if os.path.isfile(ruta_arg) else None
    env = os.environ.get("ACCORECONSOLE")
    if env and os.path.isfile(env):
        return env
    candidatos = []
    for base in {os.environ.get("ProgramFiles", ""), os.environ.get("ProgramW6432", "")}:
        if base:
            candidatos += glob.glob(os.path.join(base, "Autodesk", "AutoCAD*", "accoreconsole.exe"))
    return sorted(candidatos)[-1] if candidatos else None


def exportar_dwg(ruta_dxf, accore):
    ruta_dwg = os.path.splitext(ruta_dxf)[0] + ".dwg"
    scr = os.path.splitext(ruta_dxf)[0] + "_dwg.scr"
    if os.path.exists(ruta_dwg):
        os.remove(ruta_dwg)
    with open(scr, "w", encoding="ascii", errors="replace") as fh:
        fh.write('FILEDIA\n0\n_.SAVEAS\n2013\n"%s"\n' % ruta_dwg)
    try:
        # CREATE_NO_WINDOW: que no aparezca una consola negra al lanzarlo desde la ventana (pythonw)
        subprocess.run([accore, "/i", ruta_dxf, "/s", scr, "/l", "en-US"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as ex:
        return None, "no se pudo ejecutar accoreconsole: %s" % ex
    finally:
        try:
            os.remove(scr)
        except OSError:
            pass
    return (ruta_dwg, None) if os.path.isfile(ruta_dwg) else (None, "accoreconsole no generó el DWG")


# ---------------------------------------------------------------------------
def main(argv=None, resultados=None):
    # resultados: lista opcional (la usa la ventana, pdf2dxf_gui.py). Si se da, se añade un dict por
    # página convertida con las rutas generadas y el contexto del análisis. No cambia la conversión.
    # Al volver, el PDF ya está cerrado y ctx["page"] es None (el resto del ctx sigue valiendo).
    filtrar_avisos_conocidos()
    ap = argparse.ArgumentParser(
        prog="pdf2dxf",
        description="Convierte un plano PDF vectorial a DXF (R2010) a escala real 1:1 en mm.")
    ap.add_argument("entrada", help="archivo PDF de entrada")
    ap.add_argument("-o", "--salida", help="DXF de salida (por defecto: salida\\<nombre>.dxf en la carpeta actual)")
    ap.add_argument("--pagina", type=int, help="nº de página a convertir (1 = primera). Por defecto, todas")
    ap.add_argument("--escala", default="auto",
                    help="'auto' (por defecto) o el denominador de la escala, p. ej. 100 para 1:100")
    ap.add_argument("--sin-marco", action="store_true", help="omitir marco y cajetín")
    ap.add_argument("--sin-preview", action="store_true", help="no generar la vista previa PNG")
    ap.add_argument("--sin-ajuste", action="store_true",
                    help="no ajustar la geometría a los valores nominales de las cotas")
    ap.add_argument("--tope-ajuste", type=float, default=0.15,
                    help="desplazamiento máximo por vértice al ajustar a cotas, en pt de papel (0.15)")
    ap.add_argument("--tol-cierre", type=float, default=0.1,
                    help="tolerancia en pt de papel para cerrar huecos entre extremos de la capa 0 "
                         "(por defecto 0.1; 0 = no cerrar)")
    ap.add_argument("--dwg", action="store_true", help="exportar también a DWG con accoreconsole (si existe)")
    ap.add_argument("--accoreconsole", help="ruta de accoreconsole.exe (si no, se busca; también variable ACCORECONSOLE)")
    args = ap.parse_args(argv)

    if args.escala.lower() != "auto":
        try:
            float(args.escala.replace("1:", "").replace(",", "."))
        except ValueError:
            ap.error("--escala debe ser 'auto' o un número (p. ej. 100)")
    if not os.path.isfile(args.entrada):
        sys.stderr.write("ERROR: no se encuentra el archivo de entrada: %s\n" % args.entrada)
        return 1
    try:
        pdf = pymupdf.open(args.entrada)
    except Exception as ex:
        sys.stderr.write("ERROR: no se puede abrir el PDF (%s)\n" % ex)
        return 1
    # El PDF se cierra SIEMPRE al terminar (también con error o excepción): en un lote el proceso
    # hijo sigue vivo y, si no, el PDF quedaría bloqueado en Windows hasta el final del lote.
    contextos = []
    try:
        return _convertir_documento(pdf, args, resultados, contextos)
    finally:
        for ctx in contextos:
            ctx["page"] = None        # la página deja de ser válida al cerrar el documento
        pdf.close()


def _convertir_documento(pdf, args, resultados, contextos):
    """Convierte las páginas pedidas del PDF ya abierto (main() lo cierra después). Añade a
    'contextos' el ctx de cada página, para que main() suelte sus referencias al documento."""
    if args.pagina is not None and not (1 <= args.pagina <= len(pdf)):
        sys.stderr.write("ERROR: el PDF tiene %d página(s); --pagina %d no existe\n" % (len(pdf), args.pagina))
        return 1
    paginas = [args.pagina - 1] if args.pagina else list(range(len(pdf)))
    nombre = os.path.splitext(os.path.basename(args.entrada))[0]
    if args.salida:
        base_dxf = os.path.abspath(args.salida)
    else:
        base_dxf = os.path.abspath(os.path.join("salida", nombre + ".dxf"))
    os.makedirs(os.path.dirname(base_dxf), exist_ok=True)

    accore = None
    if args.dwg:
        accore = buscar_accoreconsole(args.accoreconsole)
        if not accore:
            print("AVISO: no se ha encontrado accoreconsole.exe (AutoCAD). Se generará solo el DXF.")

    for npag in paginas:
        ruta = base_dxf
        if len(paginas) > 1 or (args.pagina and len(pdf) > 1):
            ruta = os.path.splitext(base_dxf)[0] + "_p%d.dxf" % (npag + 1)
        raiz = os.path.splitext(ruta)[0]
        inf, doc, ctx = convertir_pagina(pdf, npag, ruta, args)
        contextos.append(ctx)
        print("DXF:      %s" % ruta)
        if not args.sin_preview:
            try:
                r = pdf[npag].rect
                notas = generar_preview(doc, raiz + "_preview.png", r.width * PT_MM, r.height * PT_MM)
                for n in notas or []:
                    print(n)
                    inf.append(n)
                print("Preview:  %s_preview.png" % raiz)
            except Exception as ex:
                print("AVISO: no se pudo generar la vista previa: %s" % ex)
                inf.append("AVISO: no se pudo generar la vista previa: %s" % ex)
        if accore:
            dwg, err = exportar_dwg(ruta, accore)
            msg = ("DWG:      %s" % dwg) if dwg else ("AVISO: DWG no generado (%s); queda el DXF." % err)
            print(msg)
            inf.append(msg)
        with open(raiz + "_informe.txt", "w", encoding="utf-8") as fh:
            fh.write("\n".join(inf) + "\n")
        print("Informe:  %s_informe.txt" % raiz)
        if resultados is not None:
            resultados.append(dict(pagina=npag + 1, dxf=ruta, informe=raiz + "_informe.txt", ctx=ctx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
