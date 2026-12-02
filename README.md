# PDF a DXF

Convierte planos **PDF vectoriales** (los que exportan Inventor, AutoCAD y otros programas de
CAD) en archivos **DXF a escala real 1:1 en milímetros**, para no tener que redibujarlos a mano.
Deduce la escala leyendo las cotas del propio plano, separa el dibujo por capas, convierte las
curvas en arcos de verdad y deja, por cada plano, un informe de precisión y una vista previa.

Es un programa para Windows con ventana (y también se puede usar desde la línea de órdenes).
Es software libre bajo la licencia [GNU AGPL v3](LICENSE).

![A la izquierda, un plano de ejemplo en PDF; a la derecha, el DXF generado por capas](ejemplos/antes_y_despues.png)

*Plano de ejemplo inventado (`ejemplos/planta_vivienda_ejemplo.pdf`, 1:50 en A3) y el DXF que
genera el programa, dibujado con los colores de sus capas.*

## Para qué sirve, y para qué no

**Sirve para:**

- Pasar a DXF, en lote, planos que se crearon desde las aplicaciones y del que solo tienes en PDF,
  con la geometría en milímetros reales: las medidas que tomes en el CAD son las del objeto, no las del papel.
- Usar el resultado como base de dibujo o para revisar medidas, sabiendo cuánto se puede fiar
  uno de cada cota: el informe compara cada cota del plano con lo que mide el DXF.

**No sirve para (limitaciones, sin rodeos):**

- **Planos escaneados o PDF de imagen.** Solo funciona con PDF vectoriales **con texto real**.
  Si el texto está trazado como líneas (p. ej. fuentes SHX de AutoCAD), no hay cotas que leer y
  no se puede deducir la escala.
- **Fabricar directamente.** La precisión la limita el PDF: los programas de CAD redondean las
  coordenadas al exportar, y el error típico es de **1 a 3 mm en planos a 1:100** (algún caso
  aislado, más). El ajuste a cotas corrige las cotas que puede, pero el resultado es para
  revisar y como base de dibujo, no para mandar a máquina sin comprobarlo.
- **Vistas a otra escala** (detalles ampliados, vistas auxiliares): se detectan y se marcan en
  la capa `AVISOS`, pero **no se reescalan**; quedan a la escala general del plano.
- **Cotas inclinadas y ángulos:** el ajuste a cotas solo usa cotas horizontales, verticales, de
  diámetro y de radio. Las inclinadas y los ángulos no se ajustan.
- **Planos 3D, isométricos o en perspectiva:** no se deduce la escala (el programa busca cotas
  horizontales y verticales con su texto). Se convierten 1:1 sobre el papel y el plano sale
  como *Hecho con avisos*.
- Las cotas salen como líneas, flechas y textos sueltos, **no como cotas asociativas**. No hay
  separación de piezas ni despiece.

## Descarga e instalación

Descarga el instalador de la página de versiones del proyecto:
**<https://github.com/RingmasterSpain/pdf2dxf/releases>**
(`PDF-a-DXF-Setup-1.1.0.exe`, o el `.zip` con el instalador y un `LEEME.txt`).

- Windows 10 u 11 de 64 bits. Lleva Python y todas las bibliotecas dentro: no hace falta
  instalar nada más. Ocupa unos 120 MB.
- Se instala **solo para tu usuario y sin permisos de administrador** (en
  `%LOCALAPPDATA%\Programs\PDF a DXF`); el asistente permite elegir instalarlo para todos los
  usuarios. Crea accesos en el menú Inicio y, si se quiere, en el escritorio.
- **Aviso de SmartScreen:** el instalador no está firmado digitalmente, así que la primera vez
  Windows puede decir "Windows protegió su PC". Pulsa **Más información** y luego **Ejecutar de
  todas formas**. Algún antivirus puede pedir confirmación por el mismo motivo.
- Para desinstalarlo: Configuración > Aplicaciones > "PDF a DXF". La configuración
  (`%APPDATA%\PDF-a-DXF`) y los DXF generados no se borran.
- Si tenías la versión 1.0.0 (que se llamaba "PDF a DWG"), la 1.1.0 la sustituye y copia tu
  configuración anterior la primera vez que se abre.

## Uso con la ventana

![La ventana de PDF a DXF después de convertir dos planos](ejemplos/ventana.png)

*La ventana después de convertir dos planos: en el de ejemplo ha deducido la escala 1:50; en el
otro, una vista 3D, no ha podido y lo avisa.*

1. **Carpeta raíz de los PDF** (*Examinar…*, o escribirla y pulsar Intro): la lista de la
   izquierda muestra los planos que contiene, con su subcarpeta (primero los de la raíz).
   *Incluir subcarpetas* mira también dentro de las subcarpetas; *Filtrar* deja ver solo los
   que tienen ese texto en el nombre; *Actualizar* vuelve a leer la carpeta. En carpetas
   enormes la búsqueda se corta (2000 PDF, 20 000 archivos, 8 niveles o 60 s) y lo dice.
2. **Pasa planos a la lista de trabajo** (derecha): selecciónalos (Ctrl/Mayús para varios) y
   pulsa **Añadir a la lista →**, haz **doble clic** en uno o usa *Añadir todos*. Nada se añade
   solo. *Añadir otros PDF…* sirve para planos de fuera de la carpeta raíz; *Quitar
   seleccionados* (o Supr) y *Vaciar lista* para corregirla.
3. **Carpeta de salida**: ahí van todos los resultados (se crea si no existe).
4. **Opciones**: ajustar la geometría a las cotas, incluir marco y cajetín, vista previa PNG y
   DWG (esta última solo se puede marcar si el PC tiene AutoCAD).
5. **Convertir**: procesa la lista en orden. Un PDF que falla queda en *Error* y se sigue con
   el siguiente. Al lado de la barra se ve "PDF x de n", la página y el tiempo que lleva.
   Si un PDF pasa de **20 minutos** se interrumpe y queda en *Error*. **Cancelar** para al
   momento: el plano a medias vuelve a *Pendiente* y se borran sus archivos a medio escribir.

Estados: *Pendiente*, *En curso*, *Hecho*, *Hecho con avisos* (escala no deducida o no entera,
zonas a otra escala, detalles sin verificar, problemas con el DWG o la vista previa: el motivo
sale en el registro; **revisa el informe** de ese plano) y *Error*.

- El registro de la ventana muestra lo esencial; **el detalle completo está en el
  `_informe.txt`** de cada plano.
- Si dos PDF de carpetas distintas se llaman igual, el segundo se guarda como `nombre (2)`.
  Si los resultados ya existían en la carpeta de salida, se sobrescriben (se avisa).
- Al volver a pulsar *Convertir* solo se procesan los que no están hechos.
- Las carpetas y opciones se recuerdan en `%APPDATA%\PDF-a-DXF\config.json`.
- *Acerca de* (abajo a la derecha): versión, licencia, código fuente y licencias de terceros.

### Qué se genera por cada plano

| Archivo | Contenido |
|---|---|
| `<nombre>.dxf` | dibujo en mm reales (AutoCAD R2010; se abre en AutoCAD 2015 y posteriores), espacio modelo, `$INSUNITS` = mm |
| `<nombre>_informe.txt` | escala deducida, entidades por capa, curvas convertidas y **tabla de precisión** de las cotas |
| `<nombre>_preview.png` | dibujo del DXF generado (fondo blanco), para compararlo con el PDF |
| `<nombre>.dwg` | solo si se pide y el PC tiene AutoCAD (se usa su `accoreconsole.exe`) |

Con varias páginas se genera un DXF por página (`_p1`, `_p2`...).

## Uso desde la línea de órdenes

Con Python 3.14 (probado con 3.14.6 en Windows 10):

```
python -m pip install -r requirements.txt
python pdf2dxf.py PLANO.pdf [-o SALIDA.dxf] [--pagina N] [--escala auto|100] [--sin-marco]
                  [--sin-preview] [--sin-ajuste] [--tope-ajuste 0.15] [--tol-cierre 0.1]
                  [--dwg] [--accoreconsole RUTA]
```

Sin `-o`, los resultados van a la carpeta `salida\` del directorio actual. `--escala 100` fuerza
la escala 1:100 en lugar de deducirla. `python pdf2dxf.py -h` explica todas las opciones.

La ventana también se puede abrir desde el código: doble clic en `PDF-a-DXF.pyw` (o en
`PDF-a-DXF.bat` si el `.pyw` no hace nada en ese equipo), o `pythonw pdf2dxf_gui.py`.

## Cómo funciona

1. **Geometría**: líneas y curvas del PDF, con el eje Y invertido y la rotación de página aplicada.
2. **Arcos reales**: cada curva Bézier se ajusta a un círculo; si entra en tolerancia sale como
   ARC. Las Bézier contiguas del mismo círculo se funden en un ARC (o CIRCLE si cierra) y los
   tramos **no contiguos** del mismo círculo (un radio cortado por ranuras) se reajustan juntos.
   Lo que no es circular sale como SPLINE con los mismos puntos de control que la curva del
   PDF. Los segmentos colineales contiguos se unen.
3. **Escala automática**: empareja cada texto de cota con el par de puntas de flecha (unidas por
   una línea de cota) que lo acota y toma el consenso; si cae a menos de un 0,3 % de una escala
   normalizada o entera, la redondea.
4. **Capas**: `0` contorno, `cota`, `Ejes` (ejes, ocultas, líneas de corte), `FINA`, `TEXTO`,
   `MARCO` (marco y cajetín). Si el PDF trae capas (Inventor, AutoCAD Mechanical) se usan sus
   nombres; si no, el grosor de trazo. Las puntas de flecha salen como SOLID.
5. **Textos**: TEXT con posición, altura y giro reales; Ø → `%%c`, ± → `%%p`, ° → `%%d`.
6. **Contornos cerrados (capa 0)**: cada ARC empieza y acaba exactamente en los extremos
   originales de sus Bézier. Los huecos pequeños que ya trae el PDF (típicamente 0,02-0,1 pt
   entre aristas consecutivas) se cierran moviendo el extremo de la línea al del vecino, solo
   hasta `--tol-cierre` pt de papel (0,1 por defecto; 0 = no cerrar). El informe da los
   extremos sueltos antes y después.
7. **Zonas a otra escala**: se marcan en la capa `AVISOS` (magenta) con un rectángulo y un
   texto del tipo "ZONA A ESCALA 1:72 - NO ESTÁ A TAMAÑO REAL". Los títulos de detalle cuya
   escala no se pudo medir se marcan con "ESCALA NO VERIFICADA".
8. **Ajuste a cotas** (activado por defecto; `--sin-ajuste` lo desactiva): mueve la geometría
   de la capa 0 lo mínimo para que cada cota fiable mida **exactamente** su valor nominal.
   - Por pieza (geometría conectada), las X y las Y de vértices y centros que coinciden dentro
     de la resolución del PDF forman "niveles"; cada cota horizontal o vertical fija la
     diferencia entre dos niveles y se resuelve por mínimos cuadrados.
   - Si hay contradicciones o se supera el tope (`--tope-ajuste`, 0,15 pt de papel por
     vértice), se descarta una cota y se repite. Los niveles no acotados se desplazan por
     interpolación entre los acotados vecinos.
   - Ø y R se ponen a su valor nominal; los arcos se recalculan por sus extremos ajustados,
     así que los contornos siguen cerrados.
   - Los textos de las cotas **no** garantizadas pasan a la capa `cota_no_ajustada` (naranja).
     El informe lista las cotas aplicadas y descartadas, con su motivo.
9. **Informe de precisión**: compara cada cota con la distancia medida en el DXF, entre las
   puntas de flecha y sobre la geometría de la pieza, y da la mediana, el p95 y el máximo.

### Más detalles y limitaciones conocidas

- Solo quedan garantizadas las cotas cuyo texto está en la capa `cota`. Las de
  `cota_no_ajustada` siguen con el error del PDF: cotas inclinadas, a una tangente lateral de
  arco, sin punto de pieza localizado, entre piezas distintas o descartadas.
- Las líneas de cota, los ejes y el resto de capas no se mueven con el ajuste, así que pueden
  quedar desplazados de la pieza hasta el tope (unos 5 mm a 1:95).
- Arcos pequeños cuyos extremos se mueven por separado pueden perder la tangencia: salen como
  AVISO en el informe.
- **Planos muy densos:** si el ajuste a cotas de una pieza saldría demasiado caro (miles de
  vértices y cientos de cotas: más de unos 2 minutos estimados), se omite en esa pieza y el
  informe lo dice. En las pruebas, un plano A1 muy denso (150 000 líneas) tardó unos 2
  minutos por página.
- **Páginas que no son planos** (hojas de texto, especificaciones) se convierten igual y salen
  *Hecho con avisos* porque no se puede deducir la escala.
- El emparejado texto-flechas falla en algunas cotas: chaflanes, cotas encadenadas muy juntas o
  textos fundidos por el PDF (p. ej. "435435"). Se listan aparte y no entran en el resumen.
- Cotas de radio/diámetro: si la flecha apoya en otro arco, la comparación es errónea. Se
  marcan con `*` y se excluyen del resumen.
- Cerrar huecos desplaza extremos de línea hasta 0,1 pt de papel (3,4 mm reales a 1:95): una
  arista horizontal o vertical corta puede quedar ligeramente inclinada.
- El marco se detecta por geometría (rectángulo de líneas largas y lo que cuelga de él). Si un
  plano no tiene marco o es atípico, el marco puede acabar en `FINA` o `0`.
- La vista previa dibuja los textos con la fuente del estilo del DXF (`isocpeur.ttf`) si está
  instalada y, si no, con una del sistema (normalmente Arial). Si la caché de fuentes de ezdxf
  lista una fuente que ya no existe, el programa la reconstruye solo. El DXF no cambia.
- **Versiones fijadas:** las bibliotecas van fijadas en `requirements.txt`. No subas NumPy (ni
  ezdxf) de versión sin pasar las pruebas: ezdxf 1.4.4 usa una forma de NumPy que NumPy 2.5
  marca como obsoleta (el programa oculta solo ese aviso concreto) y que una NumPy futura
  podría dejar de admitir; además, el arreglo de las fuentes de la vista previa se apoya en
  detalles internos de ezdxf 1.4.4.
- `--dwg` usa `accoreconsole.exe` de AutoCAD (lo busca en `%ProgramFiles%\Autodesk\AutoCAD*`,
  en la variable `ACCORECONSOLE` o en `--accoreconsole`). Si no lo encuentra, avisa y deja solo
  el DXF.

## Compilar desde el código

Hace falta **Python 3.14 de 64 bits** y, para el instalador, **Inno Setup 6**
(<https://jrsoftware.org/isinfo.php>).

```
git clone https://github.com/RingmasterSpain/pdf2dxf.git
cd pdf2dxf
powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1 [-Limpio]
```

El script crea `_build\venv` con `requirements-build.txt` (versiones fijadas; PyInstaller
6.22.3), genera los datos de versión y el `LEEME.txt` a partir de `datos_programa.py`, crea el
icono, empaqueta con PyInstaller (`empaquetado\PDF-a-DXF.spec`: carpeta, **sin consola**),
comprueba que el ejecutable es de subsistema GUI, compila `empaquetado\PDF-a-DXF.iss` con Inno
Setup y deja en `instalador\` el `PDF-a-DXF-Setup-<versión>.exe` y su `.zip`.

**Nombre, versión, autor y dirección del proyecto se cambian solo en `datos_programa.py`.**

Pruebas automáticas (con las dependencias de `requirements.txt` instaladas, p. ej. en
`_build\venv`):

```
python -m unittest -v
```

Comprueban, con el plano de ejemplo, que se deduce la escala 1:50, que el contorno mide
12 000 × 8000 mm, que las puertas salen como arcos reales, las capas y que el lote termina en
*Hecho*; que una elipse sale como SPLINE con el trazado exacto del PDF; que la vista previa
se recupera de una caché de fuentes con fuentes que ya no existen; que el PDF de entrada queda
cerrado (se puede renombrar o borrar) al terminar, también si la conversión falla; y que solo
se oculta el aviso conocido de NumPy/ezdxf.

Para probar el programa empaquetado sin ventana (no abre consola; escribe `autoprueba.json`):

```
PDF-a-DXF.exe --autoprueba CARPETA_SALIDA [--con-ventana] [--cancelar-a SEG] [--tiempo-max SEG] PLANO.pdf [...]
```

### Archivos del proyecto

| Archivo | Qué es |
|---|---|
| `pdf2dxf.py` | el conversor (también se usa solo, desde la línea de órdenes) |
| `lote.py` | conversión en lote en un proceso aparte (sin ventanas) |
| `pdf2dxf_gui.py` | la ventana (tkinter) |
| `datos_programa.py` | nombre, versión, autor y dirección del proyecto |
| `PDF-a-DXF.pyw`, `PDF-a-DXF.bat` | lanzadores de la ventana sin consola |
| `empaquetado/` | construcción del ejecutable y del instalador |
| `ejemplos/` | plano de ejemplo inventado (dominio público, CC0), su DXF, informe y vista previa, y los scripts que los generan |
| `pruebas/` | pruebas automáticas |
| `licencias/`, `LICENCIAS-DE-TERCEROS.md` | licencias de las bibliotecas que incluye el programa |

La conversión va en un proceso aparte (`multiprocessing`, método *spawn*) para que la ventana
no se quede en "No responde". Por eso cualquier script que use `lote.EjecutorLote` debe tener
su código dentro de `if __name__ == "__main__":` y llamar a `multiprocessing.freeze_support()`.

## Licencia

Copyright (C) 2026 David Losada & IA

Este programa es software libre: puedes redistribuirlo y/o modificarlo según los términos de
la **GNU Affero General Public License** publicada por la Free Software Foundation, versión 3
o (a tu elección) cualquier versión posterior (`AGPL-3.0-or-later`). Se distribuye con la
esperanza de que sea útil, pero **SIN NINGUNA GARANTÍA**. Texto completo en [`LICENSE`](LICENSE).

La licencia es la AGPL porque el programa se apoya en PyMuPDF/MuPDF, que se distribuyen bajo
esa licencia. Las licencias de todas las bibliotecas incluidas están en
[`LICENCIAS-DE-TERCEROS.md`](LICENCIAS-DE-TERCEROS.md) y en la carpeta [`licencias/`](licencias/).

El plano de ejemplo (`ejemplos/planta_vivienda_ejemplo.pdf` y lo generado a partir de él) es
inventado y se cede al dominio público (CC0).

## Créditos

- **Idea, requisitos, dirección y pruebas con planos reales:** David Losada.
- **Programador principal:** Claude, la inteligencia artificial de Anthropic. La mayor parte
  del código la escribieron agentes Claude Opus 5.5; Claude Fable 5.2 dirigió el trabajo, lo
  revisó y verificó los resultados.
- **Bibliotecas de terceros:** ver [`LICENCIAS-DE-TERCEROS.md`](LICENCIAS-DE-TERCEROS.md).

Es un proyecto personal de David Losada; no es un producto de Anthropic.

## Agradecimientos

A los autores y comunidades de [PyMuPDF y MuPDF](https://github.com/pymupdf/PyMuPDF) (Artifex),
[ezdxf](https://github.com/mozman/ezdxf), [NumPy](https://numpy.org),
[Pillow](https://python-pillow.github.io), [fontTools](https://github.com/fonttools/fonttools),
[Python](https://www.python.org), [Tcl/Tk](https://www.tcl-lang.org),
[PyInstaller](https://pyinstaller.org) e [Inno Setup](https://jrsoftware.org/isinfo.php).

---

## Summary in English

**PDF a DXF** ("PDF to DXF") is a Windows desktop program (with a command-line mode) that
converts **vector PDF drawings** exported by CAD software into **DXF files at real 1:1 scale in
millimetres**. It infers the drawing scale from the dimension texts and arrowheads, sorts the
geometry into layers, turns Bézier curves into true arcs (or splines when they are not
circular), optionally adjusts the geometry so that reliable dimensions measure exactly their
nominal value, and writes an accuracy report and a PNG preview for every page. A DWG copy can
also be produced if AutoCAD is installed.

Limitations: it only works with vector PDFs containing real text (not scans); accuracy is
limited by the PDF (typically 1-3 mm on 1:100 drawings), so the output is meant for review and
as a drawing base, not for direct manufacturing; views at a different scale are flagged but not
rescaled; inclined and angular dimensions are not adjusted; 3D/isometric drawings or drawings
with outlined text do not yield a scale. The user interface and documentation are in Spanish.

Download the Windows installer from <https://github.com/RingmasterSpain/pdf2dxf/releases>
(unsigned: Windows SmartScreen will warn the first time). Licensed under the
**GNU AGPL v3 or later**; third-party licenses are listed in `LICENCIAS-DE-TERCEROS.md`.

**Credits:** idea, requirements, direction and testing with real drawings by David Losada.
Lead programmer: Claude, Anthropic's AI; most of the code was written by Claude Opus 5.5
agents, and Claude Fable 5.2 directed the work, reviewed it and verified the results. This is
David Losada's personal project, not an Anthropic product.
