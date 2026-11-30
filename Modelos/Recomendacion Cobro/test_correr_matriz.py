"""Pruebas del armado de filas de la corrida diaria: no tocan la base ni el modelo."""
import numpy as np
import pandas as pd

from correr_matriz import SIN_BALANZA, filas_para_tabla

DIA = pd.Timestamp('2026-11-27')
UBIC = pd.DataFrame({'zona': ['ATLANTICO SUR'], 'municipio': ['SOLEDAD'], 'barrio': ['CENTRO']},
                    index=pd.Index(['111'], name='cuenta'))


def _hoy(filas: list[tuple[int, str | None]]) -> pd.DataFrame:
    """(cuenta, fecha de pago del mes en la balanza)."""
    return pd.DataFrame({
        'CUENTA': [f[0] for f in filas], 'F_APLICACION_PAGO': [f[1] for f in filas],
        'PLAN': 'MULTIFAMILIAR', 'DEUDA_TOTAL_M1': 150000.4, 'NUM_FACTURAS_M1': 2.0,
        'NUM_VISITAS_PREVIAS': 3.0, 'ULT_RESULTADO_VISITA': 'PAGO',
    })


def _por_nic(t: pd.DataFrame) -> dict:
    return t.set_index('nic').to_dict('index')


def test_pct_redondeado_pronostico_y_ubicacion() -> None:
    t = _por_nic(filas_para_tabla(_hoy([(111, None)]), np.array([0.87654]), ['111'], UBIC, DIA))
    f = t['111']
    assert (f['pct_recomendado'], f['pronostico'], f['municipio']) == (87.7, 'Paga (50 % o más)', 'SOLEDAD')
    assert (f['proyecto'], f['actividad'], str(f['calculado_al'])) == ('aire', 'cobros', '2026-11-27')
    assert f['pct_por_alcance'] == {'plan': 'MULTIFAMILIAR', 'deuda_mes_anterior': 150000,
                                    'facturas_mes_anterior': 2}
    assert pd.isna(f['motivo_exclusion'])


def test_quien_ya_pago_este_mes_sale_sin_pct() -> None:
    # Pagó el mes pasado: sigue en la matriz. Pagó este mes: no hay cobro que lograr.
    t = _por_nic(filas_para_tabla(_hoy([(111, '2026-10-20'), (222, '2026-11-03')]),
                                  np.array([0.3, 0.9]), ['111', '222'], UBIC, DIA))
    assert t['111']['pct_recomendado'] == 30.0
    assert pd.isna(t['222']['pct_recomendado']) and pd.isna(t['222']['pronostico'])
    assert t['222']['motivo_exclusion'].startswith('Ya pagó este mes 03/11')


def test_cuenta_sin_balanza_queda_con_motivo() -> None:
    t = _por_nic(filas_para_tabla(_hoy([(111, None)]), np.array([0.1]), ['111', '333'], UBIC, DIA))
    assert t['333']['motivo_exclusion'] == SIN_BALANZA and pd.isna(t['333']['pct_recomendado'])
    assert t['111']['pronostico'] == 'No paga (menos de 50 %)'


def test_sin_dato_en_json_es_null_y_no_nan() -> None:
    # Un NaN viaja a JSONB como 'NaN', que Postgres rechaza.
    h = _hoy([(111, None)]).assign(DEUDA_TOTAL_M1=np.nan, NUM_FACTURAS_M1=np.nan, PLAN=None)
    f = _por_nic(filas_para_tabla(h, np.array([0.5]), ['111'], UBIC, DIA))['111']
    assert f['pct_por_alcance'] == {'plan': None, 'deuda_mes_anterior': None, 'facturas_mes_anterior': None}
