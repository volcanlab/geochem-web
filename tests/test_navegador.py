"""Prueba de extremo a extremo en Chrome instalado: todos los diagramas y los errores.

Descarga Pyodide y geochem de internet, como un estudiante. Guarda figuras, capturas y
un resumen en evidencia/<fecha>/, que no se publica. La CSP de la página queda activa.
"""

import csv
import functools
import http.server
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET  # solo lee SVG generados por estas pruebas
from datetime import datetime

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from comun import CATALOGO, DIAGRAMAS, FUENTES, RAIZ, ejemplo, variantes
from figuras import CLAVES, comparar, comprobar_clave, simbolos

COLORES = {"#1f77b4", "#8c564b", "#17becf"}  # tres grupos de las tablas de ejemplo
CENTINELA = "CENTINELA93517"
LISTO = "html[data-motor]"
SVG = "{http://www.w3.org/2000/svg}"
RESUMEN = {"figuras": [], "notas": {}}


@pytest.fixture(scope="module")
def carpeta():
    destino = RAIZ / "evidencia" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    destino.mkdir(parents=True)
    yield destino
    (destino / "resumen.json").write_text(
        json.dumps(RESUMEN, ensure_ascii=False, indent=1), encoding="utf-8")


@pytest.fixture(scope="module")
def url():
    class Silencioso(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    manejador = functools.partial(Silencioso, directory=str(RAIZ))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), manejador) as servidor:
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{servidor.server_port}/index.html"
        servidor.shutdown()


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as playwright:
        navegador = playwright.chromium.launch(channel="chrome")
        RESUMEN["notas"]["chrome"] = navegador.version
        yield navegador
        navegador.close()


class Pagina:
    """Una pestaña con la página, y el registro de su red y su consola."""

    def __init__(self, chrome, url, esperar="listo", idioma="es", **contexto):
        self.contexto = chrome.new_context(
            viewport=contexto.pop("viewport", {"width": 1366, "height": 850}), **contexto)
        self.red, self.consola = [], []
        self.contexto.on("request", lambda r: self.red.append((r.url, r.post_data or "")))
        self.p = self.contexto.new_page()
        self.p.on("console", lambda m: self.consola.append(f"{m.type}: {m.text}"))
        self.p.on("pageerror", lambda e: self.consola.append(f"pageerror: {e}"))
        inicio = time.monotonic()
        self.p.goto(url)
        if idioma == "es" and url != "about:blank":
            self.p.click("#idioma")
        if esperar:
            self.p.wait_for_selector(f"html[data-motor={esperar}]", timeout=180_000)
        self.segundos = round(time.monotonic() - inicio, 1)

    def tabla(self, contenido, nombre="prueba.csv"):
        if isinstance(contenido, str):
            contenido = contenido.encode("utf-8")
        self.p.locator("#archivo").set_input_files(
            {"name": nombre, "mimeType": "text/csv", "buffer": contenido})
        self._quieto()

    def ejemplo(self, tabla):
        self.p.click(f"[data-ejemplo={tabla}]")
        self._quieto()

    def _quieto(self):
        self.p.wait_for_selector("#graficar:not([disabled]), #error:not([hidden])",
                                 timeout=60_000)

    def graficar(self):
        self.p.click("#graficar")
        self.p.wait_for_selector("#cancelar", state="hidden", timeout=120_000)
        if self.p.locator("#error").is_visible():
            return None
        return self.p.inner_text("#conteo")

    def error(self):
        assert self.p.locator("#error").is_visible(), self.p.inner_text("#estado")
        return self.p.locator("#error").inner_text()

    def descargar(self, formato, destino=None):
        with self.p.expect_download() as espera:
            self.p.click(f"#bajar-{formato}")
        ruta = espera.value.path()
        contenido = ruta.read_bytes()
        if destino is not None:
            (destino / espera.value.suggested_filename).write_bytes(contenido)
        return espera.value.suggested_filename, contenido


@pytest.fixture(scope="module")
def pagina(chrome, url):
    abierta = Pagina(chrome, url)
    RESUMEN["notas"]["segundos_hasta_listo_http"] = abierta.segundos
    yield abierta
    abierta.contexto.close()


def ejecutar_script(codigo, tabla, carpeta):
    """Ejecuta el código de la página en un Python normal. Devuelve su SVG."""
    (carpeta / tabla).write_bytes((FUENTES / tabla).read_bytes())
    (carpeta / "g.py").write_text(codigo, encoding="utf-8")
    proceso = subprocess.run([sys.executable, "g.py"], cwd=carpeta, capture_output=True,
                             text=True, env={**os.environ, "MPLBACKEND": "Agg"})
    assert proceso.returncode == 0, proceso.stderr
    svg, = carpeta.glob("*.svg")
    return ET.parse(svg).getroot()


def pixeles_de_grupos(png, translucido=False):
    """Píxeles con el color de un grupo. Los polígonos de Stiff son semitransparentes."""
    imagen = Image.open(io.BytesIO(png))
    objetivo = {tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in COLORES}
    colores = imagen.convert("RGB").getcolors(maxcolors=2 ** 24)
    if translucido:
        return sum(n for n, color in colores if max(color) - min(color) > 40), imagen
    return sum(n for n, color in colores if color in objetivo), imagen


# --- Todos los diagramas ----------------------------------------------------

@pytest.mark.parametrize("nombre,args", list(variantes()))
def test_diagrama_completo(nombre, args, pagina, carpeta, tmp_path):
    diagrama = DIAGRAMAS[nombre]
    tabla = "aguas" if "waters" in ejemplo(diagrama) else "rocas"
    if not pagina.p.locator("#resumen").is_visible() or (
            tabla not in pagina.p.inner_text("#resumen")):
        pagina.ejemplo(tabla)
    pagina.p.select_option("#diagrama", nombre)
    for argumento, valor in args.items():
        pagina.p.select_option(f"#arg-{argumento}", valor)
    if "iron" in diagrama["opciones"]:
        pagina.p.select_option("#op-iron", "medido")
    inicio = time.monotonic()
    conteo = pagina.graficar()
    demora = round(time.monotonic() - inicio, 2)
    assert conteo is not None, pagina.p.locator("#error").inner_text()
    leidas, dibujadas = map(int, re.match(r"(\d+) filas leídas; (\d+) muestras", conteo).groups())
    assert leidas == {"rocas": 26, "aguas": 14}[tabla]
    assert dibujadas > 0

    archivo_svg, svg = pagina.descargar("svg", carpeta)
    raiz = ET.fromstring(svg)
    assert raiz.tag == f"{SVG}svg"
    assert any(True for _ in raiz.iter(f"{SVG}text")), "el SVG no tiene texto"
    dibujos = sum(len(posiciones) for posiciones in simbolos(raiz).values())
    assert dibujos >= dibujadas, "el SVG no tiene un símbolo por muestra"
    comprobar_clave(raiz, nombre)
    assert archivo_svg[:-4] in svg.decode(), "el título interno no es el del archivo"

    archivo_png, png = pagina.descargar("png", carpeta)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    pintados, imagen = pixeles_de_grupos(png, nombre == "stiff")
    assert pintados > 200, "el PNG no tiene muestras"
    assert min(imagen.size) > 900 and round(imagen.info["dpi"][0]) == 300
    # La figura completa cabe: el borde de la imagen es blanco en los cuatro lados
    gris = imagen.convert("L")
    ancho, alto = gris.size
    for borde in ((0, 0, ancho, 4), (0, alto - 4, ancho, alto), (0, 0, 4, alto),
                  (ancho - 4, 0, ancho, alto)):
        assert gris.crop(borde).getextrema()[0] == 255, "algo toca el borde de la figura"
    assert archivo_svg[:-4] == archivo_png[:-4] and nombre in archivo_png
    assert archivo_png[:-4] in imagen.info["Title"]
    codigo = pagina.p.inner_text("#codigo")
    assert f"gc.{nombre}(" in codigo
    assert "geochem==0.9.2" in codigo
    # La descarga del navegador y el script tienen el mismo contenido (ver figuras.py)
    residuo = comparar(ejecutar_script(codigo, ejemplo(diagrama), tmp_path), raiz)
    RESUMEN["figuras"].append({
        "diagrama": nombre, "args": args, "archivo": archivo_png[:-4], "leidas": leidas,
        "dibujadas": dibujadas, "simbolos_svg": dibujos, "residuo_pt": round(residuo, 3), "px": imagen.size,
        "segundos": demora, "avisos": pagina.p.locator("#avisos li").all_inner_texts()})


def test_se_recorrieron_los_35():
    assert {figura["diagrama"] for figura in RESUMEN["figuras"]} == set(DIAGRAMAS)
    assert set(CLAVES) == set(DIAGRAMAS)


def test_el_comparador_distingue_diagramas(carpeta):
    """Un AFM con el nombre de un TAS no pasa: ni por la clave ni por las posiciones."""
    afm = ET.parse(carpeta / "synthetic_example_rocks_AFM.svg").getroot()
    tas = ET.parse(carpeta / "synthetic_example_rocks_TAS.svg").getroot()
    comprobar_clave(afm, "AFM")
    for diagrama in set(DIAGRAMAS) - {"AFM"}:
        with pytest.raises(AssertionError):
            comprobar_clave(afm, diagrama)
    with pytest.raises(AssertionError):
        comparar(afm, tas)
    # Correr todas las muestras lo mismo, sin mover los ejes, también se detecta
    corrida = ET.parse(carpeta / "synthetic_example_rocks_TAS.svg").getroot()
    for marca in corrida.iter(f"{SVG}use"):
        if any(f"fill: {color}" in marca.get("style", "") for color in COLORES):
            marca.set("x", str(float(marca.get("x")) + 3))
    with pytest.raises(AssertionError, match="posiciones"):
        comparar(tas, corrida)
    # Mover una sola muestra 2 puntos también se detecta
    movida = ET.parse(carpeta / "synthetic_example_rocks_TAS.svg").getroot()
    marca = [n for n in movida.iter(f"{SVG}use") if "fill: #1f77b4" in n.get("style", "")][3]
    marca.set("x", str(float(marca.get("x")) + 2))
    with pytest.raises(AssertionError, match="posiciones"):
        comparar(tas, movida)


# --- Tablas de estudiantes --------------------------------------------------

def test_csv_vacio(pagina):
    pagina.tabla(b"")
    assert "vacío" in pagina.error()
    assert pagina.p.locator("#graficar").is_disabled()


def test_faltan_columnas(pagina):
    pagina.tabla("Muestra,SiO2,K2O\nA,50,1\nB,60,2\n")
    pagina.p.select_option("#diagrama", "TAS")
    assert "faltan columnas" in pagina.p.locator("#diagrama option:checked").inner_text()
    assert pagina.graficar() is None
    assert "Faltan columnas para este diagrama: Na2O" in pagina.error()
    pagina.p.select_option("#diagrama", "K2O_SiO2")
    assert "2 muestras graficadas" in pagina.graficar()
    assert "sin normalizar" in pagina.p.inner_text("#avisos")


def test_punto_y_coma_con_coma_decimal(pagina, carpeta):
    pagina.tabla("Muestra;Volcán;La;Yb;Sr;Y\nA;Ñuble;12,5;2,1;400,5;18,2\n"
                 "B;Láscar;<0,5;1,9;600,1;12,4\n".encode("latin-1"), "europeo.csv")
    resumen = pagina.p.inner_text("#resumen")
    assert "punto y coma" in resumen and "decimal: coma" in resumen and "Latin-1" in resumen
    assert "Ñuble" in pagina.p.text_content("#vista")
    pagina.p.select_option("#diagrama", "la_yb")
    pagina.p.select_option("#grupo", "Volcán")
    assert "2 muestras graficadas" in pagina.graficar()
    # Con el decimal equivocado avisa, y no inventa números
    pagina.p.select_option("#decimal", ".")
    pagina.p.wait_for_selector("#avisos-lectura li.aviso")
    assert "números con coma" in pagina.p.inner_text("#avisos-lectura")
    pagina.p.wait_for_selector("#graficar:not([disabled])")
    assert "0 muestras graficadas" in pagina.graficar()
    assert "No se dibujó ninguna muestra" in pagina.p.inner_text("#avisos")


def test_variantes_solas_y_hierro_total_explicado(pagina, carpeta):
    pagina.tabla("Muestra,sio2,Fe2O3T,MgO (wt%),Au,Yb\nA,50,10,8,12000,2\nB,60,6,3,20000,1.5\n")
    pagina.p.select_option("#diagrama", "miyashiro")
    cabecera = pagina.p.inner_text("#columnas-cabecera")
    assert "2 renombradas" in cabecera and "1 por corregir" in cabecera
    # La rueda incluye Au entre los elementos; solo Muestra queda sin reconocer.
    assert "faltan: FeOT / FeO / Fe2O3" in cabecera and "1 no reconocidas" in cabecera
    assert "4 reconocidas" in cabecera and "Au" in CATALOGO["componentes"]["elementos"]
    decisiones = pagina.p.inner_text("#decisiones")
    assert "Faltan para este diagrama: FeOT / FeO / Fe2O3" in decisiones
    assert "«Fe2O3T» parece hierro total" in decisiones and "agrega una columna FeOT" in decisiones
    assert pagina.p.locator("#decisiones button").count() == 0
    pagina.p.screenshot(path=carpeta / "captura_decision.png", full_page=True)
    assert pagina.graficar() is None and "Faltan columnas" in pagina.error()
    # Con el archivo corregido como se explica, funciona y avisa del supuesto
    pagina.tabla("Muestra,sio2,Fe2O3,MgO (wt%)\nA,50,10,8\nB,60,6,3\n")
    pagina.p.select_option("#diagrama", "miyashiro")
    assert "2 muestras graficadas" in pagina.graficar()
    avisos = pagina.p.inner_text("#avisos")
    assert "un solo óxido de hierro: 2" in avisos and "sio2 → SiO2" in avisos


def test_cambios_marcan_la_figura_como_antigua(pagina):
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "TAS")
    pagina.graficar()
    assert not pagina.p.locator("#antigua").is_visible()
    pagina.p.select_option("#op-esquema_tas", "cox_volcanic")
    assert pagina.p.locator("#antigua").is_visible()
    pagina.graficar()
    assert not pagina.p.locator("#antigua").is_visible()
    assert "'scheme': 'cox_volcanic'" in pagina.p.inner_text("#codigo")


def test_formato_y_titulo(pagina):
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "scatter")
    pagina.p.locator("#opciones-formato").evaluate("n => { n.parentElement.open = true; }")
    pagina.p.fill("#op-title", "Título de prueba <b>")
    pagina.p.fill("#op-ms", "9")
    assert pagina.graficar()
    raiz = ET.fromstring(pagina.descargar("svg")[1])
    assert "Título de prueba <b>" in ["".join(t.itertext()).strip() for t in raiz.iter(f"{SVG}text")]
    pagina.p.fill("#op-ms", "500")
    assert pagina.graficar() is None and "entre 1 y 20" in pagina.error()


def test_excel(pagina, tmp_path):
    from openpyxl import Workbook
    libro = Workbook()
    libro.active.title = "Portada"
    hoja = libro.create_sheet("Datos")
    for fila in csv.reader((FUENTES / "synthetic_example_waters.csv").open(encoding="utf-8")):
        hoja.append([float(x) if re.fullmatch(r"[\d.]+", x) else x for x in fila])
    libro.active["A1"] = "nota"
    libro.active["A2"] = "portada sin datos"
    libro.save(tmp_path / "a.xlsx")
    pagina.tabla((tmp_path / "a.xlsx").read_bytes(), "aguas.xlsx")
    pagina.p.select_option("#hoja", "Datos")
    pagina.p.wait_for_selector("#resumen:has-text('14 filas')")
    assert pagina.p.input_value("#diagrama") == "piper"
    assert "14 muestras graficadas" in pagina.graficar()
    assert "Balance iónico: muestras con error superior al 5 %: 1" in pagina.p.inner_text("#avisos")
    assert 'pd.read_excel' in pagina.p.inner_text("#codigo")


def test_celdas_maliciosas_son_texto(pagina):
    malo = "<img src=x onerror=document.title='HACKEADO'>"
    pagina.tabla(f'"{malo}",SiO2,Na2O,K2O\n"{malo}",50,3,1\nb,60,4,2\n', f"{'x' * 5}<b>.csv")
    pagina.p.select_option("#diagrama", "TAS")
    pagina.p.select_option("#grupo", malo)
    assert "2 muestras graficadas" in pagina.graficar()
    assert "HACKEADO" not in pagina.p.title()
    assert pagina.p.locator("main img").count() == 1
    assert malo in pagina.p.inner_text("#codigo").replace("\\'", "'")


# --- Regresiones de la revisión ---------------------------------------------

def test_descarga_no_mezcla_figuras(pagina):
    """Graficar y descargar en la misma tarea: antes, un AFM salía llamado TAS."""
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "TAS")
    assert pagina.graficar()
    descargas = []
    pagina.p.on("download", lambda descarga: descargas.append(descarga))
    pagina.p.evaluate("""() => { const d = document.getElementById('diagrama');
        d.value = 'AFM'; d.dispatchEvent(new Event('change'));
        document.getElementById('graficar').click(); document.getElementById('bajar-svg').click(); }""")
    pagina.p.wait_for_selector("#graficar:not([disabled])")
    pagina.p.wait_for_timeout(1000)
    for descarga in descargas:
        raiz = ET.parse(descarga.path()).getroot()
        comprobar_clave(raiz, "TAS" if "TAS" in descarga.suggested_filename else "AFM")
    nombre, svg = pagina.descargar("svg")
    assert "AFM" in nombre
    comprobar_clave(ET.fromstring(svg), "AFM")


def test_una_seleccion_antigua_no_reemplaza_la_tabla(pagina):
    pagina.p.evaluate("""() => { const f = File.prototype.arrayBuffer; window.original = f;
        File.prototype.arrayBuffer = function () {
          return new Promise(r => setTimeout(r, 600)).then(() => f.call(this)); }; }""")
    try:
        pagina.p.locator("#archivo").set_input_files(
            {"name": "primero.csv", "mimeType": "text/csv", "buffer": b"SiO2,K2O\n50,1\n"})
        pagina.p.click("[data-ejemplo=aguas]")
        pagina.p.wait_for_selector("#resumen:has-text('14 filas')")
        pagina.p.wait_for_timeout(1200)
        assert "14 filas" in pagina.p.inner_text("#resumen")
        assert "primero" not in pagina.p.inner_text("#resumen")
        assert pagina.p.locator("#graficar").is_enabled()
    finally:
        pagina.p.evaluate("() => { File.prototype.arrayBuffer = window.original; }")


@pytest.mark.parametrize("demora", [0, 450])
def test_un_archivo_no_valido_no_deja_otra_tabla(demora, pagina):
    """Con demora: el primer archivo termina de leerse después de elegir el no válido."""
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "TAS")
    assert pagina.graficar()
    pagina.p.evaluate("""(ms) => { const f = File.prototype.arrayBuffer; window.original = f;
        File.prototype.arrayBuffer = function () {
          return new Promise(r => setTimeout(r, ms)).then(() => f.call(this)); }; }""", demora)
    try:
        if demora:
            pagina.p.locator("#archivo").set_input_files(
                {"name": "lento.csv", "mimeType": "text/csv", "buffer": b"SiO2,K2O\n50,1\n"})
        pagina.p.locator("#archivo").set_input_files(
            {"name": "malo.xyz", "mimeType": "text/plain", "buffer": b"x"})
        pagina.p.wait_for_timeout(demora * 2 + 300)
        assert "Formato no admitido" in pagina.error()
        for boton in ("#graficar", "#bajar-svg", "#lectura", "#salida"):
            assert not (pagina.p.locator(boton).is_visible() and pagina.p.locator(boton).is_enabled())
    finally:
        pagina.p.evaluate("() => { File.prototype.arrayBuffer = window.original; }")


def test_columnas_en_competencia_se_muestran(pagina):
    pagina.tabla("SiO2,Na2O,K2O,K2O,k2o\n50,3,1,8,9\n")
    pagina.p.select_option("#diagrama", "TAS")
    decisiones = pagina.p.inner_text("#decisiones")
    assert all(f"«{c}» es una de varias" in decisiones for c in ("K2O #3", "K2O #4", "k2o"))
    assert pagina.graficar() is None and "Faltan columnas" in pagina.error()


@pytest.mark.parametrize("diagrama", ["harker", "scatter", "ternary"])
def test_no_quedan_ejes_invisibles(diagrama, pagina):
    pagina.tabla("SiO2,MgO,FeO,Fe2O3\n50,8,5,5\n60,5,4,6\n")
    pagina.p.select_option("#diagrama", diagrama)
    if diagrama == "scatter":  # otra prueba deja aquí un tamaño no válido
        pagina.p.evaluate("document.querySelector('#op-ms').closest('details').open = true")
        pagina.p.fill("#op-ms", "6")
    if diagrama == "harker":
        for etiqueta in ("MgO", "FeO"):
            pagina.p.get_by_label(etiqueta, exact=True).click()
        assert pagina.p.is_checked("#argumentos input >> nth=-1")  # FeOT (calculado)
    else:
        ejes = {"scatter": ("#arg-x_col", "#arg-y_col"),
                "ternary": ("#arg-columns-0", "#arg-columns-1", "#arg-columns-2")}[diagrama]
        for eje, valor in zip(ejes, ("col:SiO2", "calc:FeOT", "col:MgO")):
            pagina.p.select_option(eje, valor)
    pagina.p.click("#paso-feot")
    assert "FeOT (calculado)" not in pagina.p.inner_text("#argumentos")
    if diagrama == "harker":
        assert pagina.p.locator("#argumentos input:checked").count() == 1
    else:
        # Lo que muestran los controles es lo que se envía
        elegido = pagina.p.input_value(ejes[1])
        assert elegido != "calc:FeOT"
        pagina.p.select_option(ejes[1], "col:FeO")
    conteo = pagina.graficar()
    assert conteo, pagina.error()
    assert "2 muestras graficadas" in conteo
    pagina.p.click("#paso-feot")


def test_harker_ofrece_mg_calculado(pagina):
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "harker")
    pagina.p.select_option("#arg-x_col", "calc:Mg#")
    assert "26 muestras graficadas" in pagina.graficar()
    assert "x_col='Mg#'" in pagina.p.inner_text("#codigo")
    pagina.p.select_option("#diagrama", "scatter")
    assert pagina.p.locator("#arg-x_col option[value='calc:Mg#']").count() == 0


def test_caracter_nulo(pagina):
    pagina.tabla(b"SiO2,Na2O,K2O\n50,3,1\x009\n")
    assert "carácter nulo en la línea 2, posición 7" in pagina.error()


def test_hoja_vacia_deja_elegir_otra(pagina):
    from openpyxl import Workbook
    libro = Workbook()
    libro.active.title = "Vacía"
    for fila in (["SiO2", "MgO"], [50, 8], [55, 6]):
        (libro["Datos"] if "Datos" in libro.sheetnames else libro.create_sheet("Datos")).append(fila)
    destino = io.BytesIO()
    libro.save(destino)
    pagina.tabla(destino.getvalue(), "a.xlsx")
    assert "Vacía" in pagina.error()
    pagina.p.select_option("#hoja", "Datos")
    pagina.p.wait_for_selector("#resumen:has-text('2 filas')")
    assert not pagina.p.locator("#error").is_visible()


def test_trazas_de_aguas_en_ppb(pagina):
    pagina.tabla("M,Cl,Li (ppb),B (ppb)\na,1000,10,50\n")
    pagina.p.select_option("#diagrama", "cl_li_b")
    pagina.p.select_option("#op-trace_units", "mg/L")
    assert "Elige µg/L en «Unidades de Li y B»" in pagina.p.inner_text("#decisiones")
    assert pagina.graficar() is None
    pagina.p.select_option("#op-trace_units", "ug/L")
    assert pagina.p.inner_text("#decisiones") == ""
    filas = pagina.p.locator("#columnas tbody tr").all_text_contents()
    assert "LiLi (ppb)µg/L10 – 100" in filas and "BB (ppb)µg/L50 – 500" in filas
    assert "1 muestras graficadas" in pagina.graficar()
    # Al volver a mg/L no queda nada aceptado
    pagina.p.select_option("#op-trace_units", "mg/L")
    assert pagina.graficar() is None and "Faltan columnas" in pagina.error()


def test_oxido_mayor_que_100_se_avisa(pagina):
    pagina.tabla("SiO2,Na2O,K2O\n500000,3,2\n")
    pagina.p.select_option("#diagrama", "TAS")
    assert "SiO2 llega a 500.000: no puede ser wt%" in pagina.p.inner_text("#decisiones")


@pytest.mark.parametrize("nombre", ["constructor", "__proto__", "toString"])
def test_elementos_con_nombres_de_objeto(nombre, pagina):
    errores = len(pagina.consola)
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "spider")
    pagina.p.fill("#arg-elements", f"La, {nombre}, Yb")
    pagina.p.locator("#arg-elements").blur()
    assert pagina.graficar() is None
    assert f"Elementos sin valor de normalización en Sun y McDonough (1989): {nombre}" in pagina.error()
    assert pagina.consola[errores:] == []
    pagina.p.select_option("#lista-elementos", "ree")
    assert pagina.graficar()


# --- Idioma, preprocesamiento y columnas -------------------------------------

def textos_visibles(p):
    """Todo el texto de la página y sus etiquetas accesibles, también lo plegado."""
    return p.evaluate("""() => { const quitar = '#original,#codigo,#vista,#referencias,script,style,noscript';
        const copia = document.body.cloneNode(true); copia.querySelectorAll(quitar).forEach(n => n.remove());
        return [...copia.querySelectorAll('*')].flatMap(n => [...n.childNodes].filter(c => c.nodeType === 3)
            .map(c => c.data.trim()).concat(n.getAttribute('aria-label') || '', n.label || '', n.placeholder || '')).filter(Boolean); }""")


def test_ingles_por_defecto_y_cambio_sin_perder_nada(chrome, url, carpeta):
    pagina = Pagina(chrome, url, idioma=None)
    p = pagina.p
    assert p.get_attribute("html", "lang") == "en"
    assert p.inner_text("#graficar") == "Plot" and p.inner_text("#idioma") == "Español"
    pagina.tabla((FUENTES / "synthetic_example_rocks.csv").read_bytes(), "rocks.csv")
    p.select_option("#diagrama", "TAS")
    p.select_option("#op-esquema_tas", "cox_volcanic")
    p.select_option("#grupo", "Suite")
    p.click("#paso-closure")
    assert pagina.graficar() == "26 rows read; 26 samples plotted."
    assert "Major elements have not been normalized" in p.inner_text("#avisos")
    assert "# 1. Read the table" in p.inner_text("#codigo")
    imagen, red = p.get_attribute("#imagen", "src"), len(pagina.red)
    p.screenshot(path=carpeta / "captura_en.png", full_page=True)
    p.click("#idioma")
    assert p.get_attribute("html", "lang") == "es" and p.inner_text("#idioma") == "English"
    assert p.inner_text("#conteo") == "26 filas leídas; 26 muestras graficadas."
    assert "no se normalizaron a 100 wt%" in p.inner_text("#avisos")
    assert "# 1. Leer la tabla" in p.inner_text("#codigo")
    # Nada se perdió, no se recargó y la figura no quedó marcada como antigua
    assert p.get_attribute("#imagen", "src") == imagen and len(pagina.red) == red
    assert p.input_value("#op-esquema_tas") == "cox_volcanic"
    assert p.input_value("#grupo") == "Suite" and not p.is_checked("#paso-closure")
    assert not p.locator("#antigua").is_visible()
    p.reload()
    assert p.get_attribute("html", "lang") == "es"
    p.click("#idioma")
    p.reload()
    assert p.get_attribute("html", "lang") == "en"
    pagina.contexto.close()


def test_sin_tabla_todo_cambia_de_idioma(chrome, url):
    pagina = Pagina(chrome, url)
    assert pagina.p.inner_text("#grupo") == "Sin grupos"
    pagina.contexto.close()


@pytest.mark.parametrize("nombre", ["TAS", "barker", "spider", "harker", "stiff", "na_k_mg"])
def test_no_quedan_textos_del_otro_idioma(nombre, chrome, url):
    """Con el mismo estado, ningún texto propio de un idioma aparece en el otro."""
    pagina = Pagina(chrome, url, idioma=None)
    pagina.ejemplo("aguas" if nombre in ("stiff", "na_k_mg") else "rocas")
    pagina.p.select_option("#diagrama", nombre)
    if nombre == "barker":
        assert pagina.graficar() is None
        pagina.p.select_option("#op-iron", "razon")
    assert pagina.graficar()
    en = textos_visibles(pagina.p)
    assert not [x for x in en if re.search(r"[áéíóúñ¿¡]", x) and "Español" not in x
                and "español" not in x]
    pagina.p.click("#idioma")
    es = textos_visibles(pagina.p)
    ingles = r"\\b(the|with|of|and|samples|rows|choose|values|column)\\b".replace("\\\\", "\\")
    assert not [x for x in es if re.search(ingles, x, re.I) and "English" not in x]
    pagina.p.click("#idioma")
    assert textos_visibles(pagina.p) == en
    pagina.contexto.close()


def test_seccion_de_columnas_plegada_y_opcional(pagina, tmp_path):
    pagina.ejemplo("rocas")
    assert not pagina.p.evaluate("document.getElementById('caja-columnas').open")
    pagina.p.select_option("#diagrama", "TAS")
    assert pagina.graficar()
    assert "reconocidas" in pagina.p.inner_text("#columnas-cabecera")
    pagina.p.click("#columnas-cabecera")
    contenido = pagina.p.inner_text("#columnas")
    oxidos = CATALOGO["componentes"]["oxidos"]
    assert {"SiO2", "TiO2", "Al2O3"} <= set(oxidos)
    assert "Óxidos mayores, en wt%: " + ", ".join(oxidos) in contenido and "pH" in contenido
    for tabla, clave in (("rocas", "FeOT"), ("aguas", "HCO3")):
        with pagina.p.expect_download() as espera:
            pagina.p.click(f"#plantilla-{tabla}")
        encabezado = espera.value.path().read_text().strip().split(",")
        assert encabezado[:2] == ["Sample", "Group"] and clave in encabezado
        assert len(set(encabezado)) == len(encabezado)
    pagina.p.click("#columnas-cabecera")


def test_filas_excluidas_y_grupos_de_la_rueda(pagina):
    pagina.tabla("G,SiO2,Na2O,K2O\n_A,50,3,1\n,,,\nB,51,3,\n,52,4,2\n")
    p = pagina.p
    p.select_option("#diagrama", "TAS")
    p.select_option("#op-esquema_tas", "lemaitre")
    p.select_option("#grupo", "G")
    assert "2 muestras graficadas" in pagina.graficar()
    assert "Others" in p.inner_text("#avisos")
    p.click("#avisos summary")
    assert p.inner_text("#avisos details").strip().endswith("3")
    assert "Le Maitre" in p.inner_text("#referencias") and "Cox" not in p.inner_text("#referencias")


def test_casillas_de_preprocesamiento(pagina):
    pagina.tabla("G, SiO2,na2o,K2O,FeO,Fe2O3,MgO\na,50,3,<1,8,2,7\nb,55,3,1,7,2,5\n")
    pagina.p.select_option("#diagrama", "miyashiro")
    pasos = ["espacios", "nombres", "numeros", "feot"]
    assert all(pagina.p.is_checked(f"#paso-{paso}") for paso in [*pasos, "closure"])
    assert "2 muestras graficadas" in pagina.graficar()
    pagina.p.click("#paso-feot")
    assert "necesita FeOT. Activa «Calcular FeOT»" in pagina.p.inner_text("#decisiones")
    assert pagina.graficar() is None and "está desactivado" in pagina.error()
    pagina.p.click("#paso-feot")
    pagina.p.click("#paso-espacios")
    assert "Faltan para este diagrama: SiO2" in pagina.p.inner_text("#decisiones")
    pagina.p.click("#paso-espacios")
    pagina.p.select_option("#diagrama", "TAS")
    pagina.p.click("#paso-nombres")
    assert "pero el reconocimiento de variantes está desactivado" in pagina.p.inner_text("#decisiones")
    pagina.p.click("#paso-nombres")
    pagina.p.click("#paso-closure")
    assert pagina.graficar() and "'closure': False" in pagina.p.inner_text("#codigo")
    # El estado inicial es el de cada diagrama
    pagina.p.select_option("#diagrama", "R1R2")
    assert not pagina.p.is_checked("#paso-closure") and pagina.p.is_enabled("#paso-closure")
    pagina.p.select_option("#diagrama", "AFM")
    assert pagina.p.is_disabled("#paso-closure")
    pagina.p.select_option("#diagrama", "piper")
    assert pagina.p.locator("#pasos input").count() == 2
    assert "geochem siempre hace esto" in pagina.p.inner_text("#pasos")
    pagina.p.select_option("#diagrama", "TAS")


# --- Interfaz ---------------------------------------------------------------

def test_controles_con_nombre_accesible(pagina):
    for tabla, nombre in (("rocas", "barker"), ("rocas", "harker"), ("rocas", "spider"),
                          ("aguas", "stiff")):
        pagina.ejemplo(tabla)
        pagina.p.select_option("#diagrama", nombre)
        sin_nombre = pagina.p.evaluate("""() => [...document.querySelectorAll('input,select,textarea,button')]
            .filter(n => !(n.labels?.length || n.getAttribute('aria-label') || n.textContent.trim()
                    && n.tagName === 'BUTTON')).map(n => n.outerHTML.slice(0, 90))""")
        assert sin_nombre == []
        ids = pagina.p.evaluate("[...document.querySelectorAll('[id]')].map(n => n.id)")
        assert len(ids) == len(set(ids))


def test_solo_con_teclado(pagina):
    pagina.p.focus("[data-ejemplo=rocas]")
    pagina.p.keyboard.press("Enter")
    pagina._quieto()
    pagina.p.focus("#diagrama")
    pagina.p.select_option("#diagrama", "AFM")
    assert pagina.p.evaluate("document.activeElement.id") == "diagrama"
    pagina.p.focus("#op-irvine")
    pagina.p.keyboard.press("Space")
    assert pagina.p.evaluate("document.activeElement.id") == "op-irvine"
    pagina.p.focus("#graficar")
    pagina.p.keyboard.press("Enter")
    pagina.p.wait_for_selector("#salida:not([hidden])")
    assert "'I&B71': False" in pagina.p.inner_text("#codigo")


def test_la_interfaz_no_se_congela(pagina):
    """Python trabaja en el worker: el hilo de la página sigue respondiendo."""
    filas = "\n".join(f"{45 + i % 300 / 10},{2 + i % 7},{i % 5}" for i in range(20000))
    pagina.tabla(f"SiO2,Na2O,K2O\n{filas}\n")
    pagina.p.select_option("#diagrama", "TAS")
    pagina.p.evaluate("""() => { const w = window; w.pausa = 0; let t = performance.now();
        w.reloj = setInterval(() => { const a = performance.now(); w.pausa = Math.max(w.pausa, a - t); t = a; }, 20); }""")
    inicio = time.monotonic()
    assert "20000 muestras graficadas" in pagina.graficar()
    pausa = pagina.p.evaluate("() => { clearInterval(window.reloj); return window.pausa; }")
    RESUMEN["notas"]["tabla_20000_filas"] = {"segundos": round(time.monotonic() - inicio, 1),
                                             "pausa_maxima_ms": round(pausa)}
    assert pausa < 1000


def test_cancelar_reinicia_python(pagina):
    pagina.ejemplo("rocas")
    pagina.p.select_option("#diagrama", "stiff")
    pagina.p.select_option("#diagrama", "harker")
    pagina.p.evaluate("""() => { document.getElementById('graficar').click();
        document.getElementById('cancelar').click(); }""")
    pagina.p.wait_for_selector("html[data-motor=listo]", timeout=180_000)
    pagina._quieto()
    assert "26 muestras graficadas" in pagina.graficar()


def test_cancelar_la_lectura(pagina):
    pagina.p.evaluate("""() => { document.querySelector('[data-ejemplo=aguas]').click();
        document.getElementById('cancelar').click(); }""")
    assert "Lectura cancelada" in pagina.p.inner_text("#estado")
    pagina.p.wait_for_selector("html[data-motor=listo]", timeout=180_000)
    assert pagina.p.locator("#graficar").is_disabled()
    pagina.ejemplo("rocas")
    assert pagina.graficar()


@pytest.mark.parametrize("ancho,alto,nombre", [(1366, 768, "notebook"), (390, 844, "movil")])
def test_capturas_y_ancho(ancho, alto, nombre, chrome, url, carpeta):
    pagina = Pagina(chrome, url, viewport={"width": ancho, "height": alto})
    for tabla, diagrama in (("rocas", "barker"), ("aguas", "piper"), ("rocas", "harker"),
                            ("rocas", "spider"), ("rocas", "ternary")):
        pagina.ejemplo(tabla)
        pagina.p.select_option("#diagrama", diagrama)
        if diagrama == "barker":
            pagina.p.select_option("#op-iron", "razon")
        assert pagina.graficar()
        assert pagina.p.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
        pagina.p.screenshot(path=carpeta / f"captura_{nombre}_{diagrama}.png", full_page=True)
    pagina.contexto.close()


# --- Red y privacidad -------------------------------------------------------

def test_los_datos_no_salen_del_navegador(chrome, url):
    pagina = Pagina(chrome, url)
    anfitriones = {re.match(r"\w+://([^/:]+)", u).group(1) for u, _ in pagina.red
                   if u.startswith("http")}
    # Los pedidos del worker se registran: si no, esta prueba no serviría
    assert anfitriones == {"127.0.0.1", "cdn.jsdelivr.net", "pypi.org", "files.pythonhosted.org"}
    RESUMEN["notas"]["anfitriones"] = sorted(anfitriones)
    antes = len(pagina.red)
    tabla = (FUENTES / "synthetic_example_rocks.csv").read_text(encoding="utf-8")
    pagina.tabla(tabla.replace("SYN-B01", CENTINELA).replace("Basalts", CENTINELA), f"{CENTINELA}.csv")
    for diagrama in ("TAS", "spider", "harker"):
        pagina.p.select_option("#diagrama", diagrama)
        assert pagina.graficar()
        pagina.descargar("svg")
        pagina.descargar("png")
    nuevos = [u for u, _ in pagina.red[antes:] if u.startswith("http")]
    RESUMEN["notas"]["peticiones_http_tras_cargar_datos"] = nuevos
    assert nuevos == []
    assert not any(CENTINELA in u + cuerpo for u, cuerpo in pagina.red if not u.startswith("blob:"))
    assert pagina.contexto.cookies() == []
    guardado = pagina.p.evaluate("JSON.stringify([{...localStorage}, {...sessionStorage}])")
    assert json.loads(guardado) == [{"geochem-web.lang": "es"}, {}]
    pagina.contexto.close()


def test_la_csp_cierra_el_egreso(pagina):
    # El evento distingue un bloqueo de la CSP de uno de CORS o de una red caída
    intento = """u => new Promise(fin => {
        addEventListener('securitypolicyviolation', e => fin(e.effectiveDirective), {once: true});
        fetch(u).then(() => fin('salió'), () => setTimeout(() => fin('otro bloqueo'), 500)); })"""
    for destino in ("https://example.com/", "https://cdn.jsdelivr.net/npm/lodash/package.json"):
        assert pagina.p.evaluate(intento, destino) == "connect-src"
        assert pagina.p.workers[0].evaluate(intento, destino) == "connect-src"


def test_sin_errores_en_consola(pagina):
    ajenos = [m for m in pagina.consola if "Content Security Policy" not in m
              and "violates the document" not in m and "Fetch API cannot load" not in m]
    assert ajenos == []


@pytest.mark.parametrize("bloqueo", ["https://cdn.jsdelivr.net/**", "https://pypi.org/**",
                                     "https://files.pythonhosted.org/**"])
def test_falla_de_descarga_y_reintento(bloqueo, chrome, url, carpeta):
    pagina = Pagina(chrome, url, esperar=None)
    pagina.contexto.close()
    pagina.contexto = chrome.new_context(viewport={"width": 1366, "height": 850})
    pagina.contexto.route(bloqueo, lambda ruta: ruta.abort())
    pagina.p = pagina.contexto.new_page()
    pagina.p.goto(url)
    pagina.p.click("#idioma")
    pagina.p.wait_for_selector("html[data-motor=error]", timeout=120_000)
    texto = pagina.p.inner_text("#motor-texto")
    assert "No se pudo descargar Python o geochem" in texto
    pagina.p.screenshot(path=carpeta / f"captura_falla_{re.sub(r'[^a-z]+', '', bloqueo[8:24])}.png")
    pagina.p.click("[data-ejemplo=rocas]")
    pagina.contexto.unroute(bloqueo)
    pagina.p.click("#motor-reintentar")
    pagina.p.wait_for_selector("html[data-motor=listo]", timeout=180_000)
    pagina._quieto()
    assert "26 muestras graficadas" in pagina.graficar()
    pagina.contexto.close()


@pytest.mark.parametrize("sabotaje,texto", [
    ("window.Worker = class { constructor() { throw new DOMException('prohibido', 'SecurityError'); } }",
     "prohibido"),
    ("""window.Worker = class { constructor() { setTimeout(() => this.onerror(new Event('error',
        {cancelable: true})), 50); } postMessage() {} terminate() {} }""", "no dio detalles"),
])
def test_visor_que_bloquea_el_worker(sabotaje, texto, chrome, url, carpeta):
    """No culpa a la red: recomienda HTTP o Pages, y deja reintentar."""
    pagina = Pagina(chrome, "about:blank", esperar=None)
    pagina.p.add_init_script(f"window.WorkerReal = window.Worker; {sabotaje}")
    pagina.p.goto(url)
    pagina.p.click("#idioma")
    pagina.p.wait_for_selector("html[data-motor=error]", timeout=20_000)
    mensaje = pagina.p.inner_text("#motor-texto")
    assert "no permitió iniciar Python" in mensaje and "GitHub Pages" in mensaje
    assert "http.server" in mensaje and texto in mensaje
    assert "cdn.jsdelivr.net" not in mensaje
    pagina.p.screenshot(path=carpeta / f"captura_visor_{len(texto)}.png")
    pagina.p.evaluate("() => { window.Worker = window.WorkerReal; }")
    pagina.p.click("#motor-reintentar")
    pagina.p.wait_for_selector("html[data-motor=listo]", timeout=180_000)
    pagina.ejemplo("rocas")
    assert pagina.graficar()
    # Un error posterior del worker invalida el estado «listo»
    pagina.p.workers[0].evaluate("() => { setTimeout(() => { throw new Error('caída'); }, 0); }")
    pagina.p.wait_for_selector("html[data-motor=error]", timeout=20_000)
    assert "Python se detuvo" in pagina.p.inner_text("#motor-texto")
    assert pagina.p.locator("#motor-reintentar").is_visible()
    assert pagina.p.locator("#bajar-svg").is_disabled()
    pagina.contexto.close()


def test_doble_clic_file(chrome, carpeta):
    pagina = Pagina(chrome, (RAIZ / "index.html").as_uri(), permissions=[])
    RESUMEN["notas"]["segundos_hasta_listo_file"] = pagina.segundos
    for tabla, diagrama in (("rocas", "TAS"), ("aguas", "piper")):
        pagina.ejemplo(tabla)
        pagina.p.select_option("#diagrama", diagrama)
        assert pagina.graficar()
        ET.fromstring(pagina.descargar("svg")[1])
        assert pagina.descargar("png")[1].startswith(b"\x89PNG")
    pagina.p.click("#copiar")
    pagina.p.wait_for_selector("#copiar:has-text('Código copiado')")
    pagina.p.screenshot(path=carpeta / "captura_file.png")
    assert [m for m in pagina.consola if "error" in m] == []
    pagina.contexto.close()


def test_index_corresponde_a_las_fuentes():
    proceso = subprocess.run([sys.executable, "construir.py", "--comprobar"], cwd=RAIZ,
                             capture_output=True, text=True)
    assert proceso.returncode == 0, proceso.stderr
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in (FUENTES / "app.js").read_text(encoding="utf-8").split("(() =>")[1]
    assert "{{" not in html.split('id="recursos"')[0]
    assert CATALOGO["version_geochem"] in html
