"""Un caso por hallazgo de la segunda revisión independiente."""

import json
import re
import xml.etree.ElementTree as ET  # solo lee SVG generados por estas pruebas

import numpy as np
import pytest

from comun import CATALOGO, DIAGRAMAS, FUENTES, RECURSOS, cargar_motor, escribir, pedido
from figuras import comparar
from test_motor import ROCAS, abrir, ejecutar, pixeles, textos
from test_regresiones import OXIDOS, puntos, sin


@pytest.fixture(scope="module")
def motor():
    return cargar_motor()


def mismo_script(motor, salida, contenido, carpeta):
    """Los programas de los dos idiomas dan la misma figura que el motor."""
    esperado = pixeles(motor.exportar("png"))
    (carpeta / "prueba.csv").write_text(contenido)
    for idioma, otro in (("en", "es"), ("es", "en")):
        ejecutar({"en": salida["codigo"][idioma], "es": salida["codigo"][otro]}, carpeta)
        imagen = carpeta / f"{salida['nombre']}.png"
        assert pixeles(imagen.read_bytes()) == esperado
        imagen.unlink()


# --- FeOT -------------------------------------------------------------------

@pytest.mark.parametrize("vacio", ["0", ""])
@pytest.mark.parametrize("nombre", ["scatter", "harker"])
def test_feot_graficado_se_completa(nombre, vacio, motor, tmp_path):
    contenido = f"SiO2,MgO,FeOT,FeO,Fe2O3\n50,8,{vacio},5,5\n60,5,9,4,6\n"
    info = abrir(motor, contenido)
    eje = "col:FeOT" if nombre == "scatter" else ["col:FeOT"]
    args = {"x_col": "col:SiO2", "y_col" if nombre == "scatter" else "y_cols": eje}
    salida = motor.graficar(pedido(DIAGRAMAS[nombre], info, grupo=None, args=args))
    # 5 + 0,8998 x 5 = 9,499; el 9 del archivo se respeta
    assert puntos(motor) == pytest.approx(np.array([[50, 9.499], [60, 9]]), abs=5e-4)
    assert "FeOT calculado como FeO + 0,8998 × Fe2O3 en 1 de 2 muestras" in textos(salida)
    mismo_script(motor, salida, contenido, tmp_path)


@pytest.mark.parametrize("columnas,valores,oxido,falta,feot", [
    ("FeO", "5", "FeO", "Fe2O3", 5), ("Fe2O3", "10", "Fe2O3", "FeO", 8.998),
    ("FeO,Fe2O3", "5,", "FeO", "Fe2O3", 5), ("FeO,Fe2O3 (ppm)", "5,50000", "FeO", "Fe2O3", 5),
])
def test_feot_con_un_solo_oxido_siempre_se_avisa(columnas, valores, oxido, falta, feot, motor):
    info = abrir(motor, f"{OXIDOS},{columnas}\n50,3,2,15,8,10,0.1,0.1,1,{valores}\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))
    total = 50 + 3 + 2 + 15 + 8 + 10 + 0.1 + 0.1 + 1 + feot
    assert puntos(motor)[0, 0] == pytest.approx(5000 / total, abs=1e-3)
    assert textos(salida).count("un solo óxido de hierro: 1") == 1
    aviso, = [a for a in salida["avisos"] if a["clave"] == "m.single_oxide"]
    assert f"only from {oxido}" in aviso["original"] and falta in aviso["original"]
    assert ("no se usaron, por su nombre o unidad: Fe2O3 (ppm)" in textos(salida)) is (
        "ppm" in columnas)


def test_feot_propio_se_respeta(motor):
    info = abrir(motor, f"{OXIDOS},FeOT,FeO\n50,3,2,15,8,10,0.1,0.1,1,9,5\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))
    assert "FeOT" not in textos(salida)
    assert puntos(motor)[0, 0] == pytest.approx(5000 / 98.2, abs=1e-6)


# --- Sin conversiones -------------------------------------------------------

def test_no_queda_ninguna_conversion():
    assert "conversiones" not in CATALOGO
    assert "factors" not in DIAGRAMAS["ternary"]["opciones"]
    assert not [clave for clave in RECURSOS["textos"]["en"] if "conv" in clave]
    for archivo in ("motor.py", "app.js"):
        fuente = (FUENTES / archivo).read_text(encoding="utf-8")
        assert not re.search(r"conversion|aceptadas|factor\b", fuente), archivo


@pytest.mark.parametrize("columna,valor", [("Fe2O3T", "10"), ("Fe2O3T (ppm)", "100000"),
                                           ("FeO*", "9"), ("FeOT (ppm)", "90000")])
def test_hierro_total_ajeno_no_se_usa(columna, valor, motor):
    info = abrir(motor, f"SiO2,MgO,{columna}\n50,8,{valor}\n")
    # Un pedido manipulado tampoco lo consigue
    malo = {**pedido(DIAGRAMAS["miyashiro"], info, grupo=None),
            "aceptadas": {"FeOT": {"columna": columna, "conversion": "fe2o3t_feot"}}}
    with pytest.raises(motor.ErrorGUI, match="Faltan columnas.*FeOT"):
        motor.graficar(malo)


def test_fe2o3t_explica_la_correccion():
    for idioma, partes in (("en", ("add a column FeOT", "no FeO", "«Fe2O3»")),
                           ("es", ("agrega una columna FeOT", "no tiene FeO", "«Fe2O3»"))):
        assert all(parte in RECURSOS["textos"][idioma]["dec.fe2o3t"] for parte in partes)


# --- Censura ----------------------------------------------------------------

@pytest.mark.parametrize("valor,y", [("<0.5", 3.25), ("<5e-1", 3.25), (" < 0.5 ", 3.25),
                                     ("<1.2.3", None), ("<", None), ("<abc", None)])
def test_solo_se_cuentan_sustituciones_reales(valor, y, motor):
    info = abrir(motor, f"SiO2,Na2O,K2O\n50,3,{valor}\n52,4,2\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None,
                                   opciones={"closure": False}))
    dibujadas = [fila for fila in puntos(motor).tolist() if np.isfinite(fila).all()]
    assert dibujadas == ([[50, y]] if y else []) + [[52, 6]]
    assert ("mitad del límite: K2O (1)" in textos(salida)) is (y is not None)


# --- Columnas repetidas y alias ---------------------------------------------

@pytest.mark.parametrize("encabezado,columnas", [
    ("K2O,K2O,k2o", {"K2O #3", "K2O #4", "k2o"}), ("k2o,K2O (ppm),Z", {"k2o", "K2O (ppm)"}),
    ("K2O (wt%),k2o,Z", {"K2O (wt%)", "k2o"})])
def test_varias_candidatas_no_se_eligen(encabezado, columnas, motor):
    info = abrir(motor, f"SiO2,Na2O,{encabezado}\n50,3,1,8,9\n")
    r = info["reconocimiento"]["11"]["rocas"]
    assert "K2O" not in {**r["exactas"], **r["renombradas"]}
    assert {i["columna"] for i in r["pendientes"] if i["motivo"] == "varias"} == columnas
    with pytest.raises(motor.ErrorGUI, match="Faltan columnas.*K2O"):
        motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))


def test_la_columna_exacta_tiene_prioridad_y_se_informa(motor):
    info = abrir(motor, "SiO2,Na2O,K2O,k2o,K2O (ppm)\n50,3,1,9,8\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None,
                                   opciones={"closure": False}))
    assert puntos(motor).tolist() == [[50, 4]]
    assert "nombre exacto tiene prioridad: k2o (K2O), K2O (ppm) (K2O)" in textos(salida)


def test_aguas_repetidas_y_cambio_de_unidad(motor):
    diagrama = DIAGRAMAS["cl_li_b"]
    repetidas = abrir(motor, "Cl,Li (ppb),Li (ppb),B (ppb),B (ppb)\n1000,10,20,50,60\n")
    una = "Cl,Li (ppb),B (ppb)\n1000,10,50\n"
    for unidad in ("ug/L", "mg/L"):
        with pytest.raises(motor.ErrorGUI, match="Faltan columnas"):
            motor.graficar(pedido(diagrama, repetidas, grupo=None,
                                  opciones={"trace_units": unidad}))
    info = abrir(motor, una)
    motor.graficar(pedido(diagrama, info, grupo=None, opciones={"trace_units": "ug/L"}))
    total = 10 + 0.01 + 0.0125  # Cl/100, Li y B/4, en mg/L
    assert puntos(motor)[0, 0] == pytest.approx((0.0125 + 10 / 2) / total, abs=1e-6)
    with pytest.raises(motor.ErrorGUI, match="Faltan columnas.*Li, B"):
        motor.graficar(pedido(diagrama, info, grupo=None, opciones={"trace_units": "mg/L"}))


# --- Lectura ----------------------------------------------------------------

def test_caracter_nulo_se_rechaza_con_su_lugar(motor):
    respuesta = json.loads(motor.atender("abrir", json.dumps(
        {"nombre": "a.csv", "opciones": {}}), b"SiO2,Na2O,K2O\n50,3,1\x009\n"))
    assert respuesta["error"]["clave"] == "e.nulo"
    assert "línea 2, posición 7" in escribir(respuesta["error"])


def test_columna_vacia_se_puede_leer(motor):
    info = abrir(motor, "SiO2,Na2O,K2O,Empty\n50,3,2,\n")
    assert info["columnas"][3]["faltantes"] == 1 and info["columnas"][3]["con_coma"] == 0


def test_la_vista_previa_muestra_el_archivo(motor):
    info = abrir(motor, "G,SiO2\n001,50\n01,51.0\nNA,x\n")
    assert info["vista"] == [["001", "50"], ["01", "51.0"], ["NA", "x"]]


def test_grupos_que_matplotlib_oculta(motor):
    info = abrir(motor, "G,SiO2,Na2O,K2O\n_abc,50,3,1\n_def,52,3,1\nNA,54,3,1\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo="G"))
    assert salida["conteo"]["dibujadas"] == 3
    leyenda = motor._estado["fig"].axes[0].get_legend()
    assert {t.get_text().strip() for t in leyenda.get_texts()} == {"_abc", "_def", "NA"}


# --- Textos -----------------------------------------------------------------

def test_los_datos_de_un_aviso_no_quedan_en_ingles(motor):
    info = abrir(motor, "SiO2,FeOT\n50,\n52,9\n60,8\n")
    salida = motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo=None, args={
        "x_col": "col:SiO2", "y_col": "col:FeOT"}))
    assert "'SiO2' or 'FeOT'" in salida["original"]
    assert "Columnas: 'FeOT'" in textos(salida)
    assert salida["muestras"][0]["excluded"][0]["columns"] == ["FeOT"]
    assert not re.search(r"\b(or|and|in)\b", textos(salida))


# --- Mg# de harker (0.9.1.6) ------------------------------------------------

@pytest.mark.parametrize("fraccion", [1, 0.85])
def test_harker_calcula_mg(fraccion, motor, tmp_path):
    contenido = "SiO2,MgO,FeO,Fe2O3\n50,8,5,5\n60,5,4,6\n"
    info = abrir(motor, contenido)
    salida = motor.graficar(pedido(DIAGRAMAS["harker"], info, grupo=None, args={
        "x_col": "calc:Mg#", "y_cols": ["col:SiO2"]}, opciones={"fe2_fraction": fraccion}))
    moles = [(8 / 40.304, fraccion * (5 + 0.8998 * 5) / 71.844),
             (5 / 40.304, fraccion * (4 + 0.8998 * 6) / 71.844)]
    assert puntos(motor)[:, 0] == pytest.approx([100 * mg / (mg + fe) for mg, fe in moles],
                                                abs=0.01)
    assert f"con {100 * fraccion:g} % de FeOT como FeO" in textos(salida)
    mismo_script(motor, salida, contenido, tmp_path)


def test_mg_solo_en_el_eje_x_de_harker(motor):
    info = abrir(motor, "SiO2,MgO,FeOT\n50,8,9\n60,5,8\n")
    with pytest.raises(motor.ErrorGUI):
        motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo=None, args={
            "x_col": "calc:Mg#", "y_col": "col:SiO2"}))


# --- Comparador de figuras --------------------------------------------------

@pytest.mark.parametrize("nombre", ["TAS", "AFM"])
@pytest.mark.parametrize("dx,dy", [(35, 0), (0, 35), (3, 0), (0, -3)])
def test_el_comparador_detecta_un_desplazamiento_comun(nombre, dx, dy, motor):
    """Todas las muestras corridas igual, con los mismos ejes."""
    info = abrir(motor, ROCAS)
    motor.graficar(pedido(DIAGRAMAS[nombre], info, grupo=None))
    svg = motor.exportar("svg")
    movida = ET.fromstring(svg)
    marcas = [n for n in movida.iter("{http://www.w3.org/2000/svg}use")
              if "fill: #1f77b4" in n.get("style", "")]
    assert len(marcas) == 4
    for marca in marcas:
        marca.set("x", str(float(marca.get("x")) + dx))
        marca.set("y", str(float(marca.get("y")) + dy))
    assert comparar(ET.fromstring(svg), ET.fromstring(svg)) < 1e-6
    with pytest.raises(AssertionError, match="posiciones"):
        comparar(ET.fromstring(svg), movida)
