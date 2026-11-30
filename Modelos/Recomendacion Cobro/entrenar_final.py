"""Modelo de producción de la matriz de cobro: todos los meses cerrados → modelos/. Mensual, a mano.

    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe 1_extraer.py
    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe entrenar_final.py

Antes, borrar datos/panel.pkl si se volvieron a bajar los datos. Es a mano, como en las otras matrices,
porque es cuando se revisa con 2_entrenar_y_probar.py que el acierto no se haya caído.

El último mes cerrado valida el número de árboles y después entra al entrenamiento. El mes en curso
no entra: no ha cerrado, y «no pagó» todavía no es un resultado.
"""
import datetime as dt
import json
import time
from pathlib import Path

import comun as C

AQUI = Path(__file__).resolve().parent
t0 = time.time()
d = C.cargar_entrenamiento(AQUI / 'datos')
hoy = dt.date.today()
mes_actual = hoy.year * 100 + hoy.month
cerrados = sorted(p for p in d['PERIODO'].unique() if p < mes_actual)
ultimo = int(cerrados[-1])
m, n, auc_val = C.entrenar(d[d['PERIODO'] <= ultimo], ultimo)

(AQUI / 'modelos').mkdir(exist_ok=True)
m.save_model(str(AQUI / 'modelos' / 'Modelo_Cobro.cbm'))
meta = {'entrenado_el': str(hoy), 'meses': [int(cerrados[0]), ultimo], 'filas': int((d['PERIODO'] <= ultimo).sum()),
        'arboles': n, 'auc_validacion': round(auc_val, 4), 'mes_validacion': ultimo,
        'features': C.FEATURES, 'categoricas': C.CATEGORICAS}
with open(AQUI / 'modelos' / 'Metadata_Modelo_Cobro.json', 'w', encoding='utf-8') as f:
    json.dump(meta, f, ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in meta.items() if k not in ('features', 'categoricas')}, ensure_ascii=False),
      f'| {time.time() - t0:.0f}s')
