# geochem-web

[English](README.md)

Página web para dibujar los 35 diagramas de alto nivel de
[geochem](https://github.com/volcanlab/geochem) (rocas y aguas) a partir de una tabla CSV o
Excel. El estudiante abre un enlace: no instala Python ni crea una cuenta. La página abre en
inglés y tiene un botón para cambiar a español.

Usa **geochem 0.9.2**, la versión publicada en PyPI.

## ¿Dónde se ejecuta Python?

En el navegador de quien abre la página. [Pyodide](https://pyodide.org) es Python compilado
para la web. La página lo descarga, instala geochem desde PyPI y procesa la tabla en la
memoria de la pestaña. No hay un servidor que ejecute código ni reciba datos; GitHub Pages
solo entrega `index.html`.

La primera visita descarga unos 22 MB. En las pruebas, con buena conexión, la página quedó
lista en 6 a 7 segundos.

## Qué hace el estudiante

1. Abre el enlace y espera el texto «Python listo».
2. Carga su tabla, o elige las rocas o aguas de ejemplo (datos sintéticos).
3. Elige el diagrama y pulsa «Graficar».
4. Lee los avisos y descarga la figura en SVG o PNG (300 dpi).

La página carga geochem. Para trabajar fuera de ella, cada figura muestra el programa
equivalente, que se ejecuta después de `pip install "geochem==0.9.2"` (o
`"geochem[excel]==0.9.2"` con tablas `.xlsx`).

### La tabla

- Una fila por muestra y una columna por componente, con el encabezado en la primera fila.
- `.csv`, `.txt` o `.tsv` con coma, punto y coma o tabulador; decimal con punto o coma; UTF-8
  o Latin-1. También `.xlsx`. Hasta 25 MB, 100 000 filas y 500 columnas.
- Óxidos en wt%, elementos traza en ppm y aguas en mg/L. Usa los nombres exactos (`SiO2`,
  `FeOT`, `La`, `HCO3`). «Columnas y unidades» los muestra todos y ofrece plantillas.
- Las variantes inequívocas se reconocen solas: `sio2`, `SiO2 (wt%)`. **La página no convierte
  unidades.** Una columna en otra unidad (`La (ppb)`), con un nombre dudoso (`CO`, `FeO*`) o
  con varias candidatas no se usa: la página explica cómo corregir el archivo.
- FeOT es el hierro total como FeO. Incluye tu propio valor en una columna `FeOT`, o deja que el
  preprocesamiento lo calcule con `FeO` y `Fe2O3`. Si tienes el hierro total como Fe₂O₃
  (`Fe2O3T`), agrega `FeOT` = 0,8998 × Fe₂O₃T o, si no hay FeO, llama a la columna `Fe2O3`.
- Las demás columnas no se asignan como componentes químicos. Las numéricas se pueden elegir
  directamente como ejes de X–Y, Harker y ternario. Los encabezados repetidos se distinguen
  por su número de columna y nunca se asignan automáticamente como componentes. Los grupos que
  empiezan por `_` conservan su nombre. Los vacíos se incorporan a `Others`.
- Con «Convertir texto en números» activo, los selectores también ofrecen los componentes
  reconocidos que geochem puede leer, aunque muchas celdas contengan texto. Cuando es posible,
  el paso de FeOT completa la columna `FeOT` que se seleccione; si no existe, elige «FeOT (calculado)».
- Usa las mismas unidades para los tres vértices del ternario. Si difieren, corrige el archivo antes de cargarlo.

### Preprocesamiento

Los pasos bajo la carga de datos están activos al empezar, y cada uno se puede desactivar:

| Paso | Qué hace |
|---|---|
| Quitar espacios | `preproc_strip_whitespace` en los nombres de columnas |
| Reconocer variantes | Lo hace esta página; nunca convierte unidades |
| Convertir texto en números | `preproc_make_numeric_columns`: `<0.5` pasa a 0,25 y otros textos quedan como faltantes |
| Calcular FeOT | `preproc_calculate_feot`: FeO + 0,8998 × Fe₂O₃, donde FeOT falta, es cero, negativo o infinito |
| Normalizar a 100 wt% | Solo en los diagramas con esa opción; parte como en geochem (desactivado en R1–R2) |

Un valor positivo y válido de FeOT se conserva. Los negativos e infinitos se tratan como
faltantes. La página indica en cuántas muestras se calculó y en cuántas se usó un solo óxido.
Esto último solo es correcto si ese óxido es el hierro total.

En aguas aparecen solo los dos primeros pasos. geochem lee el texto como número, y los valores
bajo el límite de detección siguen lo elegido en «Opciones».

Ningún paso rellena celdas vacías con estimaciones, pero algunos diagramas usan valores
sustitutos. Calculan Ti desde TiO₂ donde falta Ti. Dos opciones, desactivadas al empezar,
estiman K, Ti y P desde sus óxidos en el diagrama multielemental, o toman como cero los TiO₂,
MnO y P₂O₅ que faltan en las normas. Los avisos de cada figura dicen cuándo ocurre. geochem
siempre toma como faltantes las concentraciones negativas e infinitas.

## Verla en tu equipo

```bash
python3 -m http.server --bind 127.0.0.1 8765
```

Luego abre <http://127.0.0.1:8765/>. El doble clic en `index.html` también funciona en Chrome
158 para macOS, el único navegador donde se probó. Los visores integrados en otros programas
pueden bloquear Python. Siempre se necesita internet.

## Publicar en GitHub Pages

El sitio se sirve en <https://volcanlab.github.io/geochem-web/>. Para publicar una copia:

1. Crea un repositorio público con el contenido de esta carpeta en la raíz.
2. En *Settings → Pages*, elige *Deploy from a branch*, rama `main`, carpeta `/ (root)`.

No hace falta compilar nada: `index.html` ya está armado y es el único archivo que usa el
sitio. `.gitignore` deja fuera `evidencia/` y todas las tablas, salvo los dos ejemplos
sintéticos.

## Estructura

| Archivo | Contenido |
|---|---|
| `index.html` | La página completa. **Se genera: no la edites.** |
| `fuentes/config.json` | Versiones de geochem, Pyodide y openpyxl, y los DOI |
| `fuentes/catalogo.json` | Solo interfaz: controles, sugerencias de ejes y tamaños |
| `fuentes/textos.en.json`, `textos.es.json` | Interfaz y traducciones por identificador estable |
| `fuentes/mensajes.json` | Códigos traducidos y patrones para excepciones |
| `fuentes/motor.py` | Lee la tabla, llama a geochem y escribe el código equivalente |
| `fuentes/trabajador.js` | Web Worker que carga Pyodide, para no congelar la página |
| `fuentes/app.js`, `estilo.css`, `plantilla.html` | Interfaz |
| `fuentes/synthetic_example_*.csv` | Datos inventados, no son análisis reales |
| `construir.py` | Arma `index.html` (solo biblioteca estándar) |

Después de cambiar algo en `fuentes/`, ejecuta `python3 construir.py`.

Al iniciar, `geochem.plt.catalog()` entrega diagramas, requisitos, argumentos, opciones,
alcance y referencias. `collect_messages()` informa los diagnósticos y las posiciones por
panel. Despliega las filas excluidas para ver sus posiciones (la primera fila de datos es 1).
Los avisos sin traducción se muestran en el idioma original. Si falta hierro u otro óxido
necesario solo para normalizar, TAS, K₂O–SiO₂, Miyashiro y las variantes de Winchester–Floyd
con SiO₂ grafican los valores originales cuando existen ambos ejes, con un aviso.

## Actualizar geochem

La versión nueva debe estar en PyPI, porque la página la instala desde allí.

1. Cambia `geochem` y el `doi_version` verificado en `fuentes/config.json`.
2. Comprueba el esquema, los controles y las traducciones contra esa rueda.
3. Actualiza ambos README, ejecuta `python3 construir.py` y corre todas las pruebas.

## Pruebas

Necesitan [uv](https://docs.astral.sh/uv/) y Google Chrome:

```bash
uv run --no-project --with geochem==0.9.2 --with openpyxl --with pytest \
  --with pillow --with playwright pytest tests
```

- `test_catalogo.py`: catálogo contra la rueda instalada, y textos de los dos idiomas.
- `test_motor.py`: lectura, reconocimiento de nombres, avisos y errores. Ejecuta el código
  equivalente de cada diagrama y compara su PNG con el del motor, en el mismo Python.
- `test_regresiones.py`: posiciones calculadas a mano, pasos del preprocesamiento y defectos
  hallados en la revisión independiente.
- `test_segunda_revision.py`: un caso por hallazgo de la segunda revisión.
- `test_tercera_revision.py`: ejes libres, ayuda del ternario y avisos de FeOT de la tercera revisión.
- `test_navegador.py`: todos los diagramas en Chrome, descargas, fallas de red, privacidad,
  idiomas, teclado y ancho de teléfono. Los resultados quedan en `evidencia/<fecha>/`.

La figura del navegador y la del programa equivalente no son idénticas píxel a píxel;
por eso la comparación geométrica entre entornos usa SVG, no PNG. Se exigen los mismos
textos y posiciones de las muestras respecto de sus ejes, con una tolerancia de 1 punto
(1/72 de pulgada); el tamaño del marco puede cambiar 5 % como máximo.

## Privacidad

- La tabla no sale del navegador. No hay analítica ni cookies. El navegador solo guarda el
  idioma elegido.
- Una política de seguridad (CSP) limita las conexiones a `cdn.jsdelivr.net/pyodide/…`,
  `pypi.org` y `files.pythonhosted.org`. Esos servicios ven la dirección IP, como en cualquier
  descarga, pero no los datos. La primera tabla `.xlsx` hace que la página descargue openpyxl
  desde PyPI.
- Los nombres y las celdas se tratan como texto, nunca como código.

## Limitaciones

- Solo se probó en Chrome de escritorio en macOS, y con el ancho de un teléfono simulado.
  Faltan Firefox, Safari, Edge y teléfonos reales.
- geochem no comprueba las unidades ni el tipo de roca. La decisión es de quien interpreta.
- No hay un filtro general de filas. Algunos diagramas pueden excluir muestras con criterios
  propios, como el balance iónico o el rango de CaO + MgO.
- Los textos dentro de las figuras están en inglés, como en geochem.
- Los grupos son etiquetas tal como están en el archivo: `001` y `01` son distintos, y se
  ordenan como texto.
- En los diagramas x–y, la figura inicial mide 8,5 × 5 pulgadas y no el tamaño de la
  biblioteca, para que una leyenda larga no recorte los nombres de los campos.
- Los colores por grupo y otros formatos solo están disponibles en el código equivalente.

## Cómo citar

> Palma, J. L. (2026). *geochem* (Version 0.9.2) [Software]. Zenodo.
> [doi:10.5281/zenodo.25769788](https://doi.org/10.5281/zenodo.25769788)

El DOI [10.5281/zenodo.25668593](https://doi.org/10.5281/zenodo.25668593) representa todas las
versiones. Cita también la referencia original de cada diagrama, que aparece bajo la figura.

La licencia no obliga a citar, pero si usas geochem-web en tu trabajo, cita geochem y los
diagramas.

## Licencia

El código de este sitio está bajo la [licencia MIT](LICENSE). No cubre las publicaciones de
donde vienen los diagramas, ni sus figuras y textos. Python (Pyodide), geochem y las demás
librerías se descargan al abrir la página y conservan sus propias licencias.
