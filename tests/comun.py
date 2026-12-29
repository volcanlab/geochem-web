"""Utilidades de las pruebas: catálogo, motor y pedidos con las tablas de ejemplo."""

import copy
import importlib.util
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

RAIZ = Path(__file__).resolve().parents[1]
FUENTES = RAIZ / "fuentes"
RECURSOS = {
    "version": json.loads((FUENTES / "config.json").read_text(encoding="utf-8"))["geochem"],
    "catalogo": json.loads((FUENTES / "catalogo.json").read_text(encoding="utf-8")),
    "mensajes": json.loads((FUENTES / "mensajes.json").read_text(encoding="utf-8")),
    "textos": {idioma: json.loads((FUENTES / f"textos.{idioma}.json").read_text(
        encoding="utf-8")) for idioma in ("en", "es")}}
AUTO = {"separador": "auto", "decimal": "auto", "codificacion": "auto"}


def cargar_motor() -> Any:
    """Importa fuentes/motor.py con el catálogo configurado."""
    especificacion = importlib.util.spec_from_file_location("motor", FUENTES / "motor.py")
    motor = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(motor)
    motor.configurar(json.dumps(RECURSOS))
    motor.IDIOMA = "es"  # los errores, en el idioma de las pruebas
    return motor


CATALOGO = cargar_motor()._catalogo
DIAGRAMAS = {d["id"]: d for d in CATALOGO["diagramas"]}


def escribir(item: Dict[str, Any], idioma: str = "es") -> str:
    """Texto de un aviso o error, como lo escribe la página."""
    def mostrar(valor: Any) -> str:
        if isinstance(valor, dict):
            return escribir(valor, idioma)
        return ", ".join(map(mostrar, valor)) if isinstance(valor, list) else str(valor)

    datos = item.get("datos") or {}
    return re.sub(r"\{(\w+)\}", lambda m: mostrar(datos.get(m.group(1), m.group(0))),
                  RECURSOS["textos"][idioma][item["clave"]])


def ejemplo(diagrama: Dict[str, Any]) -> str:
    """Nombre de la tabla de ejemplo de un diagrama."""
    tabla = "waters" if diagrama["tabla"] == "aguas" else "rocks"
    return f"synthetic_example_{tabla}.csv"


def pedido(diagrama: Dict[str, Any], info: Dict[str, Any], **cambios: Any) -> Dict[str, Any]:
    """Pedido con los valores por defecto de la página para un diagrama."""
    columnas = [columna["nombre"] for columna in info["columnas"]]

    def buscar(opciones: Any) -> str:
        return next((f"col:{c}" for c in opciones if c in columnas), "")

    args: Dict[str, Any] = {}
    for arg in diagrama["argumentos"]:
        if arg["tipo"] == "opcion":
            args[arg["nombre"]] = arg["defecto"]
        elif arg["tipo"] == "elementos":
            args[arg["nombre"]] = CATALOGO["listas_elementos"][arg["defecto"]]
        elif arg["tipo"] == "columna":
            args[arg["nombre"]] = buscar(arg["defecto"])
        elif arg["tipo"] == "columnas":
            args[arg["nombre"]] = [
                "calc:FeOT" if c == "FeOT" and c not in columnas else f"col:{c}"
                for c in arg["defecto"]]
        elif arg["tipo"] == "vertices":
            args[arg["nombre"]] = [buscar(opciones) for opciones in arg["defecto"]]
    opciones = {"iron": "medido"} if "iron" in diagrama["opciones"] else {}
    base = {"diagrama": diagrama["id"], "args": args, "opciones": opciones,
            "pasos": {}, "grupo": columnas[1] if len(columnas) > 1 else None}
    base = copy.deepcopy(base)
    base["args"].update(cambios.pop("args", {}))
    base["opciones"].update(cambios.pop("opciones", {}))
    return {**base, **cambios}


def variantes() -> Iterator[Tuple[str, Dict[str, Any]]]:
    """Cada diagrama con cada valor de sus argumentos cerrados (kind, scheme, norm)."""
    for identificador, diagrama in DIAGRAMAS.items():
        cerrados = [arg for arg in diagrama["argumentos"] if arg["tipo"] == "opcion"]
        if not cerrados:
            yield identificador, {}
        for arg in cerrados:
            for opcion in arg["opciones"]:
                yield identificador, {arg["nombre"]: opcion["valor"]}
