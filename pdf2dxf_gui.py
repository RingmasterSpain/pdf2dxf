# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
pdf2dxf_gui.py - Ventana de "PDF a DXF": convierte en lote planos PDF vectoriales a DXF con
pdf2dxf (y, si el PC tiene AutoCAD, opcionalmente también a DWG).

    pythonw pdf2dxf_gui.py        (o doble clic en PDF-a-DXF.pyw)

Solo usa tkinter/ttk. La conversión va en un proceso hijo (lote.EjecutorLote, multiprocessing
con 'spawn'); la ventana recoge sus mensajes con after() sin bloquearse nunca.
La búsqueda de PDF en la carpeta raíz y la lectura del nº de páginas van en hilos (es E/S, a
menudo en unidades de red) y también se recogen con after().
La configuración (carpetas y opciones) se guarda en %APPDATA%\\PDF-a-DXF\\config.json (la de
versiones anteriores, %APPDATA%\\PDF-A-DWG, se copia la primera vez).
"""
import json
import multiprocessing
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk
import tkinter.font as tkfont

import datos_programa as datos

TITULO = datos.NOMBRE
VERSION = datos.VERSION
CONFIG_DEFECTO = {"carpeta_raiz": "", "carpeta_salida": "",
                  "opciones": {"ajuste": True, "marco": True, "dwg": True, "preview": True,
                               "subcarpetas": True}}

# Topes de la búsqueda de PDF en la carpeta raíz (una raíz mal elegida puede ser enorme)
TOPE_ARCHIVOS = 20000      # entradas (archivos + carpetas) revisadas
TOPE_PROFUNDIDAD = 8       # niveles de subcarpetas por debajo de la raíz
TOPE_PDF = 2000            # PDF listados
TOPE_SEGUNDOS = 60         # duración máxima de una búsqueda (unidades de red lentas)
TOPE_LECTURA_MEMORIA = 200 * 1024 * 1024   # PDF más grandes se abren directamente


def contar_paginas_sin_bloquear(ruta, pymupdf):
    """Nº de páginas de un PDF, o None. Primero lee el archivo entero con Python (la lectura,
    lenta en red, suelta el GIL) y luego lo abre desde memoria; si se abriera desde la ruta,
    PyMuPDF haría la lectura de red reteniendo el GIL y la ventana se quedaría parada."""
    try:
        if os.path.getsize(ruta) <= TOPE_LECTURA_MEMORIA:
            with open(ruta, "rb") as fh:
                datos = fh.read()
            with pymupdf.open(stream=datos, filetype="pdf") as d:
                return len(d)
        with pymupdf.open(ruta) as d:
            return len(d)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Utilidades (sin ventanas)
# ---------------------------------------------------------------------------
def ruta_recurso(nombre):
    """Ruta de un recurso que va junto al programa (compatible con PyInstaller)."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, nombre)


def ruta_programa():
    """Carpeta donde está instalado el programa (la del .exe) o la del código fuente. Ahí están
    LICENSE, LICENCIAS-DE-TERCEROS.md y la carpeta licencias."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def carpeta_appdata():
    return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")


def migrar_config_antigua(base=None):
    """Si existe la carpeta de configuración de versiones anteriores (PDF-A-DWG) y aún no la
    nueva (PDF-a-DXF), copia la antigua. No borra nada. Devuelve True si ha copiado."""
    base = base or carpeta_appdata()
    nueva = os.path.join(base, datos.CARPETA_CONFIG)
    antigua = os.path.join(base, datos.CARPETA_CONFIG_ANTIGUA)
    try:
        if os.path.normcase(nueva) == os.path.normcase(antigua) or os.path.exists(nueva) \
                or not os.path.isdir(antigua):
            return False
        shutil.copytree(antigua, nueva)
        return True
    except OSError:
        return False


def ruta_config_por_defecto():
    return os.path.join(carpeta_appdata(), datos.CARPETA_CONFIG, "config.json")


def leer_config(ruta):
    cfg = json.loads(json.dumps(CONFIG_DEFECTO))
    try:
        with open(ruta, encoding="utf-8") as fh:
            datos = json.load(fh)
        if isinstance(datos, dict):
            for k in ("carpeta_raiz", "carpeta_salida"):
                if isinstance(datos.get(k), str):
                    cfg[k] = datos[k]
            for k, v in (datos.get("opciones") or {}).items():
                if k in cfg["opciones"] and isinstance(v, bool):
                    cfg["opciones"][k] = v
    except (OSError, ValueError):
        pass
    return cfg


def guardar_config(ruta, cfg):
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
        return True
    except OSError:
        return False


def carpeta_documentos():
    d = os.path.join(os.path.expanduser("~"), "Documents")
    return d if os.path.isdir(d) else os.path.expanduser("~")


def activar_dpi():
    """Que Windows no amplíe la ventana como un mapa de bits borroso a 125 %: Tk escala solo."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def buscar_pdf(raiz, subcarpetas, anulada=lambda: False, progreso=None,
               tope_archivos=TOPE_ARCHIVOS, tope_prof=TOPE_PROFUNDIDAD, tope_pdf=TOPE_PDF,
               tope_segundos=TOPE_SEGUNDOS):
    """Busca PDF en 'raiz' (y en sus subcarpetas si se pide). No abre los PDF.
    Devuelve dict: estado ('ok', 'noexiste', 'anulada'), pdfs [(ruta, nombre, subcarpeta)],
    revisados, errores (carpetas ilegibles), topes (lista de textos si se ha cortado)."""
    res = dict(raiz=raiz, estado="ok", pdfs=[], revisados=0, errores=0, topes=[])
    try:
        if not raiz or not os.path.isdir(raiz):
            res["estado"] = "noexiste"
            return res
    except OSError:
        res["estado"] = "noexiste"
        return res
    pila = [(raiz, 0)]
    ultimo = inicio = time.monotonic()
    prof_cortada = False
    parar = False
    while pila and not parar:
        if anulada():
            res["estado"] = "anulada"
            return res
        if time.monotonic() - inicio > tope_segundos:
            res["topes"].append("la búsqueda ha durado más de %d s" % tope_segundos)
            break
        d, prof = pila.pop()
        try:
            it = os.scandir(d)
        except OSError:
            res["errores"] += 1
            continue
        with it:
            rel = os.path.relpath(d, raiz)
            rel = "" if rel == "." else rel
            for e in it:
                res["revisados"] += 1
                if res["revisados"] % 200 == 0 and anulada():
                    res["estado"] = "anulada"
                    return res
                if res["revisados"] > tope_archivos:
                    res["topes"].append("se han revisado más de %d archivos y carpetas" % tope_archivos)
                    parar = True
                    break
                try:
                    if e.is_dir(follow_symlinks=False):
                        if subcarpetas:
                            if prof + 1 > tope_prof:
                                prof_cortada = True
                            else:
                                pila.append((e.path, prof + 1))
                    elif e.name.lower().endswith(".pdf") and e.is_file():
                        res["pdfs"].append((e.path, e.name, rel))
                        if len(res["pdfs"]) >= tope_pdf:
                            res["topes"].append("se han encontrado %d PDF" % tope_pdf)
                            parar = True
                            break
                except OSError:
                    res["errores"] += 1
                if progreso and time.monotonic() - ultimo > 0.25:
                    ultimo = time.monotonic()
                    progreso(res["revisados"], len(res["pdfs"]))
    if prof_cortada:
        res["topes"].append("no se ha entrado en subcarpetas a más de %d niveles" % tope_prof)
    # raíz primero, luego por subcarpeta y nombre (sin distinguir mayúsculas)
    res["pdfs"].sort(key=lambda p: (p[2] != "", p[2].casefold(), p[1].casefold()))
    return res


# ---------------------------------------------------------------------------
# Ventana
# ---------------------------------------------------------------------------
class Ventana:
    INTERVALO_MS = 100        # lectura del proceso de conversión
    INTERVALO_UI_MS = 50      # lectura de los hilos de búsqueda y páginas
    MAX_LINEAS_REGISTRO = 30000
    FILAS_POR_TIC = 400       # filas que se meten en la lista de la izquierda en cada vuelta

    def __init__(self, raiz, lote_mod, ruta_config=None):
        self.root = raiz
        self.lote = lote_mod
        self.ruta_config = ruta_config or ruta_config_por_defecto()
        self.cfg = leer_config(self.ruta_config)
        self._lineas_pend = []
        self._iids_lote = []
        self.trabajos = {}          # iid -> Trabajo
        self._contador = 0
        self.ejecutor = None
        self.en_marcha = False
        self.ultimo_resumen = None
        self.accore = self.lote.buscar_autocad()
        # hilos auxiliares -> cola -> after()
        self.cola_ui = queue.Queue()
        self._gen_busqueda = 0
        self.buscando = False
        self._raiz_buscada = None          # (ruta, subcarpetas) de la última búsqueda lanzada
        self._raiz_todos = []              # [(ruta, nombre, subcarpeta)] de la última búsqueda
        self._raiz_vista = []              # índices de _raiz_todos que pasan el filtro
        self._raiz_llenando = 0            # cuántos de _raiz_vista están ya en el árbol
        self._raiz_marca = {}              # iid izquierda -> está en la lista (bool)
        self._raiz_res = None
        self._filtro_id = None
        self._pend_paginas = {}            # iid derecha -> ruta (nº de páginas aún sin leer)
        self._preparando = None            # Convertir pulsado, esperando a leer páginas
        self._prog_base = ""               # "PDF x de n · pág. k de m" (sin el reloj)
        self._tareas_paginas = queue.Queue()
        threading.Thread(target=self._hilo_paginas, name="paginas", daemon=True).start()

        self.var_raiz = tk.StringVar(value=self.cfg["carpeta_raiz"] or carpeta_documentos())
        self.var_salida = tk.StringVar(
            value=self.cfg["carpeta_salida"] or os.path.join(carpeta_documentos(), datos.NOMBRE))
        op = self.cfg["opciones"]
        self.var_ajuste = tk.BooleanVar(value=op["ajuste"])
        self.var_marco = tk.BooleanVar(value=op["marco"])
        self.var_dwg = tk.BooleanVar(value=op["dwg"] and self.accore is not None)
        self.var_preview = tk.BooleanVar(value=op["preview"])
        self.var_sub = tk.BooleanVar(value=op["subcarpetas"])
        self.var_filtro = tk.StringVar(value="")
        self.var_raiz_estado = tk.StringVar(value="")
        self.var_progreso_txt = tk.StringVar(value="")
        self.var_resumen = tk.StringVar(value="")

        self._estilo()
        self._construir()
        self._actualizar_botones()
        self.root.protocol("WM_DELETE_WINDOW", self.cerrar)
        self.root.after(self.INTERVALO_UI_MS, self._tic_ui)
        self.root.after_idle(self.buscar_raiz)

    # ---------------------------------------------------------------- aspecto
    def _estilo(self):
        r = self.root
        r.title(TITULO)
        try:
            ico = ruta_recurso("pdf2dxf.ico")
            if os.path.isfile(ico):
                r.iconbitmap(ico)
        except tk.TclError:
            pass
        st = ttk.Style(r)
        if "vista" in st.theme_names():
            st.theme_use("vista")
        f = tkfont.nametofont("TkDefaultFont")
        self.fuente_negrita = (f.actual("family"), f.actual("size"), "bold")
        alto = f.metrics("linespace")
        st.configure("Treeview", rowheight=int(alto * 1.35))
        st.configure("Resumen.TLabel", font=self.fuente_negrita)
        st.configure("Ayuda.TLabel", foreground="#1f4e79")
        st.configure("Nota.TLabel", foreground="#555555")
        st.configure("Enlace.TLabel", foreground="#1f4e79", font=(f.actual("family"), f.actual("size"), "underline"))
        # Tamaño en función de los ppp (100 % = 96 ppp) y sin pasarse de la pantalla: a 150-200 %
        # una pantalla normal se queda en 960-1280 x 540-720 "puntos lógicos".
        k = max(1.0, r.winfo_fpixels("1i") / 96.0)
        self.k = k
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        w = min(int(1180 * k), sw - int(40 * k))
        h = min(int(760 * k), sh - int(90 * k))       # deja sitio a la barra de tareas
        r.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - int(20 * k))))
        r.minsize(min(int(820 * k), w), min(int(520 * k), h))

    def _construir(self):
        r = self.root
        k = self.k
        pad = int(5 * k)
        principal = ttk.Frame(r, padding=pad)
        principal.pack(fill="both", expand=True)
        principal.columnconfigure(0, weight=1)

        # --- carpetas
        fc = ttk.Frame(principal)
        fc.grid(row=0, column=0, sticky="ew")
        fc.columnconfigure(1, weight=1)
        ttk.Label(fc, text="Carpeta raíz de los PDF:").grid(row=0, column=0, sticky="w", padx=(0, pad))
        self.ent_raiz = ttk.Entry(fc, textvariable=self.var_raiz)
        self.ent_raiz.grid(row=0, column=1, sticky="ew")
        self.ent_raiz.bind("<Return>", lambda e: self.buscar_raiz())
        self.ent_raiz.bind("<FocusOut>", lambda e: self.buscar_raiz(solo_si_cambia=True))
        self.btn_raiz = ttk.Button(fc, text="Examinar…", command=self.elegir_raiz)
        self.btn_raiz.grid(row=0, column=2, padx=(pad, 0))
        ttk.Label(fc, text="Carpeta de salida:").grid(row=1, column=0, sticky="w", padx=(0, pad), pady=(pad, 0))
        self.ent_salida = ttk.Entry(fc, textvariable=self.var_salida)
        self.ent_salida.grid(row=1, column=1, sticky="ew", pady=(pad, 0))
        self.btn_salida = ttk.Button(fc, text="Examinar…", command=self.elegir_salida)
        self.btn_salida.grid(row=1, column=2, padx=(pad, 0), pady=(pad, 0))

        # --- panel vertical: (listas lado a lado) arriba, registro abajo
        pan = ttk.PanedWindow(principal, orient="vertical")
        pan.grid(row=1, column=0, sticky="nsew", pady=(pad, 0))
        principal.rowconfigure(1, weight=1)
        self.pan_h = ttk.PanedWindow(pan, orient="horizontal")
        pan.add(self.pan_h, weight=3)

        # izquierda: PDF en la carpeta raíz
        fi = ttk.LabelFrame(self.pan_h, text="PDF en la carpeta raíz", padding=pad)
        fi.columnconfigure(0, weight=1)
        fi.rowconfigure(1, weight=1)
        bi = ttk.Frame(fi)
        bi.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, pad))
        bi.columnconfigure(1, weight=1)
        ttk.Label(bi, text="Filtrar:").grid(row=0, column=0, padx=(0, pad))
        self.ent_filtro = ttk.Entry(bi, textvariable=self.var_filtro, width=12)
        self.ent_filtro.grid(row=0, column=1, sticky="ew")
        self.var_filtro.trace_add("write", lambda *a: self._programar_filtro())
        self.chk_sub = ttk.Checkbutton(bi, text="Incluir subcarpetas", variable=self.var_sub,
                                       command=lambda: self.buscar_raiz())
        self.chk_sub.grid(row=0, column=2, padx=(pad, 0))
        self.btn_actualizar = ttk.Button(bi, text="Actualizar", command=lambda: self.buscar_raiz())
        self.btn_actualizar.grid(row=0, column=3, padx=(pad, 0))
        self.arbol_raiz = ttk.Treeview(fi, columns=("nombre", "sub", "lista"), show="headings",
                                       selectmode="extended", height=5)
        for c, t, w, est in (("nombre", "Nombre", 200, True), ("sub", "Subcarpeta", 110, True),
                             ("lista", "En lista", 60, False)):
            self.arbol_raiz.heading(c, text=t, anchor="w" if c != "lista" else "center")
            self.arbol_raiz.column(c, width=int(w * k), minwidth=int(40 * k), stretch=est,
                                   anchor="w" if c != "lista" else "center")
        sbi = ttk.Scrollbar(fi, orient="vertical", command=self.arbol_raiz.yview)
        self.arbol_raiz.configure(yscrollcommand=sbi.set)
        self.arbol_raiz.grid(row=1, column=0, sticky="nsew")
        sbi.grid(row=1, column=1, sticky="ns")
        self.arbol_raiz.tag_configure("en_lista", foreground="#9a9a9a")
        self.arbol_raiz.bind("<Double-1>", self._doble_clic_raiz)
        self.arbol_raiz.bind("<Return>", lambda e: self.anadir_seleccion_raiz())
        self.arbol_raiz.bind("<<TreeviewSelect>>", lambda e: self._actualizar_botones())
        self.lbl_raiz_estado = ttk.Label(fi, textvariable=self.var_raiz_estado, style="Nota.TLabel")
        self.lbl_raiz_estado.grid(row=2, column=0, columnspan=2, sticky="w", pady=(pad // 2, 0))
        # mensaje dentro de la lista cuando no hay nada que mostrar
        fondo = ttk.Style(r).lookup("Treeview", "background") or "white"
        self.lbl_raiz_vacia = tk.Label(self.arbol_raiz, text="", background=fondo, foreground="#555555",
                                       justify="center", wraplength=int(260 * k))
        fbi = ttk.Frame(fi)
        fbi.grid(row=3, column=0, columnspan=2, sticky="w", pady=(pad, 0))
        self.btn_anadir_sel = ttk.Button(fbi, text="Añadir a la lista →", command=self.anadir_seleccion_raiz)
        self.btn_anadir_sel.pack(side="left")
        self.btn_anadir_todos = ttk.Button(fbi, text="Añadir todos", command=self.anadir_todos_raiz)
        self.btn_anadir_todos.pack(side="left", padx=(pad, 0))
        self.pan_h.add(fi, weight=1)

        # derecha: lista de trabajo
        fl = ttk.LabelFrame(self.pan_h, text="Lista de trabajo", padding=pad)
        fl.columnconfigure(0, weight=1)
        fl.rowconfigure(0, weight=1)
        self.arbol = ttk.Treeview(fl, columns=("nombre", "carpeta", "paginas", "estado"), show="headings",
                                  selectmode="extended", height=5)
        for c, t, w, est, anc in (("nombre", "Nombre", 170, True, "w"), ("carpeta", "Carpeta", 150, True, "w"),
                                  ("paginas", "Págs.", 45, False, "center"),
                                  ("estado", "Estado", 115, False, "w")):
            self.arbol.heading(c, text=t, anchor=anc)
            self.arbol.column(c, width=int(w * k), minwidth=int(40 * k), stretch=est, anchor=anc)
        sb = ttk.Scrollbar(fl, orient="vertical", command=self.arbol.yview)
        self.arbol.configure(yscrollcommand=sb.set)
        self.arbol.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.arbol.tag_configure("error", foreground="#a00000")
        self.arbol.tag_configure("avisos", foreground="#8a5a00")
        self.arbol.tag_configure("curso", font=self.fuente_negrita)
        self.arbol.bind("<Delete>", lambda e: self.quitar_seleccionados())
        self.arbol.bind("<<TreeviewSelect>>", lambda e: self._actualizar_botones())
        self.lbl_lista_vacia = tk.Label(
            self.arbol, background=fondo, foreground="#1f4e79", justify="center", wraplength=int(300 * k),
            text="La lista de trabajo está vacía.\n\nElige planos a la izquierda y pulsa «Añadir a la "
                 "lista» (o haz doble clic en un plano).")
        fb = ttk.Frame(fl)
        fb.grid(row=1, column=0, columnspan=2, sticky="w", pady=(pad, 0))
        self.btn_anadir = ttk.Button(fb, text="Añadir otros PDF…", command=self.anadir_dialogo)
        self.btn_anadir.pack(side="left")
        self.btn_quitar = ttk.Button(fb, text="Quitar seleccionados", command=self.quitar_seleccionados)
        self.btn_quitar.pack(side="left", padx=(pad, 0))
        self.btn_vaciar = ttk.Button(fb, text="Vaciar lista", command=self.vaciar)
        self.btn_vaciar.pack(side="left", padx=(pad, 0))
        self.pan_h.add(fl, weight=1)

        # registro
        fr = ttk.LabelFrame(pan, text="Registro", padding=pad)
        fr.columnconfigure(0, weight=1)
        fr.rowconfigure(0, weight=1)
        familias = set(tkfont.families(self.root))
        fija = tkfont.nametofont("TkFixedFont").copy()
        if "Consolas" in familias:
            fija.configure(family="Consolas")
        fija.configure(size=9)
        self.fuente_registro = fija
        self.txt = tk.Text(fr, height=4, wrap="none", font=fija, state="disabled",
                           relief="flat", borderwidth=1, highlightthickness=1, highlightcolor="#b0b0b0",
                           highlightbackground="#c8c8c8", background="#fbfbfb")
        sy = ttk.Scrollbar(fr, orient="vertical", command=self.txt.yview)
        sx = ttk.Scrollbar(fr, orient="horizontal", command=self.txt.xview)
        # se guarda la posición del desplazamiento para no tener que preguntarla con yview(), que
        # obliga a Tk a medir todo el texto
        self._y_fin = 1.0

        def yscroll(a, b):
            self._y_fin = float(b)
            sy.set(a, b)
        self.txt.configure(yscrollcommand=yscroll, xscrollcommand=sx.set)
        self.txt.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        self.txt.tag_configure("aviso", foreground="#8a5a00")
        self.txt.tag_configure("error", foreground="#a00000")
        self.txt.tag_configure("titulo", font=(fija.actual("family"), fija.actual("size"), "bold"))
        pan.add(fr, weight=2)

        # --- opciones
        fo = ttk.LabelFrame(principal, text="Opciones", padding=(pad, pad // 2))
        fo.grid(row=2, column=0, sticky="ew", pady=(pad, 0))
        c1 = ttk.Checkbutton(fo, text="Ajustar la geometría a las cotas", variable=self.var_ajuste)
        c2 = ttk.Checkbutton(fo, text="Incluir marco y cajetín", variable=self.var_marco)
        c3 = ttk.Checkbutton(fo, text="Generar vista previa PNG", variable=self.var_preview)
        c4 = ttk.Checkbutton(fo, text="Generar también DWG si hay AutoCAD instalado", variable=self.var_dwg)
        c1.grid(row=0, column=0, sticky="w", padx=(0, 3 * pad))
        c2.grid(row=0, column=1, sticky="w", padx=(0, 3 * pad))
        c3.grid(row=0, column=2, sticky="w")
        c4.grid(row=1, column=0, columnspan=2, sticky="w")
        self.chk = [c1, c2, c3, c4]
        self.chk_dwg = c4
        if self.accore is None:
            c4.state(["disabled"])
            ttk.Label(fo, text="(no se ha encontrado AutoCAD en este equipo: solo se generará DXF)",
                      style="Nota.TLabel").grid(row=1, column=2, sticky="w")

        # --- acciones y progreso
        fa = ttk.Frame(principal)
        fa.grid(row=3, column=0, sticky="ew", pady=(pad, 0))
        fa.columnconfigure(2, weight=1)
        self.btn_convertir = ttk.Button(fa, text="Convertir", command=self.convertir)
        self.btn_convertir.grid(row=0, column=0)
        self.btn_cancelar = ttk.Button(fa, text="Cancelar", command=self.cancelar)
        self.btn_cancelar.grid(row=0, column=1, padx=(pad, 0))
        self.barra = ttk.Progressbar(fa, mode="determinate", maximum=1, value=0)
        self.barra.grid(row=0, column=2, sticky="ew", padx=(2 * pad, pad))
        ttk.Label(fa, textvariable=self.var_progreso_txt, width=31).grid(row=0, column=3, sticky="w")
        self.btn_abrir = ttk.Button(fa, text="Abrir carpeta de salida", command=self.abrir_salida)
        self.btn_abrir.grid(row=0, column=4, padx=(pad, 0))
        fpie = ttk.Frame(principal)
        fpie.grid(row=4, column=0, sticky="ew", pady=(pad // 2, 0))
        fpie.columnconfigure(0, weight=1)
        self.lbl_resumen = ttk.Label(fpie, textvariable=self.var_resumen, style="Resumen.TLabel")
        self.lbl_resumen.grid(row=0, column=0, sticky="w")
        # enlace discreto "Acerca de" (abajo a la derecha)
        self.lbl_acerca = ttk.Label(fpie, text="Acerca de", style="Enlace.TLabel", cursor="hand2",
                                    takefocus=True)
        self.lbl_acerca.grid(row=0, column=1, sticky="e")
        self.lbl_acerca.bind("<Button-1>", lambda e: self.acerca_de())
        self.lbl_acerca.bind("<Return>", lambda e: self.acerca_de())

        # que las dos listas empiecen repartiéndose el ancho a partes iguales (en cuanto el panel
        # tiene su tamaño real; luego, al redimensionar, se reparten el cambio por igual: weight=1)
        self._sash_puesto = False

        def repartir(ev):
            if not self._sash_puesto and ev.width > 200:
                self._sash_puesto = True
                try:
                    self.pan_h.sashpos(0, ev.width // 2)
                except tk.TclError:
                    pass
        self.pan_h.bind("<Configure>", repartir, add="+")

    # ---------------------------------------------------------------- estado de botones
    def _actualizar_botones(self):
        libre = not self.en_marcha
        hay = bool(self.arbol.get_children())

        def pon(w, activo):
            w.state(["!disabled"] if activo else ["disabled"])
        pon(self.btn_anadir, libre)
        pon(self.btn_anadir_sel, libre and bool(self.arbol_raiz.selection()))
        pon(self.btn_anadir_todos, libre and bool(self.arbol_raiz.get_children()))
        pon(self.btn_quitar, libre and bool(self.arbol.selection()))
        pon(self.btn_vaciar, libre and hay)
        pon(self.btn_convertir, libre and hay)
        pon(self.btn_cancelar, self.en_marcha and (self._preparando is not None
                                                   or not (self.ejecutor and self.ejecutor.cancelado)))
        pon(self.btn_raiz, libre)
        pon(self.btn_salida, libre)
        pon(self.ent_raiz, libre)
        pon(self.ent_salida, libre)
        for c in self.chk:
            pon(c, libre and (c is not self.chk_dwg or self.accore is not None))
        # ayuda: por qué no se puede convertir
        if hay:
            self.lbl_lista_vacia.place_forget()
        else:
            self.lbl_lista_vacia.place(relx=0.5, rely=0.5, anchor="center")
        if libre and not hay:
            self.lbl_resumen.configure(style="Ayuda.TLabel")
            self.var_resumen.set("Añade algún plano a la lista de trabajo para poder convertir.")
        elif self.var_resumen.get().startswith("Añade algún"):
            self._poner_resumen("")

    def _poner_resumen(self, texto):
        self.lbl_resumen.configure(style="Resumen.TLabel")
        self.var_resumen.set(texto)

    # ---------------------------------------------------------------- carpetas
    def elegir_raiz(self):
        ini = self.var_raiz.get()
        d = filedialog.askdirectory(parent=self.root, title="Carpeta raíz de los PDF",
                                    initialdir=ini if os.path.isdir(ini) else carpeta_documentos())
        if d:
            self.var_raiz.set(os.path.normpath(d))
            self.buscar_raiz()

    def elegir_salida(self):
        ini = self.var_salida.get()
        while ini and not os.path.isdir(ini):
            nuevo = os.path.dirname(ini)
            if nuevo == ini:
                break
            ini = nuevo
        d = filedialog.askdirectory(parent=self.root, title="Carpeta de salida",
                                    initialdir=ini if os.path.isdir(ini) else carpeta_documentos())
        if d:
            self.var_salida.set(os.path.normpath(d))

    def abrir_salida(self):
        d = self.var_salida.get().strip()
        if not d or not os.path.isdir(d):
            messagebox.showinfo(TITULO, "La carpeta de salida todavía no existe:\n%s" % d, parent=self.root)
            return
        try:
            os.startfile(d)
        except (OSError, AttributeError) as ex:
            messagebox.showerror(TITULO, "No se pudo abrir la carpeta:\n%s" % ex, parent=self.root)

    # ---------------------------------------------------------------- acerca de
    def acerca_de(self):
        """Ventana "Acerca de": nombre, versión, licencia, código fuente y licencias."""
        if getattr(self, "_win_acerca", None) is not None and self._win_acerca.winfo_exists():
            self._win_acerca.lift()
            self._win_acerca.focus_set()
            return
        k = self.k
        pad = int(8 * k)
        w = tk.Toplevel(self.root)
        self._win_acerca = w
        w.title("Acerca de %s" % TITULO)
        w.transient(self.root)
        w.resizable(False, False)
        try:
            ico = ruta_recurso("pdf2dxf.ico")
            if os.path.isfile(ico):
                w.iconbitmap(ico)
        except tk.TclError:
            pass
        f = ttk.Frame(w, padding=2 * pad)
        f.pack(fill="both", expand=True)
        ancho = int(420 * k)
        ttk.Label(f, text="%s %s" % (TITULO, VERSION), font=(self.fuente_negrita[0], self.fuente_negrita[1] + 3,
                                                             "bold")).pack(anchor="w")
        ttk.Label(f, text=datos.DESCRIPCION + ".", wraplength=ancho).pack(anchor="w", pady=(pad // 2, 0))
        ttk.Label(f, text=datos.COPYRIGHT).pack(anchor="w", pady=(pad, 0))
        ttk.Label(f, text=datos.CREDITO_AUTOR, wraplength=ancho).pack(anchor="w", pady=(pad // 2, 0))
        ttk.Label(f, text=datos.CREDITO_PROGRAMADOR, wraplength=ancho).pack(anchor="w")
        ttk.Label(f, wraplength=ancho, justify="left",
                  text="Software libre bajo la licencia GNU AGPL v3 (o posterior). Se distribuye "
                       "SIN NINGUNA GARANTÍA. Puedes usarlo, estudiarlo, modificarlo y redistribuirlo "
                       "según esa licencia.").pack(anchor="w", pady=(pad // 2, 0))
        if datos.URL_PROYECTO:
            ttk.Label(f, text="Código fuente:").pack(anchor="w", pady=(pad, 0))
            enlace = ttk.Label(f, text=datos.URL_PROYECTO, style="Enlace.TLabel", cursor="hand2")
            enlace.pack(anchor="w")
            enlace.bind("<Button-1>", lambda e: self._abrir_url(datos.URL_PROYECTO))
        ttk.Label(f, wraplength=ancho, justify="left", style="Nota.TLabel",
                  text="Usa PyMuPDF/MuPDF, ezdxf, NumPy, Pillow, fontTools, Python y Tcl/Tk, "
                       "cada uno con su propia licencia.").pack(anchor="w", pady=(pad, 0))
        fb = ttk.Frame(f)
        fb.pack(anchor="e", pady=(2 * pad, 0))
        ttk.Button(fb, text="Abrir carpeta de licencias", command=self.abrir_licencias).pack(side="left")
        cerrar = ttk.Button(fb, text="Cerrar", command=w.destroy)
        cerrar.pack(side="left", padx=(pad, 0))
        w.bind("<Escape>", lambda e: w.destroy())
        w.update_idletasks()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w.winfo_reqwidth()) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - w.winfo_reqheight()) // 3)
        w.geometry("+%d+%d" % (x, y))
        cerrar.focus_set()

    def _abrir_url(self, url):
        try:
            webbrowser.open(url)
        except Exception as ex:
            messagebox.showerror(TITULO, "No se pudo abrir la dirección:\n%s\n\n%s" % (url, ex),
                                 parent=self._win_acerca or self.root)

    def abrir_licencias(self):
        d = os.path.join(ruta_programa(), "licencias")
        padre = getattr(self, "_win_acerca", None) or self.root
        if not os.path.isdir(d):
            messagebox.showinfo(TITULO, "No se encuentra la carpeta de licencias:\n%s" % d, parent=padre)
            return
        try:
            os.startfile(d)
        except (OSError, AttributeError) as ex:
            messagebox.showerror(TITULO, "No se pudo abrir la carpeta:\n%s" % ex, parent=padre)

    # ---------------------------------------------------------------- búsqueda en la carpeta raíz
    def buscar_raiz(self, solo_si_cambia=False):
        """Lanza (en un hilo) la búsqueda de PDF en la carpeta raíz. Anula la anterior."""
        raiz = self.var_raiz.get().strip()
        raiz = os.path.normpath(raiz) if raiz else ""
        clave = (raiz.casefold(), bool(self.var_sub.get()))
        if solo_si_cambia and clave == self._raiz_buscada:
            return
        self._raiz_buscada = clave
        self._gen_busqueda += 1
        gen = self._gen_busqueda
        self.buscando = True
        self._raiz_todos, self._raiz_vista, self._raiz_res = [], [], None
        self._vaciar_arbol_raiz()
        if not raiz:
            self.buscando = False
            self._mensaje_raiz("Elige la carpeta raíz donde están los planos (botón «Examinar…»).")
            self.var_raiz_estado.set("")
            return
        self._mensaje_raiz("Buscando PDF…")
        self.var_raiz_estado.set("Buscando…")
        sub = bool(self.var_sub.get())
        cola = self.cola_ui

        def anulada():
            return self._gen_busqueda != gen

        def progreso(revisados, n):
            cola.put(("busqueda_prog", gen, revisados, n))

        def trabajo():
            try:
                res = buscar_pdf(raiz, sub, anulada, progreso)
            except Exception as ex:      # no debería pasar
                res = dict(raiz=raiz, estado="error", pdfs=[], revisados=0, errores=1, topes=[], detalle=str(ex))
            cola.put(("busqueda_fin", gen, res))
        threading.Thread(target=trabajo, name="busqueda-pdf", daemon=True).start()

    def _vaciar_arbol_raiz(self):
        hijos = self.arbol_raiz.get_children()
        if hijos:
            self.arbol_raiz.delete(*hijos)
        self._raiz_marca = {}
        self._raiz_llenando = 0

    def _mensaje_raiz(self, texto):
        if texto:
            self.lbl_raiz_vacia.configure(text=texto)
            self.lbl_raiz_vacia.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.lbl_raiz_vacia.place_forget()

    def _fin_busqueda(self, res):
        self.buscando = False
        self._raiz_res = res
        if res["estado"] == "noexiste":
            self._raiz_todos = []
            self._mensaje_raiz("La carpeta no existe (o no se puede leer):\n%s" % res["raiz"])
            self.var_raiz_estado.set("")
            self._actualizar_botones()
            return
        if res["estado"] == "error":
            self._mensaje_raiz("No se pudo leer la carpeta:\n%s" % res.get("detalle", ""))
            self.var_raiz_estado.set("")
            return
        self._raiz_todos = res["pdfs"]
        self._aplicar_filtro()

    def _texto_estado_raiz(self):
        res = self._raiz_res
        if res is None:
            return ""
        n = len(self._raiz_todos)
        en_raiz = sum(1 for p in self._raiz_todos if not p[2])
        partes = ["%d PDF" % n]
        if n and self.var_sub.get():
            partes[0] += " (%d en la raíz, %d en subcarpetas)" % (en_raiz, n - en_raiz)
        if self.var_filtro.get().strip():
            partes.append("se muestran %d" % len(self._raiz_vista))
        if res["errores"]:
            partes.append("%d carpeta(s) o archivo(s) sin permiso de lectura" % res["errores"])
        txt = "; ".join(partes) + "."
        if res["topes"]:
            txt += "  BÚSQUEDA INCOMPLETA: " + "; ".join(res["topes"]) + ". Elige una carpeta más concreta."
        return txt

    def _programar_filtro(self):
        if self._filtro_id is not None:
            self.root.after_cancel(self._filtro_id)
        self._filtro_id = self.root.after(200, self._aplicar_filtro)

    def _aplicar_filtro(self):
        self._filtro_id = None
        if self.buscando or self._raiz_res is None or self._raiz_res["estado"] != "ok":
            return
        f = self.var_filtro.get().strip().casefold()
        self._raiz_vista = [i for i, p in enumerate(self._raiz_todos) if not f or f in p[1].casefold()]
        self._vaciar_arbol_raiz()
        if not self._raiz_todos:
            self._mensaje_raiz("No hay PDF en esta carpeta%s." % (" ni en sus subcarpetas" if self.var_sub.get() else
                                                                 " (prueba a marcar «Incluir subcarpetas»)"))
        elif not self._raiz_vista:
            self._mensaje_raiz("Ningún PDF contiene «%s» en el nombre." % self.var_filtro.get().strip())
        else:
            self._mensaje_raiz("")
        self.var_raiz_estado.set(self._texto_estado_raiz())
        self._llenar_raiz()
        self._actualizar_botones()

    def _llenar_raiz(self):
        """Mete en el árbol un trozo de las filas pendientes (el resto en las siguientes vueltas)."""
        claves = self._claves_lista()
        fin = min(len(self._raiz_vista), self._raiz_llenando + self.FILAS_POR_TIC)
        for i in self._raiz_vista[self._raiz_llenando:fin]:
            ruta, nombre, sub = self._raiz_todos[i]
            marca = self.lote.clave_ruta(ruta) in claves
            iid = "r%d" % i
            self.arbol_raiz.insert("", "end", iid=iid, values=(nombre, sub or "(raíz)", "✓" if marca else ""),
                                   tags=("en_lista",) if marca else ())
            self._raiz_marca[iid] = marca
        primera = self._raiz_llenando == 0
        self._raiz_llenando = fin
        if primera:
            self._actualizar_botones()

    def _claves_lista(self):
        return {self.lote.clave_ruta(t.ruta) for t in self.trabajos.values()}

    def _remarcar_raiz(self):
        """Atenúa/marca a la izquierda los PDF que están en la lista de trabajo."""
        claves = self._claves_lista()
        for iid, antes in list(self._raiz_marca.items()):
            ahora = self.lote.clave_ruta(self._raiz_todos[int(iid[1:])][0]) in claves
            if ahora != antes:
                self._raiz_marca[iid] = ahora
                self.arbol_raiz.set(iid, "lista", "✓" if ahora else "")
                self.arbol_raiz.item(iid, tags=("en_lista",) if ahora else ())

    def rutas_raiz_visibles(self):
        """Rutas de los PDF que se ven a la izquierda (respetando el filtro)."""
        return [self._raiz_todos[i][0] for i in self._raiz_vista]

    def anadir_seleccion_raiz(self):
        if self.en_marcha:
            return 0
        rutas = [self._raiz_todos[int(i[1:])][0] for i in self.arbol_raiz.selection()]
        return self.anadir_rutas(rutas, silencioso=True)

    def anadir_todos_raiz(self):
        if self.en_marcha:
            return 0
        return self.anadir_rutas(self.rutas_raiz_visibles(), silencioso=True)

    def _doble_clic_raiz(self, ev):
        iid = self.arbol_raiz.identify_row(ev.y)
        if iid and not self.en_marcha:
            self.anadir_rutas([self._raiz_todos[int(iid[1:])][0]], silencioso=True)
        return "break"

    # ---------------------------------------------------------------- hilos -> ventana
    def _tic_ui(self):
        try:
            for _ in range(200):
                ev = self.cola_ui.get_nowait()
                tipo = ev[0]
                if tipo == "busqueda_prog":
                    if ev[1] == self._gen_busqueda:
                        self.var_raiz_estado.set("Buscando… %d archivos revisados, %d PDF" % (ev[2], ev[3]))
                elif tipo == "busqueda_fin":
                    if ev[1] == self._gen_busqueda:
                        self._fin_busqueda(ev[2])
                elif tipo == "paginas":
                    _, iid, n = ev
                    if self._pend_paginas.pop(iid, None) is not None and iid in self.trabajos:
                        self.trabajos[iid].paginas = n
                        self._refrescar_fila(iid)
        except queue.Empty:
            pass
        if self._raiz_llenando < len(self._raiz_vista):
            self._llenar_raiz()
        try:
            self.root.after(self.INTERVALO_UI_MS, self._tic_ui)
        except tk.TclError:
            pass

    def _hilo_paginas(self):
        """Lee el nº de páginas de los PDF añadidos (abre el PDF: puede tardar en red)."""
        while True:
            iid, ruta = self._tareas_paginas.get()
            n = contar_paginas_sin_bloquear(ruta, self.lote.pdf2dxf.pymupdf)
            self.cola_ui.put(("paginas", iid, n))

    # ---------------------------------------------------------------- lista de trabajo
    def anadir_dialogo(self):
        ini = self.var_raiz.get().strip()
        rutas = filedialog.askopenfilenames(
            parent=self.root, title="Añadir otros PDF a la lista",
            initialdir=ini if os.path.isdir(ini) else carpeta_documentos(),
            filetypes=[("Planos PDF", "*.pdf")])
        if rutas:
            self.anadir_rutas(self.root.tk.splitlist(rutas) if isinstance(rutas, str) else rutas)

    def anadir_rutas(self, rutas, silencioso=False):
        """Añade PDF a la lista (sin duplicados). El nº de páginas se lee después en un hilo.
        Devuelve cuántos se han añadido."""
        claves = self._claves_lista()
        n = 0
        for r in rutas:
            r = os.path.normpath(os.path.abspath(r))
            if self.lote.clave_ruta(r) in claves:
                if not silencioso:
                    self.registrar("Ya estaba en la lista: %s" % r)
                continue
            t = self.lote.Trabajo(r, paginas=0)
            t.paginas = None
            claves.add(self.lote.clave_ruta(r))
            self._contador += 1
            iid = "t%d" % self._contador
            self.trabajos[iid] = t
            self._pend_paginas[iid] = r
            self._tareas_paginas.put((iid, r))
            self.arbol.insert("", "end", iid=iid, values=self._valores(t, iid))
            n += 1
        if n:
            self._remarcar_raiz()
        self._actualizar_botones()
        return n

    def _valores(self, t, iid=None):
        if iid is not None and iid in self._pend_paginas:
            pag = "…"
        else:
            pag = str(t.paginas) if t.paginas else "?"
        return (t.nombre, t.carpeta, pag, t.estado)

    def _refrescar_fila(self, iid):
        t = self.trabajos.get(iid)
        if t is None or not self.arbol.exists(iid):
            return
        tag = {self.lote.ERROR: "error", self.lote.HECHO_AVISOS: "avisos",
               self.lote.EN_CURSO: "curso"}.get(t.estado, "")
        self.arbol.item(iid, values=self._valores(t, iid), tags=(tag,) if tag else ())
        if t.estado == self.lote.EN_CURSO:
            self.arbol.see(iid)

    def quitar_seleccionados(self):
        if self.en_marcha:
            return
        for iid in self.arbol.selection():
            self.arbol.delete(iid)
            self.trabajos.pop(iid, None)
            self._pend_paginas.pop(iid, None)
        self._remarcar_raiz()
        self._actualizar_botones()

    def vaciar(self):
        if self.en_marcha:
            return
        for iid in self.arbol.get_children():
            self.arbol.delete(iid)
        self.trabajos.clear()
        self._pend_paginas.clear()
        self._remarcar_raiz()
        self._actualizar_botones()

    def estados(self):
        """Lista (nombre, estado) en el orden de la lista (para pruebas)."""
        return [(self.trabajos[i].nombre, self.trabajos[i].estado) for i in self.arbol.get_children()]

    # ---------------------------------------------------------------- registro
    def registrar(self, texto):
        self._escribir_lineas([texto])

    def _escribir_lineas(self, lineas):
        if not lineas:
            return
        abajo = self._y_fin >= 0.999
        self.txt.configure(state="normal")
        trozos = []      # una sola llamada insert con pares texto/etiqueta
        for l in lineas:
            for sub in str(l).split("\n"):
                s = sub.lstrip()
                tag = ""
                if s.startswith("ERROR") or s.startswith(">>") and "ERROR" in s:
                    tag = "error"
                elif s.startswith("AVISO") or (s.startswith(">>") and "AVISOS" in s) or s.startswith("- "):
                    tag = "aviso"
                elif s.startswith("PDF ") or s.startswith("RESUMEN"):
                    tag = "titulo"
                trozos += [sub + "\n", tag]
        self.txt.insert("end", *trozos)
        exceso = int(self.txt.index("end-1c").split(".")[0]) - self.MAX_LINEAS_REGISTRO
        if exceso > 0:
            self.txt.delete("1.0", "%d.0" % (exceso + 1))
        self.txt.configure(state="disabled")
        if abajo:
            self.txt.see("end")

    def texto_registro(self):
        return self.txt.get("1.0", "end-1c")

    # ---------------------------------------------------------------- configuración
    def _config_actual(self):
        dwg = self.var_dwg.get() if self.accore is not None else self.cfg["opciones"]["dwg"]
        return {"carpeta_raiz": self.var_raiz.get().strip(), "carpeta_salida": self.var_salida.get().strip(),
                "opciones": {"ajuste": self.var_ajuste.get(), "marco": self.var_marco.get(),
                             "dwg": bool(dwg), "preview": self.var_preview.get(),
                             "subcarpetas": bool(self.var_sub.get())}}

    def guardar(self):
        self.cfg = self._config_actual()
        return guardar_config(self.ruta_config, self.cfg)

    # ---------------------------------------------------------------- conversión
    def convertir(self, preguntar=True):
        if self.en_marcha:
            return False
        iids = list(self.arbol.get_children())
        if not iids:
            messagebox.showinfo(TITULO, "Añade primero algún plano a la lista de trabajo.", parent=self.root)
            return False
        salida = self.var_salida.get().strip()
        if not salida:
            messagebox.showwarning(TITULO, "Indica la carpeta de salida.", parent=self.root)
            return False
        salida = os.path.abspath(salida)
        try:
            os.makedirs(salida, exist_ok=True)
        except OSError as ex:
            messagebox.showerror(TITULO, "No se puede crear la carpeta de salida:\n%s\n\n%s" % (salida, ex),
                                 parent=self.root)
            return False
        hechos = (self.lote.HECHO, self.lote.HECHO_AVISOS)
        a_convertir = [i for i in iids if self.trabajos[i].estado not in hechos]
        if not a_convertir:
            if preguntar and not messagebox.askyesno(
                    TITULO, "Todos los PDF de la lista ya están convertidos.\n¿Convertirlos otra vez?",
                    parent=self.root):
                return False
            a_convertir = iids
        self.guardar()
        if self._pend_paginas:
            # los nombres de salida dependen del nº de páginas: se espera (sin bloquear la ventana)
            # a que el hilo termine de leerlas; Cancelar también vale durante la espera
            self.en_marcha = True
            self._preparando = (a_convertir, iids, salida)
            self.ultimo_resumen = None
            self._poner_resumen("Leyendo el número de páginas de los PDF añadidos…")
            self.barra.configure(mode="indeterminate", value=0, maximum=100)
            self.barra.start(20)
            self._actualizar_botones()
            self.root.after(self.INTERVALO_MS, self._esperar_paginas)
            return True
        self._arrancar(a_convertir, iids, salida)
        return True

    def _esperar_paginas(self):
        if self._preparando is None:
            return
        if self._pend_paginas:
            self.root.after(self.INTERVALO_MS, self._esperar_paginas)
            return
        a_convertir, iids, salida = self._preparando
        self._preparando = None
        # por si mientras tanto ha cambiado algo (no debería: los botones están desactivados)
        a_convertir = [i for i in a_convertir if i in self.trabajos]
        iids = [i for i in iids if i in self.trabajos]
        if not a_convertir:
            self.en_marcha = False
            self.barra.stop()
            self._actualizar_botones()
            return
        self._arrancar(a_convertir, iids, salida)

    def _arrancar(self, a_convertir, iids, salida):
        for i in a_convertir:
            self.trabajos[i].estado = self.lote.PENDIENTE
            self._refrescar_fila(i)
        op = self.lote.Opciones(ajuste=self.var_ajuste.get(), marco=self.var_marco.get(),
                                dwg=self.var_dwg.get() and self.accore is not None,
                                preview=self.var_preview.get())
        self._iids_lote = a_convertir
        self._lineas_pend = []
        self.ejecutor = self.lote.EjecutorLote([self.trabajos[i] for i in a_convertir], salida, op,
                                               self._evento, todos=[self.trabajos[i] for i in iids])
        self.en_marcha = True
        self.ultimo_resumen = None
        self._poner_resumen("")
        self.var_progreso_txt.set("0 de %d" % len(a_convertir))
        # barra animada mientras hay un PDF en curso (un plano grande puede tardar más de un minuto)
        self.barra.configure(mode="indeterminate", value=0, maximum=100)
        self.barra.start(20)
        self._actualizar_botones()
        self.registrar("=" * 80)
        self.registrar("Convirtiendo %d PDF en %s" % (len(a_convertir), salida))
        self.registrar("(el detalle completo de cada plano queda en su archivo _informe.txt)")
        self.ejecutor.iniciar()
        self._volcar()
        if self.ejecutor.en_marcha:
            self.root.after(self.INTERVALO_MS, self._tic)

    def cancelar(self):
        """Para al momento: se termina el proceso de conversión."""
        if self._preparando is not None:          # aún no había empezado: solo se deja de esperar
            self._preparando = None
            self.en_marcha = False
            self.barra.stop()
            self.barra.configure(mode="determinate", value=0)
            self._poner_resumen("Cancelado antes de empezar.")
            self._actualizar_botones()
            return
        if self.ejecutor and self.en_marcha and not self.ejecutor.cancelado:
            self._poner_resumen("Cancelando…")
            self.root.update_idletasks()
            self.ejecutor.cancelar()       # llama a _evento(("fin", ...)) antes de volver
            self._volcar()

    def _evento(self, ev):
        """Recibe los eventos del lote (siempre en el hilo de la ventana, desde paso())."""
        tipo = ev[0]
        if tipo == "log":
            self._lineas_pend.append(ev[1])
            return
        self._volcar()
        if tipo == "estado":
            self._refrescar_fila(self._iids_lote[ev[1]])
            if ev[2].estado == self.lote.EN_CURSO:
                self._prog_base = "PDF %d de %d" % (ev[1] + 1, len(self._iids_lote))
                self._poner_progreso()
        elif tipo == "pagina":
            _, i, hechas, total = ev
            if total and total > 1 and hechas < total:
                self._prog_base = "PDF %d de %d · pág. %d de %d" % (i + 1, len(self._iids_lote), hechas + 1, total)
                self._poner_progreso()
        elif tipo == "fin":
            self._terminar(ev[1])

    def _volcar(self):
        if self._lineas_pend:
            lineas, self._lineas_pend = self._lineas_pend, []
            self._escribir_lineas(lineas)

    def _poner_progreso(self):
        """'PDF 2 de 5 · pág. 1 de 2 · 3:12' (tiempo que lleva el PDF en curso)."""
        seg = self.ejecutor.segundos_pdf_actual() if (self.ejecutor and self.en_marcha) else None
        if seg is None:
            return
        seg = int(seg)
        reloj = ("%d:%02d:%02d" % (seg // 3600, seg // 60 % 60, seg % 60)) if seg >= 3600 else \
                ("%d:%02d" % (seg // 60, seg % 60))
        self.var_progreso_txt.set("%s · %s" % (self._prog_base, reloj))

    def _tic(self):
        if self.ejecutor is None or not self.en_marcha:
            return
        try:
            self.ejecutor.paso()
        finally:
            self._volcar()
        if self.en_marcha:
            self._poner_progreso()
            self.root.after(self.INTERVALO_MS, self._tic)

    def _terminar(self, r):
        self.en_marcha = False
        self.ultimo_resumen = r
        self.barra.stop()
        hechos = r["total"] - r.get("sin_procesar", 0)
        self.barra.configure(mode="determinate", maximum=max(1, r["total"]), value=hechos)
        txt = "Terminado: %d bien, %d con avisos, %d con error" % (r["hechos"], r["con_avisos"], r["errores"])
        if r.get("cancelado"):
            txt += ", %d sin procesar (cancelado)" % r["sin_procesar"]
        self._poner_resumen(txt + ".")
        self.var_progreso_txt.set("%d de %d" % (hechos, r["total"]))
        self._actualizar_botones()

    # ---------------------------------------------------------------- cierre
    def cerrar(self, preguntar=True):
        if self.en_marcha:
            if preguntar and not messagebox.askyesno(
                    TITULO, "Hay una conversión en marcha.\n¿Cancelarla y cerrar?\n\n"
                            "El plano que se está convirtiendo se queda sin hacer.", parent=self.root):
                return
            self.cancelar()
        self._destruir()

    def _destruir(self):
        if self.ejecutor is not None and self.ejecutor.en_marcha:   # que no quede el proceso hijo
            self.ejecutor.cancelar()
        self._gen_busqueda += 1          # anula una búsqueda en curso
        self.guardar()
        self.root.destroy()


def crear_ventana(ruta_config=None):
    """Crea la ventana (sin entrar en mainloop). Devuelve (root, Ventana)."""
    activar_dpi()
    if ruta_config is None:
        migrar_config_antigua()      # %APPDATA%\PDF-A-DWG -> %APPDATA%\PDF-a-DXF (una vez)
    root = tk.Tk()
    root.withdraw()
    import io
    err, viejo = io.StringIO(), sys.stderr
    sys.stderr = err
    try:
        import lote as lote_mod
    except BaseException as ex:   # faltan dependencias: pdf2dxf escribe el motivo y hace sys.exit(2)
        if isinstance(ex, KeyboardInterrupt):
            raise
        motivo = err.getvalue().strip() or ("%s: %s" % (type(ex).__name__, ex))
        sys.stderr = viejo
        messagebox.showerror(TITULO, "No se puede cargar el conversor (pdf2dxf):\n\n%s" % motivo)
        root.destroy()
        return None, None
    finally:
        sys.stderr = viejo
    v = Ventana(root, lote_mod, ruta_config)
    root.deiconify()
    return root, v


def autoprueba(argv):
    """Modo oculto para probar el programa empaquetado sin ventana ni consola:
        PDF-a-DXF.exe --autoprueba CARPETA_SALIDA [--tiempo-max SEG] [--cancelar-a SEG] PDF [PDF...]
    Convierte la lista con el mismo EjecutorLote (y proceso hijo) que la ventana, con las
    opciones por defecto, y escribe CARPETA_SALIDA\\autoprueba.json. Código 0 si termina el lote."""
    import lote
    salida = os.path.abspath(argv[0])
    resto = list(argv[1:])
    tiempo_max = cancelar_a = None
    con_ventana = False
    pdfs = []
    while resto:
        a = resto.pop(0)
        if a == "--tiempo-max":
            tiempo_max = float(resto.pop(0))
        elif a == "--cancelar-a":
            cancelar_a = float(resto.pop(0))
        elif a == "--con-ventana":
            con_ventana = True
        else:
            pdfs.append(a)
    os.makedirs(salida, exist_ok=True)
    if con_ventana:
        return _autoprueba_ventana(salida, pdfs, tiempo_max, cancelar_a)
    res = dict(version=VERSION, congelado=bool(getattr(sys, "frozen", False)), ejecutable=sys.executable,
               salida=salida, pdfs=[], registro=[], eventos=[])
    t0 = time.time()
    inicio = {}

    def notificar(ev):
        if ev[0] == "log":
            res["registro"].append(ev[1])
        elif ev[0] == "estado":
            res["eventos"].append([round(time.time() - t0, 2), "estado", ev[1], ev[2].estado])
            if ev[2].estado == lote.EN_CURSO:
                inicio[ev[1]] = time.time()
            elif ev[1] in inicio:
                pdf_tiempos[ev[1]] = round(time.time() - inicio[ev[1]], 1)
        elif ev[0] == "fin":
            res["resumen"] = {k: v for k, v in ev[1].items()}

    pdf_tiempos = {}
    try:
        accore = lote.buscar_autocad()
        trabajos = [lote.Trabajo(p) for p in pdfs]
        ej = lote.EjecutorLote(trabajos, salida, lote.Opciones(dwg=accore is not None), notificar)
        if tiempo_max:
            ej.tiempo_max = tiempo_max
        ej.iniciar()
        while ej.paso():
            if cancelar_a and time.time() - t0 > cancelar_a:
                ej.cancelar()
            time.sleep(0.05)
        for i, t in enumerate(trabajos):
            res["pdfs"].append(dict(ruta=t.ruta, paginas=t.paginas, estado=t.estado, avisos=t.avisos,
                                    error=t.error, salidas=t.salidas, segundos=pdf_tiempos.get(i)))
        codigo = 0
    except BaseException as ex:      # nada de cuadros ni consola: todo al JSON
        import traceback
        res["excepcion"] = traceback.format_exc()
        codigo = 1
    res["segundos_total"] = round(time.time() - t0, 1)
    res["archivos"] = {f: os.path.getsize(os.path.join(salida, f)) for f in sorted(os.listdir(salida))
                       if f != "autoprueba.json"}
    with open(os.path.join(salida, "autoprueba.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    return codigo


def _autoprueba_ventana(salida, pdfs, tiempo_max=None, cancelar_a=None):
    """Igual que la autoprueba, pero con la ventana real: añade los PDF, pulsa Convertir (y
    Cancelar si se pide), espera al final, cierra la ventana y escribe autoprueba.json.
    La configuración del usuario no se toca (se usa una en la carpeta de salida)."""
    import lote
    if tiempo_max:
        lote.EjecutorLote.TIEMPO_MAX_PDF = tiempo_max
    root, v = crear_ventana(ruta_config=os.path.join(salida, "config_autoprueba.json"))
    res = dict(version=VERSION, congelado=bool(getattr(sys, "frozen", False)), con_ventana=True, salida=salida)
    t0 = time.time()
    progreso = []
    v.var_salida.set(salida)
    v.anadir_rutas(pdfs)

    def vigilar():
        tx = v.var_progreso_txt.get()
        if not progreso or progreso[-1] != tx:
            progreso.append(tx)
        if cancelar_a and v.en_marcha and time.time() - t0 > cancelar_a and not res.get("cancelado"):
            res["cancelado"] = round(time.time() - t0, 1)
            v.btn_cancelar.invoke()
        if v.en_marcha or time.time() - t0 < 2:
            root.after(100, vigilar)
        else:
            res["estados"] = v.estados()
            res["resumen"] = v.var_resumen.get()
            res["registro"] = v.texto_registro().splitlines()
            root.after(1500, lambda: v.cerrar(preguntar=False))

    root.after(1000, v.btn_convertir.invoke)
    root.after(1100, vigilar)
    root.mainloop()
    res["progreso"] = progreso
    res["segundos_total"] = round(time.time() - t0, 1)
    res["archivos"] = {f: os.path.getsize(os.path.join(salida, f)) for f in sorted(os.listdir(salida))
                       if not f.startswith(("autoprueba", "config_autoprueba"))}
    with open(os.path.join(salida, "autoprueba.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    return 0


def main(argv=None):
    multiprocessing.freeze_support()   # necesario con PyInstaller (el hijo es el propio .exe)
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--autoprueba" and len(argv) >= 2:
        return autoprueba(argv[1:])
    root, v = crear_ventana()
    if root is None:
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
