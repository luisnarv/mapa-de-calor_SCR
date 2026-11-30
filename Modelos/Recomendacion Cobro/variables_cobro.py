# Copiado el 2026-11-30 de app/services/cobro_variables_service.py del "Modelo Propensión de Pago
# Servic 2" (respaldo del 2026-11-27). La v3 del servicio dejó de calcular la propensión de cobros y
# borró este archivo, así que ahora es de la matriz de cobro: sus 45 variables son las que aprendió
# Modelo_Cobro.cbm. Si se cambia algo aquí, hay que reentrenar (entrenar_final.py); correr_matriz.py
# se niega a correr si la lista de variables no coincide con la del modelo.
"""
Calculo de variables para los modelos de propension de la actividad COBRO.

Replica CreacionVariablesModelos_Cobro.ipynb (misma numeracion de secciones)
para un conjunto reducido de cuentas. Diferencias con SCR:

- Las ordenes SCR (historico_mo) se reemplazan por las visitas de cobro
  (historico_aire_cobros). Queda una fila por NIC y mes; si hubo varias
  visitas en el mes se usa la primera.
- El panel tiene todos los meses de cada NIC, sin huecos (FILA_RELLENO), asi
  que "mes anterior" siempre es el mes calendario anterior.
- Todas las variables historicas usan solo meses anteriores al de la fila.
"""

import warnings
from typing import Optional

import numpy as np
import pandas as pd

DIAS_VENTANA = 6          # dias despues de la visita en los que el pago cuenta como reaccion
VIGENCIA_ACUERDO = 12     # meses que se sigue evaluando un acuerdo de pago
MIN_MESES_ACUERDO = 2     # meses evaluados minimos para llamar PAGADOR a alguien con acuerdo

GESTIONES_VISITA = ["VISITA GESTOR", "GESTION SITIO"]
ANOMALIAS_PAGO_GESTOR = ["PAGO TOTAL", "ABONO", "FINANCIACION"]

COLUMNAS_PREDIO = ["TERRITORIAL", "MUNICIPIO", "CATEGORIA", "SUBCATEGORIA_COMERCIAL", "ZONA", "BARRIO", "TARIFA"]

COLUMNAS_PRIMERA_VISITA = [
    "CUENTA", "PERIODO_ORDEN", "FECHA_GESTION", "FECHA_ASIGNACION", "CODIGO_CAMPANA", "PLAN",
    "LINEA_ACCION", "ZONA", "BARRIO", "TARIFA", "ALARMAS", "TOTAL_FACTURAS", "DEUDA_CAMPANA",
    "RESULTADO_VISITA",
]

_NUMERICAS_BALANZA = [
    "FACTURADO_ENERGIA", "RECAUDO_ENERGIA", "RECAUDO_CORRIENTE", "RECAUDO_CARTERA",
    "DEUDA_TOTAL", "NUM_FACTURAS",
]


def valor_mes(df: pd.DataFrame, col: str, k: int) -> pd.Series:
    """Valor de `col` en el mes PERIODO_ORDEN + k del mismo NIC (k=-1 mes anterior)."""
    return df.groupby("CUENTA", sort=False)[col].shift(-k)


def ultimos(df: pd.DataFrame, col: str, n: int = 6) -> np.ndarray:
    """Matriz con los valores de `col` en los n meses ANTERIORES (columna 0 = mes anterior)."""
    g = df.groupby("CUENTA", sort=False)[col]
    return np.column_stack([g.shift(k).to_numpy(dtype="float32") for k in range(1, n + 1)])


def acumulado_previo(df: pd.DataFrame, col: str) -> pd.Series:
    """Suma de `col` en todos los meses ANTERIORES del NIC (no incluye el mes actual)."""
    return df.groupby("CUENTA", sort=False)[col].cumsum() - df[col]


def _preparar_balanza(balanza: pd.DataFrame) -> pd.DataFrame:
    balanza = balanza.copy()
    balanza["CUENTA"] = balanza["CUENTA"].astype("int64")
    for col in _NUMERICAS_BALANZA:
        balanza[col] = pd.to_numeric(balanza[col], errors="coerce")

    balanza.rename(columns={"PAGA": "PAGA_FP", "ANIO": "ANIO_PERIODO", "MES": "MES_PERIODO"}, inplace=True)
    balanza["PERIODO_ORDEN"] = balanza["ANIO_PERIODO"].astype(int) * 12 + balanza["MES_PERIODO"].astype(int)

    # 1.1 Estandariza fechas
    for col in ["F_APLICACION_PAGO", "FECHA_FACTURACION"]:
        balanza[col] = pd.to_datetime(balanza[col], errors="coerce").dt.floor("D")

    balanza = balanza.drop_duplicates(["CUENTA", "PERIODO"], keep="last")

    # Fotos de balanza copiadas del mes anterior: pago y deuda no confiables
    mes_pago = balanza["F_APLICACION_PAGO"].dt.year * 100 + balanza["F_APLICACION_PAGO"].dt.month
    mes_fact = balanza["FECHA_FACTURACION"].dt.year * 100 + balanza["FECHA_FACTURACION"].dt.month
    balanza["BALANZA_COPIADA"] = (
        (mes_pago.notna() & (mes_pago != balanza["PERIODO"]))
        | (mes_fact.notna() & (mes_fact != balanza["PERIODO"]))
    )
    cols_no_confiables = ["F_APLICACION_PAGO", "RECAUDO_ENERGIA", "RECAUDO_CORRIENTE", "RECAUDO_CARTERA",
                          "DEUDA_TOTAL", "NUM_FACTURAS", "FACTURADO_ENERGIA"]
    balanza.loc[balanza["BALANZA_COPIADA"], cols_no_confiables] = np.nan

    # PAGA_FP: 1 = pago en el mes, 0 = no pago, vacio = no se sabe
    balanza["PAGA_FP"] = np.where(balanza["BALANZA_COPIADA"], np.nan,
                                  balanza["F_APLICACION_PAGO"].notna().astype("float32")).astype("float32")
    balanza["NUM_FACTURAS"] = balanza["NUM_FACTURAS"].astype("float32")
    return balanza


def _preparar_visitas(cobros: pd.DataFrame):
    """1.2 Visitas de cobro: devuelve (primera_visita, visitas_mes, pagos_gestor)."""
    cobros = cobros.copy()
    cobros["CUENTA"] = pd.to_numeric(cobros["CUENTA"], errors="coerce")
    cobros = cobros[cobros["CUENTA"].notna()]
    cobros["CUENTA"] = cobros["CUENTA"].astype("int64")
    for col in ["FECHA_GESTION", "FECHA_ASIGNACION", "FECHA_COM_PAGO", "FECHA_PAGO_GESTOR"]:
        cobros[col] = pd.to_datetime(cobros[col], errors="coerce")
    for col in ["VALOR_PAGO", "DEUDA_CAMPANA", "TOTAL_FACTURAS"]:
        cobros[col] = pd.to_numeric(cobros[col], errors="coerce")

    # Solo visitas en terreno (las llamadas son otra actividad)
    cobros = cobros[cobros["GESTION"].isin(GESTIONES_VISITA)].copy()

    cobros["LINEA_ACCION"] = (
        cobros["LINEA_ACCION"].str.upper().str.strip()
        .replace({"MULTFAMILIAR": "MULTIFAMILIAR", "OPOTUNIDAD NORMALIZACION": "OPORTUNIDAD NORMALIZACION"})
    )
    cobros["PLAN"] = cobros["PLAN"].str.upper().str.strip()
    cobros["ZONA"] = cobros["TERRITORIO"].str.upper().str.strip()

    cobros["PERIODO_ORDEN"] = cobros["FECHA_GESTION"].dt.year * 12 + cobros["FECHA_GESTION"].dt.month

    # RESULTADO_VISITA: que paso en cada visita (solo sirve como historia)
    res = cobros["RESULTADO"].fillna("")
    anom = cobros["ANOMALIA"].fillna("")
    cobros["RESULTADO_VISITA"] = np.select(
        [
            (res == "REALIZO PAGO") | anom.isin(["PAGO TOTAL", "ABONO"]),
            res.isin(["REALIZO ACUERDO DE PAGO", "PRE-ACUERDO"]) | (anom == "FINANCIACION"),
            anom == "COMPROMISO",
            anom == "CLIENTE NO TIENE VOLUNTAD DE PAGO",
            anom == "NO ES EL TITULAR DE LA DEUDA",
            (res == "CONTACTO NO EFECTIVO") | anom.isin([
                "NO ES POSIBLE CONTACTAR AL CLIENTE EN EL PREDIO", "PREDIO DESOCUPADO", "DIRECCION ERRADA",
                "PREDIO DEMOLIDO / INEXISTENTE", "SECTOR PELIGROSO"]),
            anom.isin(["INCONFORMIDAD CONSUMOS", "RECLAMO EN TRAMITE", "DOBLE FACTURADO",
                       "NO RECIBIO FACTURA", "DEUDA ANTERIOR OPERADOR"]),
        ],
        ["PAGO", "ACUERDO", "COMPROMISO", "SIN VOLUNTAD", "NO TITULAR", "NO CONTACTO", "RECLAMO"],
        default="OTRO",
    )

    # Resumen de todas las visitas del NIC en el mes (para la historia)
    for r in ["PAGO", "ACUERDO", "COMPROMISO", "SIN VOLUNTAD", "NO TITULAR", "NO CONTACTO"]:
        cobros["V_" + r.replace(" ", "_")] = (cobros["RESULTADO_VISITA"] == r).astype("int8")

    cobros = cobros.sort_values(["CUENTA", "FECHA_GESTION"], kind="stable")

    visitas_mes = (
        cobros
        .groupby(["CUENTA", "PERIODO_ORDEN"], as_index=False)
        .agg(
            NUM_VISITAS_MES=("FECHA_GESTION", "size"),
            V_PAGO=("V_PAGO", "max"),
            V_ACUERDO=("V_ACUERDO", "max"),
            V_COMPROMISO=("V_COMPROMISO", "max"),
            V_SIN_VOLUNTAD=("V_SIN_VOLUNTAD", "max"),
            V_NO_TITULAR=("V_NO_TITULAR", "max"),
            V_NO_CONTACTO=("V_NO_CONTACTO", "max"),
            ULT_RESULTADO_MES=("RESULTADO_VISITA", "last"),
        )
    )

    # Primera visita del NIC en el mes: la que se decide con el modelo
    primera_visita = cobros.drop_duplicates(["CUENTA", "PERIODO_ORDEN"], keep="first")[COLUMNAS_PRIMERA_VISITA]

    # Pagos registrados por el gestor (PAGO TOTAL, ABONO, FINANCIACION; no COMPROMISO)
    pagos_gestor = (
        cobros.loc[
            cobros["ANOMALIA"].isin(ANOMALIAS_PAGO_GESTOR)
            & cobros["FECHA_PAGO_GESTOR"].notna()
            & (cobros["VALOR_PAGO"] > 0),
            ["CUENTA", "FECHA_PAGO_GESTOR"],
        ]
        .drop_duplicates()
        .sort_values("FECHA_PAGO_GESTOR")
    )
    pagos_gestor["FECHA_PAGO_GESTOR"] = pagos_gestor["FECHA_PAGO_GESTOR"].dt.floor("D").astype("datetime64[s]")

    return primera_visita, visitas_mes, pagos_gestor


def _armar_panel(balanza: pd.DataFrame, periodo_orden_min_fin: Optional[int]) -> pd.DataFrame:
    """2. Panel con todos los meses de cada NIC. Se extiende hasta el periodo a
    predecir aunque la balanza de ese mes todavia no este cargada."""
    rango = balanza.groupby("CUENTA")["PERIODO_ORDEN"].agg(["min", "max"])
    if periodo_orden_min_fin is not None:
        rango["max"] = rango["max"].clip(lower=periodo_orden_min_fin)
    n_meses = (rango["max"] - rango["min"] + 1).to_numpy()

    df_base = pd.DataFrame({"CUENTA": np.repeat(rango.index.to_numpy(), n_meses)})
    df_base["PERIODO_ORDEN"] = (
        np.repeat(rango["min"].to_numpy(), n_meses) + df_base.groupby("CUENTA").cumcount().to_numpy()
    )

    df_base = df_base.merge(balanza, on=["CUENTA", "PERIODO_ORDEN"], how="left", validate="one_to_one")
    df_base["FILA_RELLENO"] = df_base["PERIODO"].isna()
    df_base["ANIO_PERIODO"] = (df_base["PERIODO_ORDEN"] - 1) // 12
    df_base["MES_PERIODO"] = (df_base["PERIODO_ORDEN"] - 1) % 12 + 1
    df_base["PERIODO"] = df_base["ANIO_PERIODO"] * 100 + df_base["MES_PERIODO"]
    return df_base


def calcular_variables_cobro(
    balanza: pd.DataFrame,
    cobros: pd.DataFrame,
    fecha_corte: pd.Timestamp,
    periodo_orden_objetivo: Optional[int] = None,
) -> pd.DataFrame:
    """Panel NIC-mes con todas las variables de los modelos de COBRO.

    `fecha_corte`: ultimo dia con pagos conocidos; las reacciones a visitas
    cuya ventana termina despues quedan sin dato.
    Las variables que dependen de la campana (LOG_DEUDA_CAMPANA, DIA_VISITA,
    DIAS_A_PAGO_HABITUAL) se calculan aparte, en `calcular_variables_campana`.
    """
    if balanza is None or balanza.empty:
        return pd.DataFrame()

    balanza = _preparar_balanza(balanza)
    primera_visita, visitas_mes, pagos_gestor = _preparar_visitas(cobros)

    df_base = _armar_panel(balanza, periodo_orden_objetivo)
    df_base = df_base.merge(primera_visita, on=["CUENTA", "PERIODO_ORDEN"], how="left", validate="one_to_one")
    df_base = df_base.merge(visitas_mes, on=["CUENTA", "PERIODO_ORDEN"], how="left", validate="one_to_one")
    df_base = df_base.sort_values(["CUENTA", "PERIODO_ORDEN"]).reset_index(drop=True)

    # 2.1 Datos fijos del predio: se completan con el valor del mismo NIC en otros meses
    for col in COLUMNAS_PREDIO:
        df_base[col] = df_base.groupby("CUENTA", sort=False)[col].ffill()
        df_base[col] = df_base.groupby("CUENTA", sort=False)[col].bfill()

    # 3.1 ABONA_DEUDA: bajo su deuda vencida en el mes
    df_base["NUM_FACTURAS_SIG"] = valor_mes(df_base, "NUM_FACTURAS", 1)
    df_base["ABONA_DEUDA"] = np.where(
        df_base["NUM_FACTURAS"].isna() | df_base["NUM_FACTURAS_SIG"].isna(),
        np.nan,
        ((df_base["RECAUDO_CARTERA"].fillna(0) > 0)
         | (df_base["NUM_FACTURAS_SIG"] < df_base["NUM_FACTURAS"])).astype("float32"),
    ).astype("float32")

    # 3.2 REACCIONA_VISITA: pago y abono en los 6 dias siguientes a la visita
    df_base["TIENE_VISITA"] = df_base["FECHA_GESTION"].notna()

    ini = df_base["FECHA_GESTION"].dt.floor("D")
    fin = ini + pd.Timedelta(days=DIAS_VENTANA)

    pago_sig = valor_mes(df_base, "F_APLICACION_PAGO", 1)
    abona_sig = valor_mes(df_base, "ABONA_DEUDA", 1)

    reacciona_balanza = (
        (df_base["F_APLICACION_PAGO"].between(ini, fin) & (df_base["ABONA_DEUDA"] == 1))
        | (pago_sig.between(ini, fin) & (abona_sig == 1))
    )

    visitas = (
        pd.DataFrame({"CUENTA": df_base["CUENTA"], "INI": ini.astype("datetime64[s]")})
        [df_base["TIENE_VISITA"]]
        .reset_index()
        .sort_values("INI")
    )
    visitas = pd.merge_asof(visitas, pagos_gestor, left_on="INI", right_on="FECHA_PAGO_GESTOR",
                            by="CUENTA", direction="forward")
    df_base["F_PAGO_GESTOR"] = visitas.set_index("index")["FECHA_PAGO_GESTOR"].reindex(df_base.index)
    df_base["PAGO_GESTOR_VENTANA"] = df_base["F_PAGO_GESTOR"].between(ini, fin)

    reacciona = reacciona_balanza | df_base["PAGO_GESTOR_VENTANA"]

    cruza_mes = fin.dt.month != ini.dt.month
    disponible = (
        df_base["TIENE_VISITA"]
        & df_base["ABONA_DEUDA"].notna()
        & (fin <= fecha_corte)
        & (~cruza_mes | abona_sig.notna())
    )
    df_base["REACCIONA_VISITA"] = reacciona.astype("boolean").where(disponible, pd.NA)

    # 4.1 DIA_PAGO
    df_base["DIA_PAGO"] = df_base["F_APLICACION_PAGO"].dt.day.astype("float32")

    # 5.1 Facturas vencidas del mes anterior
    df_base["NUM_FACTURAS_M1"] = valor_mes(df_base, "NUM_FACTURAS", -1)
    df_base["MOROSO"] = df_base["NUM_FACTURAS_M1"] >= 1

    # 6. Resumen del dia de pago con los 6 meses anteriores
    dias = ultimos(df_base, "DIA_PAGO", 6)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        df_base["PAGOS_CON_DIA_6M"] = (~np.isnan(dias)).sum(axis=1).astype("float32")
        df_base["DIA_PROMEDIO_PAGO"] = np.nanmean(dias, axis=1)
        df_base["DIA_MEDIANA_PAGO"] = np.nanmedian(dias, axis=1)
        df_base["DIA_STD_PAGO"] = np.nanstd(dias, axis=1, ddof=1)

    # 6.2 Regularidad del patron de pago
    std = df_base["DIA_STD_PAGO"]
    df_base["CLASIFICACION_PATRON_PAGO"] = np.select(
        [df_base["PAGOS_CON_DIA_6M"] < 3, std <= 3, (std > 3) & (std <= 5), std > 5],
        ["Insuficiente historial", "Muy estable", "Estable", "Variable"],
        default="Sin clasificar",
    )

    # 6.3 Epoca del mes mas frecuente en la que paga
    epocas = ["Inicio de mes", "Primera decena", "Alrededor de quincena", "Segunda mitad del mes", "Fin de mes"]
    limites = [5, 10, 16, 25, 31]
    epoca_lag = np.digitize(dias, limites, right=True).astype("float32")
    epoca_lag[np.isnan(dias)] = np.nan
    conteo = np.column_stack([(epoca_lag == i).sum(axis=1) for i in range(len(epocas))])
    maximo = conteo.max(axis=1)
    empate = (conteo == maximo[:, None]).sum(axis=1) > 1
    df_base["TENDENCIA_PAGO"] = np.select(
        [maximo == 0, empate],
        ["Sin dato", "Sin tendencia"],
        default=np.array(epocas)[conteo.argmax(axis=1)],
    )

    # 6.4 RANGO_DIA_PAGO: rango del dia de pago habitual (mediana de 6 meses anteriores)
    df_base["RANGO_DIA_PAGO"] = pd.cut(
        df_base["DIA_MEDIANA_PAGO"],
        bins=[0, 5, 10, 16, 25, 31],
        labels=["1-5", "6-10", "11-16", "17-25", "26-31"],
        include_lowest=True,
    ).astype(str).fillna("SIN_VALOR").replace("nan", "SIN_VALOR")

    # 7. Rachas pagando y sin pagar hasta el mes anterior (un mes sin dato corta la racha)
    paga = df_base["PAGA_FP"].fillna(0)
    no_paga = (df_base["PAGA_FP"] == 0).astype("float32")

    grupo_pago = (paga == 0).groupby(df_base["CUENTA"], sort=False).cumsum()
    racha_pago = paga.groupby([df_base["CUENTA"], grupo_pago], sort=False).cumsum()
    grupo_no_pago = (no_paga == 0).groupby(df_base["CUENTA"], sort=False).cumsum()
    racha_no_pago = no_paga.groupby([df_base["CUENTA"], grupo_no_pago], sort=False).cumsum()

    df_base["RACHA_RECIENTE"] = racha_pago.groupby(df_base["CUENTA"], sort=False).shift(1).fillna(0).astype("float32")
    df_base["RACHA_SIN_PAGO"] = racha_no_pago.groupby(df_base["CUENTA"], sort=False).shift(1).fillna(0).astype("float32")

    # 8.1 Meses existentes, pagados, sin pagar y tasa (solo meses anteriores)
    df_base["_CON_DATO"] = df_base["PAGA_FP"].notna().astype("float32")
    df_base["_PAGA"] = paga.astype("float32")
    df_base["MESES_EXISTENTES"] = acumulado_previo(df_base, "_CON_DATO")
    df_base["MESES_PAGADOS"] = acumulado_previo(df_base, "_PAGA")
    df_base["MESES_SIN_PAGAR"] = df_base["MESES_EXISTENTES"] - df_base["MESES_PAGADOS"]
    df_base["NUM_PAGOS"] = df_base["MESES_PAGADOS"]
    df_base["TASA_PAG_HIST"] = np.divide(
        df_base["MESES_PAGADOS"],
        df_base["MESES_EXISTENTES"],
        out=np.zeros(len(df_base), dtype="float32"),
        where=df_base["MESES_EXISTENTES"].to_numpy() > 0,
    )
    df_base.drop(columns=["_CON_DATO", "_PAGA"], inplace=True)

    df_base["MES_SIN"] = np.sin(2 * np.pi * df_base["MES_PERIODO"] / 12).astype("float32")
    df_base["MES_COS"] = np.cos(2 * np.pi * df_base["MES_PERIODO"] / 12).astype("float32")

    # 8.2 Deuda y facturas vencidas de meses anteriores
    df_base["DEUDA_TOTAL_M1"] = valor_mes(df_base, "DEUDA_TOTAL", -1)
    df_base["LOG_DEUDA_M1"] = np.log1p(df_base["DEUDA_TOTAL_M1"].clip(lower=0)).astype("float32")
    df_base["CAMBIO_NF_2M"] = df_base["NUM_FACTURAS_M1"] - valor_mes(df_base, "NUM_FACTURAS", -3)

    df_base["_ABONO"] = (df_base["RECAUDO_CARTERA"].fillna(0) > 0).astype("float32")
    df_base["ABONO_M1"] = valor_mes(df_base, "_ABONO", -1)
    abonos = ultimos(df_base, "_ABONO", 6)
    df_base["ABONOS_ULT_6M"] = np.nansum(abonos, axis=1).astype("float32")
    df_base.drop(columns=["_ABONO"], inplace=True)

    # 9. INDICE_PAGADOR: cumplimiento del ultimo acuerdo de pago hasta el mes anterior
    df_base["V_ACUERDO"] = df_base["V_ACUERDO"].fillna(0)
    hubo_acuerdo = df_base["V_ACUERDO"] == 1
    no_pago_acum = no_paga.groupby(df_base["CUENTA"], sort=False).cumsum()

    def ultimo_en_acuerdo(serie):
        """Valor de `serie` en el mes del ultimo acuerdo ANTERIOR al mes actual."""
        return (
            serie.where(hubo_acuerdo).groupby(df_base["CUENTA"], sort=False).ffill()
            .groupby(df_base["CUENTA"], sort=False).shift(1)
        )

    per_acuerdo = ultimo_en_acuerdo(df_base["PERIODO_ORDEN"].astype("float32"))
    vigente = (df_base["PERIODO_ORDEN"] - per_acuerdo) <= VIGENCIA_ACUERDO

    df_base["PER_ULT_ACUERDO"] = (((per_acuerdo - 1) // 12) * 100 + (per_acuerdo - 1) % 12 + 1).where(vigente)
    df_base["MESES_ACUERDO"] = (df_base["PERIODO_ORDEN"] - 1 - per_acuerdo).where(vigente)
    df_base["MESES_SIN_PAGO_ACUERDO"] = (
        no_pago_acum.groupby(df_base["CUENTA"], sort=False).shift(1) - ultimo_en_acuerdo(no_pago_acum)
    ).where(vigente)
    df_base["SUBIDA_NF_ACUERDO"] = (df_base["NUM_FACTURAS_M1"] - ultimo_en_acuerdo(df_base["NUM_FACTURAS"])).where(vigente)

    con_acuerdo = df_base["PER_ULT_ACUERDO"].notna()
    df_base["INDICE_PAGADOR"] = np.select(
        [
            ~con_acuerdo,
            con_acuerdo & (df_base["MESES_ACUERDO"] >= MIN_MESES_ACUERDO)
            & (df_base["MESES_SIN_PAGO_ACUERDO"] == 0) & (df_base["SUBIDA_NF_ACUERDO"].fillna(0) <= 0),
            con_acuerdo & ((df_base["MESES_SIN_PAGO_ACUERDO"] >= 2) | (df_base["SUBIDA_NF_ACUERDO"] >= 2)),
        ],
        ["SIN ACUERDO", "PAGADOR", "NO PAGADOR"],
        default="PAGADOR EN OBSERVACION",
    )

    # 10.1 PAGO_M1, PAGOS_ULT_3M, PAGOS_ULT_6M
    pagos = ultimos(df_base, "PAGA_FP", 6)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        df_base["PAGO_M1"] = pagos[:, 0]
        df_base["PAGOS_ULT_3M"] = np.where(
            np.isnan(pagos[:, :3]).all(axis=1), np.nan, np.nansum(pagos[:, :3], axis=1)
        ).astype("float32")
        df_base["PAGOS_ULT_6M"] = np.where(
            np.isnan(pagos).all(axis=1), np.nan, np.nansum(pagos, axis=1)
        ).astype("float32")

    # 10.2 Visitas previas, reacciones previas y tasa de reaccion historica
    for col in ["NUM_VISITAS_MES", "V_PAGO", "V_COMPROMISO", "V_SIN_VOLUNTAD", "V_NO_TITULAR", "V_NO_CONTACTO"]:
        df_base[col] = df_base[col].fillna(0).astype("float32")

    df_base["_CON_VISITA"] = df_base["TIENE_VISITA"].astype("float32")
    df_base["_REACCIONA"] = df_base["REACCIONA_VISITA"].fillna(False).astype("float32")

    df_base["MESES_CON_VISITA_PREVIOS"] = acumulado_previo(df_base, "_CON_VISITA")
    df_base["NUM_VISITAS_PREVIAS"] = acumulado_previo(df_base, "NUM_VISITAS_MES")
    df_base["REACCIONES_PREVIAS"] = acumulado_previo(df_base, "_REACCIONA")
    df_base["PAGOS_EN_VISITA_PREVIOS"] = acumulado_previo(df_base, "V_PAGO")
    df_base["ACUERDOS_PREVIOS"] = acumulado_previo(df_base, "V_ACUERDO")
    df_base["COMPROMISOS_PREVIOS"] = acumulado_previo(df_base, "V_COMPROMISO")
    df_base["SIN_VOLUNTAD_PREVIAS"] = acumulado_previo(df_base, "V_SIN_VOLUNTAD")
    df_base["NO_TITULAR_PREVIAS"] = acumulado_previo(df_base, "V_NO_TITULAR")
    df_base["NO_CONTACTO_PREVIOS"] = acumulado_previo(df_base, "V_NO_CONTACTO")

    df_base["TASA_REACCION_HIST"] = np.divide(
        df_base["REACCIONES_PREVIAS"],
        df_base["MESES_CON_VISITA_PREVIOS"],
        out=np.zeros(len(df_base), dtype="float32"),
        where=df_base["MESES_CON_VISITA_PREVIOS"].to_numpy() > 0,
    )
    df_base.drop(columns=["_CON_VISITA", "_REACCIONA"], inplace=True)

    # 10.3 Ultima visita: meses transcurridos y como termino
    ult_visita = df_base["PERIODO_ORDEN"].where(df_base["TIENE_VISITA"]).groupby(df_base["CUENTA"], sort=False).ffill()
    df_base["MESES_DESDE_ULT_VISITA"] = (
        df_base["PERIODO_ORDEN"] - ult_visita.groupby(df_base["CUENTA"], sort=False).shift(1)
    ).astype("float32")
    df_base["ULT_RESULTADO_VISITA"] = (
        df_base.groupby("CUENTA", sort=False)["ULT_RESULTADO_MES"].ffill()
        .groupby(df_base["CUENTA"], sort=False).shift(1)
        .fillna("SIN VISITA PREVIA")
    )

    # Ultimo plan y linea de accion conocidos ANTES del mes: se usan para
    # estimar la campana de un NIC que todavia no tiene visita en el periodo.
    for col in ["PLAN", "LINEA_ACCION"]:
        df_base[col + "_PREVIO"] = (
            df_base.groupby("CUENTA", sort=False)[col].ffill()
            .groupby(df_base["CUENTA"], sort=False).shift(1)
        )

    calcular_variables_campana(df_base)
    return df_base


def calcular_variables_campana(df: pd.DataFrame) -> None:
    """8.2 (parte de campana): variables que salen de los datos de la visita.
    Se recalculan despues de completar o reemplazar esos datos."""
    df["LOG_DEUDA_CAMPANA"] = np.log1p(pd.to_numeric(df["DEUDA_CAMPANA"], errors="coerce").clip(lower=0)).astype("float32")
    df["DIA_VISITA"] = pd.to_datetime(df["FECHA_GESTION"]).dt.day.astype("float32")
    df["DIAS_A_PAGO_HABITUAL"] = (df["DIA_MEDIANA_PAGO"] - df["DIA_VISITA"]).astype("float32")
