"""Entrena la matriz de cobro con los meses anteriores a uno y la prueba con ese mes, que no vio.

    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe 2_entrenar_y_probar.py [AAAAMM]

Sin mes, prueba octubre de 2026. El mes anterior al de prueba elige el número de árboles y después
entra al entrenamiento: nada del mes de prueba toca el modelo.

Hasta el 2026-11-30 comparaba también contra el modelo de cobro del servicio de propensión (CatBoost
«con intervención»): la matriz le ganó en septiembre (AUC 0,902 contra 0,829) y en octubre (0,915
contra 0,860). Ese modelo se retiró con la v3 del servicio, y la comparación se quitó con él.

Noviembre no entra: el mes no ha cerrado y su balanza está incompleta, así que «no pagó» todavía no
es un resultado.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score

import comun as C

AQUI = Path(__file__).resolve().parent
DATOS = AQUI / 'datos'
PRUEBA = int(sys.argv[1]) if len(sys.argv) > 1 else 202610
VALIDACION = PRUEBA - 1 if PRUEBA % 100 > 1 else PRUEBA - 89


def medir(y: np.ndarray, p: np.ndarray) -> dict:
    return {'auc': round(roc_auc_score(y, p), 4), 'brier': round(brier_score_loss(y, p), 4),
            'predicho': round(float(p.mean()), 3), 'real': round(float(y.mean()), 3),
            'acierto_50': round(float(((p >= .5) == (y == 1)).mean()), 3)}


def main() -> None:
    t0 = time.time()
    d = C.cargar_entrenamiento(DATOS)
    te = d[d['PERIODO'] == PRUEBA]
    y = te['y'].values
    print('filas por mes:', d.groupby('PERIODO').size().to_dict())
    print(f'{PRUEBA}: {len(te)} cuentas, pagó desde la visita {y.mean():.3f}\n', flush=True)

    m, n, auc_val = C.entrenar(d, VALIDACION)
    p = m.predict_proba(C.matriz_x(te))[:, 1]
    m.save_model(str(DATOS / f'backtest_{PRUEBA}.cbm'))

    res = {'matriz': {**medir(y, p), 'arboles': n, 'mes_validacion': VALIDACION,
                      'auc_validacion': round(auc_val, 4)}}
    res['matriz']['variables_que_mas_pesan'] = (pd.Series(m.get_feature_importance(), index=C.FEATURES)
                                                .sort_values(ascending=False).head(10).round(1).to_dict())
    # Por plan: que el AUC global no esconda un plan donde la matriz no distingue a nadie.
    res['auc_por_plan'] = {
        plan: {'n': len(g), 'pago_real': round(float(g['y'].mean()), 3),
               'matriz': round(roc_auc_score(g['y'], p[te.index.get_indexer(g.index)]), 4)}
        for plan, g in te.groupby('PLAN') if g['y'].nunique() == 2 and len(g) >= 500}
    # Por día de visita: con el objetivo anterior el fin de mes «cobraba» por pagos ya hechos.
    dia = pd.cut(te['DIA_VISITA'], [0, 5, 10, 15, 20, 25, 31]).astype(str)
    res['por_dia_visita'] = (pd.DataFrame({'dia': dia.values, 'p': p, 'y': y}).groupby('dia')
                             .agg(n=('y', 'size'), predicho=('p', 'mean'), real=('y', 'mean'))
                             .round(3).to_dict('index'))
    # Calibración por décimos: si el % que va a ver el gestor se parece al pago real.
    dec = pd.qcut(p, 10, labels=False, duplicates='drop')
    res['calibracion'] = (pd.DataFrame({'dec': dec, 'p': p, 'y': y}).groupby('dec')
                          .agg(predicho=('p', 'mean'), real=('y', 'mean'), n=('y', 'size'))
                          .round(3).reset_index().to_dict('records'))
    res['segundos'] = round(time.time() - t0)
    (AQUI / 'salidas').mkdir(exist_ok=True)
    with open(AQUI / 'salidas' / f'backtest_{PRUEBA}.json', 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
