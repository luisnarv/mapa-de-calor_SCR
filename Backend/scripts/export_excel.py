import argparse
import json
import pandas as pd
import datetime
import os
import glob

parser = argparse.ArgumentParser(description="Genera el reporte operativo en Excel.")
parser.add_argument("proceso", nargs="?", choices=["scr", "cobros"], default="scr")
# El backend pasa su propia copia de los JSON y un archivo temporal: en el
# servidor no existe Frontend/ y dos descargas no deben pisarse el archivo.
parser.add_argument("--datos", help="Carpeta con data.json y data_*.json")
parser.add_argument("--salida", help="Ruta del .xlsx a generar")
args = parser.parse_args()

print("Cargando data.json...")
base_path = args.datos or f"Frontend/dashboard/public/{args.proceso}"
with open(os.path.join(base_path, "data.json"), encoding="utf8") as f:
    main_data = json.load(f)

dim = main_data["dim"]
fecha_min = datetime.datetime.strptime(main_data["meta"]["fecha_min"], "%Y-%m-%d")

print(fecha_min, "-------------->")

def texto_pago(pago, mes_siguiente):
    # Mismo texto que pone el ETL (payload.texto_pago) a las órdenes sin GPS.
    return "No" if not pago else ("Sí, mes siguiente" if mes_siguiente else "Sí, mismo mes")


def process_pts(pts):
    records = []
    n_rows = len(pts['n'])
    # Datos generados antes del cruce con la balanza no traen pago.
    con_pago = "pg" in pts
    for i in range(n_rows):
        b_idx = pts['b'][i]
        
        # Dimensions lookups
        barrio = dim['barrios'][b_idx] if b_idx < len(dim['barrios']) else "Sin Barrio"
        muni_idx = dim['b_muni'][b_idx] if b_idx < len(dim['b_muni']) else -1
        muni = dim['munis'][muni_idx] if muni_idx >= 0 else "Sin Municipio"
        
        zona_idx = dim['b_zona'][b_idx] if b_idx < len(dim['b_zona']) else -1
        zona = dim['zonas'][zona_idx] if zona_idx >= 0 else "Sin Zona"
        
        estado = dim['estados'][pts['e'][i]]
        tec = dim['tecs'][pts['t'][i]]
        brig = dim['brigs'][pts['g'][i]]
        causa = dim['causas'][pts['c'][i]]
        sub = dim['subs'][pts['s'][i]]
        
        # Time
        m_mins = pts['m'][i]
        dt = fecha_min + datetime.timedelta(minutes=m_mins)
        
        pago = {}
        if con_pago:
            pagado = pts['pg'][i] == 1
            mes_sig = bool(pts.get('pm', [0] * n_rows)[i])
            # `pd` es el día; el mes del pago es el de la orden, o el siguiente si `pm`.
            mes_pago = (dt.replace(day=1) + datetime.timedelta(days=32)) if mes_sig else dt
            pago = {
                "Reacción de pago": texto_pago(pts['pg'][i], mes_sig),
                "Fecha último pago": f"{mes_pago:%Y-%m}-{pts['pd'][i]:02d}" if pagado else None,
                "Valor pagado": pts['pv'][i],
            }

        records.append({
            "Orden": pts['n'][i],
            "NIC": pts['nic'][i],
            "Fecha": dt.strftime("%Y-%m-%d"),
            "Hora": dt.strftime("%H:%M"),
            "Estado": estado,
            "Causa": causa,
            "Subaccion": sub,
            "Tecnico": tec,
            "Brigada": brig,
            "Barrio": barrio,
            "Municipio": muni,
            "Zona": zona,
            "En mapa": "Sí",
            **pago,
        })
    return records

all_records = []
print("Procesando mes en curso (data.json)...")
all_records.extend(process_pts(main_data["pts"]))

# Load historical months
for fpath in glob.glob(os.path.join(base_path, "data_*.json")):
    print(f"Procesando histórico {os.path.basename(fpath)}...")
    with open(fpath, encoding="utf8") as f:
        m_data = json.load(f)
    all_records.extend(process_pts(m_data["pts"]))

# Órdenes sin GPS: el mapa no las dibuja, pero el reporte debe contarlas para
# cuadrar con el tablero operativo. Datos de antes de este archivo no lo traen.
sin_gps_path = os.path.join(base_path, "sin_gps.json")
if os.path.exists(sin_gps_path):
    with open(sin_gps_path, encoding="utf8") as f:
        sin_gps = json.load(f)["filas"]
    print(f"Agregando {len(sin_gps)} órdenes sin GPS...")
    all_records.extend({**fila, "En mapa": "No"} for fila in sin_gps)

df = pd.DataFrame(all_records)
print(f"Total de registros procesados: {len(df)}")

print("Generando reportes...")
df = df.sort_values(by=["Fecha", "Hora"], ascending=[False, False])

# 2. Rendimiento por Técnico
tec_perf = df.groupby(["Tecnico", "Brigada"]).agg(
    Total=("Orden", "count"),
    Efectivas=("Estado", lambda x: (x == "Efectiva").sum()),
    Fallidas=("Estado", lambda x: (x == "Fallida").sum()),
    Perdidas=("Estado", lambda x: (x == "Perdida").sum())
).reset_index()
tec_perf["% Efectividad"] = (tec_perf["Efectivas"] / tec_perf["Total"]).apply(lambda x: f"{x:.1%}")
tec_perf = tec_perf.sort_values(by="Total", ascending=False)

# 3. Análisis Geográfico (Barrios)
geo_perf = df.groupby(["Municipio", "Zona", "Barrio"]).agg(
    Total=("Orden", "count"),
    Efectivas=("Estado", lambda x: (x == "Efectiva").sum()),
    Fallidas=("Estado", lambda x: (x == "Fallida").sum()),
    Perdidas=("Estado", lambda x: (x == "Perdida").sum())
).reset_index()
geo_perf["% Pérdida"] = (geo_perf["Perdidas"] / geo_perf["Total"]).apply(lambda x: f"{x:.1%}")
geo_perf = geo_perf.sort_values(by="Total", ascending=False)

# 4. Pareto de Causales
df_fallidas = df[df["Estado"].isin(["Fallida", "Perdida"])]
pareto = df_fallidas.groupby("Causa").agg(Frecuencia=("Orden", "count")).reset_index()
pareto = pareto.sort_values(by="Frecuencia", ascending=False)
total_fallidas = pareto["Frecuencia"].sum()
pareto["% Impacto"] = (pareto["Frecuencia"] / total_fallidas).apply(lambda x: f"{x:.1%}")

print("Guardando Excel...")
out_path = args.salida or f"Reporte_Operativo_{args.proceso.upper()}.xlsx"
with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
    tec_perf.to_excel(writer, sheet_name="Rendimiento_Tecnicos", index=False)
    geo_perf.to_excel(writer, sheet_name="Analisis_Geografico", index=False)
    pareto.to_excel(writer, sheet_name="Pareto_Causales", index=False)
    df.to_excel(writer, sheet_name="Historial_Completo", index=False)

print(f"Reporte generado exitosamente en: {out_path}")
