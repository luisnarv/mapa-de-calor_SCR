"""Pruebas del objetivo de la matriz de cobro: no tocan la base.

    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe -m pytest -q
"""
import pandas as pd

from comun import objetivo


def _visita(cuenta: str, fecha: str, resultado: str, gestion: str = 'VISITA GESTOR') -> dict:
    return {'cuenta': cuenta, 'fecha_gestion': fecha, 'resultado_cobranza': resultado, 'gestion': gestion}


def _pago(cuenta: str, periodo: int, fecha: str | None) -> dict:
    return {'cuenta': int(cuenta), 'periodo': periodo, 'fecha_pago': fecha}


def _y(visitas: list[dict], pagos: list[dict]) -> dict:
    s = objetivo(pd.DataFrame(visitas), pd.DataFrame(pagos, columns=['cuenta', 'periodo', 'fecha_pago']))
    return {(c, p): int(v) for (c, p), v in s.items()}


def test_pago_antes_de_la_visita_queda_fuera() -> None:
    # La visita no tenía nada que lograr: contarla como cobro era el error que inflaba el AUC.
    y = _y([_visita('1', '2026-10-20 10:00', 'Cobro total')], [_pago('1', 202610, '2026-10-05')])
    assert y == {}


def test_pago_el_mismo_dia_o_despues_cuenta() -> None:
    y = _y([_visita('1', '2026-10-20 10:00', 'Cobro total'), _visita('2', '2026-10-20 08:00', 'Cobro parcial')],
           [_pago('1', 202610, '2026-10-20'), _pago('2', 202610, '2026-10-28')])
    assert y == {(1, 202610): 1, (2, 202610): 1}


def test_se_mide_contra_la_primera_visita_del_mes() -> None:
    # Pagó entre la primera y la segunda visita: la primera sí lo logró.
    y = _y([_visita('1', '2026-10-03', 'Cobro total'), _visita('1', '2026-10-25', 'Cobro total')],
           [_pago('1', 202610, '2026-10-10')])
    assert y == {(1, 202610): 1}


def test_sin_cobro_es_cero_y_sin_facturacion_y_llamadas_no_entran() -> None:
    y = _y([_visita('1', '2026-10-03', 'Sin cobro'), _visita('2', '2026-10-03', 'Sin facturacion'),
            _visita('3', '2026-10-03', 'Cobro total', gestion='LLAMADA')],
           [_pago('1', 202610, None), _pago('3', 202610, '2026-10-04')])
    assert y == {(1, 202610): 0}


def test_cobro_sin_fecha_de_pago_se_conserva() -> None:
    # Sin fecha no se puede decir que pagó antes: se queda con lo que dice el resultado del mes.
    y = _y([_visita('1', '2026-10-03', 'Cobro total')], [])
    assert y == {(1, 202610): 1}
