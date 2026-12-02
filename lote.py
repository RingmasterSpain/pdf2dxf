# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
lote.py - Lógica de la conversión en lote de pdf2dxf, sin nada de ventanas.

La usa pdf2dxf_gui.py, pero se puede usar (y probar) sola:

    from lote import Trabajo, Opciones, EjecutorLote
    if __name__ == "__main__":          # obligatorio: el proceso hijo se crea con 'spawn'
        trabajos = [Trabajo(r"C:\\planos\\A.pdf"), Trabajo(r"C:\\planos\\B.pdf")]
        EjecutorLote(trabajos, r"C:\\salida", Opciones(), print).ejecutar()

La conversión se hace en UN proceso hijo por lote (multiprocessing, método 'spawn', compatible
con PyInstaller si el programa llama a multiprocessing.freeze_support()). El hijo llama a
pdf2dxf.main([...]) para cada PDF y devuelve por una cola las líneas esenciales del registro, el
avance por páginas y el resultado (estado, avisos ya calculados, archivos). Así la ventana nunca
se bloquea por cálculos largos, y "Cancelar" puede parar al momento terminando el hijo.
El proceso padre reparte los PDF de uno en uno: siempre sabe cuál está en curso y desde cuándo,
para poder borrar lo que ese PDF haya dejado a medias si se cancela o el hijo muere.
"""
import io
import multiprocessing
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field

import pdf2dxf

PENDIENTE = "Pendiente"
EN_CURSO = "En curso"
HECHO = "Hecho"
HECHO_AVISOS = "Hecho con avisos"
ERROR = "Error"
CANCELADO = PENDIENTE   # los que no se llegan a procesar al cancelar vuelven a "Pendiente"

# Extensiones/sufijos de los archivos que genera pdf2dxf por cada página
SUFIJOS_SALIDA = (".dxf", "_informe.txt", "_preview.png", ".dwg")


@dataclass
class Opciones:
    ajuste: bool = True      # ajustar la geometría a las cotas (si no: --sin-ajuste)
    marco: bool = True       # incluir marco y cajetín (si no: --sin-marco)
    dwg: bool = True         # generar también DWG si hay AutoCAD (--dwg)
    preview: bool = True     # vista previa PNG (si no: --sin-preview)


@dataclass
class Trabajo:
    ruta: str
    paginas: object = None          # int, o None si no se pudo leer
    estado: str = PENDIENTE
    avisos: list = field(default_factory=list)
    error: str = ""
    salidas: list = field(default_factory=list)   # rutas DXF generadas
    nombre_salida: str = ""         # nombre base usado en la carpeta de salida

    def __post_init__(self):
        self.ruta = os.path.abspath(self.ruta)
        if self.paginas is None:
            self.paginas = contar_paginas(self.ruta)

    @property
    def nombre(self):
        return os.path.basename(self.ruta)

    @property
    def carpeta(self):
        return os.path.dirname(self.ruta)


def contar_paginas(ruta):
    """Nº de páginas del PDF, o None si no se puede abrir."""
    try:
        with pdf2dxf.pymupdf.open(ruta) as d:
            return len(d)
    except Exception:
        return None


def clave_ruta(ruta):
    """Clave para comparar rutas en Windows (sin distinguir mayúsculas)."""
    return os.path.normcase(os.path.abspath(ruta))


def buscar_autocad():
    """Ruta de accoreconsole.exe o None."""
    try:
        return pdf2dxf.buscar_accoreconsole(None)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Nombres de salida
# ---------------------------------------------------------------------------
def raices_de(nombre, paginas):
    """Nombres base (sin extensión) que generará pdf2dxf para un PDF de 'paginas' páginas."""
    if paginas and paginas > 1:
        return [nombre + "_p%d" % (i + 1) for i in range(paginas)]
    return [nombre]


def asignar_nombres(trabajos):
    """Da a cada trabajo un nombre base único dentro del lote. Si dos PDF (de carpetas distintas)
    se llaman igual, el segundo sale como 'nombre (2)', el tercero 'nombre (3)', etc.
    Devuelve una lista de (trabajo, nombre_original, nombre_nuevo) con los renombrados."""
    usadas = set()
    renombrados = []
    for t in trabajos:
        base = os.path.splitext(t.nombre)[0]
        nombre, n = base, 1
        while any(r.lower() in usadas for r in raices_de(nombre, t.paginas)):
            n += 1
            nombre = "%s (%d)" % (base, n)
        usadas.update(r.lower() for r in raices_de(nombre, t.paginas))
        t.nombre_salida = nombre
        if nombre != base:
            renombrados.append((t, base, nombre))
    return renombrados


def existentes(carpeta_salida, nombre, paginas):
    """Archivos de resultado que ya existen en la carpeta de salida para ese nombre base."""
    res = []
    for r in raices_de(nombre, paginas):
        for suf in SUFIJOS_SALIDA:
            p = os.path.join(carpeta_salida, r + suf)
            if os.path.isfile(p):
                res.append(p)
    return res


def argumentos(trabajo, carpeta_salida, opciones, accore=None):
    """Lista de argumentos para pdf2dxf.main()."""
    argv = [trabajo.ruta, "-o", os.path.join(carpeta_salida, trabajo.nombre_salida + ".dxf")]
    if not opciones.ajuste:
        argv.append("--sin-ajuste")
    if not opciones.marco:
        argv.append("--sin-marco")
    if not opciones.preview:
        argv.append("--sin-preview")
    if opciones.dwg:
        argv.append("--dwg")
        if accore:
            argv += ["--accoreconsole", accore]
    return argv


# ---------------------------------------------------------------------------
# Detección de avisos
# ---------------------------------------------------------------------------
def avisos_de_pagina(ctx):
    """Avisos relevantes de una página, leídos del contexto del análisis (no del texto)."""
    av = []
    if ctx.get("med") is None:
        av.append("no se pudo deducir la escala (no hay cotas emparejadas): se ha usado 1:1 sobre el papel")
    else:
        esc = ctx.get("escala", 1.0)
        if abs(esc - round(esc)) > 1e-9:
            av.append("escala deducida 1:%.3f, no es entera ni normalizada: revisar" % esc)
    zonas = ctx.get("zonas") or []
    if zonas:
        av.append("%d zona(s) dibujada(s) a otra escala, NO a tamaño real (capa AVISOS)" % len(zonas))
    det = ctx.get("detalles_sin_verificar") or []
    if det:
        av.append("%d vista(s) de detalle con escala no verificada (capa AVISOS)" % len(det))
    return av


def avisos_de_registro(lineas):
    """Líneas que pdf2dxf imprime empezando por 'AVISO' (AutoCAD no encontrado, DWG no generado,
    vista previa fallida). Las líneas 'AVISO' sangradas del informe (arcos del ajuste) no cuentan."""
    return [l[len("AVISO"):].lstrip(": ").strip() for l in lineas if l.startswith("AVISO")]


# ---------------------------------------------------------------------------
# Captura de lo que imprime pdf2dxf, por hilo
# ---------------------------------------------------------------------------
class _Desvio(io.TextIOBase):
    """Sustituye a sys.stdout / sys.stderr. Lo que escribe un hilo con destino registrado va a ese
    destino (línea a línea); lo demás va al flujo original (que con pythonw es None: se descarta)."""

    def __init__(self, original, local):
        self.original = original
        self.local = local

    def writable(self):
        return True

    def write(self, s):
        dest = getattr(self.local, "destino", None)
        if dest is not None:
            buf = self.local.buffer + s
            *completas, resto = buf.split("\n")
            self.local.buffer = resto
            for l in completas:
                dest(l.rstrip("\r"))
        elif self.original is not None:
            try:
                self.original.write(s)
            except Exception:
                pass
        return len(s)

    def flush(self):
        if getattr(self.local, "destino", None) is None and self.original is not None:
            try:
                self.original.flush()
            except Exception:
                pass

    @property
    def encoding(self):
        return getattr(self.original, "encoding", None) or "utf-8"


_local = threading.local()
_cerrojo = threading.Lock()


def _instalar_desvio():
    with _cerrojo:
        if not isinstance(sys.stdout, _Desvio):
            sys.stdout = _Desvio(sys.stdout, _local)
        if not isinstance(sys.stderr, _Desvio):
            sys.stderr = _Desvio(sys.stderr, _local)


class capturar:
    """with capturar(funcion): todo lo que imprima ESTE hilo llega a funcion(linea)."""

    def __init__(self, destino):
        self.destino = destino

    def __enter__(self):
        _instalar_desvio()
        _local.destino = self.destino
        _local.buffer = ""
        return self

    def __exit__(self, *exc):
        resto = getattr(_local, "buffer", "")
        if resto:
            self.destino(resto)
        _local.destino = None
        _local.buffer = ""
        return False


# ---------------------------------------------------------------------------
# Conversión de un PDF y del lote
# ---------------------------------------------------------------------------
def convertir_uno(trabajo, carpeta_salida, opciones, log, accore=None):
    """Convierte un PDF. Deja en 'trabajo' el estado, avisos, error y salidas. Nunca lanza
    excepciones (salvo KeyboardInterrupt): un fallo deja el estado ERROR."""
    trabajo.avisos, trabajo.error, trabajo.salidas = [], "", []
    lineas = []

    def recoger(l):
        lineas.append(l)
        log(l)

    resultados = []
    codigo = None
    try:
        with capturar(recoger):
            codigo = pdf2dxf.main(argumentos(trabajo, carpeta_salida, opciones, accore), resultados=resultados)
    except SystemExit as ex:      # argparse u otro sys.exit dentro de pdf2dxf
        codigo = ex.code if isinstance(ex.code, int) else 1
        if ex.code and not isinstance(ex.code, int):
            log(str(ex.code))
    except Exception as ex:
        trabajo.error = "%s: %s" % (type(ex).__name__, ex)
        log("ERROR durante la conversión: %s" % trabajo.error)
        for l in traceback.format_exc().rstrip().splitlines():
            log("  traza: " + l)
    trabajo.salidas = [r["dxf"] for r in resultados]
    for r in resultados:
        pref = ("página %d: " % r["pagina"]) if (trabajo.paginas or 1) > 1 else ""
        trabajo.avisos += [pref + a for a in avisos_de_pagina(r["ctx"])]
    resultados.clear()   # soltar los contextos (memoria)
    for a in avisos_de_registro(lineas):
        if a not in trabajo.avisos:
            trabajo.avisos.append(a)

    if trabajo.error or codigo not in (0, None):
        if not trabajo.error:
            errs = [l for l in lineas if l.startswith("ERROR")]
            trabajo.error = errs[-1][len("ERROR"):].lstrip(": ") if errs else "pdf2dxf terminó con código %s" % codigo
        trabajo.estado = ERROR
    elif not trabajo.salidas:
        trabajo.error = "no se generó ningún DXF"
        trabajo.estado = ERROR
    else:
        trabajo.estado = HECHO_AVISOS if trabajo.avisos else HECHO
    return trabajo.estado


# ---------------------------------------------------------------------------
# Proceso hijo
# ---------------------------------------------------------------------------
class _FiltroRegistro:
    """En el hijo: de todo lo que imprime pdf2dxf (el informe completo de cada página), manda a
    la ventana solo lo esencial. El detalle completo ya queda en <nombre>_informe.txt."""

    PREFIJOS = ("DXF:", "Preview:", "DWG:", "Informe:")

    def __init__(self, enviar, idx, paginas):
        self.enviar = enviar
        self.idx = idx
        self.paginas = paginas or 1
        self.pag_actual = None
        self.hechas = 0

    def __call__(self, l):
        s = l.strip()
        if s.startswith("INFORME pdf2dxf"):
            # "INFORME pdf2dxf  -  X.pdf  (página k de n)": se imprime al acabar el cálculo de la página
            try:
                self.pag_actual = int(s.rsplit("(página", 1)[1].split()[0])
            except (IndexError, ValueError):
                self.pag_actual = None
            if self.paginas > 1 and self.pag_actual:
                self.enviar(("log", "  Página %d de %d" % (self.pag_actual, self.paginas)))
        elif s.startswith("ESCALA:"):
            self.enviar(("log", "  Escala: " + s[len("ESCALA:"):].strip()))
        elif l.startswith(self.PREFIJOS):
            self.enviar(("log", "  " + l))
            if l.startswith("Informe:"):
                self.hechas += 1
                self.enviar(("pagina", self.idx, self.hechas, self.paginas))
        elif l.startswith("AVISO") or l.startswith("  traza:"):
            # (las líneas ERROR no se mandan: el padre ya escribe el error del PDF en su línea '>>')
            self.enviar(("log", l))


def _vigilar_padre():
    """En el hijo: si el proceso padre (la ventana) desaparece, el hijo termina también."""
    try:
        padre = multiprocessing.parent_process()
        if padre is not None:
            padre.join()
            os._exit(3)
    except Exception:
        pass


class _SalidaACola(io.TextIOBase):
    """En el hijo: stdout/stderr de fuera de una conversión (p. ej. avisos de bibliotecas al
    importar) van a la ventana tal cual; no hay consola."""

    def __init__(self, enviar):
        self.enviar = enviar
        self.buf = ""

    def writable(self):
        return True

    def write(self, s):
        self.buf += s
        *completas, self.buf = self.buf.split("\n")
        for l in completas:
            if l.strip():
                self.enviar(("log", l.rstrip("\r")))
        return len(s)


def proceso_hijo(tareas, eventos):
    """Punto de entrada del proceso hijo. Lee tareas (tuplas) de 'tareas' hasta recibir None."""
    threading.Thread(target=_vigilar_padre, daemon=True).start()
    enviar = eventos.put
    sys.stdout = sys.stderr = _SalidaACola(enviar)
    enviar(("listo", os.getpid()))
    while True:
        tarea = tareas.get()
        if tarea is None:
            break
        idx, ruta, paginas, nombre_salida, carpeta, opciones, accore = tarea
        t = Trabajo(ruta, paginas=paginas if paginas is not None else 0)
        t.paginas = paginas
        t.nombre_salida = nombre_salida
        try:
            convertir_uno(t, carpeta, opciones, _FiltroRegistro(enviar, idx, paginas), accore)
        except BaseException as ex:     # no debería pasar: convertir_uno ya recoge los errores
            t.estado, t.error = ERROR, "%s: %s" % (type(ex).__name__, ex)
        enviar(("resultado", idx, t.estado, list(t.avisos), t.error, list(t.salidas)))
    enviar(("adios", None))


def _matar_arbol(proc, arbol=True):
    """Termina el proceso hijo y, si arbol, lo que haya lanzado (accoreconsole, solo con DWG).
    Sin DWG el hijo no lanza nada y basta con terminarlo (más rápido que taskkill)."""
    if proc is None:
        return
    if not arbol:
        if proc.is_alive():
            try:
                proc.kill()
            except Exception:
                pass
        proc.join(10)
        return
    if proc.is_alive() and sys.platform == "win32" and proc.pid:
        tk_exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([tk_exe, "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
    if proc.is_alive():
        try:
            proc.terminate()
        except Exception:
            pass
    proc.join(10)


# ---------------------------------------------------------------------------
# Lote (en el proceso padre)
# ---------------------------------------------------------------------------
class EjecutorLote:
    """Procesa la lista en orden en un proceso hijo. 'notificar' recibe tuplas:
        ("log", texto)
        ("estado", indice, trabajo)            al empezar y al acabar cada PDF
        ("pagina", indice, hechas, total)      al terminar cada página de un PDF
        ("progreso", hechos, total)            hechos = PDF terminados
        ("fin", resumen_dict)
    No usa hilos: iniciar() lanza el hijo y paso() (no bloqueante) recoge lo que haya llegado y
    llama a 'notificar' en el hilo que lo llama. La ventana llama a paso() con after();
    ejecutar() hace el bucle completo (para usarlo sin ventana)."""

    # Tiempo máximo por PDF: pasado este tiempo se termina el proceso hijo, el PDF queda en
    # Error ("tiempo máximo superado") y el lote sigue con el siguiente.
    TIEMPO_MAX_PDF = 20 * 60

    def __init__(self, trabajos, carpeta_salida, opciones, notificar, todos=None):
        # todos: la lista completa (si solo se convierte una parte), para que los nombres de
        # salida no choquen con los de otros PDF de la lista que se llamen igual.
        self.trabajos = list(trabajos)
        self.todos = list(todos) if todos is not None else self.trabajos
        self.tiempo_max = self.TIEMPO_MAX_PDF
        self.carpeta_salida = os.path.abspath(carpeta_salida)
        self.opciones = opciones
        self.notificar = notificar
        self.en_marcha = False
        self.cancelado = False
        self.resumen = None
        self._mp = multiprocessing.get_context("spawn")
        self._proc = self._tareas = self._eventos = None
        self._sig = 0              # índice del siguiente PDF a repartir
        self._actual = None        # índice del PDF en curso (repartido y sin resultado)
        self._t_actual = 0.0       # momento en que se repartió
        self._previos = {}         # archivos de salida que ya existían antes de ese PDF: ruta -> mtime
        self.accore = None

    # ------------------------------------------------------------ arranque
    def _log(self, texto):
        self.notificar(("log", texto))

    def iniciar(self):
        n = len(self.trabajos)
        self.resumen = dict(total=n, hechos=0, con_avisos=0, errores=0, sin_procesar=0, cancelado=False,
                            carpeta_salida=self.carpeta_salida)
        self.en_marcha = True
        try:
            os.makedirs(self.carpeta_salida, exist_ok=True)
        except OSError as ex:
            self._log("ERROR: no se puede crear la carpeta de salida %s (%s)" % (self.carpeta_salida, ex))
            for i, t in enumerate(self.trabajos):
                t.estado, t.error = ERROR, "carpeta de salida no disponible"
                self.notificar(("estado", i, t))
            self.resumen["errores"] = n
            self._terminar()
            return
        if self.opciones.dwg:
            self.accore = buscar_autocad()
        for t, viejo, nuevo in asignar_nombres(self.todos):
            if not any(t is x for x in self.trabajos):
                continue
            self._log("AVISO: hay otro PDF que se llama igual en la lista; los resultados de\n"
                      "    %s\n    se guardan como '%s' en lugar de '%s'." % (t.ruta, nuevo, viejo))
        self.notificar(("progreso", 0, n))
        if n:
            self._lanzar_hijo()
            self._repartir()
        else:
            self._terminar()

    def _lanzar_hijo(self):
        self._tareas = self._mp.Queue()
        self._eventos = self._mp.Queue()
        self._proc = self._mp.Process(target=proceso_hijo, args=(self._tareas, self._eventos),
                                      name="pdf2dxf-conversion", daemon=True)
        self._proc.start()

    def _cerrar_colas(self):
        for q in (self._tareas, self._eventos):
            if q is not None:
                try:
                    q.cancel_join_thread()
                    q.close()
                except Exception:
                    pass
        self._tareas = self._eventos = None

    def _repartir(self):
        """Manda al hijo el siguiente PDF (o la orden de terminar)."""
        i = self._sig
        n = len(self.trabajos)
        if i >= n:
            self._actual = None
            self._tareas.put(None)
            return
        t = self.trabajos[i]
        self._sig += 1
        self._actual = i
        self._t_actual = time.time()     # (se vuelve a fijar justo antes de mandarlo al hijo)
        t.estado, t.avisos, t.error, t.salidas = EN_CURSO, [], "", []
        self.notificar(("estado", i, t))
        self._log("")
        self._log("PDF %d de %d: %s" % (i + 1, n, t.ruta))
        ya = existentes(self.carpeta_salida, t.nombre_salida, t.paginas)
        self._previos = {}
        for p in ya:
            try:
                self._previos[p] = os.path.getmtime(p)
            except OSError:
                pass
        if ya:
            self._log("AVISO: ya existen en la carpeta de salida y se SOBRESCRIBEN: "
                      + ", ".join(os.path.basename(p) for p in ya))
            if not self.opciones.dwg and any(p.lower().endswith(".dwg") for p in ya):
                self._log("  (los .dwg antiguos se quedan como estaban: esta vez no se genera DWG)")
        self._t_actual = time.time()
        self._tareas.put((i, t.ruta, t.paginas, t.nombre_salida, self.carpeta_salida, self.opciones, self.accore))

    # ------------------------------------------------------------ bucle
    def paso(self, max_eventos=500):
        """Recoge lo que haya llegado del hijo, sin esperar. Devuelve True mientras siga en marcha."""
        if not self.en_marcha:
            return False
        for _ in range(max_eventos):
            if self._eventos is None:
                break
            try:
                ev = self._eventos.get_nowait()
            except queue.Empty:
                break
            except (OSError, EOFError, ValueError):
                break
            self._evento(ev)
            if not self.en_marcha:
                return False
        else:
            return True
        # ¿ha muerto el hijo sin avisar?
        if self.en_marcha and self._proc is not None and not self._proc.is_alive():
            self._hijo_muerto()
        # ¿lleva demasiado tiempo el PDF en curso?
        if self.en_marcha and self._actual is not None and self.segundos_pdf_actual() > self.tiempo_max:
            self._tiempo_superado()
        return self.en_marcha

    def segundos_pdf_actual(self):
        """Segundos que lleva el PDF en curso (None si no hay ninguno)."""
        if self._actual is None:
            return None
        return time.time() - self._t_actual

    def _tiempo_superado(self):
        i = self._actual
        t = self.trabajos[i]
        mins = self.tiempo_max / 60.0
        _matar_arbol(self._proc, arbol=bool(self.opciones.dwg and self.accore))
        self._proc = None
        self._cerrar_colas()
        t.estado = ERROR
        if self.tiempo_max < 60:
            limite = "%d s" % self.tiempo_max
        else:
            limite = ("%d min" % mins) if mins == int(mins) else ("%.1f min" % mins)
        t.error = "tiempo máximo superado (%s); se ha interrumpido" % limite
        self._limpiar_parciales(t)
        self._cerrar_pdf(i, t)
        if self._sig < len(self.trabajos):
            self._lanzar_hijo()
            self._repartir()
        else:
            self._terminar()

    def _evento(self, ev):
        tipo = ev[0]
        if tipo == "log":
            self.notificar(ev)
        elif tipo == "pagina":
            self.notificar(ev)
        elif tipo == "resultado":
            _, i, estado, avisos, error, salidas = ev
            t = self.trabajos[i]
            t.estado, t.avisos, t.error, t.salidas = estado, avisos, error, salidas
            self._cerrar_pdf(i, t)
            self._repartir()
        elif tipo == "adios":
            self._proc.join(10)
            self._proc = None
            self._cerrar_colas()
            self._terminar()

    def _cerrar_pdf(self, i, t):
        if t.estado == ERROR:
            self.resumen["errores"] += 1
            self._log(">> %s: ERROR - %s" % (t.nombre, t.error))
        elif t.estado == HECHO_AVISOS:
            self.resumen["con_avisos"] += 1
            self._log(">> %s: hecho CON AVISOS:" % t.nombre)
            for a in t.avisos:
                self._log("     - " + a)
        else:
            self.resumen["hechos"] += 1
            self._log(">> %s: hecho." % t.nombre)
        self.notificar(("estado", i, t))
        self.notificar(("progreso", self._sig, len(self.trabajos)))
        self._actual = None

    def _hijo_muerto(self):
        codigo = self._proc.exitcode
        self._proc = None
        self._cerrar_colas()
        if self._actual is None:          # murió entre PDF: seguir si queda algo
            if self._sig < len(self.trabajos):
                self._lanzar_hijo()
                self._repartir()
            else:
                self._terminar()
            return
        i = self._actual
        t = self.trabajos[i]
        t.estado, t.error = ERROR, "el proceso de conversión terminó de forma inesperada (código %s)" % codigo
        self._limpiar_parciales(t)
        self._cerrar_pdf(i, t)
        if self._sig < len(self.trabajos):
            self._lanzar_hijo()
            self._repartir()
        else:
            self._terminar()

    def _limpiar_parciales(self, t):
        """Borra lo que el PDF en curso haya escrito en esta ejecución (puede estar a medias) y lo
        dice en el registro; avisa también de los archivos antiguos de ese PDF que siguen ahí."""
        borrados, antiguos = [], []
        for r in raices_de(t.nombre_salida, t.paginas):
            for suf in SUFIJOS_SALIDA + ("_dwg.scr",):
                p = os.path.join(self.carpeta_salida, r + suf)
                if not os.path.isfile(p):
                    continue
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if p in self._previos and mt == self._previos[p]:
                    antiguos.append(p)
                    continue
                for intento in range(20):      # el proceso recién terminado puede tardar en soltarlo
                    try:
                        os.remove(p)
                        borrados.append(p)
                        break
                    except OSError:
                        time.sleep(0.05)
                else:
                    self._log("AVISO: no se pudo borrar el archivo a medio escribir %s: bórralo a mano." % p)
        if borrados:
            self._log("AVISO: borrados los archivos que la conversión interrumpida de %s ya había escrito "
                      "(podían estar a medias; el PDF queda %s): %s"
                      % (t.nombre, "en Error" if t.estado == ERROR else "Pendiente",
                         ", ".join(os.path.basename(p) for p in borrados)))
        if antiguos:
            self._log("AVISO: siguen en la carpeta de salida archivos de una conversión ANTERIOR de %s "
                      "(no se han tocado): %s" % (t.nombre, ", ".join(os.path.basename(p) for p in antiguos)))

    # ------------------------------------------------------------ cancelar / terminar
    def cancelar(self):
        """Para al momento: termina el proceso hijo. El PDF en curso vuelve a 'Pendiente' y se
        borra lo que hubiera escrito de él."""
        if not self.en_marcha or self.cancelado:
            return
        self.cancelado = True
        _matar_arbol(self._proc, arbol=bool(self.opciones.dwg and self.accore))
        self._proc = None
        self._cerrar_colas()
        n = len(self.trabajos)
        pendientes = []
        if self._actual is not None:
            t = self.trabajos[self._actual]
            self._log("")
            self._log("Cancelado durante %s: se ha interrumpido." % t.nombre)
            self._limpiar_parciales(t)
            pendientes.append(self._actual)
        pendientes += list(range(self._sig, n))
        for j in pendientes:
            self.trabajos[j].estado = CANCELADO
            self.notificar(("estado", j, self.trabajos[j]))
        self._actual = None
        self._sig = n
        self.resumen["sin_procesar"] = len(pendientes)
        self.resumen["cancelado"] = True
        self._log("Lote cancelado: %d PDF sin procesar." % len(pendientes))
        self._terminar()

    def _terminar(self):
        if not self.en_marcha:
            return
        self.en_marcha = False
        r = self.resumen
        self._log("")
        self._log("RESUMEN: %d bien, %d con avisos, %d con error%s." % (
            r["hechos"], r["con_avisos"], r["errores"],
            (", %d sin procesar (cancelado)" % r["sin_procesar"]) if r["cancelado"] else ""))
        self.notificar(("fin", r))

    def ejecutar(self, intervalo=0.05):
        """Lote completo en el hilo actual (sin ventana). Devuelve el resumen."""
        self.iniciar()
        while self.paso():
            time.sleep(intervalo)
        return self.resumen
