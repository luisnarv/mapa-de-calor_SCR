"""Corrige el sesgo (optimismo) del % del modelo con una calibración sobre meses recientes.
Se prueba mes a mes (jul-oct 2026): para cada mes, el calibrador solo usa meses ANTERIORES. Elige la estrategia con menor error de calibración."""
import json, numpy as np, pandas as pd, warnings; warnings.filterwarnings("ignore")
from catboost import CatBoostClassifier, Pool
from sklearn.linear_model import LogisticRegression
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
import comun as C
d = pd.read_pickle("datos/variables.pkl"); ent = d[d.CANASTA.notna()].copy()
ci = [C.FEATURES.index(c) for c in C.CATEGORICAS]
P = dict(loss_function="Logloss", depth=6, learning_rate=0.06, l2_leaf_reg=6, random_seed=7, verbose=0, iterations=200)
mes = lambda s, k: (pd.Period(s, "M") + k).strftime("%Y-%m")
def entrenar(corte):
    t = ent[ent.periodo <= corte]; w = 0.5 ** ((pd.Period(corte, "M").ordinal - pd.PeriodIndex(t.periodo, freq="M").asi8) / 2.0)
    return CatBoostClassifier(**P).fit(Pool(C.matriz_x(t), t.y, cat_features=ci, weight=w))
pred = lambda m, df, c=None: m.predict_proba(Pool(C.matriz_x(df, c), cat_features=ci))[:, 1]
lg = lambda p: np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
def platt(p, y): m = LogisticRegression(C=1e4).fit(lg(p).reshape(-1, 1), y); return lambda q: m.predict_proba(lg(q).reshape(-1, 1))[:, 1]
def iso(p, y): m = IsotonicRegression(out_of_bounds="clip", y_min=0.02, y_max=0.995).fit(p, y); return lambda q: m.predict(q)
BINS = [0, .4, .6, .75, .85, .92, 1.0001]
def ece(p, y):
    b = pd.cut(p, BINS, right=False); g = pd.DataFrame({"p": p, "y": y, "b": b}).groupby("b", observed=True).agg(n=("y", "size"), p=("p", "mean"), y=("y", "mean"))
    return float((g.n * (g.p - g.y).abs()).sum() / g.n.sum())
def estrategias(m):
    """(corte del modelo base, meses de calibración, método)"""
    return {"S0 sin calibrar (modelo hasta m-1)": (mes(m, -1), [], None), "S1 Platt, base m-2, calibra mes m-1": (mes(m, -2), [mes(m, -1)], platt),
            "S2 Platt, base m-3, calibra m-2..m-1": (mes(m, -3), [mes(m, -2), mes(m, -1)], platt), "S3 Isotónica, base m-3, calibra m-2..m-1": (mes(m, -3), [mes(m, -2), mes(m, -1)], iso)}
filas = []
for m in ["2026-07", "2026-08", "2026-09", "2026-10"]:
    te = ent[ent.periodo == m]; modelos = {}
    for nom, (corte, cal_m, f) in estrategias(m).items():
        if corte not in modelos: modelos[corte] = entrenar(corte)
        mod = modelos[corte]; p = pred(mod, te)
        if f: cal = ent[ent.periodo.isin(cal_m)]; p = f(pred(mod, cal), cal.y.values)(p)
        filas.append({"mes": m, "estrategia": nom, "n": len(te), "predicho": p.mean(), "real": te.y.mean(), "sesgo_pp": 100 * (p.mean() - te.y.mean()), "ECE": ece(p, te.y.values), "brier": brier_score_loss(te.y, p), "auc": roc_auc_score(te.y, p)})
    print(m, "listo", flush=True)
R = pd.DataFrame(filas); R.to_pickle("datos/calibracion_resultados.pkl")
res = R.groupby("estrategia").agg(sesgo_abs_pp=("sesgo_pp", lambda s: s.abs().mean()), ECE=("ECE", "mean"), brier=("brier", "mean"), auc=("auc", "mean")).round(4)
print(res.to_string()); print("\nOctubre:"); print(R[R.mes == "2026-10"][["estrategia", "predicho", "real", "ECE", "brier", "auc"]].round(4).to_string(index=False))
mejor = res["ECE"].idxmin(); print("\nMEJOR (menor ECE promedio):", mejor)
json.dump({"mejor": mejor, "tabla": res.reset_index().to_dict("records")}, open("datos/calibracion_resumen.json", "w"), ensure_ascii=False, indent=1)
