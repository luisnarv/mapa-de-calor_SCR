"""Capa geográfica: límites de barrio/municipio/zona y su enlace con las órdenes.

Las órdenes se enlazan a los polígonos catastrales por **geometría** (punto en
polígono), no por nombre: el nombre solo cruzaba el 46% de las órdenes; la
geometría cruza el 99,8%. Lógica idéntica al `Index.py` original.
"""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .logging_conf import get_logger

log = get_logger()


def _cargar_geojson(path: Path) -> dict[str, Any] | None:
    """Lee un GeoJSON; devuelve None (con aviso) si no existe."""
    if not path.exists():
        log.warning("No encuentro %s. Se omite esa capa.", path.name)
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# Un «barrio» más grande que esto es un municipio entero. El geojson trae uno así:
# «SABANALARGA», ~400 km² con toda su zona rural (los cascos urbanos que llevan el
# nombre del municipio miden 1-3 km²). Usado como barrio, en cobros rebautizaba
# cientos de gestiones de veredas distintas como «SABANALARGA», y en el mapa tapaba
# los barrios rurales que caen dentro.
MAX_KM2_BARRIO = 20.0
# km² por grado² cerca de la latitud del Atlántico (~10,8° N).
_KM2_POR_GRADO2 = 111.32 * 109.35


def _area_km2(geom: dict[str, Any]) -> float:
    """Área aproximada (anillos exteriores, fórmula del cordón) de un Polygon/MultiPolygon."""
    polis = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    total = 0.0
    for poli in polis:
        r = poli[0]
        total += abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(r, r[1:] + r[:1]))) / 2
    return total * _KM2_POR_GRADO2


def _cargar_barrios(path: Path) -> dict[str, Any] | None:
    """El geojson de barrios sin los polígonos del tamaño de un municipio."""
    gj = _cargar_geojson(path)
    if gj is None:
        return None
    quedan = []
    for f in gj["features"]:
        km2 = _area_km2(f["geometry"])
        if km2 > MAX_KM2_BARRIO:
            log.info("Barrio «%s» descartado: %.0f km² es un municipio, no un barrio.",
                     f["properties"].get("nombre", ""), km2)
        else:
            quedan.append(f)
    return {**gj, "features": quedan}


def _anillos(geom: dict[str, Any]) -> list:
    """GeoJSON usa [lon,lat]; Leaflet quiere [lat,lon]. Devuelve polígonos->anillos."""
    tipo, coords = geom["type"], geom["coordinates"]
    polis = [coords] if tipo == "Polygon" else coords
    return [
        [[[round(p[1], 5), round(p[0], 5)] for p in anillo] for anillo in poli]
        for poli in polis
    ]


def _sin_tildes(texto: str) -> str:
    """'MANATÍ' -> 'MANATI': la base escribe los municipios sin tilde, los geojson con ella."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def asignar_territorio(d: pd.DataFrame, path_barrios: Path, path_municipios: Path) -> pd.DataFrame:
    """Corrige MUNICIPIO y barrio de cada gestión con lo que dice su GPS.

    El nombre de barrio de la base no es confiable: puede traer un barrio de
    Soledad pegado a un municipio que no es. Aquí manda el punto: si cae dentro
    de un polígono de barrio, se toman su nombre y su municipio; si solo cae en un
    municipio, se corrige el municipio y se deja el barrio de la base; si no cae
    en nada, no se toca. El municipio de un polígono se saca del polígono de
    municipio que contiene su punto interior, no de su propiedad `municipio`,
    porque el geojson de barrios trae tildes dañadas ("SANTO TOM�S").

    Requiere ``LATITUD``/``LONGITUD`` y un índice de posiciones 0..n-1.
    """
    gb, gm = _cargar_barrios(path_barrios), _cargar_geojson(path_municipios)
    if gb is None or gm is None:
        return d
    try:
        import shapely as _sh
        from shapely.geometry import shape
        from shapely.strtree import STRtree
    except ImportError:
        log.warning("Falta 'shapely'. Se dejan MUNICIPIO y barrio como vienen de la base.")
        return d

    formas_b = [shape(f["geometry"]) for f in gb["features"]]
    formas_m = [shape(f["geometry"]) for f in gm["features"]]
    nom_b = np.array([f["properties"].get("nombre", "") for f in gb["features"]], dtype=object)
    nom_m = np.array([_sin_tildes(f["properties"].get("nombre", "")) for f in gm["features"]], dtype=object)
    arbol_m = STRtree(formas_m)
    arbol_b = STRtree(formas_b)

    # Municipio de cada polígono de barrio (por su punto interior).
    muni_de_b = np.array([_sin_tildes(f["properties"].get("municipio", "")) for f in gb["features"]], dtype=object)
    interior = _sh.points(np.array([[g.representative_point().x, g.representative_point().y] for g in formas_b]))
    ib, im = arbol_m.query(interior, predicate="within")
    muni_de_b[ib] = nom_m[im]
    # Los que quedan fuera de todo municipio (borde mal dibujado) toman el más cercano.
    sin = np.setdiff1d(np.arange(len(formas_b)), ib)
    if len(sin):
        ib2, im2 = arbol_m.query_nearest(interior[sin])
        muni_de_b[sin[ib2]] = nom_m[im2]

    puntos = _sh.points(d["LONGITUD"].values, d["LATITUD"].values)
    en_muni = np.full(len(d), -1)
    pm = arbol_m.query(puntos, predicate="within")
    en_muni[pm[0]] = pm[1]
    en_barrio = np.full(len(d), -1)
    pb = arbol_b.query(puntos, predicate="within")
    en_barrio[pb[0]] = pb[1]

    muni = d["MUNICIPIO"].to_numpy(dtype=object).copy()
    barrio = d["LOCALIDAD/BARRIO"].to_numpy(dtype=object).copy()
    ok = en_muni >= 0
    muni[ok] = nom_m[en_muni[ok]]
    ok = en_barrio >= 0
    muni[ok] = muni_de_b[en_barrio[ok]]
    barrio[ok] = nom_b[en_barrio[ok]]

    cambian = int((muni != d["MUNICIPIO"].to_numpy(dtype=object)).sum())
    log.info("Territorio por GPS: %s de %s gestiones con municipio corregido; "
             "%s dentro de un barrio oficial.", f"{cambian:,}", f"{len(d):,}", f"{int(ok.sum()):,}")
    d = d.copy()
    d["MUNICIPIO"], d["LOCALIDAD/BARRIO"] = muni, barrio
    # Marca qué nombres vienen de un polígono: `unificar_barrios` los prefiere.
    d["_BARRIO_POLIGONO"] = ok
    return d


def link_barrios(d: pd.DataFrame, path: Path) -> list[dict[str, Any]]:
    """Enlaza cada polígono de barrio con el barrio del dato por mayoría geométrica.

    Args:
        d: DataFrame indexado; requiere columnas ``b`` (índice de barrio),
            ``LATITUD`` y ``LONGITUD``.
        path: ruta al GeoJSON de barrios.

    Returns:
        Lista de polígonos ``{n, m, b, cf, r}`` (nombre, municipio, índice de
        barrio enlazado o -1, confianza, anillos). Lista vacía si no hay geojson
        o falta shapely.
    """
    gj = _cargar_barrios(path)
    if gj is None:
        return []
    try:
        import shapely as _sh
        from shapely.geometry import shape
        from shapely.strtree import STRtree
    except ImportError:
        log.warning("Falta 'shapely' (pip install shapely). Sin límites de barrio.")
        return []

    formas = [shape(f["geometry"]) for f in gj["features"]]
    arbol = STRtree(formas)
    puntos = _sh.points(d["LONGITUD"].values, d["LATITUD"].values)
    pares = arbol.query(puntos, predicate="within")
    asignacion = np.full(len(d), -1)
    asignacion[pares[0]] = pares[1]
    d = d.reset_index(drop=True)
    d["_poly"] = asignacion
    fuera = int((asignacion < 0).sum())

    # Voto de mayoría: barrio del dato -> polígono con más de sus órdenes.
    enlace: dict[int, list[tuple[int, int, int]]] = {}
    for bidx, grp in d[d["_poly"] >= 0].groupby("b"):
        vc = grp["_poly"].value_counts()
        enlace.setdefault(int(vc.index[0]), []).append((int(bidx), int(vc.iloc[0]), len(grp)))

    # Un polígono puede recibir varios barrios del dato: se queda con el mayor.
    pol2b: dict[int, tuple[int, float]] = {}
    for poly, candidatos in enlace.items():
        bidx, n, total = max(candidatos, key=lambda x: x[1])
        pol2b[poly] = (bidx, round(n / total, 2))

    bpoly: list[dict[str, Any]] = []
    bajos = 0
    for i, feature in enumerate(gj["features"]):
        props = feature["properties"]
        bidx, cf = pol2b.get(i, (-1, 0))
        if cf and cf < 0.6:
            bajos += 1
        bpoly.append({
            "n": props.get("nombre", ""),
            "m": props.get("municipio", ""),
            "b": bidx,
            "cf": cf,
            "r": _anillos(feature["geometry"]),
        })

    enlazados = sum(1 for p in bpoly if p["b"] >= 0)
    dentro = len(d) - fuera
    log.info("Límites de barrio: %d polígonos, %d enlazados. %s/%s órdenes dentro (%.1f%%).",
             len(bpoly), enlazados, f"{dentro:,}", f"{len(d):,}",
             dentro / len(d) * 100 if len(d) else 0)
    if bajos:
        log.warning("%d polígonos con enlace de baja confianza (<60%%).", bajos)
    return bpoly


def load_municipios(path: Path) -> list[dict[str, Any]]:
    """Carga los polígonos de municipio: ``{n, r}``."""
    gj = _cargar_geojson(path)
    if gj is None:
        return []
    mpoly = [{"n": f["properties"].get("nombre", ""), "r": _anillos(f["geometry"])}
             for f in gj["features"]]
    log.info("Límites de municipio: %d polígonos.", len(mpoly))
    return mpoly


def load_zonas(path: Path) -> list[dict[str, Any]]:
    """Carga los polígonos de zona: ``{n, c, r}`` (nombre, color, anillos)."""
    gj = _cargar_geojson(path)
    if gj is None:
        return []
    zpoly = [{"n": f["properties"].get("zona", ""),
              "c": f["properties"].get("color", ""),
              "r": _anillos(f["geometry"])}
             for f in gj["features"]]
    log.info("Límites de zona: %d polígonos.", len(zpoly))
    return zpoly
