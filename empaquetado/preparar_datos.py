# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Genera en _build\\ los archivos del empaquetado que llevan nombre, versión, autor y dirección,
a partir de datos_programa.py (el único sitio donde se definen):

    _build\\version_info.txt     datos de versión del .exe (formato de PyInstaller)
    _build\\datos_programa.iss   #define para Inno Setup (lo incluye PDF-a-DXF.iss)
    _build\\LEEME.txt            LEEME del ZIP, desde empaquetado\\LEEME.plantilla.txt
    _build\\licencia_asistente.txt   página informativa de la licencia en el asistente

    python empaquetado\\preparar_datos.py      (lo llama construir.ps1)
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
PROYECTO = os.path.dirname(AQUI)
BUILD = os.path.join(PROYECTO, "_build")
sys.path.insert(0, PROYECTO)
import datos_programa as d  # noqa: E402


def numeros_version(v):
    partes = [int(x) for x in v.split(".")]
    return tuple((partes + [0, 0, 0, 0])[:4])


def version_info():
    n = numeros_version(d.VERSION)
    cadenas = [
        ("FileDescription", d.NOMBRE),
        ("FileVersion", d.VERSION),
        ("InternalName", d.NOMBRE_ARCHIVO),
        ("OriginalFilename", d.NOMBRE_ARCHIVO + ".exe"),
        ("ProductName", d.NOMBRE),
        ("ProductVersion", d.VERSION),
        ("LegalCopyright", d.COPYRIGHT),
        ("Comments", "%s. Software libre: GNU AGPL v3 o posterior.%s"
         % (d.DESCRIPCION, (" " + d.URL_PROYECTO) if d.URL_PROYECTO else "")),
    ]
    lineas = ",\n         ".join("StringStruct(%r, %r)" % kv for kv in cadenas)
    return """# Generado por empaquetado\\preparar_datos.py desde datos_programa.py: no editar a mano.
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%(n)r,
    prodvers=%(n)r,
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '0C0A04B0',
        [%(lineas)s])
    ]),
    VarFileInfo([VarStruct('Translation', [0x0C0A, 1200])])
  ]
)
""" % dict(n=n, lineas=lineas)


def iss_texto(s):
    """Literal de cadena de ISPP (las comillas se duplican)."""
    return '"%s"' % s.replace('"', '""')


def datos_iss():
    defs = [("MiNombre", d.NOMBRE), ("MiVersion", d.VERSION), ("MiNombreArchivo", d.NOMBRE_ARCHIVO),
            ("MiExe", d.NOMBRE_ARCHIVO + ".exe"), ("MiAutor", d.AUTOR), ("MiCopyright", d.COPYRIGHT),
            ("MiURL", d.URL_PROYECTO), ("MiDescripcion", d.DESCRIPCION),
            ("MiCarpetaConfig", d.CARPETA_CONFIG)]
    return ("; Generado por empaquetado\\preparar_datos.py desde datos_programa.py: no editar a mano.\n"
            + "".join("#define %s %s\n" % (k, iss_texto(v)) for k, v in defs))


def leeme():
    with open(os.path.join(AQUI, "LEEME.plantilla.txt"), encoding="utf-8") as fh:
        t = fh.read()
    url = d.URL_PROYECTO
    valores = {
        "NOMBRE": d.NOMBRE, "VERSION": d.VERSION, "NOMBRE_ARCHIVO": d.NOMBRE_ARCHIVO,
        "COPYRIGHT": d.COPYRIGHT, "CARPETA_CONFIG": d.CARPETA_CONFIG,
        "URL_PROYECTO": url or "(todavía sin publicar)",
        "URL_DESCARGAS": (url.rstrip("/") + "/releases") if url else "(todavía sin publicar)",
    }
    titulo = "%s %s" % (d.NOMBRE, d.VERSION)
    valores["SUBRAYADO"] = "=" * len(titulo)
    for k, v in valores.items():
        t = t.replace("{%s}" % k, v)
    return t.replace("\n", "\r\n")


def licencia_asistente():
    """Texto de la página informativa del asistente: aviso en español + texto completo de LICENSE.
    Es informativa (InfoBeforeFile): la AGPL no exige aceptarla para usar el programa."""
    with open(os.path.join(PROYECTO, "LICENSE"), encoding="utf-8") as fh:
        agpl = fh.read()
    # párrafos en una sola línea: el cuadro del asistente los ajusta a su ancho
    cab = """%(nombre)s %(version)s
%(copyright)s

%(nombre)s es SOFTWARE LIBRE: puedes usarlo, estudiarlo, modificarlo y redistribuirlo según la licencia GNU Affero General Public License, versión 3 o (a tu elección) cualquier versión posterior (AGPL-3.0-or-later).

Se distribuye SIN NINGUNA GARANTÍA, ni siquiera la de COMERCIABILIDAD o IDONEIDAD PARA UN FIN DETERMINADO. Los detalles están en la licencia.

No hace falta aceptar nada para instalarlo ni para usarlo: esta página es solo informativa. El texto completo de la licencia (LICENSE) y las licencias de las bibliotecas de terceros (LICENCIAS-DE-TERCEROS.md y la carpeta "licencias") se instalan junto al programa.
%(fuente)s
A continuación, el texto completo de la licencia (en inglés, que es el texto oficial):

==========================================================================================

""" % dict(nombre=d.NOMBRE, version=d.VERSION, copyright=d.COPYRIGHT,
           fuente=("Código fuente: %s\n" % d.URL_PROYECTO) if d.URL_PROYECTO else "")
    return (cab + agpl).replace("\r\n", "\n").replace("\n", "\r\n")


def escribir(nombre, texto, bom=False):
    os.makedirs(BUILD, exist_ok=True)
    ruta = os.path.join(BUILD, nombre)
    with open(ruta, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        fh.write(texto)
    print("  ", ruta)


if __name__ == "__main__":
    escribir("version_info.txt", version_info())
    escribir("datos_programa.iss", datos_iss(), bom=True)     # ISCC lee UTF-8 con BOM
    escribir("LEEME.txt", leeme(), bom=True)                  # el Bloc de notas lo abre bien
    escribir("licencia_asistente.txt", licencia_asistente(), bom=True)   # Inno lee UTF-8 con BOM
