"""Regla de «pagó en el mes»: mismo NIC, mismo mes y pago en o después de la gestión."""
from __future__ import annotations

import pandas as pd

from etl.pagos import marcar_pago


def _ordenes(*filas: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame(filas, columns=["NIC", "FECHA_EJECUCION"])


PERIODOS = pd.DataFrame({"PERIODO": [202610, 202611]})


def test_marca_pago_segun_fecha_y_mes() -> None:
    ordenes = _ordenes(
        ("1", "2026-11-10 08:00:00"),  # pagó después de la visita
        ("2", "2026-11-10 15:00:00"),  # pagó el mismo día, más temprano: cuenta
        ("3", "2026-11-10 08:00:00"),  # pagó antes de la visita
        ("4", "2026-11-10 08:00:00"),  # no pagó
        ("5", "2026-10-31 08:00:00"),  # pagó, pero en noviembre: otro mes
        ("6", "2026-08-15 08:00:00"),  # antes de PAGO_DESDE
        ("7", "2026-12-02 08:00:00"),  # mes que la balanza aún no trae
    )
    pagos = pd.DataFrame({
        "NIC": ["1", "2", "3", "5", "7"],
        "PERIODO": [202611, 202611, 202611, 202611, 202612],
        "FECHA_PAGO": ["2026-11-20", "2026-11-10", "2026-11-05", "2026-11-03", "2026-12-05"],
        "VALOR_PAGO": [50000.4, 1000, 9999, 777, 10],
    })

    out = marcar_pago(ordenes, pagos, PERIODOS)

    assert out["PAGO"].tolist() == [1, 1, 0, 0, 0, 2, 2]
    assert out["PAGO_FECHA"].tolist()[:3] == ["2026-11-20", "2026-11-10", None]
    assert out["PAGO_VALOR"].tolist()[:4] == [50000, 1000, 0, 0]


def test_nic_numerico_cruza_con_cuenta_de_texto() -> None:
    out = marcar_pago(
        _ordenes(("00123 ", "2026-11-10 08:00:00")).assign(NIC=[" 123"]),
        pd.DataFrame({"NIC": ["123"], "PERIODO": [202611], "FECHA_PAGO": ["2026-11-11"], "VALOR_PAGO": [5]}),
        PERIODOS,
    )
    assert out["PAGO"].tolist() == [1]
