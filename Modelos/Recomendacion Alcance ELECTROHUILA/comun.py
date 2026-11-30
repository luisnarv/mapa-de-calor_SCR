"""Matriz de recomendación de alcance (brigada) para ELECTROHUILA.
Mismo diseño que la de Air-E (CatBoost + % por canasta), adaptado a `dbanalitica.historico_electrohuila`.
Las credenciales NO se guardan: se leen de la variable de entorno SCR_DATABASE_URL."""
import os, sys
import numpy as np, pandas as pd

# Canastas = tipo de brigada (columna tipo_brigada). Lista blanca: lo demás no compite.
CANASTAS = ["MOTO", "CAMIONETA", "DOBLE MOTO"]
K_ENTORNO = 20
# ---- Propensión de pago: AÚN NO EXISTE para ELECTROHUILA. Cuando exista, poner las dos columnas aquí
# y el entrenamiento les aplicará restricción monótona negativa (más propensión -> menos % de efectividad).
PROPENSION_COLS: list[str] = []   # luego: ["PROB_PAGO_SIN_INTERVENCION", "PROB_PAGO_CON_INTERVENCION"]

CONSULTA = """
SELECT id, cuenta::text AS nic, fecha_accion, estado_gestion, causal_no_efectiva, tipo_brigada, canal_baja,
       coalesce(periodos_vencidos,0) AS facturas,
       coalesce(capital_corte_sum,0)+coalesce(intereses_corte_sum,0) AS deuda,
       ubicacion, nombre_zona, nombre_muni, left(codigo_ruta,5) AS ruta, estrato, clase_servicio
FROM dbanalitica.historico_electrohuila
WHERE actividad='SUSPENSION' AND estado_gestion IN ('EFECTIVA','FALLIDA') AND fecha_accion IS NOT NULL
"""

CONSULTA_TEXTO = """
SELECT id, observaciones, suspension_en
FROM dbanalitica.historico_electrohuila
WHERE actividad='SUSPENSION' AND estado_gestion IN ('EFECTIVA','FALLIDA') AND fecha_accion IS NOT NULL
"""

def leer_campo(engine) -> pd.DataFrame:
    """Órdenes de campo con observaciones y tipo de instalación: lo mismo que arma 2_entrenar_y_probar.py
    desde datos/*.pkl, pero leído en el momento. Usa SQLAlchemy (la conexión de la matriz de Aire) para que
    la corrida diaria corra en el mismo entorno, sin psycopg 3."""
    raw = pd.read_sql(CONSULTA, engine)
    texto = pd.read_sql(CONSULTA_TEXTO, engine)
    # Las bajas por web service (canal_baja lleno) no pasan por brigada: no hay alcance que recomendar.
    return raw[raw["canal_baja"].isna()].merge(texto, on="id", how="left")

def conectar():
    import psycopg
    url = os.environ.get("SCR_DATABASE_URL")
    if not url: sys.exit("Falta la variable de entorno SCR_DATABASE_URL")
    c = psycopg.connect(url, connect_timeout=15, options="-c default_transaction_read_only=on -c statement_timeout=600000")
    c.read_only = True
    return c

def leer(conn):
    cur = conn.execute(CONSULTA)
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])

def preparar(df):
    df = df.copy()
    df["fecha_accion"] = pd.to_datetime(df["fecha_accion"])
    for c in ("facturas", "deuda"): df[c] = df[c].astype(float)
    for c in ("causal_no_efectiva", "tipo_brigada", "ubicacion", "nombre_zona", "nombre_muni", "ruta", "estrato", "clase_servicio"):
        df[c] = df[c].astype("object").where(df[c].notna(), None)
    df["CANASTA"] = df["tipo_brigada"].where(df["tipo_brigada"].isin(CANASTAS))
    df["y"] = (df["estado_gestion"] == "EFECTIVA").astype(int)
    df = df.sort_values(["fecha_accion", "id"]).reset_index(drop=True)   # orden calendario global
    df["periodo"] = df["fecha_accion"].dt.strftime("%Y-%m")
    return df

def _prev(df, key, col):  # acumulado del grupo EXCLUYENDO la fila actual (orden calendario)
    return df.groupby(key, sort=False)[col].cumsum() - df[col]

def variables(df):
    """Variables de cada orden con corte en el tiempo (nada del futuro de esa orden)."""
    d = df.copy()
    d["LOG_DEUDA"] = np.log1p(d["deuda"].clip(lower=0)); d["LOG_FACT"] = np.log1p(d["facturas"].clip(lower=0))
    prior = d["y"].mean()
    # ---- historial del NIC
    d["_f"] = 1 - d["y"]
    g = d.groupby("nic", sort=False)
    d["ORDENES_PREVIAS"] = g.cumcount()
    d["EFECTIVAS_PREVIAS"] = _prev(d, "nic", "y"); d["FALLIDAS_PREVIAS"] = d["ORDENES_PREVIAS"] - d["EFECTIVAS_PREVIAS"]
    d["TASA_EF_HIST"] = (d["EFECTIVAS_PREVIAS"] / d["ORDENES_PREVIAS"]).where(d["ORDENES_PREVIAS"] > 0)   # tasa REAL del NIC, sin valor base; vacía si no hay órdenes previas
    d["RESULTADO_ANTERIOR"] = g["estado_gestion"].shift(1).fillna("SIN HISTORIA")
    d["CAUSAL_ANTERIOR"] = g["causal_no_efectiva"].shift(1).fillna("NINGUNA")
    d["BRIGADA_ANTERIOR"] = g["tipo_brigada"].shift(1).fillna("SIN DATO")
    d["DIAS_DESDE_ANTERIOR"] = (d["fecha_accion"] - g["fecha_accion"].shift(1)).dt.days
    ult_f = d["fecha_accion"].where(d["y"] == 0)
    d["_uf"] = ult_f.groupby(d["nic"]).ffill(); d["_uf"] = d.groupby("nic")["_uf"].shift(1)
    d["MESES_DESDE_ULT_FALLA"] = ((d["fecha_accion"] - d["_uf"]).dt.days / 30.0).clip(upper=36).fillna(36)
    d["FALLAS_ULT3"] = sum(d["_f"].groupby(d["nic"]).shift(k).fillna(0) for k in (1, 2, 3))
    # ---- texto de las observaciones previas y tipo de instalación conocido (PI pin, GA gabinete, PO poste, CA caja)
    if "observaciones" in d.columns:
        txt = d["observaciones"].fillna("").str.lower().str.normalize("NFKD").str.encode("ascii", "ignore").str.decode("ascii")
        for n, rx in OBS_GRUPOS.items():
            d["_o"] = txt.str.contains(rx, regex=True).astype(int)
            d[f"PREV_OBS_{n}"] = _prev(d, "nic", "_o").clip(upper=5); d[f"ULT_OBS_{n}"] = d.groupby("nic")["_o"].shift(1).fillna(0)
        inst = d["suspension_en"].where(d["suspension_en"].isin(["PI", "GA", "PO", "CA"]))
        d["INSTALACION_PREVIA"] = inst.groupby(d["nic"]).ffill().groupby(d["nic"]).shift(1).fillna("SIN DATO")
    else:
        for n in OBS_GRUPOS: d[f"PREV_OBS_{n}"] = 0; d[f"ULT_OBS_{n}"] = 0
        d["INSTALACION_PREVIA"] = "SIN DATO"
    # ---- historial del NIC por causal de falla
    for causa, n in CAUSAS.items():
        d["_c"] = (d["causal_no_efectiva"] == causa).astype(int)
        d[f"PREV_{n}"] = _prev(d, "nic", "_c").clip(upper=5)
        if n in ("CANDADO", "OPOSICION"):
            uc = d["fecha_accion"].where(d["_c"] == 1); uc = uc.groupby(d["nic"]).ffill(); uc = uc.groupby(d["nic"]).shift(1)
            d[f"MESES_DESDE_{n}"] = ((d["fecha_accion"] - uc).dt.days / 30.0).clip(upper=36).fillna(36)
            tot = d["_c"].mean()
            for key, k in (("ruta", "RUTA"), ("nombre_muni", "MUN")):
                d["_k"] = d[key].fillna("SD"); nn = d.groupby("_k", sort=False).cumcount(); cc = _prev(d, "_k", "_c")
                d[f"TASA_{n}_{k}"] = (cc + K_ENTORNO * tot) / (nn + K_ENTORNO)
    # ---- entornos (tasa de efectividad suavizada, solo pasado)
    for key, nom in (("nombre_muni", "MUN"), ("ruta", "RUTA"), ("nombre_zona", "ZONA")):
        d["_k"] = d[key].fillna("SD"); n = d.groupby("_k", sort=False).cumcount(); ef = _prev(d, "_k", "y")
        d[f"TASA_{nom}"] = (ef + K_ENTORNO * prior) / (n + K_ENTORNO); d[f"N_{nom}"] = n
    # ---- entornos por canasta: para CADA canasta c, el estado previo aunque la fila use otra
    for c in CANASTAS:
        i = (d["CANASTA"] == c).astype(int); d["_n"] = i; d["_e"] = i * d["y"]
        for key, nom in (("nombre_muni", "MUN"), ("ruta", "RUTA")):
            d["_k"] = d[key].fillna("SD")
            n = _prev(d, "_k", "_n"); e = _prev(d, "_k", "_e")
            d[f"TASA_{nom}_CAN|{c}"] = (e + K_ENTORNO * prior) / (n + K_ENTORNO); d[f"N_{nom}_CAN|{c}"] = n
        n = _prev(d, "nic", "_n"); e = _prev(d, "nic", "_e")
        d[f"N_NIC_CAN|{c}"] = n; d[f"EF_NIC_CAN|{c}"] = e
    d = d.drop(columns=[c for c in d.columns if c.startswith("_")])
    return d

# Causales de falla que el modelo debe aprender por NIC (cuántas veces) y por entorno (qué tan seguido pasan en su ruta/municipio)
CAUSAS = {"CANDADO / REJA": "CANDADO", "OPOSICION DEL USUARIO": "OPOSICION", "VISITA SIN EJECUCION, SIN MOTIVO ESCRITO": "SINMOTIVO",
          "SIN ACCESO": "SINACCESO", "DIFICIL GESTION": "DIFICIL", "PREDIO CERRADO / NADIE ATIENDE": "CERRADO",
          "ORDEN PUBLICO": "ORDPUB", "USUARIO PROTEGIDO": "PROTEGIDO"}
CAUSA_NUM = [f"PREV_{n}" for n in CAUSAS.values()] + ["MESES_DESDE_CANDADO", "MESES_DESDE_OPOSICION"] 
# Marcas en el TEXTO de las observaciones de órdenes ANTERIORES del NIC (lo que escribió el técnico: candado, reja, perro, agresivo...)
OBS_GRUPOS = {
    "CANDADO": r"candado|reja|rejas|porton|cadena|enrejad|puerta metalica|encerrad",
    "PERRO": r"perro|animal|mascota|canino",
    "AGRESIVO": r"agresiv|amenaz|molest|grocer|insult|se opone|oposicion|no permite|no deja|no autoriza|impide|rechaz|ofend|violen",
    "CERRADO": r"cerrad|nadie|ausente|deshabitad|no atiende|desocupad",
    "PAGO": r"pago|pagó|cancelo|abon|acuerdo|compromiso|al dia|reclamo",
    "ACCESO": r"sin acceso|no hay acceso|no se puede acceder|dificil acceso|no es posible acceder|inaccesible|dentro del predio",
    "ORDPUB": r"orden publico|inseguridad|zona roja|armad|peligro|riesgo",
}
OBS_NUM = [f"PREV_OBS_{n}" for n in OBS_GRUPOS] + [f"ULT_OBS_{n}" for n in OBS_GRUPOS]
# MODO "SOLO NIC": el % de cada NIC sale de SU historial y de SUS datos (deuda, facturas, ubicación, estrato). Sin tasas de ruta/municipio/zona ni geografía.
BASE_NUM = ["LOG_DEUDA", "LOG_FACT", "ORDENES_PREVIAS", "EFECTIVAS_PREVIAS", "FALLIDAS_PREVIAS", "TASA_EF_HIST",
            "DIAS_DESDE_ANTERIOR", "MESES_DESDE_ULT_FALLA", "FALLAS_ULT3"] + CAUSA_NUM + OBS_NUM
BASE_CAT = ["ubicacion", "estrato", "clase_servicio", "RESULTADO_ANTERIOR", "CAUSAL_ANTERIOR", "BRIGADA_ANTERIOR", "INSTALACION_PREVIA"]
CAN_NUM = ["N_NIC_CAN", "EF_NIC_CAN"]
FEATURES = BASE_NUM + BASE_CAT + ["CANASTA"] + CAN_NUM + PROPENSION_COLS
CATEGORICAS = BASE_CAT + ["CANASTA"]

def matriz_x(d, canasta=None):
    """Variables que ve el modelo. Si `canasta` es None usa la real de cada fila; si no, simula esa canasta."""
    x = d[BASE_NUM + BASE_CAT].copy()
    x["CANASTA"] = d["CANASTA"] if canasta is None else canasta
    cs = d["CANASTA"] if canasta is None else pd.Series(canasta, index=d.index)
    for col in CAN_NUM:
        x[col] = np.nan
    for c in CANASTAS:
        m = (cs == c).values
        if not m.any(): continue
        for nom, src in (("TASA_MUN_CAN", "TASA_MUN_CAN|"), ("N_MUN_CAN", "N_MUN_CAN|"), ("TASA_RUTA_CAN", "TASA_RUTA_CAN|"),
                         ("N_RUTA_CAN", "N_RUTA_CAN|"), ("N_NIC_CAN", "N_NIC_CAN|"), ("EF_NIC_CAN", "EF_NIC_CAN|")):
            x.loc[m, nom] = d.loc[m, src + c].values
    for c in CATEGORICAS: x[c] = x[c].astype(str).fillna("SD")
    for c in PROPENSION_COLS: x[c] = d[c]
    return x[FEATURES]
