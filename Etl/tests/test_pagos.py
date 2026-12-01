"""Regla de reacción de pago: mismo mes en o después de la visita, o el mes siguiente."""
from __future__ import annotations

import pandas as pd

from etl.pagos import marcar_pago


def _ordenes(*filas: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame(filas, columns=["NIC", "FECHA_EJECUCION"])


def test_marca_pago_mismo_mes_o_siguiente() -> None:
    ordenes = _ordenes(
        ("1", "2026-11-10 08:00:00"),  # pagó después de la visita
        ("2", "2026-11-10 15:00:00"),  # pagó el mismo día, más temprano: cuenta
        ("3", "2026-11-10 08:00:00"),  # pagó antes de la visita y nada en diciembre
        ("4", "2026-11-10 08:00:00"),  # no pagó (y la balanza de diciembre no existe)
        ("5", "2026-10-31 08:00:00"),  # pagó el mes siguiente
        ("6", "2026-12-20 08:00:00"),  # diciembre -> enero del año siguiente
        ("7", "2026-09-15 08:00:00"),  # pagó dos meses después: no cuenta
        ("8", "2026-11-10 08:00:00"),  # antes de la visita y también el mes siguiente
    )
    pagos = pd.DataFrame({
        "NIC": ["1", "2", "3", "5", "6", "7", "8", "8"],
        "PERIODO": [202611, 202611, 202611, 202611, 202701, 202611, 202611, 202612],
        "FECHA_PAGO": ["2026-11-20", "2026-11-10", "2026-11-05", "2026-11-03",
                       "2027-01-04", "2026-11-02", "2026-11-01", "2026-12-07"],
        "VALOR_PAGO": [50000.4, 1000, 9999, 777, 10, 5, 6, 70],
    })

    out = marcar_pago(ordenes, pagos)

    assert out["PAGO"].tolist() == [1, 1, 0, 0, 1, 1, 0, 1]
    assert out["PAGO_MES_SIG"].tolist() == [False, False, False, False, True, True, False, True]
    assert out["PAGO_FECHA"].tolist() == ["2026-11-20", "2026-11-10", None, None,
                                          "2026-11-03", "2027-01-04", None, "2026-12-07"]
    assert out["PAGO_VALOR"].tolist() == [50000, 1000, 0, 0, 777, 10, 0, 70]


def test_nic_con_espacios_cruza_con_cuenta_de_texto() -> None:
    out = marcar_pago(
        _ordenes((" 123", "2026-11-10 08:00:00")),
        pd.DataFrame({"NIC": ["123"], "PERIODO": [202611], "FECHA_PAGO": ["2026-11-11"], "VALOR_PAGO": [5]}),
    )
    assert out["PAGO"].tolist() == [1]
