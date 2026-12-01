"""Los polígonos de barrio del tamaño de un municipio no se usan como barrio."""
from __future__ import annotations

import json
from pathlib import Path

from etl.geo import _cargar_barrios


def _cuadro(nombre: str, lado: float) -> dict:
    r = [[-74.9, 10.6], [-74.9 + lado, 10.6], [-74.9 + lado, 10.6 + lado], [-74.9, 10.6 + lado], [-74.9, 10.6]]
    return {"type": "Feature", "properties": {"nombre": nombre, "municipio": nombre},
            "geometry": {"type": "Polygon", "coordinates": [r]}}


def test_descarta_poligono_de_municipio(tmp_path: Path) -> None:
    # 0,01° de lado ≈ 1,2 km²: casco urbano. 0,18° ≈ 400 km²: todo Sabanalarga.
    ruta = tmp_path / "barrios.geojson"
    ruta.write_text(json.dumps({"type": "FeatureCollection",
                                "features": [_cuadro("Baranoa", 0.01), _cuadro("SABANALARGA", 0.18)]}),
                    encoding="utf-8")
    nombres = [f["properties"]["nombre"] for f in _cargar_barrios(ruta)["features"]]
    assert nombres == ["Baranoa"]
