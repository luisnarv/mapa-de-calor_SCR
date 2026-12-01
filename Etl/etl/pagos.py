"""Reacción de pago: ¿el cliente pagó después de la gestión en terreno?

Cada orden (SCR) o gestión (COBROS) se cruza por NIC con la balanza. Es reacción si:

* pagó en el **mismo mes** de la orden, en o después del día de la visita, o
* pagó en el **mes siguiente**, cualquier día.

Si no hay rastro de pago es «sin reacción», también cuando la balanza del mes aún no
ha cargado: una orden de noviembre queda en «no» hasta que llegue la de diciembre, y
el ETL diario la pasa a «sí» si el cliente pagó. Columnas que agrega:

* ``PAGO``: 1 = reacción; 0 = sin reacción.
* ``PAGO_MES_SIG``: True si la reacción fue en el mes siguiente.
* ``PAGO_FECHA``: fecha del pago que cuenta (solo si ``PAGO`` = 1).
* ``PAGO_VALOR``: recaudo sin irregularidades de ese mes (solo si ``PAGO`` = 1).

La balanza solo guarda la última fecha de pago de cada mes: si en el mismo mes pagó
antes y después de la visita, cuenta como reacción.
"""
from __future__ import annotations

import pandas as pd

from .logging_conf import get_logger

log = get_logger()


def _periodo(dt: pd.Series) -> pd.Series:
    return (dt.dt.year * 100 + dt.dt.month).astype("Int64")


def marcar_pago(df: pd.DataFrame, pagos: pd.DataFrame) -> pd.DataFrame:
    """Agrega PAGO, PAGO_MES_SIG, PAGO_FECHA y PAGO_VALOR a `df` (no lo modifica en sitio)."""
    out = df.copy()
    dt = pd.to_datetime(out["FECHA_EJECUCION"], errors="coerce")
    nic = out["NIC"].astype("string").str.strip()

    p = pagos.assign(
        NIC=pagos["NIC"].astype("string").str.strip(),
        PERIODO=pd.to_numeric(pagos["PERIODO"]).astype("Int64"),
        FECHA_PAGO=pd.to_datetime(pagos["FECHA_PAGO"], errors="coerce"),
        VALOR_PAGO=pd.to_numeric(pagos["VALOR_PAGO"], errors="coerce"),
    ).drop_duplicates(["NIC", "PERIODO"], keep="last")

    def cruce(periodo: pd.Series) -> pd.DataFrame:
        llave = pd.DataFrame({"NIC": nic, "PERIODO": periodo}, index=out.index)
        c = llave.merge(p, on=["NIC", "PERIODO"], how="left")
        c.index = out.index
        return c

    mismo = cruce(_periodo(dt))
    sig = cruce(_periodo(dt + pd.offsets.MonthBegin(1)))
    en_mes = (mismo["FECHA_PAGO"] >= dt.dt.normalize()).fillna(False)
    en_sig = sig["FECHA_PAGO"].notna() & ~en_mes

    out["PAGO"] = (en_mes | en_sig).astype(int)
    out["PAGO_MES_SIG"] = en_sig
    fecha = mismo["FECHA_PAGO"].where(en_mes, sig["FECHA_PAGO"])
    pagaron = out["PAGO"] == 1
    # None y no NaN: esta columna va a sin_gps.json, y NaN no es JSON válido.
    out["PAGO_FECHA"] = fecha.dt.strftime("%Y-%m-%d").astype(object).where(pagaron, None)
    valor = mismo["VALOR_PAGO"].where(en_mes, sig["VALOR_PAGO"])
    out["PAGO_VALOR"] = valor.where(pagaron).fillna(0).round(0)

    total = len(out)
    log.info("Reacción de pago: %s de %s (%.1f%%); %s de ellas en el mes siguiente.",
             f"{int(pagaron.sum()):,}", f"{total:,}", 100 * pagaron.sum() / total if total else 0,
             f"{int(en_sig.sum()):,}")
    return out
