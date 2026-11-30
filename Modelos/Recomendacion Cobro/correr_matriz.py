"""Calcula la matriz de cobro de hoy y la guarda en dbanalitica.matriz_alcance (aire / cobros). Diaria.

    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe correr_matriz.py [--seco]

Usa el modelo de modelos/ (lo deja entrenar_final.py): no reentrena. Corre con el entorno y la conexión
de la matriz de Aire SCR (Modelos/Recomendacion Alcance/.env, SCR_DATABASE_URL). `--seco` hace todo
menos escribir. Tarda unos 25 minutos, casi todos bajando la balanza.

El % es el de pagar si se visita HOY: el día de la visita pesa en el modelo (la gente paga cerca de su
fecha habitual), así que el % de mañana puede ser otro aunque la cuenta no cambie.

Universo: toda cuenta con alguna gestión de cobro. Una cuenta que nunca se gestionó no tiene plan ni
historia de visitas, y el modelo nunca vio un caso así.
"""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import JSONB

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comun as C  # noqa: E402

TABLA, ESQUEMA = 'matriz_alcance', 'dbanalitica'
# La tabla la comparten varios proyectos: esta corrida solo escribe y borra lo de Aire cobros.
PROYECTO, ACTIVIDAD = 'aire', 'cobros'
SIN_BALANZA = 'Sin balanza: el modelo no tiene con qué calcular'


def _sin_nan(v: object) -> object:
    return None if pd.isna(v) else v


def ubicacion(visitas: pd.DataFrame) -> pd.DataFrame:
    """Zona, municipio y barrio de la última gestión de cada cuenta (índice = nic)."""
    v = visitas.sort_values('fecha_gestion').drop_duplicates('cuenta', keep='last')
    return v.set_index('cuenta')[['territorio', 'municipio', 'barrio']].rename(columns={'territorio': 'zona'})


def filas_para_tabla(hoy: pd.DataFrame, pct: np.ndarray, cuentas: list[str], ubic: pd.DataFrame,
                     dia: pd.Timestamp) -> pd.DataFrame:
    """Una fila por cuenta del universo, con los nombres de matriz_alcance.

    Quien ya pagó en el mes queda excluido: visitarlo no tiene qué lograr, y es la misma regla con
    que se entrenó (se aprende el pago desde la visita, no el de antes). Quien no tiene balanza
    también, con su motivo, para que el servicio diga por qué en vez de responder que no existe.
    """
    inicio_mes = dia.replace(day=1).normalize()
    pagado = pd.to_datetime(hoy['F_APLICACION_PAGO'])
    ya_pago = (pagado >= inicio_mes).fillna(False).values
    t = pd.DataFrame({
        'nic': hoy['CUENTA'].astype(str).values,
        'pct_recomendado': np.where(ya_pago, np.nan, np.round(pct * 100, 1)),
        'motivo_exclusion': np.where(ya_pago, 'Ya pagó este mes ' + pagado.dt.strftime('%d/%m').fillna('') +
                                     ': no hay cobro que lograr', None),
        'pct_por_alcance': [
            {'plan': _sin_nan(pl), 'deuda_mes_anterior': None if pd.isna(dd) else round(float(dd)),
             'facturas_mes_anterior': None if pd.isna(nf) else int(nf)}
            for pl, dd, nf in zip(hoy['PLAN'], hoy['DEUDA_TOTAL_M1'], hoy['NUM_FACTURAS_M1'])],
        'ordenes_previas': hoy['NUM_VISITAS_PREVIAS'].fillna(0).astype(int).values,
        'resultado_ultima_orden': hoy['ULT_RESULTADO_VISITA'].map(_sin_nan).values,
    })
    t['pronostico'] = np.where(t['pct_recomendado'].isna(), None,
                               np.where(t['pct_recomendado'] >= 50, 'Paga (50 % o más)', 'No paga (menos de 50 %)'))
    faltan = sorted(set(cuentas) - set(t['nic']))
    t = pd.concat([t, pd.DataFrame({'nic': faltan, 'motivo_exclusion': SIN_BALANZA})], ignore_index=True)
    t = t.join(ubic, on='nic')
    t['calculado_al'] = dia.date()
    t['proyecto'], t['actividad'] = PROYECTO, ACTIVIDAD
    return t


def main() -> None:
    seco = '--seco' in sys.argv[1:]
    load_dotenv(AQUI.parent / 'Recomendacion Alcance' / '.env')
    url = os.getenv('SCR_DATABASE_URL')
    if not url:
        raise RuntimeError('Falta SCR_DATABASE_URL en Modelos/Recomendacion Alcance/.env: '
                           'es la misma conexión de la matriz de Aire SCR.')
    with open(AQUI / 'modelos' / 'Metadata_Modelo_Cobro.json', encoding='utf-8') as f:
        meta = json.load(f)
    if meta['features'] != C.FEATURES:
        raise RuntimeError('El modelo de modelos/ se entrenó con otras variables que las de comun.py: '
                           'vuelve a correr entrenar_final.py.')
    modelo = CatBoostClassifier()
    modelo.load_model(str(AQUI / 'modelos' / 'Modelo_Cobro.cbm'))

    engine = create_engine(url, connect_args={'connect_timeout': 15})
    t0 = time.time()
    dia = pd.Timestamp(dt.date.today())
    visitas = C.bajar_visitas(engine)
    cuentas = sorted(visitas['cuenta'].unique())
    balanza = C.bajar_balanza(engine, [int(c) for c in cuentas])
    hoy = C.panel_hoy(visitas, balanza, dia)
    del balanza
    pct = modelo.predict_proba(C.matriz_x(hoy))[:, 1]
    t = filas_para_tabla(hoy, pct, cuentas, ubicacion(visitas), dia)

    if not seco:
        # Una sola transacción: si algo falla a mitad, queda la matriz de ayer entera.
        with engine.begin() as c:
            c.execute(text(f'DELETE FROM {ESQUEMA}.{TABLA} WHERE proyecto = :p AND actividad = :a'),
                      {'p': PROYECTO, 'a': ACTIVIDAD})
            t.to_sql(TABLA, c, schema=ESQUEMA, if_exists='append', index=False,
                     method='multi', chunksize=2000, dtype={'pct_por_alcance': JSONB})
    print(json.dumps({
        'calculado_al': str(dia.date()), 'escrito': not seco, 'cuentas': len(t),
        'con_pct': int(t['pct_recomendado'].notna().sum()),
        'excluidas': t['motivo_exclusion'].str.split(':').str[0].str.replace(r' \d\d/\d\d', '', regex=True)
                     .value_counts().to_dict(),
        'pct_promedio': round(float(t['pct_recomendado'].mean()), 1),
        'pronostico': t['pronostico'].value_counts().to_dict(),
        'segundos': round(time.time() - t0)}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
