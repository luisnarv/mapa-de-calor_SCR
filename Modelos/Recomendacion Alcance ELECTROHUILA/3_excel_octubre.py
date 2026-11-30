import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score
import comun as C
o = pd.read_pickle("datos/octubre_matriz.pkl")
sh_rows = o[o.ORDENES_PREVIAS == 0].copy()          # NICs sin historial: no se les calcula % (el % sale del historial de cada NIC)
o = o[o.ORDENES_PREVIAS > 0].copy().reset_index(drop=True)
# Elegibilidad: una canasta solo compite si hay historial suficiente con esa ubicación (sin esto el modelo extrapola: p. ej. DOBLE MOTO casi no existe en zona urbana)
hist = pd.read_pickle("datos/variables.pkl"); hist = hist[(hist.periodo <= "2026-09") & hist.CANASTA.notna()]
cnt = hist.groupby([hist.ubicacion.fillna("ND"), "CANASTA"]).size().unstack(fill_value=0)
MIN_HIST = 300
for c in C.CANASTAS:
    ok = o.ubicacion.fillna("ND").map(lambda u: (cnt.loc[u, c] >= MIN_HIST) if u in cnt.index else True)
    o.loc[~ok.values, f"p_{c}"] = np.nan
P = o[[f"p_{c}" for c in C.CANASTAS]].values; P_ = np.where(np.isnan(P), -1, P); ordn = np.argsort(-P_, axis=1)
o["alcance_recomendado"] = np.array(C.CANASTAS)[ordn[:, 0]]; o["pct_recomendado"] = np.take_along_axis(P, ordn[:, :1], 1)[:, 0]
cs = np.array(C.CANASTAS); seg = np.take_along_axis(P, ordn[:, 1:2], 1)[:, 0]; o["segundo_alcance"] = np.where(np.isnan(seg), "—", cs[ordn[:, 1]]); o["pct_segundo"] = seg
o["ventaja_pp"] = 100 * (o.pct_recomendado - o.pct_segundo)
o["real"] = np.where(o.y == 1, "EFECTIVA", "FALLIDA")
o["p_real"] = [o.at[i, f"p_{c}"] if isinstance(c, str) else np.nan for i, c in zip(o.index, o.CANASTA)]
o["pronostico"] = np.where(o.pct_recomendado >= 0.5, "Efectiva (50 % o más)", "No efectiva (menos de 50 %)")
o["acierto"] = np.where((o.pct_recomendado >= .5) == (o.y == 1), "SI", "NO")
o["nivel"] = pd.qcut(o.pct_recomendado.rank(method="first"), 3, labels=["BAJA", "MEDIA", "ALTA"])
o = o.sort_values("pct_recomendado", ascending=False).reset_index(drop=True); o.insert(0, "ranking", o.index + 1)
det = pd.DataFrame({"Ranking": o.ranking, "NIC": o.nic, "Fecha orden": o.fecha_accion.dt.date, "Municipio": o.nombre_muni, "Zona": o.nombre_zona, "Ubicación": o.ubicacion,
  "Facturas vencidas": o.facturas.astype(int), "Deuda ($)": o.deuda.round(0), "Órdenes previas": o.ORDENES_PREVIAS.astype(int), "Poco historial (<3 previas)": np.where(o.ORDENES_PREVIAS < 3, "SI", ""), "Efectividad histórica NIC": o.TASA_EF_HIST.round(3),
  "Resultado orden anterior": o.RESULTADO_ANTERIOR, "% MOTO": (100*o.p_MOTO).round(1), "% CAMIONETA": (100*o.p_CAMIONETA).round(1), "% DOBLE MOTO": (100*o.p_DOBLE_MOTO if "p_DOBLE_MOTO" in o else 100*o["p_DOBLE MOTO"]).round(1),
  "Alcance recomendado": o.alcance_recomendado, "% recomendado": (100*o.pct_recomendado).round(1), "Segundo alcance": o.segundo_alcance, "% segundo": (100*o.pct_segundo).round(1),
  "Ventaja (pp)": o.ventaja_pp.round(1), "Nivel": o.nivel, "Pronóstico": o.pronostico, "Brigada REAL": o.tipo_brigada, "Resultado REAL": o.real, "Causal real": o.causal_no_efectiva, "¿Acertó?": o.acierto,
  "Prob. pago sin intervención": np.nan, "Prob. pago con intervención": np.nan})
sh = pd.DataFrame({"NIC": sh_rows.nic, "Fecha orden": sh_rows.fecha_accion.dt.date, "Municipio": sh_rows.nombre_muni, "Zona": sh_rows.nombre_zona, "Ubicación": sh_rows.ubicacion,
  "Facturas vencidas": sh_rows.facturas.astype(int), "Deuda ($)": sh_rows.deuda.round(0), "Órdenes previas": 0, "Poco historial (<3 previas)": "SIN HISTORIAL", "Alcance recomendado": "Sin historial: no se calcula %",
  "Pronóstico": "Sin historial", "Brigada REAL": sh_rows.tipo_brigada, "Resultado REAL": np.where(sh_rows.y == 1, "EFECTIVA", "FALLIDA"), "Causal real": sh_rows.causal_no_efectiva})
det = pd.concat([det, sh.reindex(columns=det.columns)], ignore_index=True)
y = o.y.values; pr = o.pct_recomendado.values
c = o[o.CANASTA.notna()]
auc_real = roc_auc_score(c.y, c.p_real)
res = pd.DataFrame({"Indicador": ["Órdenes de campo en octubre (con historial)", "NICs distintos (con historial)", "% promedio del modelo (alcance recomendado)", "Efectividad real", "AUC con la brigada REAL (órdenes con brigada conocida)",
  "Aciertos con umbral 50 %", "Aciertos si dijera siempre «efectiva»"],
  "Valor": [len(o), o.nic.nunique(), f"{pr.mean():.1%}", f"{y.mean():.1%}", f"{auc_real:.3f}", f"{(o.acierto=='SI').mean():.1%}", f"{y.mean():.1%}"]})
niv = o.groupby("nivel", observed=True).agg(Órdenes=("y", "size"), **{"% promedio modelo": ("pct_recomendado", "mean"), "Efectividad real": ("y", "mean")}).reindex(["ALTA", "MEDIA", "BAJA"]).reset_index()
rec = o.groupby("alcance_recomendado").agg(Órdenes=("y", "size"), **{"% promedio recomendado": ("pct_recomendado", "mean")}).reset_index()
# ¿se cumple la recomendación? Órdenes donde la brigada real coincidió con la recomendada vs no (comparación observacional, con sesgo de asignación)
c2 = c.assign(coincide=np.where(c.tipo_brigada == c.alcance_recomendado, "La brigada REAL = la recomendada", "La brigada REAL ≠ la recomendada"))
coin = c2.groupby("coincide").agg(Órdenes=("y", "size"), **{"% promedio del modelo (brigada real)": ("p_real", "mean"), "Efectividad real": ("y", "mean")}).reset_index()
real = c.groupby("tipo_brigada").agg(Órdenes=("y", "size"), **{"% promedio del modelo": ("p_real", "mean"), "Efectividad real": ("y", "mean")}).reset_index()
nota = pd.DataFrame({"Notas": ["Cada NIC saca su % SOLO de su propio historial y sus datos (deuda, facturas, ubicación, estrato). Sin tasas de ruta, municipio ni zona. Los NICs sin ninguna orden previa quedan al final, sin %.", "Elegibilidad: una canasta solo compite si tuvo al menos 300 órdenes históricas con esa ubicación (urbano/rural). Hoy DOBLE MOTO solo compite en zona rural.", "Matriz de recomendación de alcance ELECTROHUILA, versión SIN propensión de pago (aún no existe para ELECTROHUILA). Mismo diseño que la de Air-E: CatBoost, % por canasta, canasta recomendada.",
 "Canastas = tipo de brigada: MOTO, CAMIONETA, DOBLE MOTO. Universo: órdenes de campo (se excluyen las bajas por web service, que no pasan por brigada).",
 "Octubre de 2026 (datos hasta el 14-oct). El modelo se entrenó SOLO con datos hasta septiembre; no vio octubre.",
 "Todas las variables son del pasado de cada orden (historial del NIC, tasas del municipio y la ruta, deuda, facturas, estrato...). No usa alcance_orden ni funcionario de la orden actual.",
 "El % de cada canasta es: probabilidad de que la orden salga efectiva SI la hace esa brigada. «% recomendado» es el de la mejor canasta.",
 "Las brigadas no se asignan al azar: «Brigada REAL ≠ recomendada» no demuestra que la recomendación mejore el resultado (sesgo de asignación).",
 "Las columnas de propensión de pago están vacías a propósito: se llenarán cuando exista el modelo de ELECTROHUILA y el modelo se reentrenará con la regla de que más propensión = menor % de efectividad.",
 "No se aplicaron exclusiones (NICs que ya pagaron tras la última suspensión): en el backtest no se conoce el pago futuro de cada orden."]})
out = "octubre_2026_matriz_alcance_ELECTROHUILA.xlsx"
with pd.ExcelWriter(out, engine="openpyxl") as w:
    for nm, df in [("Resumen", res), ("Por nivel", niv), ("Alcance recomendado", rec), ("Real vs recomendado", coin), ("Por brigada real", real), ("Detalle NICs", det), ("Leeme", nota)]:
        df.to_excel(w, sheet_name=nm, index=False)
    for nm, ws in w.sheets.items():
        ws.freeze_panes = "A2"
        for col in ws.columns: ws.column_dimensions[col[0].column_letter].width = min(60, max(12, max(len(str(x.value or "")) for x in col[:40]) + 2))
        if nm in ("Por nivel", "Alcance recomendado", "Real vs recomendado", "Por brigada real"):
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    if isinstance(cell.value, float) and cell.value <= 1.0: cell.number_format = "0.0%"
    ws = w.sheets["Detalle NICs"]; ws.auto_filter.ref = ws.dimensions; w.sheets["Leeme"].column_dimensions["A"].width = 150
print(res.to_string(index=False)); print(niv.round(3).to_string(index=False)); print(rec.round(3).to_string(index=False)); print(coin.round(3).to_string(index=False)); print(real.round(3).to_string(index=False))
print((o.alcance_recomendado.value_counts(normalize=True)).round(3).to_dict())
