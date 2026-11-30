"""Baja las observaciones y el tipo de instalación (solo para usarlos del PASADO de cada NIC)."""
import pandas as pd, comun as C
cur = C.conectar().execute("""SELECT id, observaciones, suspension_en, alcance_orden FROM dbanalitica.historico_electrohuila
  WHERE actividad='SUSPENSION' AND estado_gestion IN ('EFECTIVA','FALLIDA') AND fecha_accion IS NOT NULL""")
t = pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description]); t.to_pickle("datos/texto.pkl")
print(len(t), "| con observaciones:", t.observaciones.notna().mean().round(3), "| con suspension_en:", t.suspension_en.notna().mean().round(3), "| con alcance:", t.alcance_orden.notna().mean().round(3))
print(t.suspension_en.value_counts().head(12).to_string())
print(t.observaciones.dropna().sample(6, random_state=3).str[:140].to_string())
