# Licencias de terceros

**PDF a DXF** es software libre bajo la licencia **GNU Affero General Public License v3.0 o
posterior** (`AGPL-3.0-or-later`); el texto completo está en [`LICENSE`](LICENSE).
Copyright (C) 2026 David Losada & IA.

El programa usa las bibliotecas y herramientas de esta tabla. El instalador de Windows lleva
dentro las de la parte "Incluido en el instalador"; las de "Solo para construir" se usan para
generarlo y no se instalan (salvo el cargador de PyInstaller, que va dentro del `.exe`).

Los textos de licencia están en la carpeta [`licencias/`](licencias/), copiados tal cual de
los archivos que acompañan a cada componente en el entorno con el que se construye el
programa (los metadatos `*.dist-info` de cada paquete de Python, `LICENSE.txt` y la
documentación de la instalación de Python, `license.terms` de Tk y `license.txt` de Inno
Setup). El programa instalado los lleva junto al ejecutable, en la misma carpeta `licencias`.

## Incluido en el instalador

| Componente | Versión | Licencia | Web | Para qué se usa | Texto de la licencia |
|---|---|---|---|---|---|
| PyMuPDF (incluye MuPDF) | 1.28.2 | AGPL-3.0 o licencia comercial de Artifex | <https://github.com/pymupdf/PyMuPDF> · <https://mupdf.com> | Leer los trazos y textos del PDF; dibujar la vista previa PNG | `licencias/PyMuPDF-COPYING.txt` (declaración de la licencia); texto completo de la AGPL-3.0 en [`LICENSE`](LICENSE) |
| ezdxf | 1.4.4 | MIT | <https://github.com/mozman/ezdxf> | Escribir el DXF y dibujarlo para la vista previa | `licencias/ezdxf-LICENSE.txt` |
| NumPy (incluye OpenBLAS, LAPACK y la biblioteca de ejecución de GCC) | 2.5.1 | BSD-3-Clause y otras (ver el texto) | <https://numpy.org> | Cálculo del ajuste a cotas (mínimos cuadrados) | `licencias/numpy/LICENSE.txt` y resto de `licencias/numpy/` |
| Pillow (incluye bibliotecas de imagen, como FreeType) | 12.3.0 | MIT-CMU (y las de las bibliotecas incluidas, ver el texto) | <https://python-pillow.github.io> | La usa el módulo de dibujo de ezdxf para la vista previa | `licencias/Pillow-LICENSE.txt` |
| fontTools | 4.65.0 | MIT (y las de terceros de `LICENSE.external`) | <https://github.com/fonttools/fonttools> | Leer las fuentes TrueType para dibujar los textos de la vista previa (dependencia de ezdxf) | `licencias/fonttools-LICENSE.txt`, `licencias/fonttools-LICENSE.external.txt` |
| pyparsing | 3.3.2 | MIT | <https://github.com/pyparsing/pyparsing> | Dependencia de ezdxf | `licencias/pyparsing-LICENSE.txt` |
| typing_extensions | 4.16.0 | PSF-2.0 | <https://github.com/python/typing_extensions> | Dependencia de ezdxf | `licencias/typing_extensions-LICENSE.txt` |
| Python (incluye OpenSSL 3.5, bzip2, libffi, zlib-ng, Zstandard y otros) | 3.14.6 | PSF-2.0 (y las de los componentes incluidos) | <https://www.python.org> | Intérprete y biblioteca estándar del programa | `licencias/Python-LICENSE.txt`, `licencias/Python-licencias-de-componentes.html` |
| Tcl/Tk | 8.6.15 | Licencia de Tcl/Tk (tipo BSD) | <https://www.tcl-lang.org> | La ventana (tkinter) | `licencias/Tk-license.terms.txt`; los términos de Tcl y de Tk también están dentro de `licencias/Python-LICENSE.txt` |
| Bibliotecas de ejecución de Microsoft Visual C++ (`VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`, `MSVCP140.dll`) | 14.42 / 14.51 | Licencia de Microsoft para código redistribuible | <https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist> | Las necesitan Python y las bibliotecas compiladas | Condiciones en la sección "Additional Conditions for this Windows binary build" de `licencias/Python-LICENSE.txt` |
| Cargador (bootloader) de PyInstaller | 6.22.3 | GPL-2.0-or-later con excepción para el cargador | <https://pyinstaller.org> | Arranca el programa empaquetado (`PDF-a-DXF.exe`) | `licencias/PyInstaller-COPYING.txt` |

## Solo para construir (no se instalan)

| Componente | Versión | Licencia | Web | Para qué se usa | Texto de la licencia |
|---|---|---|---|---|---|
| PyInstaller | 6.22.3 | GPL-2.0-or-later con excepción para el cargador | <https://pyinstaller.org> | Empaquetar el programa con Python dentro | `licencias/PyInstaller-COPYING.txt` |
| Inno Setup | 6.7.3 | Licencia de Inno Setup (permite cualquier uso, también comercial) | <https://jrsoftware.org/isinfo.php> | Crear el instalador | `licencias/InnoSetup-license.txt` |
| Pillow | 12.3.0 | MIT-CMU | <https://python-pillow.github.io> | Dibujar el icono (`empaquetado/crear_icono.py`) y la imagen del README | `licencias/Pillow-LICENSE.txt` |

## Notas

- **Por qué AGPL:** PyMuPDF/MuPDF se distribuyen bajo la AGPL-3.0 (o bajo licencia comercial de
  Artifex). Como el programa los incluye, se publica también bajo la AGPL (versión 3 o
  posterior). Si redistribuyes el programa, modificado o no, tienes que ofrecer su código
  fuente en las mismas condiciones.
- **MuPDF** incorpora a su vez bibliotecas de terceros. El paquete de PyMuPDF instalado no trae
  sus textos de licencia; están en el código fuente de MuPDF (<https://mupdf.com>, carpeta
  `thirdparty` de su repositorio).
- El texto de la licencia de **Tcl** no viene como archivo aparte en la instalación de Python;
  sí está, junto con el de Tk, dentro de `licencias/Python-LICENSE.txt`.
- Las versiones son las de `requirements.txt` y `requirements-build.txt`, con las que se ha
  construido y probado el instalador.
