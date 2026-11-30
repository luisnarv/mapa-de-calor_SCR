"""Baja de la base las gestiones de cobro y la balanza de esas cuentas a datos/ (solo lectura).

    cd "Modelos/Recomendacion Cobro" && ../"Recomendacion Alcance"/.venv/Scripts/python.exe 1_extraer.py

Los .pkl llevan cuentas de clientes: el .gitignore los deja fuera del repo.
"""
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

import comun as C

AQUI = Path(__file__).resolve().parent
load_dotenv(AQUI.parent / 'Recomendacion Alcance' / '.env')
url = os.getenv('SCR_DATABASE_URL')
if not url:
    raise RuntimeError('Falta SCR_DATABASE_URL en Modelos/Recomendacion Alcance/.env.')
# Solo lectura a nivel de sesión: este script nunca debe escribir en producción.
engine = create_engine(url, connect_args={'connect_timeout': 15,
                                          'options': '-c default_transaction_read_only=on'})
(AQUI / 'datos').mkdir(exist_ok=True)

t0 = time.time()
v = C.bajar_visitas(engine)
v.to_pickle(AQUI / 'datos' / 'visitas.pkl')
print('gestiones:', len(v), '| cuentas:', v['cuenta'].nunique(), f'| {time.time() - t0:.0f}s', flush=True)
b = C.bajar_balanza(engine, sorted(v['cuenta'].astype('int64').unique().tolist()))
b.to_pickle(AQUI / 'datos' / 'balanza.pkl')
print('balanza:', len(b), '| cuentas:', b['cuenta'].nunique(), '| periodos:', b['periodo'].min(), '-',
      b['periodo'].max(), f'| {time.time() - t0:.0f}s')
