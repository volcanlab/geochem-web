"""Regresiones de la tercera revisión: selector, medida y avisos."""

import xml.etree.ElementTree as ET  # solo lee SVG generados por estas pruebas

import numpy as np
import pytest

from comun import DIAGRAMAS, cargar_motor, pedido
from figuras import SVG, simbolos, textos as textos_svg
from test_motor import abrir, textos
from test_navegador import Pagina, chrome, url  # fixtures de Chrome y servidor efímero
from test_regresiones import puntos


@pytest.fixture
def pagina(chrome, url):
    abierta = Pagina(chrome, url)
    try:
        yield abierta
    finally:
        abierta.contexto.close()


def comprobar_xy(pagina: Pagina, x: str, y: str, esperados: list[tuple[float, float]]) -> None:
    """Lee las muestras del SVG y las convierte a datos usando las marcas de los ejes."""
    _, svg = pagina.descargar("svg")
    figura = ET.fromstring(svg)
    assert {x, y} <= textos_svg(figura).keys()
    panel, = figura.findall(f".//{SVG}g[@id='axes_1']")
    marcas = np.array(simbolos(panel)["#1f77b4"])
    coords = []
    for i, eje in enumerate(("x", "y")):
        ticks = panel.find(f"{SVG}g[@id='matplotlib.axis_{i + 1}']")
        puntos_tick = []
        for tick in ticks.findall(f"{SVG}g"):
            if not tick.get("id", "").startswith(f"{eje}tick_"):
                continue
            texto = tick.find(f".//{SVG}text")
            marca = tick.find(f".//{SVG}use")
            if texto is not None and marca is not None:
                puntos_tick.append((float(marca.get(eje)), float(texto.text.replace("−", "-"))))
        assert len(puntos_tick) >= 2
        pixeles, valores = np.array(sorted(puntos_tick)).T
        coords.append(np.interp(marcas[:, i], pixeles, valores))
    assert np.array(sorted(zip(*coords))) == pytest.approx(np.array(esperados), abs=1e-3)


@pytest.mark.parametrize("diagrama", ["scatter", "harker"])
def test_feot_reconocido_con_texto_es_graficable(diagrama: str, pagina: Pagina) -> None:
    pagina.tabla("SiO2,MgO,FeO,Fe2O3,FeOT\n50,8,5,5,n.d.\n60,5,4,6,9\n")
    p = pagina.p
    p.select_option("#diagrama", diagrama)
    assert p.input_value("#arg-x_col") == "col:SiO2"
    if diagrama == "scatter":
        assert p.locator("#arg-y_col option[value='col:FeOT']").count() == 1
        p.select_option("#arg-y_col", "col:FeOT")
        y_codigo = "y_col='FeOT'"
    else:
        assert p.get_by_label("FeOT", exact=True).is_checked()
        p.get_by_label("MgO", exact=True).uncheck()
        y_codigo = "y_cols=['FeOT']"
    assert "2 muestras graficadas" in pagina.graficar()
    assert y_codigo in p.inner_text("#codigo")
    comprobar_xy(pagina, "SiO2", "FeOT", [(50, 9.499), (60, 9)])


def test_scatter_solo_envia_ejes_visibles(pagina: Pagina) -> None:
    pagina.tabla("SiO2,MgO,FeOT\n50,8,6\n52,n.d.,7\n")
    p = pagina.p
    p.select_option("#diagrama", "scatter")
    assert p.input_value("#arg-y_col") == "col:MgO"
    assert "1 muestras graficadas" in pagina.graficar()
    assert "y_col='MgO'" in p.inner_text("#codigo")
    comprobar_xy(pagina, "SiO2", "MgO", [(50, 8)])
    p.click("#paso-numeros")
    assert p.input_value("#arg-y_col") == ""
    assert pagina.graficar() is None
    assert "eje" in pagina.error()


def test_ternario_sin_factores_de_conversion(pagina: Pagina) -> None:
    pagina.tabla("Rb,Ba,Sr\n10,10,10\n20,30,40\n")
    p = pagina.p
    p.select_option("#diagrama", "ternary")
    for idioma in ("es", "en"):
        assert p.get_attribute("html", "lang") == idioma
        assert not p.locator("#op-factors").count()
        if idioma == "en":
            assert DIAGRAMAS["ternary"]["scope"]["avoid"][0] in p.inner_text("#diagrama-alcance")
        p.click("#idioma")
    assert "2 muestras graficadas" in pagina.graficar()
    assert "factors" not in p.inner_text("#codigo")


def test_avisa_feot_infinito_sin_conversion_numerica() -> None:
    motor = cargar_motor()
    info = abrir(motor, "SiO2,FeOT,FeO\n50,inf,5\n52,9,6\n")
    salida = motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo=None,
                                   args={"y_col": "col:FeOT"}, pasos={"numeros": False}))
    assert puntos(motor) == pytest.approx(np.array([[50, 5], [52, 9]]))
    assert "FeOT calculado" in textos(salida)
    assert textos(salida).count("un solo óxido de hierro: 1") == 1


def test_aviso_nativo_de_un_oxido_no_se_pierde_ni_se_duplica() -> None:
    motor = cargar_motor()
    info = abrir(motor, "SiO2,FeOT,FeO,Fe2O3\n50,inf,5,inf\n52,9,6,1\n")
    salida = motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo=None,
                                   args={"y_col": "col:FeOT"}, pasos={"numeros": False}))
    assert puntos(motor) == pytest.approx(np.array([[50, 5], [52, 9]]))
    assert textos(salida).count("un solo óxido de hierro") == 1
    assert [a["clave"] for a in salida["avisos"]].count("m.single_oxide") == 1


def test_eje_duplicado_identifica_la_columna_sin_asignarla(pagina: Pagina) -> None:
    pagina.tabla("SiO2,Na2O,K2O,K2O\n50,3,1,8\n52,3,1,2\n")
    p = pagina.p
    p.select_option("#diagrama", "TAS")
    assert pagina.graficar() is None and "Faltan columnas" in pagina.error()
    p.select_option("#diagrama", "scatter")
    for numero in (3, 4):
        opcion = p.locator(f"#arg-y_col option[value='col:K2O #{numero}']")
        assert opcion.text_content() == f"K2O #{numero} (duplicada; solo como eje libre)"
    p.click("#idioma")
    assert opcion.text_content() == "K2O #4 (duplicate; free axis only)"
    p.click("#idioma")
    p.select_option("#arg-y_col", "col:K2O #4")
    assert "2 muestras graficadas" in pagina.graficar()
    assert "y_col='K2O #4'" in p.inner_text("#codigo")
    comprobar_xy(pagina, "SiO2", "K2O#4", [(50, 8), (52, 2)])
