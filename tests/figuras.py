"""Comparación de figuras SVG: claves de cada diagrama y posición de las muestras.

La página dibuja con el Matplotlib de Pyodide y el estudiante con el suyo: los márgenes
cambian unos puntos y los píxeles no coinciden. Lo que debe coincidir es el contenido:
los textos, y la posición de cada símbolo respecto del marco de sus ejes.
"""

import re
import xml.etree.ElementTree as ET  # solo lee SVG generados por estas pruebas
from collections import Counter
from typing import Dict, Iterator, List, Tuple

import numpy as np

SVG = "{http://www.w3.org/2000/svg}"
COLORES = ("#1f77b4", "#8c564b", "#17becf")  # los tres grupos de las tablas de ejemplo
TOLERANCIA_PT = 1.0  # residuo máximo de una posición, en puntos (1/72 de pulgada)
TOLERANCIA_ESCALA = 0.05  # cambio máximo del tamaño de los ejes entre versiones

# Texto de la figura que no aparece en ningún otro diagrama (sin espacios)
CLAVES: Dict[str, str] = {
    "TAS": "Tephriphonolite", "winchester_floyd": "(WinchesterandFloyd,1977)",
    "R1R2": "R=6Ca+2Mg+Al", "K2O_SiO2": "KO-SiOdiagram", "AFM": "Irvine&Baragar(1971)",
    "miyashiro": "(Miyashiro,1974)", "jensen": "KOMATIITIC", "shand": "Metaluminous",
    "pearce_cann": "(PearceandCann,1973)", "wood": "(Wood,1980)",
    "meschede": "(Meschede,1986)", "shervais": "(Shervais,1982)",
    "cabanis": "(CabanisandLecolle,1989)", "mullen": "(Mullen,1983)",
    "cr_y": "Cr-Ydiagram(Pearce,1982)", "tkp": "TiO2-K2O-P2O5diagram",
    "taktip": "TAKTIPdiagram", "pearce_granite": "forgranites(Pearceetal.,1984)",
    "harris": "(Harrisetal.,1986)", "sr_y": "Sr/Y-Ydiagram", "la_yb": "(La/Yb)-Ybdiagram",
    "barker": "NormativeAn-Ab-Or", "streckeisen_lemaitre": "(StreckeisenandLeMaitre,1979)",
    "qz_ab_or": "NormativeQ-Ab-Or", "yoder_tilley": "(Yoder|(Thompson,1984)",
    "cmas": "CMASprojectionfromolivine", "spider": "Rock/", "harker": "HarkerDiagrams",
    "scatter": "MgOvsSiO2", "ternary": "=Ba", "piper": "Piperdiagram",
    "stiff": "Stiffdiagrams", "cl_so4_hco3": "Cl-SO-HCOdiagram", "cl_li_b": "Cl-Li-Bdiagram",
    "na_k_mg": "Na-K-Mgdiagram(Giggenbach,1988)",
}


def textos(raiz: ET.Element) -> Counter:
    """Textos de la figura, sin espacios."""
    return Counter(re.sub(r"\s+", "", "".join(nodo.itertext()))
                   for nodo in raiz.iter(f"{SVG}text"))


def _visibles(nodo: ET.Element) -> Iterator[ET.Element]:
    """Elementos dibujados, sin definiciones ni leyendas."""
    if (nodo.get("id") or "").startswith("legend") or nodo.tag == f"{SVG}defs":
        return
    yield nodo
    for hijo in nodo:
        yield from _visibles(hijo)


def _vertices(nodo: ET.Element) -> List[Tuple[float, ...]]:
    numeros = [float(n) for n in re.findall(r"-?\d+\.?\d*", nodo.get("d", ""))]
    return list(zip(numeros[::2], numeros[1::2]))


def simbolos(raiz: ET.Element) -> Dict[str, List[Tuple[float, ...]]]:
    """Posición de lo dibujado con el color de cada grupo, sin contar la leyenda."""
    halladas: Dict[str, List[Tuple[float, ...]]] = {color: [] for color in COLORES}
    for nodo in _visibles(raiz):
        for color in COLORES:
            if f"fill: {color}" not in nodo.get("style", ""):
                continue
            if nodo.tag == f"{SVG}use":
                halladas[color].append((float(nodo.get("x")), float(nodo.get("y"))))
            elif nodo.tag == f"{SVG}path":
                halladas[color] += _vertices(nodo)
    return halladas


def marco(ejes: ET.Element) -> Tuple[np.ndarray, np.ndarray]:
    """Esquinas del recuadro de unos ejes. Sin recuadro, las de su plantilla.

    Nunca usa las muestras: si se corren respecto de los ejes, se debe notar.
    """
    trazos = [np.array(_vertices(nodo)) for nodo in _visibles(ejes)
              if nodo.tag == f"{SVG}path" and nodo.get("d")
              and not any(color in nodo.get("style", "") for color in COLORES)]
    primero = trazos[0]
    recuadro = len(primero) in (4, 5) and all(
        len(np.unique(primero[:, eje].round(3))) == 2 for eje in (0, 1))
    puntos = primero if recuadro else np.concatenate(trazos)
    return puntos.min(axis=0), puntos.max(axis=0)


def comprobar_clave(raiz: ET.Element, diagrama: str) -> None:
    """Falla si la figura no tiene el texto propio de ese diagrama."""
    presentes = textos(raiz)
    assert any(parte in f"={texto}=" if parte[0] != "=" else parte == f"={texto}"
               for parte in CLAVES[diagrama].split("|") for texto in presentes), (
        f"la figura no parece un {diagrama}")


def _ejes(raiz: ET.Element) -> List[ET.Element]:
    return [n for n in raiz.iter(f"{SVG}g") if (n.get("id") or "").startswith("axes_")]


def comparar(una: ET.Element, otra: ET.Element) -> float:
    """Falla si dos figuras no tienen el mismo contenido. Devuelve el residuo en puntos.

    El cambio de escala y origen se calcula con el marco de cada panel, no con las muestras.
    """
    assert textos(una) == textos(otra), "los textos de las figuras son distintos"
    paneles = list(zip(_ejes(una), _ejes(otra)))
    assert len(_ejes(una)) == len(_ejes(otra)), "distinto número de paneles"
    residuo, muestras = 0.0, 0
    for primero, segundo in paneles:
        a, b = simbolos(primero), simbolos(segundo)
        assert {c: len(p) for c, p in a.items()} == {c: len(p) for c, p in b.items()}
        a, b = (np.array([p for color in COLORES for p in x[color]]) for x in (a, b))
        if not len(a):
            continue
        muestras += len(a)
        (inicio_a, fin_a), (inicio_b, fin_b) = marco(primero), marco(segundo)
        escala = (fin_b - inicio_b) / (fin_a - inicio_a)
        assert np.abs(escala - 1).max() <= TOLERANCIA_ESCALA, f"escala {escala}"
        residuo = max(residuo, float(np.abs((a - inicio_a) * escala + inicio_b - b).max()))
    assert muestras, "la figura no tiene muestras"
    assert residuo <= TOLERANCIA_PT, f"posiciones distintas: {residuo:.2f} pt"
    return residuo
