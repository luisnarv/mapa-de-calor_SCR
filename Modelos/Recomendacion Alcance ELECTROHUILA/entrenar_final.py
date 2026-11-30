"""Entrena el modelo de producción de ELECTROHUILA con TODO el histórico. Se corre a mano, una vez al mes.

    cd "Modelos/Recomendacion Alcance ELECTROHUILA" && ../"Recomendacion Alcance"/.venv/bin/python entrenar_final.py

Mismo procedimiento que 2_entrenar_y_probar.py (parámetros, pesos por recencia, número de árboles por
validación), pero sin dejar un mes afuera: el backtest ya mostró cómo le va con un mes que no vio, y la
matriz diaria tiene que usar lo último que pasó. Guarda en modelos/, aparte del modelo del backtest
(datos/Modelo_Alcance_ELECTROHUILA.cbm), para que el informe de octubre siga reproduciéndose.
"""
import json
import os
import sys
from pathlib import Path

import pandas as pd
from catboost import CatBoostClassifier, Pool
from dotenv import load_dotenv
from sqlalchemy import create_engine

AQUI = Path(__file__).resolve().parent
os.chdir(AQUI)
sys.path.insert(0, str(AQUI))
import comun as C  # noqa: E402

# Los mismos de 2_entrenar_y_probar.py: si se cambian allá, se cambian aquí.
P = dict(loss_function="Logloss", eval_metric="AUC", depth=6, learning_rate=0.06, l2_leaf_reg=6, random_seed=7, verbose=0)


def pesos(df: pd.DataFrame, ref: str) -> pd.Series:
    """Cada dos meses hacia atrás pesa la mitad: el comportamiento de los clientes cambia."""
    r = pd.Period(ref, "M").ordinal
    return 0.5 ** ((r - pd.PeriodIndex(df["periodo"], freq="M").asi8) / 2.0)


def pool(df: pd.DataFrame, ref: str | None = None) -> Pool:
    ci = [C.FEATURES.index(c) for c in C.CATEGORICAS]
    return Pool(C.matriz_x(df), df["y"], cat_features=ci, weight=pesos(df, ref) if ref else None)


def main() -> None:
    load_dotenv(AQUI.parent / "Recomendacion Alcance" / ".env")
    load_dotenv(".env")  # uno propio, si se pone, manda
    url = os.getenv("SCR_DATABASE_URL")
    if not url:
        raise RuntimeError("Falta SCR_DATABASE_URL: es la misma conexión de Modelos/Recomendacion Alcance/.env.")
    d = C.variables(C.preparar(C.leer_campo(create_engine(url))))
    ent = d[d["CANASTA"].notna()]
    meses = sorted(ent["periodo"].unique())
    # El último mes puede venir a medias (la tabla se carga por lotes): los árboles se eligen validando
    # con el penúltimo, que sí está completo.
    valida, ultimo = meses[-2], meses[-1]
    a, v = ent[ent["periodo"] < valida], ent[ent["periodo"] == valida]
    m0 = CatBoostClassifier(iterations=1500, od_type="Iter", od_wait=80, **P).fit(pool(a, meses[-3]), eval_set=pool(v))
    arboles = max(100, int(m0.get_best_iteration() * 1.1))
    auc_val = round(m0.get_best_score()["validation"]["AUC"], 4)

    m = CatBoostClassifier(iterations=arboles, **P).fit(pool(ent, ultimo))
    Path("modelos").mkdir(exist_ok=True)
    m.save_model("modelos/Modelo_Alcance_ELECTROHUILA.cbm")
    meta = {"entrenado_hasta": str(ent["fecha_accion"].max().date()), "meses": [meses[0], ultimo],
            "validacion": valida, "auc_validacion": auc_val, "arboles": arboles, "ordenes": len(ent),
            "features": C.FEATURES, "categoricas": C.CATEGORICAS, "canastas": C.CANASTAS}
    json.dump(meta, open("modelos/Metadata_Modelo_Alcance.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in meta.items() if k not in ("features", "categoricas")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
