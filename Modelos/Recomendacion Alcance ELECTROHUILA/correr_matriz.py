"""Calcula la matriz de alcance de hoy para ELECTROHUILA y la guarda en dbanalitica.matriz_alcance.

    cd "Modelos/Recomendacion Alcance ELECTROHUILA" && ../"Recomendacion Alcance"/.venv/bin/python correr_matriz.py

Usa el modelo de modelos/ (lo deja entrenar_final.py): no reentrena. Corre en el mismo entorno y con
la misma conexión que la matriz de Aire (Modelos/Recomendacion Alcance/.env, SCR_DATABASE_URL).

Cómo saca el % de hoy: a cada NIC con alguna orden de campo le agrega una orden "siguiente", fechada
justo después del último dato, y la pasa por las mismas `variables()` del entrenamiento. Así el
historial del NIC se calcula con el mismo código y no con una copia que pueda desviarse.
"""
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, Pool
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import JSONB

AQUI = Path(__file__).resolve().parent
os.chdir(AQUI)
sys.path.insert(0, str(AQUI))
import comun as C  # noqa: E402

TABLA, ESQUEMA = "matriz_alcance", "dbanalitica"
# La tabla la comparten varios proyectos: esta corrida solo escribe y borra lo de Electrohuila SCR.
PROYECTO, ACTIVIDAD = "electrohuila", "scr"
# Una canasta solo compite donde tuvo al menos estas órdenes con la misma ubicación (urbano/rural).
# Mismo umbral de 3_excel_octubre.py: sin él el modelo recomendaba DOBLE MOTO en zona urbana, donde
# casi no existe y su % es pura extrapolación.
MIN_HIST = 300


def orden_siguiente(campo: pd.DataFrame) -> tuple[pd.DataFrame, pd.Timestamp]:
    """Una orden ficticia por NIC, después de su última orden real.

    La deuda, las facturas y la ubicación son las de su última orden: la próxima todavía no existe.
    La fecha es el último dato conocido, no el día de hoy: si la tabla de origen se atrasa, los
    "días desde la orden anterior" no se inflan solos.
    """
    corte = campo["fecha_accion"].max()
    ult = campo.sort_values(["fecha_accion", "id"]).groupby("nic").tail(1)
    nueva = ult[["nic", "facturas", "deuda", "ubicacion", "nombre_zona", "nombre_muni", "ruta",
                 "estrato", "clase_servicio"]].copy()
    nueva["id"] = -np.arange(1, len(nueva) + 1)  # negativos: no chocan con los ids reales
    nueva["fecha_accion"] = corte + pd.Timedelta(seconds=1)  # después de todas las reales
    for c in ["estado_gestion", "causal_no_efectiva", "tipo_brigada", "canal_baja", "observaciones", "suspension_en"]:
        nueva[c] = None
    return nueva, corte


def elegibles(historia: pd.DataFrame, hoy: pd.DataFrame) -> pd.DataFrame:
    """True donde la canasta puede competir para ese NIC según las órdenes históricas en su ubicación."""
    cnt = (historia[historia["CANASTA"].notna()]
           .groupby([historia["ubicacion"].fillna("ND"), "CANASTA"]).size().unstack(fill_value=0))
    u = hoy["ubicacion"].fillna("ND")
    # Una ubicación que el histórico no conoce no tiene con qué descartar ninguna canasta.
    return pd.DataFrame({c: u.map(lambda x, c=c: cnt.at[x, c] >= MIN_HIST if x in cnt.index and c in cnt.columns
                                  else True).values for c in C.CANASTAS}, index=hoy.index)


def main() -> None:
    load_dotenv(AQUI.parent / "Recomendacion Alcance" / ".env")
    load_dotenv(".env")
    url = os.getenv("SCR_DATABASE_URL")
    if not url:
        raise RuntimeError("Falta SCR_DATABASE_URL: es la misma conexión de Modelos/Recomendacion Alcance/.env.")
    engine = create_engine(url)
    t0 = time.time()

    meta = json.load(open("modelos/Metadata_Modelo_Alcance.json", encoding="utf-8"))
    if meta["features"] != C.FEATURES:
        raise RuntimeError("El modelo de modelos/ se entrenó con otras variables que las de comun.py: "
                           "vuelve a correr entrenar_final.py.")
    modelo = CatBoostClassifier()
    modelo.load_model("modelos/Modelo_Alcance_ELECTROHUILA.cbm")

    campo = C.leer_campo(engine)
    nueva, corte = orden_siguiente(campo)
    d = C.variables(C.preparar(pd.concat([campo, nueva], ignore_index=True)))
    hoy = d[d["id"] < 0].reset_index(drop=True)
    ci = [C.FEATURES.index(c) for c in C.CATEGORICAS]
    P = pd.DataFrame({c: modelo.predict_proba(Pool(C.matriz_x(hoy, c), cat_features=ci))[:, 1]
                      for c in C.CANASTAS}) * 100
    P = P.where(elegibles(d[d["id"] > 0], hoy))

    orden = np.argsort(-P.fillna(-1).values, axis=1)
    canastas = np.array(C.CANASTAS)
    pct1 = np.take_along_axis(P.values, orden[:, :1], 1)[:, 0]
    pct2 = np.take_along_axis(P.values, orden[:, 1:2], 1)[:, 0]
    t = pd.DataFrame({
        "nic": hoy["nic"].astype(str), "calculado_al": corte.date(),
        "zona": hoy["nombre_zona"], "municipio": hoy["nombre_muni"],
        "alcance_recomendado": np.where(np.isnan(pct1), None, canastas[orden[:, 0]]),
        "pct_recomendado": np.round(pct1, 1),
        "segundo_alcance": np.where(np.isnan(pct2), None, canastas[orden[:, 1]]),
        "pct_segundo": np.round(pct2, 1),
        "ventaja_pp": np.round(pct1 - pct2, 1),
        "pct_por_alcance": [{c: (None if np.isnan(v) else round(float(v), 1)) for c, v in zip(C.CANASTAS, fila)}
                            for fila in P.values],
        "deuda_ultima_suspension": hoy["deuda"].round(0),
        "canasta_ultima_orden": hoy["BRIGADA_ANTERIOR"].replace("SIN DATO", None),
        "resultado_ultima_orden": hoy["RESULTADO_ANTERIOR"],
        "dias_sin_orden": hoy["DIAS_DESDE_ANTERIOR"].astype(int),
        "ordenes_previas": hoy["ORDENES_PREVIAS"].astype(int),
    })
    t["pronostico"] = np.where(t["pct_recomendado"] >= 50, "Efectiva (50 % o más)", "No efectiva (menos de 50 %)")
    sin = t["pct_recomendado"].isna()
    t.loc[sin, "pronostico"] = None
    t["motivo_exclusion"] = np.where(sin, "Ningún alcance tiene historial suficiente en su ubicación", None)
    t["proyecto"], t["actividad"] = PROYECTO, ACTIVIDAD

    # Una sola transacción: si algo falla a mitad, queda la matriz de ayer entera.
    with engine.begin() as c:
        c.execute(text(f"DELETE FROM {ESQUEMA}.{TABLA} WHERE proyecto = :p AND actividad = :a"),
                  {"p": PROYECTO, "a": ACTIVIDAD})
        t.to_sql(TABLA, c, schema=ESQUEMA, if_exists="append", index=False,
                 method="multi", chunksize=2000, dtype={"pct_por_alcance": JSONB})
    print(json.dumps({"calculado_al": str(corte.date()), "nics": len(t), "sin_alcance": int(sin.sum()),
                      "recomendado": t["alcance_recomendado"].value_counts().to_dict(),
                      "pct_promedio": round(float(t["pct_recomendado"].mean()), 1),
                      "segundos": round(time.time() - t0)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
