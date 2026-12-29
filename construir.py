#!/usr/bin/env python3
"""Arma index.html, un solo archivo, con el contenido de fuentes/.

Uso:
    python3 construir.py              escribe index.html
    python3 construir.py --comprobar  falla si index.html no corresponde a fuentes/

Solo usa la biblioteca estándar. Las versiones están en fuentes/config.json.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
FUENTES = RAIZ / "fuentes"
# Lista cerrada: ninguna otra tabla de fuentes/ puede terminar en la página
EJEMPLOS = ("synthetic_example_waters.csv", "synthetic_example_rocks.csv")


def leer(nombre: str) -> str:
    """Devuelve el texto de un archivo de fuentes/."""
    return (FUENTES / nombre).read_text(encoding="utf-8")


def huella(texto: str) -> str:
    """Hash de un bloque en línea, como lo pide la política de seguridad (CSP)."""
    resumen = hashlib.sha256(texto.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(resumen).decode()}'"


def armar() -> str:
    """Devuelve el HTML completo."""
    config = json.loads(leer("config.json"))
    catalogo = json.loads(leer("catalogo.json"))
    textos = {}
    for idioma in ("en", "es"):
        textos[idioma] = {
            clave: valor.replace("{mb}", str(config["descarga_mb"]))
            for clave, valor in json.loads(leer(f"textos.{idioma}.json")).items()}
    if set(textos["en"]) != set(textos["es"]):
        raise SystemExit("textos.en.json y textos.es.json no tienen las mismas claves")
    css, js = leer("estilo.css"), leer("app.js")
    if "</script" in js.lower() or "</style" in css.lower():
        raise SystemExit("app.js o estilo.css cierran su propio bloque")
    ejemplos = {nombre: leer(nombre) for nombre in EJEMPLOS}
    recursos = json.dumps(
        {"config": config, "catalogo": catalogo, "motor": leer("motor.py"),
         "mensajes": json.loads(leer("mensajes.json")), "textos": textos,
         "trabajador": leer("trabajador.js"), "ejemplos": ejemplos},
        ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    pyodide = f"https://cdn.jsdelivr.net/pyodide/v{config['pyodide']}/full/"
    csp = "; ".join([
        "default-src 'none'",
        f"script-src {huella(js)} 'wasm-unsafe-eval' {pyodide}",
        "worker-src blob:",
        f"connect-src {pyodide} https://pypi.org/ https://files.pythonhosted.org/",
        f"style-src {huella(css)}",
        "img-src blob: data:", "base-uri 'none'", "form-action 'none'",
    ])
    valores = {"CSP": csp, "GEOCHEM": config["geochem"], "PYODIDE": config["pyodide"],
               "DOI": config["doi_version"],
               "CSS": css, "JS": js, "RECURSOS": recursos}
    # Una sola pasada: el contenido insertado no se vuelve a examinar
    return re.sub(r"\{\{([A-Z]+)\}\}", lambda marca: valores[marca.group(1)],
                  leer("plantilla.html"))


def main() -> None:
    """Escribe o comprueba index.html."""
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--comprobar", action="store_true")
    opciones = argumentos.parse_args()
    destino, html = RAIZ / "index.html", armar()
    if opciones.comprobar:
        if not destino.exists() or destino.read_text(encoding="utf-8") != html:
            sys.exit("index.html no corresponde a fuentes/: ejecuta python3 construir.py")
        print("index.html corresponde a fuentes/")
        return
    destino.write_text(html, encoding="utf-8")
    print(f"{destino.name}: {len(html.encode('utf-8')) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
