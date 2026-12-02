# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Pruebas automáticas (sin dependencias nuevas: unittest, pymupdf, ezdxf, numpy).

    python -m unittest discover -s pruebas -v          (desde la carpeta del proyecto)

Usan el plano de ejemplo inventado (ejemplos\\planta_vivienda_ejemplo.pdf, 1:50 en A3) y un PDF
mínimo con una elipse que se genera en una carpeta temporal. No escriben nada en el proyecto.
"""
import contextlib
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROYECTO)

import ezdxf          # noqa: E402
import numpy as np    # noqa: E402
import pymupdf        # noqa: E402

import lote           # noqa: E402
import pdf2dxf        # noqa: E402

EJEMPLO = os.path.join(PROYECTO, "ejemplos", "planta_vivienda_ejemplo.pdf")


def convertir(pdf, carpeta, *opciones):
    """Convierte con pdf2dxf.main sin ensuciar la salida de las pruebas. Devuelve (rc, resultados, texto)."""
    res = []
    buf = io.StringIO()
    salida = os.path.join(carpeta, os.path.splitext(os.path.basename(pdf))[0] + ".dxf")
    with contextlib.redirect_stdout(buf):
        rc = pdf2dxf.main([pdf, "-o", salida] + list(opciones), resultados=res)
    return rc, res, buf.getvalue()


class PlanoDeEjemplo(unittest.TestCase):
    """Conversión del plano de ejemplo: escala, medidas, arcos, capas y vista previa."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="pdf2dxf_prueba_")
        cls.rc, res, cls.texto = convertir(EJEMPLO, cls.tmp.name)
        cls.r = res[0]
        cls.doc = ezdxf.readfile(cls.r["dxf"])
        cls.msp = cls.doc.modelspace()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_termina_bien(self):
        self.assertEqual(self.rc, 0)
        self.assertTrue(os.path.isfile(self.r["dxf"]))
        self.assertTrue(os.path.isfile(self.r["informe"]))
        self.assertTrue(os.path.isfile(os.path.splitext(self.r["dxf"])[0] + "_preview.png"))

    def test_escala_1_50(self):
        self.assertEqual(self.r["ctx"]["escala"], 50)
        with open(self.r["informe"], encoding="utf-8") as fh:
            self.assertIn("ESCALA: 1:50", fh.read())

    def test_unidades_mm(self):
        self.assertEqual(self.doc.header["$INSUNITS"], 4)

    def test_contorno_12000_x_8000(self):
        xs, ys = [], []
        for e in self.msp.query('LINE[layer=="0"]'):
            xs += [e.dxf.start.x, e.dxf.end.x]
            ys += [e.dxf.start.y, e.dxf.end.y]
        self.assertGreater(len(xs), 0)
        self.assertAlmostEqual(max(xs) - min(xs), 12000.0, delta=0.5)
        self.assertAlmostEqual(max(ys) - min(ys), 8000.0, delta=0.5)

    def test_puertas_son_arcos_reales(self):
        arcos = list(self.msp.query("ARC"))
        self.assertEqual(len(arcos), 4)
        radios = sorted(round(a.dxf.radius) for a in arcos)
        self.assertEqual(radios, [800, 800, 800, 1000])
        for a in arcos:            # barrido de 90° (puerta abierta)
            barrido = (a.dxf.end_angle - a.dxf.start_angle) % 360.0
            self.assertAlmostEqual(barrido, 90.0, delta=0.5)
        self.assertEqual(len(self.msp.query("SPLINE")), 0)

    def test_capas(self):
        usadas = {e.dxf.layer for e in self.msp}
        self.assertEqual(usadas, {"0", "FINA", "MARCO", "TEXTO", "cota", "cota_no_ajustada"})
        for capa in pdf2dxf.CAPAS:
            self.assertIn(capa, self.doc.layers)

    def test_textos(self):
        textos = {t.dxf.text for t in self.msp.query("TEXT")}
        self.assertIn("12000", textos)
        self.assertIn("8000", textos)
        self.assertIn("DORMITORIO 1", textos)


class Lote(unittest.TestCase):
    """El lote (proceso hijo con multiprocessing 'spawn', como en la ventana) termina en "Hecho"."""

    def test_lote_hecho(self):
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_lote_") as tmp:
            eventos = []
            t = lote.Trabajo(EJEMPLO)
            ej = lote.EjecutorLote([t], tmp, lote.Opciones(dwg=False), eventos.append)
            ej.ejecutar()
            self.assertEqual(t.estado, lote.HECHO, "avisos=%r error=%r" % (t.avisos, t.error))
            self.assertEqual(ej.resumen["hechos"], 1)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "planta_vivienda_ejemplo.dxf")))
            self.assertTrue(any(ev[0] == "fin" for ev in eventos))

    def test_pdf_terminado_no_queda_bloqueado(self):
        """En un lote, el PDF ya convertido se puede renombrar y borrar mientras el proceso hijo
        sigue con el siguiente (antes quedaba abierto y bloqueado hasta el final del lote)."""
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_bloqueo_") as tmp:
            primero = os.path.join(tmp, "primero.pdf")
            segundo = os.path.join(tmp, "segundo.pdf")
            with open(EJEMPLO, "rb") as fh, open(primero, "wb") as sal:
                sal.write(fh.read())
            # el segundo, más largo (6 páginas), para que siga en curso mientras se prueba el primero
            with pymupdf.open() as d, pymupdf.open(EJEMPLO) as e:
                for _ in range(6):
                    d.insert_pdf(e)
                d.save(segundo)
            salida = os.path.join(tmp, "salida")
            trabajos = [lote.Trabajo(primero), lote.Trabajo(segundo)]
            visto = {}

            def notificar(ev):
                if ev[0] == "estado" and ev[1] == 0 and ev[2].estado in (lote.HECHO, lote.HECHO_AVISOS) \
                        and "renombrado" not in visto:
                    visto["segundo_terminado"] = trabajos[1].estado in (lote.HECHO, lote.HECHO_AVISOS,
                                                                       lote.ERROR)
                    visto["hijo_vivo"] = ej._proc is not None and ej._proc.is_alive()
                    try:
                        os.rename(primero, primero + ".renombrado")
                        os.remove(primero + ".renombrado")
                        visto["renombrado"] = True
                    except OSError as ex:
                        visto["renombrado"] = "%s" % ex

            ej = lote.EjecutorLote(trabajos, salida, lote.Opciones(dwg=False), notificar)
            ej.ejecutar()
            self.assertEqual(visto.get("renombrado"), True, visto)
            self.assertFalse(visto["segundo_terminado"], "el segundo PDF ya había terminado: prueba no válida")
            self.assertTrue(visto["hijo_vivo"], "el proceso hijo ya había terminado: prueba no válida")
            self.assertEqual([t.estado for t in trabajos], [lote.HECHO, lote.HECHO])


def crear_pdf_elipse(ruta, centro=(300.0, 200.0), semiejes=(150.0, 60.0)):
    """PDF A4 apaisado con una sola elipse trazada (PyMuPDF la dibuja con 4 Bézier cúbicas)."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    cx, cy = centro
    a, b = semiejes
    s = page.new_shape()
    s.draw_oval(pymupdf.Rect(cx - a, cy - b, cx + a, cy + b))
    s.finish(width=1.0, color=(0, 0, 0))
    s.commit()
    alto = page.rect.height
    doc.save(ruta)
    doc.close()
    return alto


class CurvasNoCirculares(unittest.TestCase):
    """Una curva que no es un arco (elipse) debe salir como SPLINE con el trazado del PDF."""

    def test_elipse_sale_como_spline(self):
        cx, cy, a, b = 300.0, 200.0, 150.0, 60.0
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_elipse_") as tmp:
            pdf = os.path.join(tmp, "elipse.pdf")
            alto = crear_pdf_elipse(pdf, (cx, cy), (a, b))
            rc, res, _ = convertir(pdf, tmp, "--sin-preview")
            self.assertEqual(rc, 0)
            self.assertIsNone(res[0]["ctx"]["page"])         # main() ya ha cerrado el PDF
            f = res[0]["ctx"]["f"]
            self.assertAlmostEqual(f, pdf2dxf.PT_MM)       # sin cotas: 1:1 sobre el papel
            msp = ezdxf.readfile(res[0]["dxf"]).modelspace()
            splines = list(msp.query("SPLINE"))
            self.assertEqual(len(splines), 1)                # las 4 Bézier encadenadas en una
            self.assertEqual(len(msp.query("ARC CIRCLE")), 0)
            sp = splines[0]
            self.assertEqual(sp.dxf.degree, 3)
            # puntos de control = los de las 4 Bézier del PDF (Y hacia arriba, en mm)
            refs = []
            with pymupdf.open(pdf) as d:
                for g in d[0].get_drawings():
                    for it in g["items"]:
                        if it[0] == "c":
                            refs.append([(p.x * f, (alto - p.y) * f) for p in it[1:5]])
            self.assertEqual(len(refs), 4)
            cp = np.array([(p[0], p[1]) for p in sp.control_points])
            self.assertEqual(len(cp), 13)
            tramos = [cp[3 * k:3 * k + 4] for k in range(4)]
            for tramo in tramos:
                self.assertTrue(any(np.abs(tramo - np.array(r)).max() < 1e-6 or
                                    np.abs(tramo[::-1] - np.array(r)).max() < 1e-6 for r in refs))
            # el trazado está sobre la elipse (la Bézier estándar se aparta < 0,03 % del radio)
            ccx, ccy, aa, bb = cx * f, (alto - cy) * f, a * f, b * f
            for p in sp.construction_tool().approximate(200):
                r = math.hypot((p.x - ccx) / aa, (p.y - ccy) / bb)
                self.assertAlmostEqual(r, 1.0, delta=5e-4)
            # con 'res' (y sus ctx) todavía vivos, el PDF de entrada ya no está bloqueado
            os.rename(pdf, pdf + ".renombrado")
            os.remove(pdf + ".renombrado")


class FuentesDeLaVistaPrevia(unittest.TestCase):
    """Con una caché de fuentes de ezdxf que lista una fuente que ya no existe, la vista previa
    reconstruye la caché y dibuja con una fuente real (no recuadros). Se ejecuta en un proceso
    aparte con su propia carpeta de caché (XDG_CACHE_HOME), sin tocar la del usuario."""

    def test_cache_de_fuentes_rota(self):
        script = textwrap.dedent(r'''
            import json, os, sys
            sys.path.insert(0, sys.argv[1])
            cache = os.path.join(os.environ["XDG_CACHE_HOME"], "ezdxf", "font_manager_cache.json")
            import ezdxf                                   # crea la caché (carpeta vacía)
            from ezdxf.fonts import fonts
            d = json.load(open(cache))
            d["font-faces"] = [x for x in d["font-faces"] if not x[0].lower().endswith("isocpeur.ttf")]
            d["font-faces"].append([os.path.join(os.environ["XDG_CACHE_HOME"], "no_existe", "isocpeur.ttf"),
                                    "ISOCPEUR", "Regular", 400, 5])
            json.dump(d, open(cache, "w"))
            fonts.load()                                   # ezdxf vuelve a leer la caché rota
            antes = type(fonts.make_font("isocpeur.ttf", 1.0)).__name__
            import pdf2dxf
            doc = ezdxf.new("R2010")
            doc.styles.add("ISOCPEUR", font="isocpeur.ttf")
            doc.modelspace().add_text("PRUEBA", height=2.5, dxfattribs={"style": "ISOCPEUR"})
            notas = pdf2dxf.preparar_fuentes(doc)
            despues = type(fonts.make_font("isocpeur.ttf", 1.0)).__name__
            rota = any("no_existe" in x[0] for x in json.load(open(cache))["font-faces"])
            print(json.dumps(dict(antes=antes, despues=despues, notas=notas, rota_en_cache=rota)))
        ''')
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_fuentes_") as tmp:
            env = dict(os.environ, XDG_CACHE_HOME=tmp)
            p = subprocess.run([sys.executable, "-c", script, PROYECTO], env=env, capture_output=True,
                               text=True, timeout=300)
            self.assertEqual(p.returncode, 0, p.stderr)
            r = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(r["antes"], "MonospaceFont")     # así salían los recuadros vacíos
        self.assertEqual(r["despues"], "TrueTypeFont")
        self.assertFalse(r["rota_en_cache"])
        self.assertTrue(any("reconstruida" in n for n in r["notas"]), r["notas"])


class CierreDelPDF(unittest.TestCase):
    """pdf2dxf.main cierra siempre el PDF de entrada, también si la conversión lanza una excepción
    (antes, la traza o los resultados guardados lo mantenían abierto y bloqueado en Windows)."""

    def test_cierra_con_excepcion(self):
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_excepcion_") as tmp:
            pdf = os.path.join(tmp, "plano.pdf")
            with open(EJEMPLO, "rb") as fh, open(pdf, "wb") as sal:
                sal.write(fh.read())
            original = pdf2dxf.convertir_pagina

            def falla(*a, **k):
                raise RuntimeError("fallo provocado por la prueba")
            pdf2dxf.convertir_pagina = falla
            error = None
            try:
                convertir(pdf, tmp, "--sin-preview")
            except RuntimeError as ex:
                error = ex                                      # se guarda CON su traza
            finally:
                pdf2dxf.convertir_pagina = original
            self.assertIsNotNone(error, "la conversión debía fallar")
            self.assertIsNotNone(error.__traceback__)          # la traza sigue viva...
            os.rename(pdf, pdf + ".renombrado")                 # ...y el PDF no está bloqueado
            os.remove(pdf + ".renombrado")


class AvisosConocidos(unittest.TestCase):
    """Solo se oculta el DeprecationWarning de ezdxf 1.4.4 con NumPy 2.5 (m.shape = ...); los
    demás avisos siguen saliendo."""

    def test_filtro_concreto(self):
        import warnings
        from ezdxf.math._matrix44 import Matrix44     # implementación en Python (la que avisa)

        def avisos():
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                pdf2dxf.filtrar_avisos_conocidos()
                Matrix44().transform_array_inplace(np.zeros((3, 2)), 2)
                Matrix44().transform_array_inplace(np.zeros((3, 3)), 3)
                warnings.warn("otro aviso obsoleto", DeprecationWarning)
            return [str(x.message) for x in w]

        msgs = avisos()
        self.assertFalse([m for m in msgs if "Setting the shape" in m], msgs)
        self.assertIn("otro aviso obsoleto", msgs)


class ConfiguracionAntigua(unittest.TestCase):
    """La configuración de la 1.0.0 (%APPDATA%\\PDF-A-DWG) se copia a la nueva una sola vez."""

    def test_migracion(self):
        import pdf2dxf_gui
        import datos_programa as d
        with tempfile.TemporaryDirectory(prefix="pdf2dxf_cfg_") as base:
            antigua = os.path.join(base, d.CARPETA_CONFIG_ANTIGUA)
            os.makedirs(antigua)
            with open(os.path.join(antigua, "config.json"), "w", encoding="utf-8") as fh:
                json.dump({"carpeta_salida": "X:\\planos"}, fh)
            self.assertTrue(pdf2dxf_gui.migrar_config_antigua(base))
            nueva = os.path.join(base, d.CARPETA_CONFIG, "config.json")
            self.assertEqual(pdf2dxf_gui.leer_config(nueva)["carpeta_salida"], "X:\\planos")
            self.assertTrue(os.path.isfile(os.path.join(antigua, "config.json")))   # no se borra
            self.assertFalse(pdf2dxf_gui.migrar_config_antigua(base))               # solo una vez


if __name__ == "__main__":
    unittest.main()
