"""Entrena el modelo de alcance con datos hasta septiembre de 2026 y lo prueba con octubre (que no vio)."""
import json, numpy as np, pandas as pd, warnings; warnings.filterwarnings("ignore")
from catboost import CatBoostClassifier, Pool
from sklearn.metrics import roc_auc_score, brier_score_loss
import comun as C
CORTE = "2026-09"; PRUEBA = "2026-10"
raw = pd.read_pickle("datos/raw.pkl")
campo = raw[raw["canal_baja"].isna()].merge(pd.read_pickle("datos/texto.pkl")[["id", "observaciones", "suspension_en"]], on="id", how="left")                      # solo órdenes de campo (las bajas por web service no tienen brigada)
d = C.variables(C.preparar(campo)); d.to_pickle("datos/variables.pkl")
ent = d[d["CANASTA"].notna()].copy()
tr = ent[ent.periodo <= CORTE]; te = ent[ent.periodo == PRUEBA]
print("entrenamiento:", len(tr), "| prueba octubre:", len(te), "| efectividad oct real:", round(te.y.mean(), 3))
def pesos(df): ref = pd.Period(CORTE, "M").ordinal; return 0.5 ** ((ref - pd.PeriodIndex(df.periodo, freq="M").asi8) / 2.0)
ci = [C.FEATURES.index(c) for c in C.CATEGORICAS]
def pool(df, y=True, w=True):
    x = C.matriz_x(df); return Pool(x, df.y if y else None, cat_features=ci, weight=pesos(df) if w else None)
P = dict(loss_function="Logloss", eval_metric="AUC", depth=6, learning_rate=0.06, l2_leaf_reg=6, random_seed=7, verbose=0)
# 1) número de árboles: entrena hasta agosto y valida en septiembre
a = ent[ent.periodo <= "2026-08"]; v = ent[ent.periodo == "2026-09"]
m0 = CatBoostClassifier(iterations=1500, od_type="Iter", od_wait=80, **P).fit(pool(a), eval_set=pool(v, w=False))
n_arb = max(100, int(m0.get_best_iteration() * 1.1)); print("árboles:", n_arb, "| AUC validación sep:", round(m0.get_best_score()["validation"]["AUC"], 4))
# 2) modelo final hasta septiembre
m = CatBoostClassifier(iterations=n_arb, **P).fit(pool(tr))
p = m.predict_proba(pool(te, y=False, w=False))[:, 1]; y = te.y.values
print(f"OCTUBRE  AUC={roc_auc_score(y,p):.4f}  Brier={brier_score_loss(y,p):.4f}  predicho={p.mean():.3f} real={y.mean():.3f}  acierto@50%={((p>=.5)==(y==1)).mean():.3f} (siempre efectiva={y.mean():.3f})")
m.save_model("datos/Modelo_Alcance_ELECTROHUILA.cbm")
# 3) % de efectividad con CADA canasta para cada orden de octubre
oct_all = d[d.periodo == PRUEBA].copy()
PP = pd.DataFrame({c: m.predict_proba(Pool(C.matriz_x(oct_all, c), cat_features=ci))[:, 1] for c in C.CANASTAS}, index=oct_all.index)
oct_all = oct_all.join(PP.add_prefix("p_"))
oct_all["alcance_recomendado"] = PP.idxmax(axis=1); oct_all["pct_recomendado"] = PP.max(axis=1)
oct_all.to_pickle("datos/octubre_matriz.pkl")
json.dump({"corte": CORTE, "prueba": PRUEBA, "arboles": n_arb, "auc_oct": float(roc_auc_score(y, p)), "features": C.FEATURES, "categoricas": C.CATEGORICAS}, open("datos/Metadata_Modelo_Alcance.json", "w"), indent=1)
imp = pd.Series(m.get_feature_importance(), index=C.FEATURES).sort_values(ascending=False).head(12); print("\nVariables que más pesan:\n", imp.round(1).to_string())
