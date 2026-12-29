"""Compara el catálogo con la rueda de geochem instalada.

Falla si sobra o falta una función, una clave de fmt u opt, o un argumento, y si un
valor por defecto no es el de la biblioteca.
"""

import importlib
import inspect
import json
import pkgutil
import re

import matplotlib

matplotlib.use("Agg")

import geochem
import geochem.plt as gc
import matplotlib.pyplot as plt
import pandas as pd
import pytest

from comun import CATALOGO, DIAGRAMAS, FUENTES, RECURSOS, cargar_motor, ejemplo, pedido, variantes

# Reciben una tabla, pero no son diagramas de alto nivel para el menú
NO_DIAGRAMAS = {
    "spider_norm": "calcula una tabla y no dibuja",
    "yoder_tilley_norm": "calcula una tabla y no dibuja",
    "spiderplot": "primitiva de spider: valores ya normalizados",
    "stiff_sample": "primitiva de stiff: una sola muestra",
}


def funciones_con_tabla() -> set:
    """Funciones públicas definidas en geochem.plt cuyo primer argumento es 'data'."""
    halladas = set()
    for nombre, objeto in vars(gc).items():
        if (nombre.startswith("_") or not inspect.isfunction(objeto)
                or not objeto.__module__.startswith("geochem.plt.")):
            continue
        if next(iter(inspect.signature(objeto).parameters), None) == "data":
            halladas.add(nombre)
    return halladas


def test_version_unica():
    config = json.loads((FUENTES / "config.json").read_text(encoding="utf-8"))
    assert geochem.__version__ == config["geochem"] == CATALOGO["version_geochem"]


def test_no_falta_ni_sobra_ninguna_funcion():
    ids = [diagrama["id"] for diagrama in CATALOGO["diagramas"]]
    assert len(ids) == len(set(ids)) == 35
    assert set(ids) == funciones_con_tabla() - set(NO_DIAGRAMAS)
    assert set(NO_DIAGRAMAS) <= funciones_con_tabla()


def test_familias_y_referencias_existen():
    familias = set(CATALOGO["familias"])
    assert {d["familia"] for d in DIAGRAMAS.values()} == familias
    assert {r["id"] for d in DIAGRAMAS.values() for r in d["referencias"]} == set(
        CATALOGO["referencias"])


@pytest.mark.parametrize("nombre", DIAGRAMAS)
def test_argumentos_y_retorno(nombre):
    firma = inspect.signature(getattr(gc, nombre))
    propios = [p for p in firma.parameters if p not in ("data", "fmt", "opt", "ax")]
    argumentos = DIAGRAMAS[nombre]["argumentos"]
    assert [arg["nombre"] for arg in argumentos] == propios
    for arg in argumentos:
        defecto = firma.parameters[arg["nombre"]].default
        if arg["tipo"] == "opcion" and defecto is not inspect.Parameter.empty:
            assert arg["defecto"] == defecto
    esperado = plt.Figure if DIAGRAMAS[nombre]["retorno"] == "Figure" else plt.Axes
    assert firma.return_annotation is esperado


@pytest.fixture(scope="module")
def motor():
    return cargar_motor()


@pytest.fixture
def espia(monkeypatch):
    """Registra las claves y los valores por defecto que declara cada función."""
    registro = []
    original = importlib.import_module("geochem.plt._common")._options

    def _options(name, defaults, user, others=()):
        # Solo cuenta la función pública, no las plantillas y bases que ella llama
        registro.append((inspect.stack()[1].function, name, dict(defaults), set(others)))
        return original(name, defaults, user, others)

    for modulo in pkgutil.iter_modules(gc.__path__):
        cargado = importlib.import_module(f"geochem.plt.{modulo.name}")
        if hasattr(cargado, "_options"):
            monkeypatch.setattr(cargado, "_options", _options)
    return registro


def _claves(registro, nombre, destino):
    for funcion, tipo, defectos, otras in registro:
        if tipo == destino and funcion in (nombre, "_plot", "_spider_options",
                                           "_spider_formats", "_plot_diagram"):
            return defectos, otras
    # Funciones que delegan en una ayudante privada
    for _, tipo, defectos, otras in registro:
        if tipo == destino:
            return defectos, otras
    raise AssertionError(f"{nombre} no declara {destino}")


@pytest.mark.parametrize("nombre", DIAGRAMAS)
def test_claves_de_fmt_y_opt(nombre, motor, espia):
    diagrama = DIAGRAMAS[nombre]
    archivo = ejemplo(diagrama)
    info = motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, {})
    motor.graficar(pedido(diagrama, info))
    sin_mostrar = CATALOGO["no_expuestas"]
    ocultas = set(sin_mostrar["comunes"]) | set(sin_mostrar.get(nombre, []))
    if nombre != "spider":
        ocultas |= set(sin_mostrar["todas_menos_spider"])
    for destino in ("fmt", "opt"):
        defectos, otras = _claves(espia, nombre, destino)
        propias = {CATALOGO["opciones"][o]["clave"]: valor
                   for o, valor in diagrama["opciones"].items()
                   if CATALOGO["opciones"][o]["destino"] == destino}
        conocidas = set(defectos) | otras
        assert set(propias) <= conocidas, "opciones que geochem no conoce"
        assert conocidas - set(propias) <= ocultas, "opciones nuevas sin catalogar"
        for clave, valor in propias.items():
            if clave in defectos and clave != "title":
                real = defectos[clave]
                assert valor == (list(real) if isinstance(real, tuple) else real), clave


def _imagen(motor, diagrama, archivo, info, **directo):
    """Dibuja con geochem, sin pasar por las opciones de la página, y da los píxeles."""
    plan = motor.planificar(pedido(diagrama, info))
    datos = motor.preparar_datos(plan)
    resultado = getattr(gc, diagrama["id"])(
        datos, **plan["args"], fmt={**plan["fmt"], **directo.get("fmt", {})},
        opt={**plan["opt"], **directo.get("opt", {})})
    figura = resultado if diagrama["retorno"] == "Figure" else resultado.figure
    pixeles = motor._guardar(figura, "png")
    plt.close("all")
    return pixeles


@pytest.mark.parametrize("nombre", DIAGRAMAS)
def test_los_valores_por_defecto_son_los_de_geochem(nombre, motor, capsys):
    """Escribir todos los valores del catálogo debe dar la misma figura que omitirlos."""
    diagrama = DIAGRAMAS[nombre]
    archivo = ejemplo(diagrama)
    info = motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, {})
    directo = {"fmt": {}, "opt": {}}
    for opcion, valor in diagrama["opciones"].items():
        definicion = CATALOGO["opciones"][opcion]
        if opcion != "title" and definicion["destino"] != "figura":
            directo[definicion["destino"]][definicion["clave"]] = valor
    assert _imagen(motor, diagrama, archivo, info) == _imagen(
        motor, diagrama, archivo, info, **directo)
    assert "unknown" not in capsys.readouterr().out


@pytest.mark.parametrize("nombre", DIAGRAMAS)
def test_cada_valor_de_opcion_funciona(nombre, motor):
    """Ningún valor del catálogo es rechazado o ignorado por geochem."""
    diagrama = DIAGRAMAS[nombre]
    archivo = ejemplo(diagrama)
    info = motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, {})
    pruebas = []
    for opcion, defecto in diagrama["opciones"].items():
        definicion = CATALOGO["opciones"][opcion]
        if definicion["tipo"] == "booleano":
            pruebas.append((opcion, not defecto))
        elif definicion["tipo"] == "opcion":
            pruebas += [(opcion, o["valor"]) for o in definicion["opciones"]]
        elif definicion["tipo"] == "varias":
            pruebas += [(opcion, [o["valor"]]) for o in definicion["opciones"]]
        elif definicion["tipo"] == "hierro":
            pruebas += [(opcion, v) for v in ("lemaitre_volcanic", "lemaitre_plutonic",
                                              {"razon": 0.15})]
    for opcion, valor in pruebas:
        resultado = motor.graficar(pedido(diagrama, info, opciones={opcion: valor}))
        assert "unknown" not in resultado["original"], (opcion, valor)


@pytest.mark.parametrize("nombre,args", list(variantes()))
def test_columnas_requeridas_son_las_justas(nombre, args, motor):
    """Con solo las columnas requeridas dibuja; sin una de ellas, geochem falla."""
    diagrama = DIAGRAMAS[nombre]
    if diagrama["tabla"] == "general" or nombre == "spider":
        return
    archivo = ejemplo(diagrama)
    info = motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, {})
    completo = pedido(diagrama, info, args=args)
    requeridas, _, _ = motor._columnas(diagrama, completo["args"], completo["opciones"])
    planas = [c for item in requeridas
              for c in (item["una_de"] if isinstance(item, dict) else [item])]
    plan = motor.planificar(completo)
    tabla = pd.read_csv(FUENTES / archivo, dtype=str)
    grupo = tabla.columns[1]
    justa = tabla[[c for c in tabla.columns if c in (tabla.columns[0], grupo, *planas)]]
    info = motor.abrir_tabla(justa.to_csv(index=False).encode(), archivo, {})
    assert motor.graficar(pedido(diagrama, info, args=args))["conteo"]["dibujadas"] > 0
    motor.abrir_tabla((FUENTES / archivo).read_bytes(), archivo, {})
    for item in requeridas:
        fuera = item["una_de"] if isinstance(item, dict) else [item]
        datos = motor.preparar_datos(plan).drop(columns=fuera, errors="ignore")
        with pytest.raises((ValueError, KeyError)):
            getattr(gc, nombre)(pd.DataFrame(datos), **plan["args"], fmt={"show": False},
                                opt=plan["opt"])
        plt.close("all")


# --- Textos -----------------------------------------------------------------

def test_los_dos_idiomas_tienen_las_mismas_claves():
    en, es = RECURSOS["textos"]["en"], RECURSOS["textos"]["es"]
    assert set(en) == set(es)
    assert all(valor.strip() for valor in [*en.values(), *es.values()])
    for clave in en:
        marcas = [set(re.findall(r"\{(\w+)\}", textos[clave])) for textos in (en, es)]
        if not clave.startswith(("m.", "d.")):  # en inglés, el mensaje o alcance original
            assert marcas[0] == marcas[1], clave
    acentos = {c: v for c, v in en.items() if re.search(r"[áéíóúñ¿¡]", v)}
    assert set(acentos) == {"u.idioma", "u.idioma.aria"} & set(acentos)


def claves_usadas() -> set:
    """Todas las claves que pueden pedir el catálogo, los mensajes, el motor y la página."""
    usadas = {f"fam.{familia}" for familia in CATALOGO["familias"]}
    for nombre, diagrama in DIAGRAMAS.items():
        usadas |= {f"d.{nombre}.{campo}" for campo in ("nombre", "uso", "evitar")}
        for arg in diagrama["argumentos"]:
            base = f"arg.{nombre}.{arg['nombre']}"
            usadas |= ({f"{base}.etiqueta.{i}" for i in range(3)} if arg["tipo"] == "vertices"
                       else {f"{base}.etiqueta"})
            usadas |= {f"{base}.{o['valor']}" for o in arg.get("opciones", [])}
    for nombre, opcion in CATALOGO["opciones"].items():
        usadas |= {f"op.{nombre}"} | {f"op.{nombre}.{c}" for c in ("ayuda", "vacio")
                                      if opcion.get(c)}
        usadas |= {f"op.{nombre}.{o['valor']}" for o in opcion.get("opciones", [])}
    usadas |= {f"m.{codigo}" for codigo in RECURSOS["mensajes"]["codigos"]}
    usadas |= {clave for _, clave in RECURSOS["mensajes"]["errores"]}
    fuentes = "".join((FUENTES / archivo).read_text(encoding="utf-8")
                      for archivo in ("motor.py", "app.js", "plantilla.html"))
    usadas |= set(re.findall(r"""["'`]((?:[uaep]|dec)\.[a-z][\w.]*\w)["'`]""", fuentes))
    usadas |= {f"c.{clave}" for clave in re.findall(r"""nota\(["'](\w+)["']""", fuentes)}
    usadas |= {f"u.paso.{i}" for i in range(4)}
    usadas |= {f"u.col_{c}" for c in ("componente", "columna", "unidad", "rango", "vacias")}
    usadas |= {f"u.plantilla_{c}" for c in ("rocas", "aguas")}
    pasos = ("espacios", "nombres", "numeros", "feot")
    usadas |= {f"p.{p}" for p in pasos} | {f"p.{p}.ayuda" for p in pasos}
    usadas |= {f"dec.{motivo}" for motivo in ("sinonimo", "ambigua", "varias", "fe2o3t",
                                              "variante", "coordenada", "ppm_agua", "unidad")}
    return usadas


def test_no_faltan_ni_sobran_textos():
    assert claves_usadas() == set(RECURSOS["textos"]["en"])

def test_catalogo_publicado():
    rueda = gc.catalog()
    assert rueda["geochem_version"] == "0.9.2"
    assert list(DIAGRAMAS) == [d["id"] for d in rueda["diagrams"]]
    assert CATALOGO["referencias"] == rueda["references"]
    for d in rueda["diagrams"]:
        assert DIAGRAMAS[d["id"]]["scope"] == d["scope"]


def test_codigo_nuevo_conserva_texto(motor):
    registro = {"code": "nuevo", "text": "Original!", "level": "warning", "data": {"columns": None}}
    aviso, = motor.traducir_informe([registro])
    assert aviso["datos"]["original"] == "Original!"
    assert aviso["nivel"] == "aviso"
    assert aviso["clave"] == "a.sin_traducir"
    for idioma in ("es", "en"):
        assert motor.texto(aviso["clave"], aviso["datos"], idioma) == "Original!"


def test_referencias_dependen_del_esquema(motor):
    info = motor.abrir_tabla(b"SiO2,Na2O,K2O\n50,3,1\n", "x.csv", {})
    for esquema, ids in [("lemaitre", {"lemaitre1989"}),
                         ("cox_plutonic", {"cox1979", "wilson1989", "rollinson1993"})]:
        salida = motor.graficar(pedido(DIAGRAMAS["TAS"], info, grupo=None,
                                      opciones={"esquema_tas": esquema}))
        assert set(salida["referencias"]) == ids


def test_componentes_de_la_rueda(motor):
    assert motor.reconocer(["Au", "F"], "rocas", True, True)["exactas"] == {"Au": "Au", "F": "F"}
    listas = CATALOGO["listas_elementos"]
    assert listas["ree"] == [x for x in gc.catalog()["element_lists"]["REE"]
                             if x in listas["normalizables"]]
