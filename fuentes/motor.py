"""Motor de la página: lee la tabla, llama a geochem y explica lo que informa.

Se ejecuta en Pyodide, dentro de un Web Worker, y también en Python normal (pruebas).
No conoce el navegador: recibe bytes y diccionarios, y devuelve diccionarios que se
pueden convertir a JSON. Cada gráfico se describe con un plan, y ese mismo plan
produce la figura y el código equivalente que ve el estudiante.

Los avisos y errores salen como una clave y sus datos; el texto de cada idioma está en
textos.en.json y textos.es.json, y lo escribe la página.
"""

import csv
import io
import json
import re
import unicodedata
import warnings
import zipfile
from collections import Counter
from contextlib import redirect_stdout
from functools import lru_cache
from pprint import pformat
from typing import Any, Callable, Dict, List, Optional, Tuple

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import geochem  # noqa: E402
import geochem.plt as gc  # noqa: E402
from geochem.preproc import (preproc_calculate_feot,  # noqa: E402
                             preproc_make_numeric_columns, preproc_strip_whitespace)

IDIOMA = "en"  # de los errores que se muestran sin pasar por la página
FILAS_VISTA = 8
COLUMNAS_VISTA = 40
MAX_FILAS = 100_000
MAX_COLUMNAS = 500
MAX_MB_DESCOMPRIMIDO = 150
MAX_GRUPOS = 50
SEPARADORES = (",", ";", "\t")
HIERRO = ("FeOT", "FeO", "Fe2O3")
PASOS = ("espacios", "nombres", "numeros", "feot")
# Qué unidades espera un diagrama: las de rocas, o las opciones de geochem para aguas
CONTEXTOS = ("rocas", "mg/L", "ug/L", "meq/L")

_catalogo: Dict[str, Any] = {}
_funciones: Dict[str, Any] = {}
_mensajes: Dict[str, Any] = {}
_textos: Dict[str, Dict[str, str]] = {}
_estado: Dict[str, Any] = {"tabla": None, "textos": None, "lectura": None, "fig": None,
                           "nombre": "", "figura": 0, "repetidas": {}}


# --- Textos -----------------------------------------------------------------

def texto(clave: str, datos: Optional[Dict[str, Any]] = None,
          idioma: Optional[str] = None) -> str:
    """Escribe un texto del diccionario con sus datos, igual que t() en app.js."""
    idioma = idioma or IDIOMA

    def mostrar(valor: Any) -> str:
        if isinstance(valor, dict):
            return texto(valor["clave"], valor.get("datos"), idioma)
        if isinstance(valor, list):
            return ", ".join(mostrar(item) for item in valor)
        return str(valor)

    return re.sub(r"\{(\w+)\}", lambda marca: mostrar((datos or {})[marca.group(1)])
                  if marca.group(1) in (datos or {}) else marca.group(0),
                  _textos[idioma][clave])


class ErrorGUI(Exception):
    """Problema con los datos o las opciones, con la clave de su explicación."""

    def __init__(self, clave: str, **datos: Any) -> None:
        super().__init__(clave)
        self.clave, self.datos = clave, datos

    def __str__(self) -> str:
        return texto(self.clave, self.datos)


def _aviso(nivel: str, clave: str, original: str = "", **datos: Any) -> Dict[str, Any]:
    return {"nivel": nivel, "clave": clave, "original": original,
            "datos": {**datos, "original": original}}


# --- Catálogo ---------------------------------------------------------------

def configurar(recursos_json: str) -> Dict[str, Any]:
    """Adapta el catálogo de la rueda a los controles del navegador."""
    recursos = json.loads(recursos_json)
    if geochem.__version__ != recursos["version"]:
        raise ErrorGUI("e.version", catalogo=recursos["version"], instalada=geochem.__version__)
    origen = gc.catalog()
    if origen["schema_version"] != "1.0":
        raise ValueError("Unsupported geochem catalog schema")
    _textos.update(recursos["textos"])
    _mensajes["errores"] = [(re.compile(patron, re.S), clave)
                            for patron, clave in recursos["mensajes"]["errores"]]
    interpretar.cache_clear()
    ui = recursos["catalogo"]
    ocultas = ui["no_expuestas"]
    componentes = {"oxidos": [], "elementos": [], "iones": [], "otros": []}
    clases = {"major_oxide": "oxidos", "element": "elementos", "ion": "iones", "variable": "otros"}
    for tabla, items in origen["components"].items():
        for item in items:
            if item["unit"] or tabla == "waters":
                componentes[clases[item["kind"]]].append(item["name"])
    opciones = dict(ui["controles"])
    tipos = {"number": "numero", "integer": "numero", "numbers": "numeros", "choice": "opcion",
             "choices": "varias", "scale": "opcion", "reference": "opcion", "marker": "opcion",
             "text": "texto", "boolean": "booleano", "column": "columna_libre", "iron": "hierro"}
    diagramas = []
    _funciones.clear()
    for d in origen["diagrams"]:
        nombre = d["id"]
        _funciones[nombre] = getattr(gc, nombre)
        excluir = ocultas["comunes"] + ocultas.get(nombre, [])
        if nombre != "spider":
            excluir += ocultas["todas_menos_spider"]
        valores = {}
        for destino in ("fmt", "opt"):
            for campo in d[destino]:
                clave = campo["name"]
                if clave in excluir or campo.get("ignored"):
                    continue
                id_op = ui["alias"].get(clave, clave)
                valores[id_op] = None if clave == "title" else campo["default"]
                control = opciones.setdefault(id_op, {})
                control.update(destino=destino, clave=clave, tipo=tipos[campo["type"]],
                               ayuda=f"op.{id_op}.ayuda" in _textos["es"])
                for limite in ("min", "max"):
                    if limite in campo:
                        control[limite] = campo[limite]
                if campo["type"] == "integer":
                    control["entero"] = True
                if "choices" in campo:
                    lista = [{"valor": x["value"]} for x in campo["choices"]]
                    if clave == "iron":
                        lista = [{"valor": "medido"}, *lista, {"valor": "razon"}]
                    control["opciones"] = lista
        if d["accepts_ax"]:
            valores["tamano"] = [8.5, 5] if nombre in ui["anchos"] else None
        argumentos = []
        for a in d["arguments"]:
            arg = {"nombre": a["name"], "defecto": a["default"]}
            if a["type"] == "choice":
                arg.update(tipo="opcion", opciones=[{"valor": x["value"]} for x in a["choices"]],
                           defecto=a["default"] or a["choices"][0]["value"])
            elif a["type"] == "elements":
                normalizables = a["choices"]
                arg.update(tipo="elementos", defecto="multielemental")
            elif a["type"] == "column":
                arg.update(tipo="columna", defecto=ui["ejes"].get(nombre, {}).get(a["name"], [a["default"]]))
            elif a.get("max_items") == 3:
                arg.update(tipo="vertices", defecto=ui["ejes"][nombre][a["name"]])
            else:
                arg.update(tipo="columnas", defecto=[x for x in a["suggested"] if x != argumentos[0]["defecto"][0]])
            argumentos.append(arg)
        reglas = []
        for regla in d["columns"] if d["table"] != "any" else []:
            if "from_argument" in regla or regla["if_column_missing"] == "index":
                continue  # ejes libres, elementos elegidos o rótulos, no componentes
            items = [({"una_de": list(HIERRO)} if x == "FeOT" else x)
                     for x in regla.get("all_of", [])]
            if "one_of" in regla:
                alternativas = [grupo[0] for grupo in regla["one_of"]]
                items = [{"una_de": list(HIERRO) if "FeOT" in alternativas else alternativas}]
            reglas.append({**regla, "items": items})
        diagramas.append(dict(id=nombre, familia=d["family"], scope=d["scope"],
                              tabla={"rocks": "rocas", "waters": "aguas", "any": "general"}[d["table"]],
                              reglas=reglas, argumentos=argumentos, opciones=valores,
                              retorno=d["returns"], referencias=d["references"]))
    listas = origen["element_lists"]
    _catalogo.update(version_geochem=origen["geochem_version"], diagramas=diagramas,
                     familias=[f["id"] for f in origen["families"]], componentes=componentes,
                     listas_elementos={"normalizables": normalizables, "multielemental": listas["trace"],
                                       "ree": [x for x in listas["REE"] if x in normalizables]},
                     opciones=opciones, no_expuestas=ocultas, referencias=origen["references"])
    return _catalogo


def _aplica(regla: Dict[str, Any], valores: Dict[str, Any]) -> bool:
    for clave, condicion in regla.get("when", {}).items():
        valor = valores[clave]
        if "in" in condicion and valor not in condicion["in"]:
            return False
        if "not_in" in condicion and valor in condicion["not_in"]:
            return False
        if "contains" in condicion and not all(x in valor for x in condicion["contains"]):
            return False
    return True


def _columnas(diagrama: Dict[str, Any], args: Dict[str, Any], opciones: Dict[str, Any]) -> Tuple[list, list, list]:
    """Resuelve los requisitos y las citas para la variante realmente solicitada."""
    valores = {f"arg.{a['nombre']}": args.get(a['nombre'], a['defecto']) for a in diagrama['argumentos']}
    for nombre, defecto in diagrama["opciones"].items():
        campo = _catalogo["opciones"][nombre]
        valor = opciones.get(nombre, defecto)
        valores[f"{campo['destino']}.{campo['clave']}"] = None if nombre == "iron" and valor == "medido" else valor
    requeridas, opcionales = [], []
    for regla in diagrama["reglas"]:
        if _aplica(regla, valores):
            if regla["role"] == "required":
                requeridas.extend(regla["items"])
            else:
                opcionales.extend(regla["all_of"])
    referencias = [r["id"] for r in diagrama["referencias"] if _aplica(r, valores)]
    return requeridas, opcionales, referencias


def _diagrama(identificador: str) -> Dict[str, Any]:
    for diagrama in _catalogo["diagramas"]:
        if diagrama["id"] == identificador:
            return diagrama
    raise ErrorGUI("e.diagrama")


# --- Lectura de la tabla ----------------------------------------------------

_NUMERO_COMA = re.compile(r"\s*[<>]?\s*[+-]?\d+,\d+\s*")
_NUMERO_PUNTO = re.compile(r"\s*[<>]?\s*[+-]?\d+\.\d+\s*")


def _decodificar(contenido: bytes, codificacion: str) -> Tuple[str, str]:
    """Devuelve el texto y la codificación usada."""
    if contenido.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ErrorGUI("e.utf16")
    nulo = contenido.find(b"\x00")
    if nulo >= 0:  # según la versión, pandas corta la celda sin avisar
        antes = contenido[:nulo]
        raise ErrorGUI("e.nulo", fila=antes.count(b"\n") + 1,
                       posicion=nulo - antes.rfind(b"\n"))
    if codificacion in ("auto", "utf-8"):
        try:
            return contenido.decode("utf-8-sig"), "utf-8"
        except UnicodeDecodeError:
            if codificacion == "utf-8":
                raise ErrorGUI("e.no_utf8") from None
    return contenido.decode("latin-1"), "latin-1"


def _detectar_formato(contenido: str) -> Tuple[str, str]:
    """Propone el separador de columnas y el decimal con las primeras filas."""
    def primeras(separador: str) -> List[List[str]]:
        # Registros completos: un encabezado entre comillas puede ocupar varias líneas
        filas = csv.reader(io.StringIO(contenido, newline=""), delimiter=separador)
        con_datos = (fila for fila in filas if any(celda.strip() for celda in fila))
        return [fila for _, fila in zip(range(30), con_datos)]

    muestras = {separador: primeras(separador) for separador in SEPARADORES}
    separador = max(muestras, key=lambda sep: len(muestras[sep][0]) if muestras[sep] else 0)
    celdas = [celda for fila in muestras[separador][1:] for celda in fila]
    comas = sum(bool(_NUMERO_COMA.fullmatch(celda)) for celda in celdas)
    puntos = sum(bool(_NUMERO_PUNTO.fullmatch(celda)) for celda in celdas)
    return separador, "," if comas > puntos else "."


def abrir_tabla(contenido: Any, nombre: str, opciones: Dict[str, str]) -> Dict[str, Any]:
    """Lee un CSV o un .xlsx y describe sus columnas.

    Args:
        contenido: Bytes del archivo.
        nombre: Nombre del archivo, solo para el código equivalente.
        opciones: 'separador', 'decimal' y 'codificacion' ('auto' los propone), y
            'hoja' para los libros de Excel.

    Raises:
        Exception: Si una hoja no se puede leer, el error lleva en 'lectura' la lista de
            hojas, para que se pueda elegir otra.
    """
    contenido = bytes(contenido)
    _estado.update(tabla=None, textos=None, lectura=None, fig=None, repetidas={})
    plt.close("all")
    if not contenido.strip():
        raise ErrorGUI("e.vacio")
    lectura: Dict[str, Any] = {"archivo": nombre, "decimal": ".", "vacias": False,
                               "nombres": None}
    if not nombre.lower().endswith((".xlsx", ".xlsm")):
        return _abrir(_lector_csv(contenido, opciones, lectura), lectura)
    lector = _lector_excel(contenido, opciones, lectura)
    try:
        return _abrir(lector, lectura)
    except Exception as error:
        error.lectura = lectura
        raise


def _lector_csv(contenido: bytes, opciones: Dict[str, str],
                lectura: Dict[str, Any]) -> Callable[..., pd.DataFrame]:
    decodificado, codificacion = _decodificar(contenido,
                                              opciones.get("codificacion", "auto"))
    if not decodificado.strip():
        raise ErrorGUI("e.vacio")
    separador, decimal = _detectar_formato(decodificado)
    if opciones.get("separador", "auto") != "auto":
        separador = opciones["separador"]
    if opciones.get("decimal", "auto") != "auto":
        decimal = opciones["decimal"]
    if separador not in SEPARADORES or decimal not in (".", ","):
        raise ErrorGUI("e.formato_no_valido")
    if separador == decimal:
        raise ErrorGUI("e.coma_doble")
    lectura.update(tipo="csv", separador=separador, decimal=decimal,
                   codificacion=codificacion)
    return lambda **extra: pd.read_csv(io.BytesIO(contenido), sep=separador,
                                       decimal=decimal, encoding=codificacion,
                                       index_col=False, **extra)


def _lector_excel(contenido: bytes, opciones: Dict[str, str],
                  lectura: Dict[str, Any]) -> Callable[..., pd.DataFrame]:
    with zipfile.ZipFile(io.BytesIO(contenido)) as comprimido:
        expandido = sum(parte.file_size for parte in comprimido.infolist())
    if expandido > MAX_MB_DESCOMPRIMIDO * 1024 ** 2:
        raise ErrorGUI("e.libro_grande", maximo=MAX_MB_DESCOMPRIMIDO)
    libro = pd.ExcelFile(io.BytesIO(contenido), engine="openpyxl")
    hojas = [str(hoja) for hoja in libro.sheet_names]
    hoja = opciones.get("hoja") or hojas[0]
    if hoja not in hojas:
        raise ErrorGUI("e.hoja")
    lectura.update(tipo="xlsx", hoja=hoja, hojas=hojas)
    return lambda **extra: pd.read_excel(libro, sheet_name=hoja, **extra)


def _abrir(leer: Callable[..., pd.DataFrame], lectura: Dict[str, Any]) -> Dict[str, Any]:
    """Lee la tabla dos veces: con números, y como texto para las etiquetas."""
    avisos: List[Dict[str, Any]] = []
    original = leer(header=None, nrows=1, dtype=str, keep_default_na=False)
    if original.shape[1] > MAX_COLUMNAS:
        raise ErrorGUI("e.muchas_columnas", n=original.shape[1], maximo=MAX_COLUMNAS)
    encabezado = [] if original.empty else [str(n).strip() for n in original.iloc[0]]
    with warnings.catch_warnings(record=True) as capturados:
        warnings.simplefilter("always")
        tabla = leer(nrows=MAX_FILAS + 1)
        etiquetas = leer(nrows=MAX_FILAS + 1, dtype=str, keep_default_na=False)
    if len(tabla) > MAX_FILAS:
        raise ErrorGUI("e.muchas_filas", maximo=MAX_FILAS)
    if tabla.empty:
        raise ErrorGUI("e.hoja_sin_filas", hoja=lectura["hoja"]) if (
            lectura["tipo"] == "xlsx") else ErrorGUI("e.sin_filas")
    if any(issubclass(item.category, pd.errors.ParserWarning) for item in capturados):
        avisos.append(_aviso("aviso", "a.filas_largas"))

    nombres = [str(columna) for columna in tabla.columns]
    repetidas = [n for n, veces in Counter(encabezado).items() if n and veces > 1]
    if repetidas:
        if len(encabezado) != len(nombres):
            raise ErrorGUI("e.repetidas", nombres=repetidas)
        # Ninguna conserva el nombre: quien usa la página debe elegir la correcta
        nombres = [f"{n} #{i}" if n in repetidas else actual for i, (n, actual)
                   in enumerate(zip(encabezado, nombres), start=1)]
        _estado["repetidas"] = {unico: n for unico, n in zip(nombres, encabezado)
                                if n in repetidas}
        lectura["nombres"] = nombres
        avisos.append(_aviso("aviso", "a.repetidas", nombres=repetidas))
    elif nombres != list(tabla.columns):
        lectura["nombres"] = nombres  # encabezados de Excel que son números
    iguales = [n for n, veces in Counter(n.strip() for n in nombres).items() if veces > 1]
    if iguales:
        raise ErrorGUI("e.repetidas", nombres=iguales)
    tabla.columns = etiquetas.columns = nombres
    vacias = int(tabla.isna().all(axis=1).sum())
    if vacias:
        lectura["vacias"] = True
        tabla = tabla.dropna(how="all")
        avisos.append(_aviso("info", "a.filas_vacias", n=vacias))
    if tabla.empty:
        raise ErrorGUI("e.solo_vacias")
    etiquetas = etiquetas.loc[tabla.index]
    if tabla.shape[1] == 1 and lectura["tipo"] == "csv":
        avisos.append(_aviso("aviso", "a.una_columna"))

    _estado.update(tabla=tabla, textos=etiquetas, lectura=lectura)
    vista = etiquetas.iloc[:FILAS_VISTA, :COLUMNAS_VISTA]
    return {"filas": len(tabla), "lectura": lectura, "avisos": avisos,
            "componentes_numericos": geochem.getnames_all(),
            "columnas": [_describir(tabla[columna], etiquetas[columna], lectura["decimal"])
                         for columna in nombres],
            "vista": vista.to_numpy().tolist(),
            # Para cada par de casillas (espacios, nombres), sin volver a preguntar
            "reconocimiento": {
                f"{int(espacios)}{int(variantes)}": {
                    contexto: reconocer(nombres, contexto, espacios, variantes)
                    for contexto in CONTEXTOS}
                for espacios in (False, True) for variantes in (False, True)}}


def _describir(columna: pd.Series, etiquetas: pd.Series, decimal: str) -> Dict[str, Any]:
    """Resume una columna: tipo, faltantes, rango y textos que no son números."""
    numerica = (pd.api.types.is_numeric_dtype(columna.dtype)
                and not pd.api.types.is_bool_dtype(columna.dtype))
    celdas = columna.dropna().astype(str).str.strip()
    if decimal == "," and not numerica:
        celdas = celdas.str.replace(",", ".", regex=False)
    numeros = pd.to_numeric(celdas, errors="coerce")
    limites = pd.to_numeric(celdas[celdas.str.startswith("<")].str[1:], errors="coerce")
    bajo_limite = int(limites.notna().sum())
    validos = numeros[np.isfinite(numeros)]
    return {
        "nombre": str(columna.name), "numerica": bool(numerica),
        "repetida": columna.name in _estado["repetidas"],
        "parcial": bool(not numerica and len(validos) + bajo_limite > len(celdas) / 2),
        "faltantes": int(columna.isna().sum()), "bajo_limite": bajo_limite,
        "con_coma": sum(bool(_NUMERO_COMA.fullmatch(str(valor))) for valor
                        in columna.dropna()) if decimal == "." else 0,
        "distintos": int(etiquetas.where(etiquetas.str.strip() != "").fillna("Others").nunique()),
        "min": float(validos.min()) if len(validos) else None,
        "max": float(validos.max()) if len(validos) else None,
    }


# --- Reconocimiento de nombres ----------------------------------------------

_UNIDADES = (
    (r"wt\.?\s*%|%\s*(?:peso|wt)?|wt\.?|pct", "wt%"), (r"ppm|[uµμ]g/g|mg/kg|g/t", "ppm"),
    (r"ppb|ng/g|[uµμ]g/kg", "ppb"), (r"mg/l", "mg/L"), (r"[uµμ]g/l", "µg/L"),
    (r"meq/l", "meq/L"), (r"mmol/l", "mmol/L"),
)
_FE_TOTAL = {"feo*", "feototal", "feotot", "tfeo", "σfeo", "feo(t)", "feo(total)"}
_FE2O3_TOTAL = {"fe2o3t", "fe2o3*", "fe2o3total", "fe2o3tot", "tfe2o3", "σfe2o3",
                "fe2o3(t)", "fe2o3(total)"}
# Con otras mayúsculas pueden ser otra cosa: CO, HF, ND (no determinado), Ga (edad)...
_AMBIGUOS = {"co", "hf", "nd", "ga", "sm", "no", "in", "as"}


def _separar_unidad(nombre: str) -> Tuple[str, Optional[str]]:
    """Separa 'SiO2 (wt%)' en el nombre y su unidad, si se reconoce."""
    normal = unicodedata.normalize("NFKC", nombre).strip()
    for patron, unidad in _UNIDADES:
        hallado = re.fullmatch(rf"(.+?)[\s_\-]*[(\[]\s*(?:{patron})\s*[)\]]", normal, re.I)
        hallado = hallado or re.fullmatch(rf"(.+?)[\s_\-,]+(?:{patron})", normal, re.I)
        if hallado:
            return hallado.group(1).strip(), unidad
    return normal, None


def _validos(contexto: str) -> List[str]:
    """Componentes de un contexto: todos en 'rocas' (también los gráficos generales)."""
    clases = _catalogo["componentes"]
    listas = (clases.values() if contexto == "rocas" else [clases["iones"], clases["otros"]])
    return list(dict.fromkeys(nombre for lista in listas for nombre in lista))


def _esperada(componente: str, contexto: str) -> str:
    """Unidad en que geochem toma un componente."""
    clases = _catalogo["componentes"]
    if componente == "pH":
        return "pH"
    if contexto == "rocas" and componente in clases["oxidos"]:
        return "wt%"
    if contexto == "rocas" and componente in clases["elementos"]:
        return "ppm"
    if contexto == "ug/L":
        return "ug/L" if componente in ("Li", "B") else "mg/L"
    return "meq/L" if contexto == "meq/L" else "mg/L"


@lru_cache(maxsize=4096)
def interpretar(nombre: str, contexto: str) -> Optional[Dict[str, Any]]:
    """Busca el componente de una columna cuyo nombre no es exacto.

    Returns:
        None si no se reconoce. Si no, 'componente', 'unidad' (la que dice el nombre),
        'esperada' y 'motivo': vacío si es una variante inequívoca con la unidad esperada,
        o la razón por la que hay que corregir el archivo. La página nunca convierte.
    """
    por_minuscula: Dict[str, str] = {}
    for valido in _validos(contexto):
        por_minuscula.setdefault(valido.lower(), valido)
    base, unidad = _separar_unidad(nombre)
    compacto = re.sub(r"[\s_]+", "", base)
    minusculas = compacto.lower()
    componente, motivo = por_minuscula.get(minusculas), ""
    if componente is None and contexto == "rocas":
        if minusculas in _FE_TOTAL:
            componente, motivo = "FeOT", "sinonimo"
        elif minusculas in _FE2O3_TOTAL:
            componente, motivo = "FeOT", "fe2o3t"
    if componente is None:
        # Carga de los iones: 'ca2+', 'hco3-', 'so42-'
        for patron in (r"[+\-]$", r"(?:\d[+\-]|[+\-]\d)$"):
            sin_carga = por_minuscula.get(re.sub(patron, "", minusculas))
            if componente is None and sin_carga in _catalogo["componentes"]["iones"]:
                componente, motivo = sin_carga, "sinonimo"
    # Una letra minúscula ('x', 'y', 'k') puede ser cualquier cosa
    if componente is None or (len(compacto) == 1 and compacto.islower()):
        return None
    if not motivo and compacto != componente and minusculas in _AMBIGUOS:
        motivo = "ambigua"
    if contexto != "rocas" and unidad in ("µg/L", "ppb"):
        unidad = "ug/L"  # como lo escribe geochem
    esperada = _esperada(componente, contexto)
    if motivo != "fe2o3t" and unidad not in (None, esperada):
        motivo = "ppm_agua" if unidad == "ppm" and esperada == "mg/L" else "unidad"
    return {"componente": componente, "unidad": unidad, "esperada": esperada,
            "motivo": motivo}


def reconocer(columnas: List[str], contexto: str, espacios: bool,
              variantes: bool) -> Dict[str, Any]:
    """Reparte las columnas según cuánto se sabe de ellas.

    Args:
        columnas: Nombres únicos; los de un encabezado repetido llevan su número.
        contexto: Uno de CONTEXTOS.
        espacios: Si se quitan los espacios de los extremos.
        variantes: Si se aceptan las variantes inequívocas del nombre.

    Returns:
        'exactas' y 'renombradas' ({componente: columna}), las únicas que se usan;
        'pendientes', que se deben corregir en el archivo, con su 'motivo'; 'relegadas',
        que se parecen a un componente que ya tiene su columna exacta, y 'desconocidas'.
    """
    validos = _validos(contexto)
    visibles = {c: c.strip() if espacios else c for c in columnas}
    exactas: Dict[str, str] = {}
    candidatas = []
    for columna, visible in visibles.items():
        repetida = _estado["repetidas"].get(columna)
        if repetida is None and visible in validos:
            exactas[visible] = columna
            continue
        nombre = repetida or visible
        if nombre != nombre.strip():
            continue
        hallado = interpretar(nombre, contexto) if nombre not in validos else {
            "componente": nombre, "unidad": None, "esperada": _esperada(nombre, contexto),
            "motivo": ""}
        if hallado:
            candidatas.append({**hallado, "columna": columna})
    veces = Counter(item["componente"] for item in candidatas)
    if "Y" in exactas and "X" in visibles.values():
        # Con una columna X, Y puede ser una coordenada y no itrio (como en preproc)
        columna = exactas.pop("Y")
        if not veces["Y"]:
            candidatas.append({"componente": "Y", "unidad": None, "motivo": "coordenada",
                               "esperada": _esperada("Y", contexto), "columna": columna})
    renombradas, pendientes, relegadas = {}, [], []
    for item in candidatas:
        componente = item["componente"]
        if componente in exactas:
            relegadas.append(item)
        elif veces[componente] > 1:
            pendientes.append({**item, "motivo": "varias"})
        elif item["motivo"] or not variantes:
            pendientes.append({**item, "motivo": item["motivo"] or "variante"})
        else:
            renombradas[componente] = item["columna"]
    usadas = {*exactas.values(), *renombradas.values(),
              *(item["columna"] for item in [*pendientes, *relegadas])}
    return {"exactas": exactas, "renombradas": renombradas, "pendientes": pendientes,
            "relegadas": relegadas,
            "desconocidas": [columna for columna in columnas if columna not in usadas]}


def _contexto(diagrama: Dict[str, Any], elegidas: Dict[str, Any]) -> str:
    """Contexto de unidades de un diagrama con sus opciones, igual que en app.js."""
    if diagrama["tabla"] != "aguas":
        return "rocas"
    for opcion in ("units", "trace_units"):
        if opcion in diagrama["opciones"] and elegidas.get(opcion) in CONTEXTOS[1:]:
            return elegidas[opcion]
    return "mg/L"


# --- Plan de un gráfico -----------------------------------------------------

def _nombre(clave: str) -> Dict[str, str]:
    """Referencia a un texto del diccionario, dentro de los datos de un aviso."""
    return {"clave": clave}


def _valor_opcion(opcion: str, valor: Any) -> Any:
    """Comprueba el valor de una opción contra el catálogo y le da su tipo."""
    definicion, etiqueta = _catalogo["opciones"][opcion], _nombre(f"op.{opcion}")
    tipo = definicion["tipo"]
    if tipo == "booleano":
        if not isinstance(valor, bool):
            raise ErrorGUI("e.valor", opcion=etiqueta)
        return valor
    if tipo in ("texto", "columna_libre"):
        return None if valor is None else str(valor)
    permitidos = [item["valor"] for item in definicion.get("opciones", [])]
    if tipo == "opcion":
        if valor not in permitidos:
            raise ErrorGUI("e.valor", opcion=etiqueta)
        return valor
    if tipo == "varias":
        if any(item not in permitidos for item in valor):
            raise ErrorGUI("e.valor", opcion=etiqueta)
        return list(valor) or None
    if valor is None and "vacio" in definicion:
        return None
    numeros = valor if tipo == "numeros" else [valor]
    if tipo == "numeros" and not numeros and "vacio" in definicion:
        return None
    try:
        numeros = [float(numero) for numero in numeros]
    except (TypeError, ValueError):
        raise ErrorGUI("e.numero", opcion=etiqueta) from None
    minimo, maximo = definicion["min"], definicion["max"]
    if not all(np.isfinite(n) and minimo <= n <= maximo for n in numeros):
        raise ErrorGUI("e.rango", opcion=etiqueta, minimo=f"{minimo:g}", maximo=f"{maximo:g}")
    if "cantidad" in definicion and len(numeros) != definicion["cantidad"]:
        raise ErrorGUI("e.cantidad", opcion=etiqueta, n=definicion["cantidad"])
    numeros = [int(n) if n == int(n) else n for n in numeros]
    if definicion.get("entero") and not all(isinstance(n, int) for n in numeros):
        raise ErrorGUI("e.entero", opcion=etiqueta)
    return numeros if tipo == "numeros" else numeros[0]


def _valor_hierro(valor: Any) -> Any:
    """La elección explícita de ambos óxidos medidos equivale a iron=None."""
    if valor in (None, ""):
        raise ErrorGUI("e.hierro")
    if isinstance(valor, dict):
        try:
            razon = float(valor.get("razon"))
        except (TypeError, ValueError):
            razon = np.nan
        if not 0 <= razon <= 10:
            raise ErrorGUI("e.razon")
        return razon
    if valor == "razon" or not any(o["valor"] == valor for o in _catalogo["opciones"]["iron"]["opciones"]):
        raise ErrorGUI("e.valor", opcion=_nombre("op.iron"))
    return None if valor == "medido" else valor


def planificar(pedido: Dict[str, Any]) -> Dict[str, Any]:
    """Convierte el pedido de la interfaz en un plan comprobado contra el catálogo.

    Args:
        pedido: 'diagrama'; 'args' y 'opciones' con los valores elegidos; 'pasos' con las
            casillas del preprocesamiento (True si no están), y 'grupo' con una columna
            o None.
    """
    tabla, lectura = _estado["tabla"], _estado["lectura"]
    if tabla is None:
        raise ErrorGUI("e.sin_tabla")
    diagrama = _diagrama(pedido["diagrama"])
    general = diagrama["tabla"] == "general"
    ambito = "aguas" if diagrama["tabla"] == "aguas" else "rocas"
    pasos = {paso: bool((pedido.get("pasos") or {}).get(paso, True)) for paso in PASOS}

    def visible(columna: str) -> str:
        """Nombre de la columna después de quitar los espacios, si corresponde."""
        return columna.strip() if pasos["espacios"] else columna

    elegidas = pedido.get("opciones") or {}
    reconocidas = reconocer(list(tabla.columns), _contexto(diagrama, elegidas),
                            pasos["espacios"], pasos["nombres"])
    asignacion = {comp: visible(columna) for comp, columna in
                  {**reconocidas["exactas"], **reconocidas["renombradas"]}.items()}
    inversa = {columna: comp for comp, columna in asignacion.items()}

    requeridas, opcionales, referencias = _columnas(diagrama, pedido.get("args") or {}, elegidas)
    formatos: Dict[str, Any] = {}
    procesos: Dict[str, Any] = {}
    tamano = None
    desconocidas = sorted(set(elegidas) - set(diagrama["opciones"]))
    if desconocidas:
        raise ErrorGUI("e.opciones", nombres=desconocidas)
    for nombre, defecto in diagrama["opciones"].items():
        definicion = _catalogo["opciones"][nombre]
        if definicion["tipo"] == "hierro":
            valor = _valor_hierro(elegidas.get(nombre))
        else:
            valor = elegidas.get(nombre, defecto)
            if valor != defecto:
                valor = _valor_opcion(nombre, valor)
        if definicion["destino"] == "figura":
            tamano = valor
        elif valor != defecto:
            destino = formatos if definicion["destino"] == "fmt" else procesos
            destino[definicion["clave"]] = valor
    if formatos.get("label"):
        formatos["label"] = visible(formatos["label"])

    # Columnas que pide cada argumento. Las generales son columnas del archivo
    fuentes: Dict[str, str] = {}
    hierro = {"una_de": list(HIERRO)}

    def nombre_final(referencia: str, eje_x: bool = False) -> str:
        if referencia == "calc:FeOT":
            requeridas.append(hierro)
            return "FeOT"
        if referencia == "calc:Mg#" and eje_x and "Mg#" not in map(visible, tabla.columns):
            requeridas.extend(["MgO", hierro])  # lo calcula harker
            return "Mg#"
        if not referencia or not referencia.startswith("col:"):
            raise ErrorGUI("e.eje_sin_columna")
        if referencia[4:] not in tabla.columns:
            raise ErrorGUI("e.sin_columna", columna=referencia[4:])
        columna = visible(referencia[4:])
        final = inversa.get(columna, columna)
        if fuentes.setdefault(final, columna) != columna:
            raise ErrorGUI("e.dos_columnas", nombre=final)
        return final

    argumentos: Dict[str, Any] = {}
    dados = pedido.get("args") or {}
    for arg in diagrama["argumentos"]:
        nombre, tipo, valor = arg["nombre"], arg["tipo"], dados.get(arg["nombre"])
        if tipo == "opcion":
            valor = arg["defecto"] if valor is None else valor
            opcion = next((o for o in arg["opciones"] if o["valor"] == valor), None)
            if opcion is None:
                raise ErrorGUI("e.valor", opcion=_nombre(
                    f"arg.{diagrama['id']}.{nombre}.etiqueta"))
            argumentos[nombre] = valor
        elif tipo == "elementos":
            argumentos[nombre] = _elementos(valor, asignacion, opcionales)
            opcionales += argumentos[nombre]
        elif tipo == "columna":
            argumentos[nombre] = nombre_final(valor, eje_x=diagrama["id"] == "harker")
        elif tipo == "columnas":
            if not valor:
                raise ErrorGUI("e.sin_ejes")
            argumentos[nombre] = [nombre_final(item) for item in valor]
        elif tipo == "vertices":
            if not isinstance(valor, list) or len(valor) != 3:
                raise ErrorGUI("e.vertices")
            argumentos[nombre] = [nombre_final(item) for item in valor]
    ejes = [v for valor in argumentos.values()
            for v in (valor if isinstance(valor, list) else [valor])] if general else []
    if len(set(ejes)) != len(ejes):
        raise ErrorGUI("e.eje_repetido")

    candidatos = {comp for item in [*requeridas, *opcionales, *fuentes]
                  for comp in (item["una_de"] if isinstance(item, dict) else [item])}
    opcionales += _comprobar_requeridas(requeridas, asignacion, pasos["feot"])
    usa_feot = "FeOT" in candidatos and ambito == "rocas"
    if usa_feot and pasos["feot"]:
        # También si se grafica una columna FeOT: el paso completa sus vacíos y ceros
        opcionales += ["FeO", "Fe2O3"]
        candidatos |= {"FeO", "Fe2O3"}
    for comp in opcionales:
        if comp in asignacion:
            fuentes.setdefault(comp, asignacion[comp])

    grupo = pedido.get("grupo") or None
    if grupo is not None and grupo not in tabla.columns:
        raise ErrorGUI("e.sin_columna", columna=grupo)
    grupo = visible(grupo) if grupo else None
    etiquetas = list(dict.fromkeys(c for c in (grupo, formatos.get("label")) if c))
    for columna in etiquetas:
        if columna not in map(visible, tabla.columns):
            raise ErrorGUI("e.sin_columna", columna=columna)
        if columna in fuentes or columna in candidatos:
            raise ErrorGUI("e.grupo_es_dato", columna=columna)
    if grupo is not None:
        distintos = _etiquetas(grupo, pasos["espacios"]).fillna("Others").nunique()
        if distintos > MAX_GRUPOS:
            raise ErrorGUI("e.grupos", columna=grupo, n=distintos, maximo=MAX_GRUPOS)
        formatos["groupby"] = grupo

    originales = {visible(columna): columna for columna in tabla.columns}
    textuales = [final for final, columna in fuentes.items()
                 if not pd.api.types.is_numeric_dtype(tabla[originales[columna]].dtype)]
    if ambito == "rocas" and textuales and not pasos["numeros"]:
        raise ErrorGUI("e.con_texto", nombres=[fuentes[final] for final in textuales],
                       paso=_nombre("p.numeros"))
    return {"diagrama": diagrama["id"], "ambito": ambito, "pasos": pasos, "fuentes": fuentes,
            "comas": textuales if lectura["decimal"] == "," else [],
            "numeros": ambito == "rocas" and pasos["numeros"],
            "feot": usa_feot and pasos["feot"], "referencias": referencias,
            "args": argumentos, "fmt": {**formatos, "show": False}, "opt": procesos,
            "tamano": tamano, "etiquetas": etiquetas,
            "sin_usar": [item["columna"] for item in reconocidas["pendientes"]
                         if item["componente"] in candidatos],
            "relegadas": [f"{item['columna']} ({item['componente']})" for item
                          in reconocidas["relegadas"] if item["componente"] in candidatos],
            "usa_ti": "Ti" in candidatos and "TiO2" in fuentes and diagrama["id"] != "spider",
            "grupo": grupo, "ejes": ejes}


def _elementos(valor: Any, asignacion: Dict[str, Any], opcionales: List[str]) -> List[str]:
    """Valida los elementos y los óxidos que permite la variante del catálogo."""
    validos = _catalogo["listas_elementos"]["normalizables"]
    pedidos = list(dict.fromkeys(valor or []))
    extranos = [str(item) for item in pedidos if item not in validos]
    if extranos:
        raise ErrorGUI("e.elementos_ajenos", nombres=extranos)
    if not pedidos:
        raise ErrorGUI("e.sin_elementos")
    if not any(e in asignacion for e in pedidos + opcionales):
        raise ErrorGUI("e.elementos_sin_columna")
    return pedidos


def _comprobar_requeridas(requeridas: List[Any], asignacion: Dict[str, Any],
                          calcula_feot: bool) -> List[str]:
    """Devuelve las columnas presentes. Falla si un requisito no tiene ninguna."""
    faltan, presentes = [], []
    for item in requeridas:
        opciones = item["una_de"] if isinstance(item, dict) else [item]
        halladas = [comp for comp in opciones if comp in asignacion]
        if halladas and "FeOT" in opciones and "FeOT" not in halladas and not calcula_feot:
            raise ErrorGUI("e.feot_apagado", paso=_nombre("p.feot"))
        if not halladas and " / ".join(opciones) not in faltan:
            faltan.append(" / ".join(opciones))
        presentes += halladas
    if faltan:
        raise ErrorGUI("e.faltan", nombres=faltan)
    return presentes


# --- Preparar los datos -----------------------------------------------------

def _ejes_3d(plan: Dict[str, Any]) -> bool:
    return plan["args"].get("kind") == "3D"


def _etiquetas(columna: str, espacios: bool) -> pd.Series:
    """Textos de una columna como están en el archivo ('001', 'NA'); vacío es faltante."""
    etiquetas = _estado["textos"]
    original = next(c for c in etiquetas.columns
                    if (c.strip() if espacios else c) == columna)
    return etiquetas[original].where(etiquetas[original].str.strip() != "")


def datos_sin_preparar(plan: Dict[str, Any]) -> pd.DataFrame:
    """Elige las columnas y corrige la coma decimal, sin convertir ningún valor."""
    tabla = _estado["tabla"].copy(deep=False)
    if plan["pasos"]["espacios"]:
        preproc_strip_whitespace(tabla)
    datos = pd.DataFrame({final: tabla[columna]
                          for final, columna in plan["fuentes"].items()})
    for columna in plan["comas"]:
        datos[columna] = datos[columna].replace(",", ".", regex=True)
    return datos


def _completo(plan: Dict[str, Any]) -> bool:
    """Los tres pasos juntos son geochem.preproc, que además revisa el hierro ilegible."""
    return plan["pasos"]["espacios"] and plan["numeros"] and plan["feot"]


def preparar_datos(plan: Dict[str, Any]) -> pd.DataFrame:
    """Aplica el plan a la tabla. codigo_equivalente escribe los mismos pasos."""
    datos = datos_sin_preparar(plan)
    if _completo(plan):
        gc.preproc(datos)
    else:
        if plan["numeros"]:
            preproc_make_numeric_columns(datos)
        if plan["feot"]:
            preproc_calculate_feot(datos)
    for columna in plan["etiquetas"]:
        datos[columna] = _etiquetas(columna, plan["pasos"]["espacios"])
    return datos


def avisos_de_valores(plan: Dict[str, Any], datos: pd.DataFrame) -> List[Dict[str, Any]]:
    """Informa lo que no es el dato del archivo: nombres, censura, FeOT y Ti.

    geochem hace las sustituciones de valores sin informarlas. Se cuentan con los números
    que leyó la biblioteca, no con otra interpretación de los textos.
    """
    avisos, total = [], len(datos)
    cambios = [f"{columna} → {final}" for final, columna in plan["fuentes"].items()
               if final != columna]
    if cambios:
        avisos.append(_aviso("info", "a.renombradas", nombres=cambios))
    if plan["sin_usar"]:
        avisos.append(_aviso("aviso", "a.sin_usar", nombres=plan["sin_usar"]))
    if plan["relegadas"]:
        avisos.append(_aviso("info", "a.relegadas", nombres=plan["relegadas"]))
    pasos = PASOS if plan["ambito"] == "rocas" else PASOS[:2]
    apagados = [_nombre(f"p.{paso}") for paso in pasos if not plan["pasos"][paso]]
    if apagados:
        avisos.append(_aviso("info", "a.pasos_apagados", pasos=apagados))
    if plan["ambito"] == "aguas":
        return avisos
    crudos = datos_sin_preparar(plan)
    leidos = crudos.copy()
    if plan["numeros"]:
        preproc_make_numeric_columns(leidos)
    limites = {comp: int((crudos[comp].astype(str).str.strip().str.startswith("<")
                          & leidos[comp].notna()).sum()) for comp in crudos}
    if plan["numeros"] and any(limites.values()):
        avisos.append(_aviso("aviso", "a.censura", cuenta=[
            f"{comp} ({n})" for comp, n in limites.items() if n]))

    def positivos(comp: str) -> pd.Series:
        if comp not in leidos:
            return pd.Series(False, index=datos.index)
        valores = pd.to_numeric(leidos[comp], errors="coerce")
        return np.isfinite(valores) & (valores > 0)

    if plan["feot"]:
        nuevos = np.isfinite(datos["FeOT"]) & (datos["FeOT"] > 0) & ~positivos("FeOT")
        if nuevos.any():
            propio = "FeOT" in crudos
            avisos.append(_aviso("aviso" if propio else "info", "a.feot_parcial" if propio
                                 else "a.feot", n=int(nuevos.sum()), total=total))
    if plan["usa_ti"]:
        titanio = positivos("TiO2") & ~positivos("Ti")
        if titanio.any():
            avisos.append(_aviso("aviso" if "Ti" in datos else "info", "a.ti_parcial"
                                 if "Ti" in datos else "a.ti", n=int(titanio.sum()),
                                 total=total))
    return avisos


# --- Graficar ---------------------------------------------------------------

def graficar(pedido: Dict[str, Any]) -> Dict[str, Any]:
    """Dibuja un diagrama y devuelve la vista previa, los avisos y el código."""
    _estado.update(fig=None, figura=_estado["figura"] + 1)
    plt.close("all")
    plan = planificar(pedido)
    with gc.collect_messages() as registros, warnings.catch_warnings(record=True) as capturados:
        try:
            return _dibujar(plan, registros, capturados)
        except Exception as error:
            # geochem conserva los diagnósticos emitidos antes de una excepción.
            error.avisos = traducir_informe(registros) + [
                _aviso("aviso", "a.sin_traducir", str(w.message)) for w in capturados]
            raise


def _dibujar(plan: Dict[str, Any], registros: list, capturados: list) -> Dict[str, Any]:
    _estado["nombre"] = nombre_archivo(plan)
    diagrama = _diagrama(plan["diagrama"])
    with redirect_stdout(io.StringIO()):
        warnings.simplefilter("always")
        datos = preparar_datos(plan)
        for eje in plan["ejes"]:
            if eje in datos and not pd.api.types.is_numeric_dtype(datos[eje].dtype):
                ejemplo = next((str(v) for v in datos[eje].dropna()), "")
                raise ErrorGUI("e.eje_con_texto", columna=eje, ejemplo=ejemplo[:30])
        ejes = {}
        if plan["tamano"]:
            proyeccion = {"projection": "3d"} if _ejes_3d(plan) else None
            ejes["ax"] = plt.subplots(figsize=plan["tamano"], subplot_kw=proyeccion)[1]
        resultado = _funciones[plan["diagrama"]](
            datos, **plan["args"], fmt=dict(plan["fmt"]), opt=dict(plan["opt"]), **ejes)
        fig = resultado if diagrama["retorno"] == "Figure" else resultado.figure
        vista = _guardar(fig, "svg", "path").decode("utf-8")
    original = "\n".join(r["text"] for r in registros)
    muestras = [r["data"] for r in registros if r["code"] == "samples"]
    paneles = [len(m["plotted"]) for m in muestras]
    fuera = {pos for m in muestras for pos in m["outside_axes"]}
    conteo = {"dibujadas": max(paneles), "fuera": len(fuera)}
    if len(paneles) > 1:
        conteo["minimo"] = min(paneles)
    # El recuento auxiliar vuelve a leer la copia cruda; no duplicar sus diagnósticos.
    with gc.collect_messages(), redirect_stdout(io.StringIO()):
        avisos = avisos_de_valores(plan, datos)
    avisos.extend(traducir_informe(registros))
    if conteo["dibujadas"] == 0:
        avisos.insert(0, _aviso("aviso", "a.ninguna"))
    if conteo.get("fuera"):
        avisos.append(_aviso("aviso", "a.fuera", n=conteo["fuera"]))
    for item in capturados:
        mensaje = str(item.message)
        if "missing from" in mensaje:
            avisos.append(_aviso("aviso", "a.fuente", mensaje))
        else:
            avisos.append(_aviso("aviso", "a.sin_traducir", mensaje))
        original += f"\n[{item.category.__name__}] {mensaje}"
    _estado["fig"] = fig
    return {"svg": vista, "avisos": avisos, "original": original.strip(),
            "muestras": muestras, "referencias": plan["referencias"],
            "filas": len(datos), "conteo": conteo, "nombre": _estado["nombre"],
            "figura": _estado["figura"],
            "codigo": {idioma: codigo_equivalente(plan, idioma) for idioma in _textos}}


def _guardar(fig: Any, formato: str, letras: str = "none") -> bytes:
    """Exporta la figura completa. bbox_inches='tight' incluye las leyendas externas."""
    destino = io.BytesIO()
    metadatos = {"Title": f"geochem {geochem.__version__}: {_estado['nombre']}"}
    if formato == "svg":
        metadatos["Date"] = None
    with plt.rc_context({"svg.fonttype": letras, "svg.hashsalt": "geochem"}):
        fig.savefig(destino, format=formato, dpi=300 if formato == "png" else "figure",
                    bbox_inches="tight", metadata=metadatos)
    return destino.getvalue()


def exportar(formato: str, letras: str = "none", figura: Optional[int] = None) -> bytes:
    """Devuelve la última figura en 'svg' o 'png' (300 dpi).

    Args:
        formato: 'svg' o 'png'.
        letras: En SVG, 'none' deja texto editable; 'path' lo convierte en trazos.
        figura: Número que devolvió graficar. Si ya se dibujó otra, no exporta.
    """
    if _estado["fig"] is None:
        raise ErrorGUI("e.sin_figura")
    if figura is not None and figura != _estado["figura"]:
        raise ErrorGUI("e.otra_figura")
    if formato not in ("svg", "png") or letras not in ("none", "path"):
        raise ErrorGUI("e.formato_no_valido")
    return _guardar(_estado["fig"], formato, letras)


def nombre_archivo(plan: Dict[str, Any]) -> str:
    """Nombre descriptivo y seguro: tabla, diagrama y variante."""
    partes = [re.sub(r"\.\w+$", "", _estado["lectura"]["archivo"]), plan["diagrama"]]
    for valor in plan["args"].values():
        partes.append("-".join(valor[:4]) if isinstance(valor, list) else str(valor))
    if "scheme" in plan["opt"]:
        partes.append(plan["opt"]["scheme"])
    nombre = unicodedata.normalize("NFKD", "_".join(partes))
    nombre = nombre.encode("ascii", "ignore").decode()
    return re.sub(r"[^\w\-]+", "-", nombre).strip("-_")[:100] or "geochem"


# --- Código equivalente -----------------------------------------------------

def _literal(valor: Any, sangria: int = 0) -> str:
    escrito = pformat(valor, width=max(40, 84 - sangria), compact=True, sort_dicts=False)
    return escrito.replace("\n", "\n" + " " * sangria)


def codigo_equivalente(plan: Dict[str, Any], idioma: str) -> str:
    """Escribe el programa que repite el gráfico fuera de la página."""
    lectura = _estado["lectura"]

    def nota(clave: str, **datos: Any) -> str:
        return "# " + texto(f"c.{clave}", datos, idioma)

    paquete = "geochem[excel]" if lectura["tipo"] == "xlsx" else "geochem"
    completo = _completo(plan)
    propias = [nombre for nombre, usa in (
        ("preproc_calculate_feot", plan["feot"] and not completo),
        ("preproc_make_numeric_columns",
         plan["numeros"] and not completo),
        ("preproc_strip_whitespace", plan["pasos"]["espacios"])) if usa]
    lineas = [f"{nota('instalar')} pip install \"{paquete}=={geochem.__version__}\"",
              "import matplotlib.pyplot as plt", "import pandas as pd",
              "import geochem.plt as gc"]
    if propias:
        lineas.append("from geochem.preproc import (\n    " + ",\n    ".join(propias) + ",\n)")

    lineas += ["", nota("leer")]
    archivo = _literal(lectura["archivo"])
    if lectura["tipo"] == "xlsx":
        leer = leer_texto = f"pd.read_excel({archivo}, sheet_name={lectura['hoja']!r}"
    else:
        leer = (f"pd.read_csv({archivo}, sep={lectura['separador']!r}, "
                f"decimal={lectura['decimal']!r},\n                    "
                f"encoding={lectura['codificacion']!r}, index_col=False")
        leer_texto = (f"pd.read_csv({archivo}, sep={lectura['separador']!r}, "
                      f"encoding={lectura['codificacion']!r}, index_col=False")
    lineas.append(f"table = {leer})")
    if lectura["nombres"]:
        lineas += [nota("repetidas"), f"table.columns = {_literal(lectura['nombres'], 16)}"]
    if plan["pasos"]["espacios"]:
        lineas.append(f"preproc_strip_whitespace(table)  {nota('espacios')}")
    if plan["etiquetas"]:
        lineas += [nota("etiquetas"),
                   f"labels = {leer_texto},\n                     dtype=str, "
                   "keep_default_na=False)", "labels.columns = table.columns"]
    if lectura["vacias"]:
        lineas.append(f'table = table.dropna(how="all")  {nota("vacias")}')

    lineas += ["", nota("columnas")]
    lineas += _codigo_columnas(plan, nota, completo)
    lineas += ["", nota("graficar")]
    lineas += _codigo_llamada(plan)
    nombre = nombre_archivo(plan)
    lineas += ["", nota("guardar"),
               f'plt.rcParams["svg.fonttype"] = "none"  {nota("editable")}',
               f'fig.savefig("{nombre}.svg", bbox_inches="tight")',
               f'fig.savefig("{nombre}.png", dpi=300, bbox_inches="tight")',
               "plt.show()", ""]
    return "\n".join(lineas)


def _codigo_columnas(plan: Dict[str, Any], nota: Callable[..., str], completo: bool) -> List[str]:
    """Líneas que eligen y preparan las columnas, igual que preparar_datos."""
    fuentes = plan["fuentes"]
    lineas = []
    if all(final == columna for final, columna in fuentes.items()):
        lineas += [f"columns = {_literal(list(fuentes), 10)}", "data = table[columns].copy()"]
    else:
        lineas.append("data = pd.DataFrame({")
        lineas += [f"    {final!r}: table[{columna!r}]," for final, columna
                   in fuentes.items()]
        lineas.append("})")
    if plan["comas"]:
        lineas += [nota("comas"), f"for column in {_literal(plan['comas'], 14)}:",
                   '    data[column] = data[column].replace(",", ".", regex=True)']
    if completo:
        lineas.append(f"gc.preproc(data)  {nota('preproc')}")
    else:
        if plan["numeros"]:
            lineas.append(f"preproc_make_numeric_columns(data)  {nota('numeros')}")
        if plan["feot"]:
            lineas.append(f"preproc_calculate_feot(data)  {nota('feot')}")
    for columna in plan["etiquetas"]:
        lineas.append(f"data[{columna!r}] = labels[{columna!r}].where("
                      f"labels[{columna!r}].str.strip() != \"\")")
    return lineas


def _codigo_llamada(plan: Dict[str, Any]) -> List[str]:
    """Líneas que llaman a la función del diagrama y dejan la figura en fig."""
    lineas, partes = [], ["data"]
    for nombre, valor in plan["args"].items():
        partes.append(f"{nombre}={_literal(valor, 6 + len(nombre))}")
    partes.append(f"fmt={_literal(plan['fmt'], 9)}")
    if plan["opt"]:
        partes.append(f"opt={_literal(plan['opt'], 9)}")
    if plan["tamano"]:
        proyeccion = ', subplot_kw={"projection": "3d"}' if _ejes_3d(plan) else ""
        lineas.append(f"fig, ax = plt.subplots(figsize={tuple(plan['tamano'])}{proyeccion})")
        partes.append("ax=ax")
    llamada = f"gc.{plan['diagrama']}(\n    " + ",\n    ".join(partes) + ",\n)"
    if _diagrama(plan["diagrama"])["retorno"] == "Figure":
        return [*lineas, f"fig = {llamada}"]
    lineas.append(f"ax = {llamada}")
    if not plan["tamano"]:
        lineas.append("fig = ax.figure")
    return lineas


# --- Avisos y errores -------------------------------------------------------

def traducir_informe(registros: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Traduce por código. El original siempre queda disponible, incluso sin traducción."""
    avisos = []
    for registro in registros:
        codigo = registro["code"]
        if registro["level"] == "info" and codigo in {
                "samples", "strip_whitespace", "columns_before", "columns_after", "make_numeric",
                "processed_columns", "check_iron", "iron_present", "iron_absent", "iron_created",
                "calculate_feot", "no_columns"}:
            continue  # trazas del procesamiento en el informe original
        clave = f"m.{codigo}"
        nivel = "info" if registro["level"] == "info" else "aviso"
        if clave not in _textos["es"]:
            avisos.append(_aviso(nivel, "a.sin_traducir", registro["text"]))
            continue
        datos = registro["data"]
        campos = " / ".join(repr(c) for c in datos.get("columns", []))
        accion = datos.get("action")
        valores = {k: v for k, v in datos.items() if k in ("column", "columns", "count", "total", "tolerance")}
        if "fraction" in datos:
            valores["porcentaje"] = f"{100 * datos['fraction']:g}"
        valores.update(campos=campos, accion=_nombre(f"m.{accion}") if accion in ("excluded", "plotted") else "")
        if not set(re.findall(r"\{(\w+)\}", _textos["es"][clave])) <= valores.keys():
            clave = "a.sin_traducir"
        avisos.append(_aviso(nivel, clave, registro["text"], **valores))
    return avisos


def explicar_error(error: BaseException) -> Dict[str, Any]:
    """Devuelve la clave del mensaje y, si el error no es de la página, el original."""
    if isinstance(error, ErrorGUI):
        return {"clave": error.clave, "datos": error.datos, "original": ""}
    original = f"{type(error).__name__}: {error}"
    if isinstance(error, MemoryError):
        return {"clave": "e.memoria", "datos": {}, "original": original}
    for patron, clave in _mensajes["errores"]:
        hallado = patron.fullmatch(str(error))
        if hallado:
            return {"clave": clave, "original": original,
                    "datos": {str(i): g for i, g in enumerate(hallado.groups(), start=1)}}
    return {"clave": "e.python", "datos": {}, "original": original}


def atender(accion: str, datos_json: str, contenido: Any = None) -> Any:
    """Entrada única desde el navegador: devuelve JSON, o bytes al exportar."""
    try:
        datos = json.loads(datos_json)
        if accion == "exportar":
            return exportar(datos["formato"], datos.get("texto", "none"), datos["figura"])
        if accion == "abrir":
            resultado = abrir_tabla(contenido, datos["nombre"], datos["opciones"])
        elif accion == "graficar":
            resultado = graficar(datos)
        else:
            raise ErrorGUI("e.python")
        return json.dumps({"ok": True, "resultado": resultado}, ensure_ascii=False,
                          allow_nan=False)
    except Exception as error:  # noqa: BLE001 - cada error se muestra en la página
        explicado = {**explicar_error(error), "lectura": getattr(error, "lectura", None),
                     "avisos": getattr(error, "avisos", [])}
        return json.dumps({"ok": False, "error": explicado},
                          ensure_ascii=False, default=str)
