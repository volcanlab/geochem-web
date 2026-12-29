# geochem-web

[Español](README.es.md)

A web page to draw the 35 high-level diagrams of
[geochem](https://github.com/volcanlab/geochem) (rocks and waters) from a CSV or Excel
table. Students open a link: they do not install Python or create an account. The page opens
in English and has a button to switch to Spanish.

It uses **geochem 0.9.2**, as published on PyPI.

## Where does Python run?

In the browser of the person who opens the page. [Pyodide](https://pyodide.org) is Python
compiled for the web. The page downloads it, installs geochem from PyPI and processes the
table in the memory of the tab. No server runs code or receives data; GitHub Pages only
delivers `index.html`.

The first visit downloads about 22 MB. In our tests, with a good connection, the page was
ready in 6 to 7 seconds.

## What a student does

1. Open the link and wait for «Python ready».
2. Load a table, or choose the example rocks or waters (synthetic data).
3. Choose the diagram and press «Plot».
4. Read the messages, and download the figure as SVG or PNG (300 dpi).

The page loads geochem. To work outside it, each figure shows the equivalent program, which
runs after `pip install "geochem==0.9.2"` (or `"geochem[excel]==0.9.2"` for `.xlsx`
tables).

### The table

- One row per sample and one column per component, with the header in the first row.
- `.csv`, `.txt` or `.tsv` with comma, semicolon or tab; decimal point or comma; UTF-8 or
  Latin-1. Also `.xlsx`. Up to 25 MB, 100 000 rows and 500 columns.
- Oxides in wt%, trace elements in ppm, and waters in mg/L. Use the exact names (`SiO2`,
  `FeOT`, `La`, `HCO3`). «Columns and units» lists them all and offers templates.
- Unambiguous variants are recognized: `sio2`, `SiO2 (wt%)`. **The page does not convert
  units.** A column in another unit (`La (ppb)`), with a doubtful name (`CO`, `FeO*`) or with
  several candidates is not used: the page explains how to correct the file.
- FeOT is the total iron as FeO. Give your own value in a column `FeOT`, or let the
  pre-processing calculate it from `FeO` and `Fe2O3`. If you have total iron as Fe₂O₃
  (`Fe2O3T`), add `FeOT` = 0.8998 × Fe₂O₃T or, if there is no FeO, name the column `Fe2O3`.
- Other columns are not assigned as chemical components. Numeric columns can be selected
  directly as axes in X–Y, Harker and ternary plots. Duplicate headers are identified by
  their column number and are never assigned automatically as components. Names starting
  with `_` remain visible in the legend. Blank groups join `Others`.
- With «Convert text to numbers» on, axis selectors also offer recognized components
  that geochem can parse, even when many cells contain text. Where possible, the FeOT
  step completes the selected `FeOT` column; if it is absent, choose «FeOT (calculated)».
- Use the same units for the three ternary vertices. If they differ, correct the file before loading it.

### Pre-processing

The steps under the data are on at the start, and each one can be turned off:

| Step | What it does |
|---|---|
| Strip spaces | `preproc_strip_whitespace` on the column names |
| Recognize name variants | Done by this page; it never converts units |
| Convert text to numbers | `preproc_make_numeric_columns`: `<0.5` becomes 0.25, and other text becomes missing |
| Calculate FeOT | `preproc_calculate_feot`: FeO + 0.8998 × Fe₂O₃, where FeOT is missing, zero, negative or infinite |
| Normalize to 100 wt% | Only in the diagrams with that option; it starts as in geochem (off in R1–R2) |

A valid, positive FeOT value from the table is kept. Negative and infinite values are treated
as missing. The page reports how many samples needed a calculation and how many used only
one oxide. The latter is correct only if that oxide is the total iron.

For waters only the first two steps appear. geochem reads the text as numbers, and values below
the detection limit follow the choice in «Options».

No step fills empty cells with estimates, but some diagrams use substitute values. They
calculate Ti from TiO₂ where Ti is missing. Two options, off at the start, estimate K, Ti and P
from their oxides in the multi-element diagram, or take missing TiO₂, MnO and P₂O₅ as zero in
the norms. The messages of each figure say when this happens. geochem always takes negative and
infinite concentrations as missing.

## View it on your computer

```bash
python3 -m http.server --bind 127.0.0.1 8765
```

Then open <http://127.0.0.1:8765/>. A double click on `index.html` also works in Chrome 158
for macOS, the only browser where it was tested. Viewers embedded in other programs can block
Python. An internet connection is always needed.

## Publish on GitHub Pages

The site is served at <https://volcanlab.github.io/geochem-web/>. To publish a copy:

1. Create a public repository with the content of this folder at its root.
2. In *Settings → Pages*, choose *Deploy from a branch*, branch `main`, folder `/ (root)`.

There is nothing to compile: `index.html` is already built and is the only file the site uses.
`.gitignore` leaves out `evidencia/` and every table, except the two synthetic examples.

## Structure

| File | Content |
|---|---|
| `index.html` | The complete page. **It is generated: do not edit it.** |
| `fuentes/config.json` | Versions of geochem, Pyodide and openpyxl, and the DOIs |
| `fuentes/catalogo.json` | UI choices only: controls, axis suggestions and layout |
| `fuentes/textos.en.json`, `textos.es.json` | Interface text and translations keyed by stable identifiers |
| `fuentes/mensajes.json` | Diagnostic codes with translations and patterns for exceptions |
| `fuentes/motor.py` | Reads the table, calls geochem and writes the equivalent code |
| `fuentes/trabajador.js` | Web Worker that loads Pyodide, so the page does not freeze |
| `fuentes/app.js`, `estilo.css`, `plantilla.html` | Interface |
| `fuentes/synthetic_example_*.csv` | Invented data, not real analyses |
| `construir.py` | Builds `index.html` (standard library only) |

After any change in `fuentes/`, run `python3 construir.py`.

At startup `geochem.plt.catalog()` supplies the diagrams, requirements, arguments, options,
scope and references. `collect_messages()` reports diagnostics and sample positions for each
panel. Expand the list of excluded rows to see their positions (the first data row is 1).
Messages without a translation are shown in the original language. If iron or another oxide
needed only for normalization is missing, TAS, K₂O–SiO₂, Miyashiro and the SiO₂ variants of
Winchester–Floyd plot original values where both axes are available, with a warning.

## Update geochem

The new version must be on PyPI, because the page installs it from there.

1. Change `geochem` and the verified `doi_version` in `fuentes/config.json`.
2. Check the schema, controls and translations against that wheel.
3. Update both READMEs, run `python3 construir.py` and run the full tests.

## Tests

They need [uv](https://docs.astral.sh/uv/) and Google Chrome:

```bash
uv run --no-project --with geochem==0.9.2 --with openpyxl --with pytest \
  --with pillow --with playwright pytest tests
```

- `test_catalogo.py`: catalog against the installed wheel, and texts of both languages.
- `test_motor.py`: reading, recognition of names, messages and errors. It runs the equivalent
  code of every diagram and compares its PNG with the one of the engine, in the same Python.
- `test_regresiones.py`: positions calculated by hand, pre-processing steps, and defects found
  in the independent review.
- `test_segunda_revision.py`: one case for each finding of the second review.
- `test_tercera_revision.py`: free axes, ternary help and FeOT warnings from the third review.
- `test_navegador.py`: every diagram in Chrome, downloads, network failures, privacy,
  languages, keyboard and phone width. Results go to `evidencia/<date>/`.

The browser figure and the one from the equivalent program are not identical pixel by pixel,
so the cross-environment geometry checks use SVG, not PNG. They require the same texts and
sample positions relative to the axes, within 1 point (1/72 inch); the size of the axes frame
can change by 5 % at most.

## Privacy

- The table does not leave the browser. There are no analytics or cookies. The browser only
  stores the chosen language.
- A security policy (CSP) limits connections to `cdn.jsdelivr.net/pyodide/…`, `pypi.org` and
  `files.pythonhosted.org`. These services see the IP address, as in any download, but not the
  data. The first `.xlsx` table makes the page download openpyxl from PyPI.
- Names and cells are handled as text, never as code.

## Limitations

- Tested only in desktop Chrome on macOS, and with a simulated phone width. Firefox, Safari,
  Edge and real phones are not tested.
- geochem does not check units or rock types. The person who interprets decides.
- There is no general row filter. Some diagrams can leave out samples by their own criteria,
  such as the ion balance or the CaO + MgO range.
- The texts inside the figures are in English, as in geochem.
- Groups are labels as written in the file: `001` and `01` are different, and they are sorted
  as text.
- In x–y diagrams the figure starts at 8.5 × 5 inches, not at the size of the library, so that
  a long legend does not crop the field names.
- Colors per group and other formats are available only in the equivalent code.

## How to cite

> Palma, J. L. (2026). *geochem* (Version 0.9.2) [Software]. Zenodo.
> [doi:10.5281/zenodo.25769788](https://doi.org/10.5281/zenodo.25769788)

The DOI [10.5281/zenodo.25668593](https://doi.org/10.5281/zenodo.25668593) represents all the
versions. Cite also the original reference of each diagram, shown under the figure.

The license does not require citation, but if you use geochem-web in your work, please cite
geochem and the diagrams.

## License

The code of this site is under the [MIT license](LICENSE). It does not cover the publications
from which the diagrams come, nor their figures and texts. Python (Pyodide), geochem and the
other libraries are downloaded when the page opens and keep their own licenses.
