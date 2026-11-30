"""Reacción de pago: ¿el cliente pagó en el mismo mes, después de la gestión en terreno?

Cada orden (SCR) o gestión (COBROS) se cruza por NIC con la balanza del mes de la
orden. Queda en tres columnas:

* ``PAGO``: 1 = pagó en el mes y en o después de la fecha de la gestión;
  0 = no pagó (o solo pagó antes de la visita); 2 = sin dato (mes anterior a
  `PAGO_DESDE` o mes que la balanza aún no trae). Las de 2 no cuentan en el %.
* ``PAGO_FECHA``: la última fecha de pago del mes (solo si ``PAGO`` = 1).
* ``PAGO_VALOR``: recaudo sin irregularidades del mes (solo si ``PAGO`` = 1).

La balanza solo guarda la última fecha de pago del mes: si el cliente pagó antes
y después de la visita, cuenta como reacción.
"""
from __future__ import annotations

import pandas as pd

from .config import PAGO_DESDE
from .logging_conf import get_logger

log = get_logger()

SIN_DATO = 2


def marcar_pago(df: pd.DataFrame, pagos: pd.DataFrame, periodos: pd.DataFrame) -> pd.DataFrame:
    """Agrega PAGO, PAGO_FECHA y PAGO_VALOR a `df` (no lo modifica en sitio)."""
    out = df.copy()
    dt = pd.to_datetime(out["FECHA_EJECUCION"], errors="coerce")
    periodo = (dt.dt.year * 100 + dt.dt.month).astype("Int64")
    nic = out["NIC"].astype("string").str.strip()

    p = pagos.assign(
        NIC=pagos["NIC"].astype("string").str.strip(),
        PERIODO=pd.to_numeric(pagos["PERIODO"]).astype("Int64"),
        FECHA_PAGO=pd.to_datetime(pagos["FECHA_PAGO"], errors="coerce"),
        VALOR_PAGO=pd.to_numeric(pagos["VALOR_PAGO"], errors="coerce"),
    ).drop_duplicates(["NIC", "PERIODO"], keep="last")

    llave = pd.DataFrame({"NIC": nic, "PERIODO": periodo}, index=out.index)
    cruce = llave.merge(p, on=["NIC", "PERIODO"], how="left")
    cruce.index = out.index

    con_balanza = periodo.isin(set(pd.to_numeric(periodos["PERIODO"]).astype(int)))
    en_ventana = (periodo >= PAGO_DESDE).fillna(False) & con_balanza.fillna(False)
    pago = cruce["FECHA_PAGO"].notna() & (cruce["FECHA_PAGO"] >= dt.dt.normalize())

    out["PAGO"] = SIN_DATO
    out.loc[en_ventana, "PAGO"] = 0
    out.loc[en_ventana & pago, "PAGO"] = 1
    out["PAGO"] = out["PAGO"].astype(int)
    pagaron = out["PAGO"] == 1
    # None y no NaN: esta columna va a sin_gps.json, y NaN no es JSON válido.
    out["PAGO_FECHA"] = cruce["FECHA_PAGO"].dt.strftime("%Y-%m-%d").astype(object).where(pagaron, None)
    out["PAGO_VALOR"] = cruce["VALOR_PAGO"].where(pagaron).fillna(0).round(0)

    base = int(en_ventana.sum())
    log.info("Pago en el mes: %s de %s órdenes desde %s (%.1f%%).",
             f"{int(pagaron.sum()):,}", f"{base:,}", PAGO_DESDE,
             100 * pagaron.sum() / base if base else 0)
    return out
