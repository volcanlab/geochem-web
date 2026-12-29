"""Pruebas del motor en Python normal: lectura, conteos, avisos, código y errores."""

import io
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET  # solo lee SVG generados por estas pruebas

import numpy as np
import pandas as pd
import pytest

from comun import (AUTO, DIAGRAMAS, FUENTES, RECURSOS, cargar_motor, ejemplo, escribir,
                   pedido, variantes)

FACTOR_FE = 0.8998


@pytest.fixture(scope="module")
def motor():
    return cargar_motor()


def abrir(motor, texto, nombre="prueba.csv", **opciones):
    contenido = texto if isinstance(texto, bytes) else texto.encode("utf-8")
    return motor.abrir_tabla(contenido, nombre, {**AUTO, **opciones})


def abrir_ejemplo(motor, diagrama):
    archivo = ejemplo(diagrama)
    return motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, AUTO)


ROCAS = """Muestra,Grupo,SiO2,TiO2,Al2O3,FeOT,MnO,MgO,CaO,Na2O,K2O,P2O5,Rb,Ba,Sr
A,Norte,50,1.2,16,10,0.18,8,11,2.5,0.6,0.2,10,200,400
B,Norte,55,1.0,17,8,0.15,5,8,3.5,1.4,0.2,30,300,500
C,Sur,60,0.8,16.5,6,0.1,3,6,4,2.2,0.2,60,500,450
D,Sur,70,0.4,14.5,3,0.06,1,2.5,4,3.8,0.1,120,700,200
"""


# --- Los 35 diagramas -------------------------------------------------------

@pytest.mark.parametrize("nombre,args", list(variantes()))
@pytest.mark.parametrize("agrupar", [True, False])
def test_dibuja_todas_las_muestras_del_ejemplo(nombre, args, agrupar, motor):
    diagrama = DIAGRAMAS[nombre]
    info = abrir_ejemplo(motor, diagrama)
    cambios = {} if agrupar else {"grupo": None}
    salida = motor.graficar(pedido(diagrama, info, args=args, **cambios))
    dibujadas = salida["conteo"]["dibujadas"]
    # Las rocas ácidas no tienen posición en la proyección Ne-Di-Qz ni el tetraedro 2D
    # siempre separa: allí basta con que lo no dibujado esté informado.
    informadas = sum(int(n) for n in re.findall(
        r"^(\d+) samples out of \d+ (?:plot outside|have normative|cannot|have only)",
        salida["original"], re.M))
    assert dibujadas + informadas == info["filas"]
    assert dibujadas > 0
    json.dumps(salida, allow_nan=False)
    ET.fromstring(salida["svg"])


@pytest.mark.parametrize("nombre,args", list(variantes()))
def test_codigo_equivalente_da_la_misma_figura(nombre, args, motor, tmp_path):
    """El código mostrado se ejecuta tal cual y produce el mismo PNG que la página."""
    diagrama = DIAGRAMAS[nombre]
    info = abrir_ejemplo(motor, diagrama)
    salida = motor.graficar(pedido(diagrama, info, args=args))
    esperado = motor.exportar("png")
    archivo = ejemplo(diagrama)
    (tmp_path / archivo).write_bytes((FUENTES / archivo).read_bytes())
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(esperado)
    ET.parse(tmp_path / f"{salida['nombre']}.svg")


def ejecutar(codigo, carpeta):
    assert codigo["en"] != codigo["es"]
    codigo = codigo["en"]
    (carpeta / "grafico.py").write_text(codigo, encoding="utf-8")
    proceso = subprocess.run([sys.executable, "grafico.py"], cwd=carpeta, text=True,
                             capture_output=True, env={**os.environ, "MPLBACKEND": "Agg"})
    assert proceso.returncode == 0, proceso.stderr + codigo


def pixeles(png):
    import matplotlib.image as mpimg
    return mpimg.imread(io.BytesIO(png)).tobytes()


@pytest.mark.parametrize("nombre,args", list(variantes()))
def test_tamano_de_figura(nombre, args, motor, tmp_path):
    """Con un tamaño propio no se pierden muestras, y el código también lo repite."""
    diagrama = DIAGRAMAS[nombre]
    if "tamano" not in diagrama["opciones"]:
        return
    info = abrir_ejemplo(motor, diagrama)
    biblioteca = motor.graficar(pedido(diagrama, info, args=args, opciones={"tamano": []}))
    propia = motor.graficar(pedido(diagrama, info, args=args, opciones={"tamano": ["9", "7"]}))
    assert propia["conteo"] == biblioteca["conteo"]
    assert "plt.subplots" in propia["codigo"]["en"]
    assert "plt.subplots" not in biblioteca["codigo"]["en"]
    esperado = motor.exportar("png")
    archivo = ejemplo(diagrama)
    (tmp_path / archivo).write_bytes((FUENTES / archivo).read_bytes())
    ejecutar(propia["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{propia['nombre']}.png").read_bytes()) == pixeles(esperado)


def test_shand_no_recorta_los_nombres(motor):
    """Con leyenda externa, los nombres de los campos caben dentro de los ejes."""
    info = abrir_ejemplo(motor, DIAGRAMAS["shand"])
    motor.graficar(pedido(DIAGRAMAS["shand"], info))
    ax = motor._estado["fig"].axes[0]
    marco = ax.get_window_extent()
    for texto in ax.texts:
        caja = texto.get_window_extent()
        assert marco.x0 <= caja.x0 and caja.x1 <= marco.x1, texto.get_text()


def test_exportar_svg_y_png(motor):
    info = abrir(motor, ROCAS)
    motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    editable = motor.exportar("svg", "none").decode()
    trazos = motor.exportar("svg", "path").decode()
    assert "<text" in editable and "Basalt" in editable and "<image" not in editable
    assert "<text" not in trazos
    png = motor.exportar("png")
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    # pHYs: 300 puntos por pulgada son 11811 por metro
    posicion = png.index(b"pHYs") + 4
    assert int.from_bytes(png[posicion:posicion + 4], "big") == 11811


def test_leyenda_externa_completa(motor):
    """Un nombre de grupo muy largo ensancha la figura en vez de cortarse."""
    largo = "Complejo volcánico con un nombre muy largo para la leyenda externa"
    anchos = []
    for nombre in ("Norte", largo):
        info = abrir(motor, ROCAS.replace("Norte", nombre))
        motor.graficar(pedido(DIAGRAMAS["TAS"], info))
        svg = ET.fromstring(motor.exportar("svg"))
        anchos.append(float(svg.get("width").removesuffix("pt")))
    assert anchos[1] > anchos[0] + 150


# --- Lectura ----------------------------------------------------------------

def test_punto_y_coma_y_coma_decimal_dan_la_misma_figura(motor):
    info = abrir(motor, ROCAS)
    motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    con_punto = motor.exportar("png")
    europeo = ROCAS.replace(",", ";").replace(".", ",")
    info = abrir(motor, europeo)
    assert (info["lectura"]["separador"], info["lectura"]["decimal"]) == (";", ",")
    motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    assert motor.exportar("png") == con_punto


def test_coma_decimal_con_limite_de_deteccion(motor):
    """'<0,5' no debe convertir en faltantes los demás valores de su columna."""
    texto = "M;G;La;Yb\nA;x;12,5;2,1\nB;x;<0,5;1,9\nC;y;20,1;2,2\n"
    info = abrir(motor, texto)
    plan = motor.planificar(pedido(DIAGRAMAS["la_yb"], info))
    assert plan["comas"] == ["La"]
    datos = motor.preparar_datos(plan)
    assert datos["La"].tolist() == [12.5, 0.25, 20.1]
    assert motor.graficar(pedido(DIAGRAMAS["la_yb"], info))["conteo"]["dibujadas"] == 3


def test_comas_sin_elegir_decimal_se_avisan(motor):
    info = abrir(motor, "M;G;La;Yb\nA;x;12,5;2,1\nB;y;15,5;1,9\n", decimal=".")
    assert info["columnas"][2]["con_coma"] == 2
    salida = motor.graficar(pedido(DIAGRAMAS["la_yb"], info))
    assert salida["conteo"]["dibujadas"] == 0
    assert "No se dibujó ninguna muestra" in textos(salida)
    assert "elige «coma»" in textos(salida)


def test_tabulador_latin1_y_bom(motor):
    info = abrir(motor, "Muestra\tVolcán\tLa\tYb\nA\tÑuñoa\t12\t2\n".encode("latin-1"))
    assert info["lectura"]["codificacion"] == "latin-1"
    assert info["lectura"]["separador"] == "\t"
    assert info["vista"][0][1] == "Ñuñoa"
    info = abrir(motor, b"\xef\xbb\xbf" + ROCAS.encode())
    assert info["columnas"][0]["nombre"] == "Muestra"


def test_latin1_codigo_equivalente(motor, tmp_path):
    contenido = "Muestra;Volcán;La;Yb\nA;Ñuñoa;12,5;<2,2\nB;Láscar;22,5;2\n;;;\n".encode("latin-1")
    info = abrir(motor, contenido, "dátos raros.csv")
    salida = motor.graficar(pedido(DIAGRAMAS["la_yb"], info))
    (tmp_path / "dátos raros.csv").write_bytes(contenido)
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


def test_excel(motor, tmp_path):
    destino = tmp_path / "rocas.xlsx"
    with pd.ExcelWriter(destino) as libro:
        pd.DataFrame({"nota": ["nada"]}).to_excel(libro, sheet_name="Portada", index=False)
        pd.read_csv(io.StringIO(ROCAS)).to_excel(libro, sheet_name="Datos", index=False)
    info = abrir(motor, destino.read_bytes(), "rocas.xlsx", hoja="Datos")
    assert info["lectura"]["hojas"] == ["Portada", "Datos"]
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info))
    assert salida["conteo"]["dibujadas"] == 4
    assert "geochem[excel]" in salida["codigo"]["en"]
    ejecutar(salida["codigo"], tmp_path)
    assert pixeles((tmp_path / f"{salida['nombre']}.png").read_bytes()) == pixeles(
        motor.exportar("png"))


@pytest.mark.parametrize("contenido,nombre,parte", [
    (b"", "a.csv", "vacío"), (b"  \n \n", "a.csv", "vacío"),
    (b"SiO2,K2O\n", "a.csv", "ninguna fila"),
    ("a,b\n1,2\n".encode("utf-16"), "a.csv", "UTF-16"),
    (b"no es un libro", "a.xlsx", "no es un libro .xlsx"),
    (b"a,b\n1,2\n1,2,3\n", "a.csv", "La fila 3"),
    (b"a,b\n1,2,3\n1,2,3\n", "a.csv", None),
])
def test_archivos_problematicos(contenido, nombre, parte, motor):
    respuesta = json.loads(motor.atender(
        "abrir", json.dumps({"nombre": nombre, "opciones": AUTO}), contenido))
    if parte is None:
        assert respuesta["ok"]
        assert "más celdas" in textos(respuesta["resultado"])
    else:
        assert not respuesta["ok"] and parte in escribir(respuesta["error"])


def test_columnas_repetidas(motor):
    info = abrir(motor, "SiO2,K2O,SiO2\n50,1,51\n")
    assert "repetidas" in textos(info)


# --- Reconocimiento -------------------------------------------

def automatico(motor, columna, contexto="rocas", espacios=True, variantes=True):
    """Componente que se asigna solo a una columna, o None."""
    r = motor.reconocer([columna], contexto, espacios, variantes)
    return next(iter({**r["exactas"], **r["renombradas"]}), None)


@pytest.mark.parametrize("columna,contexto,componente", [
    ("SiO2 (wt%)", "rocas", "SiO2"), ("sio2", "rocas", "SiO2"), ("SIO2", "rocas", "SiO2"),
    ("SiO₂", "rocas", "SiO2"), ("Al2O3_wt%", "rocas", "Al2O3"), ("TiO2 [%]", "rocas", "TiO2"),
    ("Si O2", "rocas", "SiO2"), (" SiO2 ", "rocas", "SiO2"), ("Rb_ppm", "rocas", "Rb"),
    ("Zr (µg/g)", "rocas", "Zr"), ("ZR", "rocas", "Zr"), ("Co (ppm)", "rocas", "Co"),
    ("feot", "rocas", "FeOT"), ("Cl (mg/L)", "mg/L", "Cl"), ("hco3", "mg/L", "HCO3"),
    ("Li (mg/L)", "mg/L", "Li"), ("PH", "mg/L", "pH"),
])
def test_variantes_inequivocas(columna, contexto, componente, motor):
    assert automatico(motor, columna, contexto) == componente
    if columna != columna.strip():
        assert automatico(motor, columna, contexto, espacios=False) is None
    else:
        assert automatico(motor, columna, contexto, variantes=False) is None


@pytest.mark.parametrize("columna,contexto,componente,motivo", [
    ("K2O ppm", "rocas", "K2O", "unidad"), ("La (ppb)", "rocas", "La", "unidad"),
    ("Cr (wt%)", "rocas", "Cr", "unidad"), ("SiO2 (mg/L)", "rocas", "SiO2", "unidad"),
    ("Fe2O3T", "rocas", "FeOT", "fe2o3t"), ("Fe2O3(T) (wt%)", "rocas", "FeOT", "fe2o3t"),
    ("Fe2O3T (ppm)", "rocas", "FeOT", "fe2o3t"),
    ("FeO*", "rocas", "FeOT", "sinonimo"), ("FeOtot", "rocas", "FeOT", "sinonimo"),
    ("HCO3-", "mg/L", "HCO3", "sinonimo"), ("Ca2+", "mg/L", "Ca", "sinonimo"),
    ("SO42-", "mg/L", "SO4", "sinonimo"), ("CO", "rocas", "Co", "ambigua"),
    ("HF", "rocas", "Hf", "ambigua"), ("ND", "rocas", "Nd", "ambigua"),
    ("Cl (ppm)", "mg/L", "Cl", "ppm_agua"), ("Li (ppb)", "mg/L", "Li", "unidad"),
    ("Li (mg/L)", "ug/L", "Li", "unidad"), ("Ca (meq/L)", "mg/L", "Ca", "unidad"),
    ("Ca (mg/L)", "meq/L", "Ca", "unidad"), ("Ca (mmol/L)", "mg/L", "Ca", "unidad"),
])
def test_lo_dudoso_no_se_usa(columna, contexto, componente, motivo, motor):
    r = motor.reconocer([columna], contexto, True, True)
    assert not r["exactas"] and not r["renombradas"]
    pendiente, = r["pendientes"]
    assert (pendiente["componente"], pendiente["motivo"]) == (componente, motivo)


@pytest.mark.parametrize("columna,contexto", [("Li (ppb)", "ug/L"), ("B (µg/L)", "ug/L"),
                                              ("Cl (mg/L)", "ug/L"), ("Ca (meq/L)", "meq/L")])
def test_unidades_de_aguas_segun_la_opcion(columna, contexto, motor):
    assert automatico(motor, columna, contexto) == columna.split()[0]


@pytest.mark.parametrize("columna", ["Muestra", "Volcán", "x", "y", "k", "LOI", "Total", "AuX",
                                     "87Sr/86Sr", "Zr/Y", "Edad (Ma)", "Mg#", "SiO2 mol%"])
def test_desconocidas_se_ignoran(columna, motor):
    assert motor.reconocer([columna], "rocas", True, True)["desconocidas"] == [columna]


def test_y_con_x_es_ambigua(motor):
    solo = motor.reconocer(["Y", "Nb"], "rocas", True, True)
    assert set(solo["exactas"]) == {"Y", "Nb"}
    con_x = motor.reconocer(["X", "Y", "Nb"], "rocas", True, True)
    assert set(con_x["exactas"]) == {"Nb"} and con_x["pendientes"][0]["motivo"] == "coordenada"
    con_unidad = motor.reconocer(["X", "Y", "Y (ppm)"], "rocas", True, True)
    assert con_unidad["renombradas"] == {"Y": "Y (ppm)"}


def test_dos_variantes_no_se_eligen_solas(motor):
    r = motor.reconocer(["sio2", "SiO2 (wt%)"], "rocas", True, True)
    assert not r["renombradas"] and {p["motivo"] for p in r["pendientes"]} == {"varias"}
    exacta = motor.reconocer(["SiO2", "sio2", "Fe2O3T", "FeOT"], "rocas", True, True)
    assert not exacta["pendientes"]
    assert [item["columna"] for item in exacta["relegadas"]] == ["sio2", "Fe2O3T"]


# --- Avisos -----------------------------------------------------------------

def textos(salida):
    return " | ".join(escribir(aviso) for aviso in salida["avisos"])


def test_aviso_de_hierro_con_un_oxido(motor):
    texto = ROCAS.replace("FeOT", "FeO,Fe2O3").replace(",10,0.18", ",9,1,0.18")
    for valor in (",8,0.15", ",6,0.1,", ",3,0.06"):
        texto = texto.replace(valor, "," + valor)
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], abrir(motor, texto)))
    assert "un solo óxido de hierro: 3" in textos(salida)
    assert "only from Fe2O3" in salida["original"]
    assert "FeOT was calculated with one oxide" in salida["original"]


def test_aviso_de_negativos_y_faltantes(motor):
    texto = ROCAS.replace("55,1.0", "-9999,1.0").replace("2.2,0.2", ",0.2")
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], abrir(motor, texto)))
    assert "Valores negativos o infinitos en SiO2 (1)" in textos(salida)
    assert "Muestras no graficadas" in textos(salida)
    assert salida["conteo"]["dibujadas"] == 2


def test_aviso_de_balance_ionico(motor):
    diagrama = DIAGRAMAS["piper"]
    salida = motor.graficar(pedido(diagrama, abrir_ejemplo(motor, diagrama)))
    assert "Balance iónico: muestras con error superior al 5 %: 1" in textos(salida)
    assert "1 of the 14" in salida["original"]


def test_sin_hierro_dibuja_sin_normalizar(motor):
    """Aunque preproc cree FeOT vacío, TAS conserva las coordenadas originales."""
    tabla = pd.read_csv(io.StringIO(ROCAS)).drop(columns="FeOT").to_csv(index=False)
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], abrir(motor, tabla)))
    assert salida["conteo"]["dibujadas"] == 4
    assert "sin normalizar a 100 wt%" in textos(salida)


@pytest.mark.parametrize("nombre", ["scatter", "harker", "TAS", "ternary", "spider"])
def test_muestras_sin_grupo_se_avisan_una_vez(nombre, motor):
    info = abrir(motor, ROCAS.replace("A,Norte", "A,"))
    salida = motor.graficar(pedido(DIAGRAMAS[nombre], info))
    assert textos(salida).count("Others") == 1
    assert salida["conteo"]["dibujadas"] == 4
    assert all(not panel["excluded"] for panel in salida["muestras"])


def test_muestras_fuera_de_los_ejes(motor):
    salida = motor.graficar(pedido(DIAGRAMAS["TAS"], abrir(
        motor, ROCAS + "E,Sur,98,0.1,0.5,0.3,0.01,0.1,0.1,0.1,0.1,0.01,1,2,3\n")))
    assert salida["conteo"] == {"dibujadas": 5, "fuera": 0}
    assert salida["muestras"][0]["outside_axes"] == []
    assert motor._estado["fig"].axes[0].get_xlim()[1] >= 98


def test_ningun_mensaje_queda_sin_traducir(motor):
    """Tablas dañadas en todos los diagramas: cada aviso debe tener explicación."""
    azar = np.random.default_rng(3)
    sin_traducir = set()
    for nombre, args in variantes():
        diagrama = DIAGRAMAS[nombre]
        for ronda in range(4):
            tabla = pd.read_csv(FUENTES / ejemplo(diagrama), dtype=str)
            for columna in tabla.columns[2:]:
                for valor in ("", "0", "-5", "<0.2", "n.d.")[:ronda + 2]:
                    tabla.loc[azar.integers(len(tabla)), columna] = valor
            tabla.loc[1, tabla.columns[1]] = ""
            info = abrir(motor, tabla.to_csv(index=False))
            extra = {}
            if ronda == 3 and nombre == "spider":
                extra = {"calc_from_oxides": True, "max_gap": 1, "mode": "both"}
            respuesta = json.loads(motor.atender("graficar", json.dumps(
                pedido(diagrama, info, args=args, opciones=extra))))
            if not respuesta["ok"]:
                assert escribir(respuesta["error"]).startswith(("La columna", "Ninguna"))
                continue
            for aviso in respuesta["resultado"]["avisos"]:
                if aviso["clave"] == "a.sin_traducir" or "especial" in escribir(aviso):
                    sin_traducir.add(aviso["original"])
    assert not sin_traducir


# --- Errores y seguridad ----------------------------------------------------

@pytest.mark.parametrize("cambio,parte", [
    ({"diagrama": "os.system"}, "no está en el catálogo"),
    ({"diagrama": "preproc"}, "no está en el catálogo"),
    ({"opciones": {"fmt_plt": {}}}, "no tiene"),
    ({"opciones": {"ms": "grande"}}, "necesita un número"),
    ({"opciones": {"ms": 1000}}, "entre 1 y 20"),
    ({"opciones": {"esquema_tas": "otro"}}, "no válido"),
    ({"grupo": "no existe"}, "no está en la tabla"),
])
def test_pedidos_no_validos(cambio, parte, motor):
    info = abrir(motor, ROCAS)
    malo = pedido(DIAGRAMAS["TAS"], info)
    malo.update({**cambio, "opciones": cambio.get("opciones", {})})
    respuesta = json.loads(motor.atender("graficar", json.dumps(malo)))
    assert not respuesta["ok"] and parte in escribir(respuesta["error"])


def test_la_norma_exige_elegir_el_hierro(motor):
    diagrama = DIAGRAMAS["barker"]
    sin_elegir = pedido(diagrama, abrir_ejemplo(motor, diagrama))
    sin_elegir["opciones"] = {}
    with pytest.raises(motor.ErrorGUI, match="Elige el estado de oxidación"):
        motor.graficar(sin_elegir)


def test_los_textos_del_archivo_no_se_ejecutan(motor, tmp_path):
    """Nombres con comillas y código quedan como textos en el programa y en el SVG."""
    raro = '"""\'+__import__(\'os\').system(\'touch hackeado\')+\'<script>alert(1)</script>'
    tabla = pd.read_csv(io.StringIO(ROCAS)).rename(columns={"Grupo": raro, "Rb": raro + "2"})
    tabla[raro] = ["<img src=x onerror=alert(1)>", "b'\"", "c", "c"]
    contenido = tabla.to_csv(index=False)
    info = abrir(motor, contenido, "raro'\".csv")
    datos = pedido(DIAGRAMAS["scatter"], info, grupo=raro,
                   args={"x_col": "col:SiO2", "y_col": f"col:{raro}2"})
    salida = motor.graficar(datos)
    (tmp_path / "raro'\".csv").write_text(contenido)
    ejecutar(salida["codigo"], tmp_path)
    assert not (tmp_path / "hackeado").exists()
    svg = motor.exportar("svg").decode()
    assert "<script" not in svg and "<img" not in svg
    ET.fromstring(svg)
    assert re.fullmatch(r"[\w\-]+", salida["nombre"])


def test_demasiados_grupos(motor):
    filas = "\n".join(f"{i},{50 + i / 10},1" for i in range(60))
    info = abrir(motor, f"n,SiO2,MgO\n{filas}\n")
    with pytest.raises(motor.ErrorGUI, match="de 1 a 50"):
        motor.graficar(pedido(DIAGRAMAS["scatter"], info, grupo="n"))


def test_aviso_antes_de_fallar(motor, monkeypatch):
    info = abrir(motor, "SiO2,Na2O,K2O,FeO\n50,3,2,6\n")

    def falla(*args, **kwargs):
        raise ValueError("fallo posterior")

    monkeypatch.setitem(motor._funciones, "TAS", falla)
    solicitud = pedido(DIAGRAMAS["TAS"], info, grupo=None)
    salida = json.loads(motor.atender("graficar", json.dumps(solicitud)))
    assert not salida["ok"] and "fallo posterior" in salida["error"]["original"]
    assert any(a["clave"] == "m.single_oxide" for a in salida["error"]["avisos"])


def test_catalogo_de_otra_version(motor):
    otro = json.dumps({**RECURSOS, "version": "9.9"})
    with pytest.raises(motor.ErrorGUI, match="9.9"):
        motor.configurar(otro)
