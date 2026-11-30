"""Consulta masiva de la matriz de alcance. No toca Postgres: la sesión se sustituye."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.deps import get_db
from app.main import app
from app.schemas.matriz_alcance import MAX_NICS, ConsultaMatrizRequest

URL = "/api/v1/matriz-alcance"
AIRE = {"proyecto": "aire", "actividad": "scr"}

FILAS = [
    {"nic": "200", "calculado_al": date(2026, 11, 13), "alcance_recomendado": "Brigada Liviana",
     "pct_recomendado": Decimal("71.5")},
    {"nic": "100", "calculado_al": date(2026, 11, 12), "alcance_recomendado": None,
     "pct_recomendado": None},
]


class SesionFalsa:
    """Devuelve FILAS filtradas por los NICs pedidos, como haría el `= ANY(:nics)`."""

    def __init__(self) -> None:
        self.parametros: dict = {}

    async def execute(self, _sentencia, parametros):
        self.parametros = parametros
        self._filas = [f for f in FILAS if f["nic"] in parametros["nics"]]
        return self

    def mappings(self):
        return self

    def all(self):
        return self._filas


@pytest.fixture
def cliente():
    sesion = SesionFalsa()

    async def _db():
        yield sesion

    app.dependency_overrides[get_db] = _db
    yield TestClient(app), sesion
    app.dependency_overrides.pop(get_db, None)


def test_devuelve_en_el_orden_pedido_y_separa_los_que_no_estan(cliente):
    c, _ = cliente
    r = c.post(URL, params=AIRE, json={"nics": ["100", "999", "200"]})
    assert r.status_code == 200
    cuerpo = r.json()
    assert [f["nic"] for f in cuerpo["resultados"]] == ["100", "200"]
    assert cuerpo["no_encontrados"] == ["999"]
    assert (cuerpo["solicitados"], cuerpo["encontrados"]) == (3, 2)


def test_solo_devuelve_el_pct_recomendado(cliente):
    c, _ = cliente
    fila = c.post(URL, params=AIRE, json={"nics": ["200"]}).json()["resultados"][0]
    # El numeric sale como número, no como texto.
    assert fila == {"nic": "200", "pct_recomendado": 71.5}


def test_un_excluido_sale_sin_recomendacion(cliente):
    c, _ = cliente
    fila = c.post(URL, params=AIRE, json={"nics": ["100"]}).json()["resultados"][0]
    assert fila == {"nic": "100", "pct_recomendado": None}


def test_acepta_numeros_quita_repetidos_y_espacios(cliente):
    c, sesion = cliente
    c.post(URL, params=AIRE, json={"nics": [200, " 200 ", "100"]})
    assert sesion.parametros["nics"] == ["200", "100"]


@pytest.mark.parametrize("nics", [[], ["12a"], [str(i) for i in range(MAX_NICS + 1)]])
def test_rechaza_lo_invalido_con_422(cliente, nics):
    c, _ = cliente
    assert c.post(URL, params=AIRE, json={"nics": nics}).status_code == 422


def test_el_error_dice_cual_nic_esta_mal():
    with pytest.raises(ValidationError, match="'12a'"):
        ConsultaMatrizRequest(nics=["100", "12a"])


def test_consulta_individual(cliente):
    c, _ = cliente
    assert c.get("/api/v1/matriz-alcance/200", params=AIRE).json()["pct_recomendado"] == 71.5
    r = c.get("/api/v1/matriz-alcance/999", params=AIRE)
    assert r.status_code == 404
    assert "SCR en aire" in r.json()["detail"]


@pytest.mark.parametrize("params", [{}, {"proyecto": "aire"}, {"actividad": "scr"}])
def test_proyecto_y_actividad_son_obligatorios(cliente, params):
    c, _ = cliente
    assert c.post(URL, params=params, json={"nics": ["200"]}).status_code == 422
    assert c.get(f"{URL}/200", params=params).status_code == 422


def test_proyecto_desconocido_dice_cuales_valen(cliente):
    c, _ = cliente
    r = c.post(URL, params={"proyecto": "afinia", "actividad": "scr"}, json={"nics": ["200"]})
    assert r.status_code == 400
    assert "electrohuila" in r.json()["detail"]


def test_mayusculas_y_espacios_en_los_parametros(cliente):
    c, _ = cliente
    r = c.post(URL, params={"proyecto": " Aire ", "actividad": "SCR"}, json={"nics": ["200"]})
    assert r.status_code == 200


@pytest.mark.parametrize("actividad", ["cobro", "cobros"])
def test_matriz_que_todavia_no_existe_no_finge_que_los_nics_no_estan(cliente, actividad):
    c, sesion = cliente
    r = c.post(URL, params={"proyecto": "electrohuila", "actividad": actividad}, json={"nics": ["200"]})
    assert r.status_code == 404
    assert "electrohuila/cobros" in r.json()["detail"] and "aire/cobros" in r.json()["detail"]
    assert sesion.parametros == {}  # ni siquiera consulta la base


@pytest.mark.parametrize("actividad", ["cobro", "cobros"])
def test_aire_cobros_lee_la_tabla_de_su_matriz(cliente, actividad):
    # Cobros no pasa por la vista de SCR: su universo es lo que dejó su propia corrida.
    c, sesion = cliente
    r = c.post(URL, params={"proyecto": "aire", "actividad": actividad}, json={"nics": ["200", "999"]})
    assert r.status_code == 200
    assert sesion.parametros["proyecto"] == "aire" and sesion.parametros["actividad"] == "cobros"
    assert r.json()["resultados"] == [{"nic": "200", "pct_recomendado": 71.5}]
    assert r.json()["no_encontrados"] == ["999"]


def test_cuenta_sin_gestiones_de_cobro_dice_cobros(cliente):
    c, _ = cliente
    r = c.get(f"{URL}/999", params={"proyecto": "aire", "actividad": "cobros"})
    assert r.status_code == 404
    assert "COBROS en aire" in r.json()["detail"]


def test_electrohuila_lee_la_tabla_filtrando_su_proyecto(cliente):
    c, sesion = cliente
    r = c.post(URL, params={"proyecto": "electrohuila", "actividad": "scr"}, json={"nics": ["200", "999"]})
    assert r.status_code == 200
    # Sin el filtro, un NIC con el mismo número en Aire saldría como de Electrohuila.
    assert sesion.parametros["proyecto"] == "electrohuila" and sesion.parametros["actividad"] == "scr"
    assert r.json()["no_encontrados"] == ["999"]
