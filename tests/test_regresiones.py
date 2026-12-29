"""Regresiones de la revisión independiente, y posiciones calculadas a mano."""

import io
import json
import math
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from comun import AUTO, DIAGRAMAS, FUENTES, RAIZ, cargar_motor, ejemplo, escribir, pedido
from test_motor import ROCAS, abrir, abrir_ejemplo, ejecutar, pixeles, textos

OXIDOS = "SiO2,Na2O,K2O,Al2O3,MgO,CaO,MnO,P2O5,TiO2"


@pytest.fixture(scope="module")
def motor():
    return cargar_motor()


def puntos(motor):
    """Coordenadas de las muestras del último gráfico, sin grupos."""
    linea = motor._estado["fig"].axes[0].get_lines()[-1]
    return np.column_stack([np.asarray(v, dtype=float) for v in linea.get_data()])


def excel(**hojas):
    """Libro con las filas dadas en cada hoja."""
    from openpyxl import Workbook
    libro = Workbook()
    libro.remove(libro.active)
    for nombre, filas in hojas.items():
        hoja = libro.create_sheet(nombre)
        for fila in filas:
            hoja.append(fila)
    destino = io.BytesIO()
    libro.save(destino)
    return destino.getvalue()


# --- Avisos ---------------------------------------------------------------

def test_spider_sin_nada_que_calcular(motor):
    info = abrir(motor, "M,La,Ce\na,3,5\n")
    salida = motor.graficar(pedido(DIAGRAMAS["spider"], info, grupo=None,
                                   opciones={"calc_from_oxides": True}))
    assert "Nothing was calculated" in salida["original"]
    assert "No se calculó ningún valor desde óxidos" in textos(salida)
    assert "estimados" not in textos(salida) and "huecos" not in textos(salida)


def test_spider_con_valores_calculados(motor):
    info = abrir(motor, "M,La,Ce,K2O,TiO2,P2O5\na,3,5,1,1,1\nb,3,5,1,1,1\n")
    salida = motor.graficar(pedido(DIAGRAMAS["spider"], info, grupo=None,
                                   opciones={"calc_from_oxides": True}))
    texto = textos(salida)
    assert "Valores calculados desde óxidos, no medidos" in texto
    assert "8302" in salida["original"] and "hollow markers" in salida["original"]
    assert "en 2 muestras" in texto


def test_spider_area_sin_simbolos(motor):
    """Tres muestras: el valor calculado queda dentro del área, sin símbolo hueco."""
    info = abrir(motor, "M,La,K,Ce,K2O\na,3,1000,5,\nb,4,,6,1\nc,5,90000,7,\n")
    salida = motor.graficar(pedido(DIAGRAMAS["spider"], info, grupo=None, opciones={
        "calc_from_oxides": True, "mode": "area"}))
    assert "hollow" not in salida["original"].replace("without hollow", "")
    assert "huecos" not in textos(salida)
    assert "valores calculados no son los límites" in textos(salida)


@pytest.mark.parametrize("nombre", ["piper", "stiff"])
def test_balance_dice_si_excluye(nombre, motor):
    diagrama = DIAGRAMAS[nombre]
    info = abrir_ejemplo(motor, diagrama)
    dibuja = motor.graficar(pedido(diagrama, info))
    assert "Igual se dibujan" in textos(dibuja) and dibuja["conteo"]["dibujadas"] == 14
    excluye = motor.graficar(pedido(diagrama, info, opciones={"drop_unbalanced": True}))
    assert "no se graficaron" in textos(excluye) and excluye["conteo"]["dibujadas"] == 13
    assert "Igual se dibujan" not in textos(excluye)


@pytest.mark.parametrize("nombre,opcion", [
    ("pearce_cann", "basalt_range"), ("barker", "quartz_rich"), ("qz_ab_or", "granitic")])
def test_rangos_dicen_si_excluyen(nombre, opcion, motor):
    diagrama = DIAGRAMAS[nombre]
    info = abrir_ejemplo(motor, diagrama)
    dibuja = textos(motor.graficar(pedido(diagrama, info, opciones={opcion: False}
                                          if opcion != "basalt_range" else {})))
    excluye = textos(motor.graficar(pedido(diagrama, info, opciones={opcion: True})))
    assert "excluidas por la opción elegida" in excluye
    assert "excluidas por la opción elegida" not in dibuja


@pytest.mark.parametrize("nombre", ["shervais", "pearce_cann"])
def test_ti_desde_tio2_se_informa(nombre, motor):
    info = abrir(motor, "M,Ti,TiO2,V,Zr,Y\na,1000,1,160,90,25\nb,,1,200,90,25\n")
    salida = motor.graficar(pedido(DIAGRAMAS[nombre], info, grupo=None))
    assert "Ti (ppm) calculado desde TiO2 (wt%) en 1 de 2 muestras" in textos(salida)
    assert "tiene prioridad" in textos(salida)
    if nombre == "shervais":
        assert puntos(motor)[:, 0] == pytest.approx([1, 5.995], abs=0.001)


@pytest.mark.parametrize("feot", ["0", ""])
def test_feot_recalculado_se_informa(feot, motor):
    info = abrir(motor, f"{OXIDOS},FeO,Fe2O3,FeOT\n50,3,2,15,8,10,0.1,0.1,1,5,5,{feot}\n"
                        "50,3,2,15,8,10,0.1,0.1,1,5,5,9.5\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))
    assert "FeOT calculado como FeO + 0,8998 × Fe2O3 en 1 de 2 muestras" in textos(salida)
    assert "vacío o en cero" in textos(salida)


def test_censura_se_informa(motor):
    info = abrir(motor, "M,SiO2,Na2O,K2O\na,50,3,<0.5\nb,55,3,1\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None,
                                   opciones={"closure": False}))
    assert puntos(motor)[:, 1] == pytest.approx([3.25, 4])
    assert "mitad del límite: K2O (1)" in textos(salida)


def test_closure_desactivado_se_traduce(motor):
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], abrir(motor, ROCAS),
                                   opciones={"closure": False}))
    assert "have not been normalized" in salida["original"]
    assert "no se normalizaron a 100 wt%" in textos(salida)
    assert "no sabe traducir" not in textos(salida)


# --- Columnas ---------------------------------------------------------------

@pytest.mark.parametrize("formato", ["csv", "xlsx"])
def test_encabezados_repetidos_no_se_asignan(formato, motor, tmp_path):
    filas = [["SiO2", "Na2O", "K2O", "K2O"], [50, 3, 1, 8]]
    contenido = (excel(Datos=filas) if formato == "xlsx" else
                 "\n".join(",".join(map(str, fila)) for fila in filas))
    info = abrir(motor, contenido, f"t.{formato}")
    nombres = [columna["nombre"] for columna in info["columnas"]]
    assert nombres == ["SiO2", "Na2O", "K2O #3", "K2O #4"]
    assert "repetidas" in textos(info)
    r = info["reconocimiento"]["11"]["rocas"]
    assert "K2O" not in {**r["exactas"], **r["renombradas"]}
    assert {item["columna"]: item["motivo"] for item in r["pendientes"]} == {
        "K2O #3": "varias", "K2O #4": "varias"}
    with pytest.raises(motor.ErrorGUI, match="Faltan columnas.*K2O"):
        motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))
    # Como ejes libres sí sirven, también en el código
    salida = motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo=None, args={
        "x_col": "col:SiO2", "y_col": "col:K2O #4"}))
    assert puntos(motor).tolist() == [[50, 8]]
    (tmp_path / f"t.{formato}").write_bytes(
        contenido if formato == "xlsx" else contenido.encode())
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


def test_encabezado_en_varias_lineas(motor):
    info = abrir(motor, '"SiO2","Nota\nlarga",Na2O,K2O,K2O\n50,x,3,1,8\n')
    nombres = [columna["nombre"] for columna in info["columnas"]]
    assert nombres == ["SiO2", "Nota\nlarga", "Na2O", "K2O #4", "K2O #5"]


# --- Etiquetas --------------------------------------------------------------

@pytest.mark.parametrize("formato", ["csv", "xlsx"])
def test_los_grupos_son_textos(formato, motor, tmp_path):
    filas = [["Id", "SiO2", "MgO"], ["001", 50, 8], ["01", 55, 6], ["NA", 60, 3],
             ["1.0", 65, 2], ["", 70, 1]]
    contenido = (excel(Datos=filas) if formato == "xlsx" else
                 "\n".join(",".join(map(str, fila)) for fila in filas))
    info = abrir(motor, contenido, f"t.{formato}")
    assert info["columnas"][0]["distintos"] == 5  # incluye Others
    salida = motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo="Id"))
    leyenda = [t.get_text() for t in motor._estado["fig"].axes[0].get_legend().get_texts()]
    assert leyenda[-1] == "Others"
    assert sorted(leyenda[:-1]) == ["001", "01", "1.0", "NA"]
    assert salida["conteo"]["dibujadas"] == 5
    assert "Muestras sin grupo en «Id»: 1" in textos(salida)
    (tmp_path / f"t.{formato}").write_bytes(
        contenido if formato == "xlsx" else contenido.encode())
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


def test_tas_sin_hierro_conserva_posicion(motor):
    info = abrir(motor, "SiO2,Na2O,K2O,Al2O3,CaO,MgO\n50,3,2,16,10,8\n")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None))
    assert puntos(motor)[0] == pytest.approx([50, 5])
    assert "gc.preproc(data)" in salida["codigo"]["en"]
    assert any(a["clave"] == "m.not_normalized" and "FeOT" in a["datos"]["columns"]
               for a in salida["avisos"])


def test_exclusiones_por_panel_y_grupo_vacio(motor):
    info = abrir(motor, "G,SiO2,MgO,CaO\n,50,,5\n ,55,4,\n,60,3,1\n")
    assert info["columnas"][0]["distintos"] == 1
    salida = motor.graficar(pedido(DIAGRAMAS["harker"], info, grupo="G",
                                   args={"y_cols": ["col:MgO", "col:CaO"]}))
    assert {p["panel"]: [x["position"] for x in p["excluded"]]
            for p in salida["muestras"]} == {"MgO": [0], "CaO": [1]}
    assert textos(salida).count("Others") == 1


def test_rotulos_de_stiff_son_textos(motor):
    tabla = pd.read_csv(FUENTES / ejemplo(DIAGRAMAS["stiff"]), dtype=str)
    tabla["Sample"] = [f"{i:03d}" for i in range(len(tabla))]
    info = abrir(motor, tabla.to_csv(index=False))
    motor.graficar(pedido(DIAGRAMAS["stiff"], info, opciones={"label": "Sample"}))
    assert [ax.get_title() for ax in motor._estado["fig"].axes][:2] == ["000", "001"]


def test_no_se_agrupa_por_un_dato_del_diagrama(motor):
    info = abrir(motor, ROCAS)
    with pytest.raises(motor.ErrorGUI, match="es un dato de este diagrama"):
        motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo="P2O5"))


# --- Preprocesamiento -------------------------------------------------------

def sin(*pasos):
    return {paso: paso not in pasos for paso in ("espacios", "nombres", "numeros", "feot")}


TABLA_PASOS = """M,G, SiO2 ,na2o,K2O (wt%),Al2O3,FeO,Fe2O3,MgO,CaO,TiO2,MnO,P2O5
a,x,50,3,<0.5,15,8,2,7,10,1,0.1,0.1
b,y,55,3,1,15,7,2,5,8,1,0.1,0.1
"""


@pytest.mark.parametrize("apagados,parte", [
    (("espacios",), "SiO2"), (("nombres",), "Na2O, K2O")])
def test_apagar_nombres_impide_graficar(apagados, parte, motor):
    info = abrir(motor, TABLA_PASOS)
    assert motor.graficar(pedido(DIAGRAMAS["TAS"], info))["conteo"]["dibujadas"] == 2
    with pytest.raises(motor.ErrorGUI, match=f"Faltan columnas.*{parte}"):
        motor.graficar(pedido(DIAGRAMAS["TAS"], info, pasos=sin(*apagados)))


def test_apagar_feot(motor):
    info = abrir(motor, TABLA_PASOS)
    con = motor.graficar(pedido(DIAGRAMAS["miyashiro"], info))
    assert "gc.preproc(data)" in con["codigo"]["en"]
    with pytest.raises(motor.ErrorGUI, match="necesita FeOT, y «Calcular FeOT» está desactivado"):
        motor.graficar(pedido(DIAGRAMAS["miyashiro"], info, pasos=sin("feot")))
    # En el TAS el hierro solo sirve para normalizar: dibuja sin normalizar, y lo dice
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, pasos=sin("feot")))
    assert "sin normalizar a 100 wt%" in textos(salida)
    assert "Preprocesamiento desactivado: Calcular FeOT" in textos(salida)


@pytest.mark.parametrize("valor", ["<0.5", "<5e-1", "n.d."])
def test_apagar_numeros(valor, motor):
    info = abrir(motor, TABLA_PASOS.replace("<0.5", valor))
    respuesta = json.loads(motor.atender("graficar", json.dumps(
        pedido(DIAGRAMAS["TAS"], info, pasos=sin("numeros")))))
    assert not respuesta["ok"] and respuesta["error"]["clave"] == "e.con_texto"
    for idioma, paso in (("en", "«Convert text to numbers» is off"),
                         ("es", "«Convertir texto en números» está desactivado")):
        assert paso in escribir(respuesta["error"], idioma)
        assert "K2O (wt%)" in escribir(respuesta["error"], idioma)


@pytest.mark.parametrize("apagados", [(), ("espacios",), ("nombres",), ("numeros",), ("feot",),
                                      ("espacios", "nombres", "numeros", "feot")])
@pytest.mark.parametrize("closure", [True, False])
def test_el_codigo_refleja_las_casillas(apagados, closure, motor, tmp_path):
    limpia = (TABLA_PASOS.replace(" SiO2 ", "SiO2").replace("na2o", "Na2O")
              .replace("K2O (wt%)", "K2O").replace("<0.5", "0.5"))
    info = abrir(motor, limpia)
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, pasos=sin(*apagados),
                                   opciones={"closure": closure}))
    codigo = salida["codigo"]["en"]
    assert ("preproc_strip_whitespace(table)" in codigo) is ("espacios" not in apagados)
    assert ("gc.preproc(data)" in codigo) is (
        closure and not {"espacios", "numeros", "feot"} & set(apagados))
    if "numeros" in apagados:
        assert "preproc_make_numeric_columns" not in codigo
    if "feot" in apagados:
        assert "feot" not in codigo.lower().replace("'feot'", "")
    assert ("'closure': False" in codigo) is (not closure)
    (tmp_path / "prueba.csv").write_text(limpia)
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


def test_variantes_en_resumen_y_codigo(motor, tmp_path):
    info = abrir(motor, TABLA_PASOS)
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    assert "Nombres de columnas reconocidos: na2o → Na2O, K2O (wt%) → K2O" in textos(salida)
    assert "'Na2O': table['na2o']" in salida["codigo"]["en"]
    (tmp_path / "prueba.csv").write_text(TABLA_PASOS)
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


def test_columnas_ajenas_no_bloquean(motor):
    contenido = ROCAS.replace("Rb,Ba,Sr", "Au (ppb),LOI,Localidad rara")
    info = abrir(motor, contenido)
    assert motor.graficar(pedido(DIAGRAMAS["TAS"], info))["conteo"]["dibujadas"] == 4
    libre = pedido(DIAGRAMAS["scatter"], info, args={"x_col": "col:Au (ppb)", "y_col": "col:LOI"})
    assert motor.graficar(libre)["conteo"]["dibujadas"] == 4


def test_mensajes_en_ingles_son_los_de_geochem(motor):
    diagrama = DIAGRAMAS["piper"]
    salida = motor.graficar(pedido(diagrama, abrir_ejemplo(motor, diagrama)))
    aviso = next(a for a in salida["avisos"] if a["clave"].startswith("m."))
    assert escribir(aviso, "en") == aviso["original"]
    assert aviso["original"].startswith("Warning: the charge balance error")


def test_sin_pasos_no_quedan_mensajes_sin_traducir(motor):
    sin_traducir = set()
    for nombre in DIAGRAMAS:
        diagrama = DIAGRAMAS[nombre]
        tabla = pd.read_csv(FUENTES / ejemplo(diagrama), dtype=str)
        for i, columna in enumerate(tabla.columns[2:]):
            tabla.loc[i % len(tabla), columna] = ("<0.2", "n.d.", "-5")[i % 3]
        info = abrir(motor, tabla.to_csv(index=False))
        for apagados in (("numeros",), ("numeros", "feot"), ("feot",)):
            respuesta = json.loads(motor.atender("graficar", json.dumps(
                pedido(diagrama, info, pasos=sin(*apagados)))))
            if not respuesta["ok"]:
                clave = respuesta["error"]["clave"]
                assert clave in ("e.con_texto", "e.feot_apagado", "e.eje_con_texto"), (
                    nombre, apagados, respuesta["error"])
            else:
                sin_traducir |= {a["original"] for a in respuesta["resultado"]["avisos"]
                                 if a["clave"] == "a.sin_traducir"}
    assert not sin_traducir


# --- Archivos ---------------------------------------------------------------

@pytest.mark.parametrize("portada", [[], [["solo un título"]]])
def test_hoja_vacia_permite_elegir_otra(portada, motor):
    libro = excel(Portada=portada, Datos=[["SiO2", "MgO"], [50, 8]])
    respuesta = json.loads(motor.atender("abrir", json.dumps(
        {"nombre": "a.xlsx", "opciones": AUTO}), libro))
    assert not respuesta["ok"] and "Portada" in escribir(respuesta["error"])
    assert respuesta["error"]["lectura"]["hojas"] == ["Portada", "Datos"]
    assert abrir(motor, libro, "a.xlsx", hoja="Datos")["filas"] == 1


def test_limites_de_tamano(motor, monkeypatch):
    ancha = ",".join(f"c{i}" for i in range(motor.MAX_COLUMNAS + 1))
    with pytest.raises(motor.ErrorGUI, match="el máximo es 500"):
        abrir(motor, f"{ancha}\n{ancha}\n")
    monkeypatch.setattr(motor, "MAX_FILAS", 3)
    with pytest.raises(motor.ErrorGUI, match="más de 3 filas"):
        abrir(motor, ROCAS)
    monkeypatch.setattr(motor, "MAX_MB_DESCOMPRIMIDO", 0.0001)
    with pytest.raises(motor.ErrorGUI, match="al abrirse"):
        abrir(motor, excel(Datos=[["a"], [1]]), "a.xlsx")


def test_vista_previa_acotada(motor):
    nombres = ",".join(f"c{i}" for i in range(60))
    info = abrir(motor, f"{nombres}\n{','.join('1' * 60)}\n")
    assert len(info["columnas"]) == 60 and len(info["vista"][0]) == 40


def test_no_se_exporta_otra_figura(motor):
    info = abrir(motor, ROCAS)
    primera = motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    segunda = motor.graficar(pedido(DIAGRAMAS["AFM"], info))
    with pytest.raises(motor.ErrorGUI, match="La figura cambió"):
        motor.exportar("svg", "none", primera["figura"])
    svg = motor.exportar("svg", "none", segunda["figura"]).decode()
    assert segunda["nombre"] in svg and primera["nombre"] not in svg


def test_solo_se_publican_los_ejemplos_sinteticos(tmp_path):
    import shutil
    copia = tmp_path / "web"
    shutil.copytree(RAIZ, copia, ignore=shutil.ignore_patterns("evidencia", "tests"))
    (copia / "fuentes" / "ejemplo_privado.csv").write_text("SECRETO,1\n")
    subprocess.run([sys.executable, "construir.py"], cwd=copia, check=True)
    assert "SECRETO" not in (copia / "index.html").read_text(encoding="utf-8")
    reglas = (RAIZ / ".gitignore").read_text().split()
    assert {"*.csv", "*.tsv", "*.txt", "*.xlsx", "*.xls"} <= set(reglas)
    assert [r for r in reglas if r.startswith("!")] == [
        f"!fuentes/synthetic_example_{t}.csv" for t in ("waters", "rocks")]


# --- Posiciones calculadas a mano -------------------------------------------

MUESTRA = {
    "SiO2": 50, "TiO2": 1.5, "Al2O3": 15, "FeOT": 9, "MnO": 0.2, "MgO": 6, "CaO": 10,
    "Na2O": 3, "K2O": 1, "P2O5": 0.3, "Rb": 60, "Ba": 200, "Sr": 400, "Zr": 120, "Y": 20,
    "Nb": 8, "Th": 2, "Hf": 3, "Ta": 0.5, "La": 10, "Yb": 2, "V": 250, "Cr": 150}
AGUA = {"Cl": 300, "SO4": 100, "HCO3": 200, "Li": 1, "B": 4, "Na": 400, "K": 20, "Mg": 4}
M = {"SiO2": 60.084, "TiO2": 79.866, "Al2O3": 101.961, "FeOT": 71.844, "MgO": 40.304,
     "CaO": 56.077, "Na2O": 61.979, "K2O": 94.196}
mol = {oxido: MUESTRA[oxido] / masa for oxido, masa in M.items()}
TI = MUESTRA["TiO2"] * 5995


def ternario(izquierda, arriba, derecha):
    """Posición en un triángulo equilátero de lado 1, con el origen a la izquierda."""
    total = izquierda + arriba + derecha
    return (derecha + arriba / 2) / total, arriba / total * math.sqrt(3) / 2


R1 = 1000 * (4 * mol["SiO2"] - 11 * 2 * (mol["Na2O"] + mol["K2O"])
             - 2 * (mol["FeOT"] + mol["TiO2"]))
R2 = 1000 * (6 * mol["CaO"] + 2 * mol["MgO"] + 2 * mol["Al2O3"])
CONOCIDAS = [
    ("TAS", {}, (50, 4)), ("K2O_SiO2", {}, (50, 1)), ("miyashiro", {}, (50, 1.5)),
    ("R1R2", {}, (R1, R2)),
    ("shand", {}, (mol["Al2O3"] / (mol["CaO"] + mol["Na2O"] + mol["K2O"]),
                   mol["Al2O3"] / (mol["Na2O"] + mol["K2O"]))),
    ("winchester_floyd", {"kind": "Zr/TiO2-Nb/Y"}, (8 / 20, 120 / 15000)),
    ("winchester_floyd", {"kind": "SiO2-Nb/Y"}, (8 / 20, 50)),
    ("AFM", {}, ternario(4, 9, 6)),
    ("jensen", {}, ternario(2 * mol["Al2O3"], mol["FeOT"] + mol["TiO2"], mol["MgO"])),
    ("pearce_cann", {"kind": "Ti-Zr-Y"}, ternario(120, TI / 100, 60)),
    ("pearce_cann", {"kind": "Ti-Zr-Sr"}, ternario(120, TI / 100, 200)),
    ("pearce_cann", {"kind": "Ti-Zr"}, (120, TI)),
    ("wood", {"kind": "Th-Hf-Ta"}, ternario(2, 1, 0.5)),
    ("meschede", {}, ternario(30, 16, 20)), ("shervais", {}, (TI / 1000, 250)),
    ("cabanis", {}, ternario(1, 20 / 15, 1)), ("mullen", {}, ternario(2, 1.5, 3)),
    ("cr_y", {}, (20, 150)), ("tkp", {}, ternario(1, 1.5, 0.3)),
    ("taktip", {}, (1.5 / 0.3, 1 / 4)),
    ("pearce_granite", {"kind": "Rb-(Y+Nb)"}, (28, 60)),
    ("pearce_granite", {"kind": "Nb-Y"}, (20, 8)),
    ("pearce_granite", {"kind": "Ta-Yb"}, (2, 0.5)),
    ("harris", {}, ternario(3, 2, 1.5)), ("sr_y", {}, (20, 20)),
    ("la_yb", {}, (2 / 0.22, (10 / 0.329) / (2 / 0.22))),
    ("scatter", {}, (50, 6)), ("ternary", {}, ternario(60, 200, 400)),
    ("cl_so4_hco3", {}, ternario(100, 300, 200)), ("cl_li_b", {}, ternario(1, 3, 1)),
    ("na_k_mg", {}, ternario(0.2, 0.4, 2)),
]


@pytest.mark.parametrize("nombre,args,esperado", CONOCIDAS)
def test_posicion_conocida(nombre, args, esperado, motor):
    diagrama = DIAGRAMAS[nombre]
    muestra = AGUA if diagrama["tabla"] == "aguas" else MUESTRA
    info = abrir(motor, f"M,{','.join(muestra)}\na,{','.join(map(str, muestra.values()))}\n")
    opciones = {"closure": False} if "closure" in diagrama["opciones"] else {}
    motor.graficar(pedido(diagrama, info, args=args, grupo=None, opciones=opciones))
    assert puntos(motor)[-1] == pytest.approx(esperado, rel=2e-3)


def test_spider_posiciones(motor):
    """Condrito C1 de Sun y McDonough (1989): La 0,237, Ce 0,612 y Yb 0,170 ppm."""
    info = abrir(motor, "M,La,Ce,Yb\na,10,25,2\n")
    motor.graficar(pedido(DIAGRAMAS["spider"], info, args={"elements": ["La", "Ce", "Yb"]},
                          grupo=None))
    alturas = [np.asarray(linea.get_ydata(), dtype=float)
               for linea in motor._estado["fig"].axes[0].get_lines()]
    assert any(len(y) == 3 and np.allclose(y, [10 / 0.237, 25 / 0.612, 2 / 0.17], rtol=1e-3)
               for y in alturas)


def test_piper_posiciones(motor):
    """Agua con proporciones exactas: Ca 50, Mg 25 y Na + K 25 % meq."""
    fila = {"Ca": 40.078, "Mg": 12.1525, "Na": 22.99, "K": 0, "Cl": 70.9, "SO4": 48.03,
            "HCO3": 61.017}
    info = abrir(motor, f"M,{','.join(fila)}\na,{','.join(map(str, fila.values()))}\n")
    motor.graficar(pedido(DIAGRAMAS["piper"], info, grupo=None))
    lineas = motor._estado["fig"].axes[0].get_lines()[-3:]
    x, y = (float(v[0]) for v in lineas[0].get_data())
    # Triángulo de cationes: Ca a la izquierda, Mg arriba, Na + K a la derecha
    lado = y / (0.25 * math.sqrt(3) / 2)
    assert x / lado == pytest.approx(0.25 + 0.25 / 2, abs=2e-3)
