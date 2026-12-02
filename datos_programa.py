# -*- coding: utf-8 -*-
# PDF a DXF - convierte planos PDF vectoriales a DXF a escala real.
# Copyright (C) 2026 David Losada & IA
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Datos del programa en UN SOLO SITIO: nombre, versión, autor y dirección del proyecto.

Los usan la ventana (título y "Acerca de"), el lanzador y el empaquetado
(empaquetado\\construir.ps1 los lee de aquí para el ejecutable, los datos de versión,
el instalador y el LEEME). Para una versión nueva basta con cambiar VERSION.
"""

NOMBRE = "PDF a DXF"                 # nombre visible del programa
NOMBRE_ARCHIVO = "PDF-a-DXF"         # ejecutable, instalador y carpeta de configuración
VERSION = "1.1.0"
ANIO = "2026"                        # año del aviso de copyright
AUTOR = "David Losada & IA"          # titular del copyright
URL_PROYECTO = "https://github.com/RingmasterSpain/pdf2dxf"   # puede quedar vacía ("")
LICENCIA = "GNU Affero General Public License v3.0 o posterior (AGPL-3.0-or-later)"
DESCRIPCION = "Convierte planos PDF vectoriales a DXF a escala real"

# Carpeta de configuración por usuario (%APPDATA%\...) y la de versiones anteriores, que se
# copia la primera vez si existe y la nueva no.
CARPETA_CONFIG = NOMBRE_ARCHIVO
CARPETA_CONFIG_ANTIGUA = "PDF-A-DWG"

COPYRIGHT = "Copyright (C) %s %s" % (ANIO, AUTOR)

# Créditos (ventana "Acerca de"; el README y el LEEME los dan con más detalle)
CREDITO_AUTOR = "Idea, requisitos, dirección y pruebas: David Losada"
CREDITO_PROGRAMADOR = "Programador principal: Claude, la inteligencia artificial de Anthropic"


if __name__ == "__main__":
    # Lo usa empaquetado\construir.ps1:  python datos_programa.py  -> JSON
    import json
    print(json.dumps({k: v for k, v in globals().items() if k.isupper()}, ensure_ascii=True))
