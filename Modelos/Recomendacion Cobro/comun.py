"""Matriz de recomendación de cobro (Aire): universo, objetivo y variables, compartidos por el
entrenamiento y la corrida diaria.

Mismo diseño que la matriz de alcance de SCR, con una diferencia de fondo: en cobro no hay un alcance
que elegir. El `plan` (Persuasivo / Multifamiliar / Personalizada) haría ese papel, pero el 94 % de las
cuentas nunca cambia de plan, así que el modelo solo aprendería qué tipo de cliente paga más, no qué
plan lo hace pagar. El plan entra como variable y la matriz da un solo %: que la cuenta pague si se
la visita.

Las variables las arma `variables_cobro.py`, que vino del servicio de propensión de cobro cuando la
v3 del servicio lo borró (2026-11-30).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, Pool
from sqlalchemy import text

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
from variables_cobro import GESTIONES_VISITA, calcular_variables_campana, calcular_variables_cobro  # noqa: E402

# Las 45 variables, en el orden en que las aprendió el modelo: las del antiguo modelo «con
# intervención» de cobro del servicio (plan, línea de acción, deuda de la campaña, historia de pagos,
# acuerdos y visitas previas). Cambiar la lista o el orden obliga a reentrenar.
CATEGORICAS: list[str] = [
    'PLAN', 'LINEA_ACCION', 'ZONA', 'MUNICIPIO', 'BARRIO', 'TARIFA', 'SUBCATEGORIA_COMERCIAL',
    'INDICE_PAGADOR', 'TENDENCIA_PAGO', 'CLASIFICACION_PATRON_PAGO', 'RANGO_DIA_PAGO', 'ULT_RESULTADO_VISITA']
FEATURES: list[str] = CATEGORICAS + [
    'TOTAL_FACTURAS', 'LOG_DEUDA_CAMPANA', 'DIA_VISITA', 'DIAS_A_PAGO_HABITUAL', 'MES_SIN', 'MES_COS',
    'RACHA_RECIENTE', 'RACHA_SIN_PAGO', 'TASA_PAG_HIST', 'NUM_PAGOS', 'PAGO_M1', 'PAGOS_ULT_6M',
    'MESES_SIN_PAGAR', 'DIA_PROMEDIO_PAGO', 'DIA_STD_PAGO', 'NUM_FACTURAS_M1', 'LOG_DEUDA_M1', 'CAMBIO_NF_2M',
    'ABONO_M1', 'ABONOS_ULT_6M', 'MESES_ACUERDO', 'MESES_SIN_PAGO_ACUERDO', 'SUBIDA_NF_ACUERDO',
    'MESES_CON_VISITA_PREVIOS', 'NUM_VISITAS_PREVIAS', 'TASA_REACCION_HIST', 'PAGOS_EN_VISITA_PREVIOS',
    'ACUERDOS_PREVIOS', 'COMPROMISOS_PREVIOS', 'SIN_VOLUNTAD_PREVIAS', 'NO_TITULAR_PREVIAS',
    'NO_CONTACTO_PREVIOS', 'MESES_DESDE_ULT_VISITA']

# Primera gestión de cada cuenta y mes: la misma consulta del servicio (db_service.consultar_visitas_cobro),
# más el resultado del mes, que es el objetivo.
CONSULTA_VISITAS = """
SELECT cuenta, codigo_campana, territorio, plan, linea_accion, municipio, barrio, tarifa, alarmas,
       gestion, resultado, anomalia, fecha_gestion, fecha_asignacion, fecha_com_pago,
       fecha_pago, valor_pago, deuda_energia, total_facturas, resultado_cobranza
FROM dbanalitica.historico_aire_cobros
WHERE cuenta IS NOT NULL AND fecha_gestion IS NOT NULL
"""
CONSULTA_BALANZA = text("""
SELECT cuenta, anio, mes, periodo, territorial, municipio, categoria, subcategoria_comercial,
       fecha_facturacion, con_pago, fecha_pago, facturado_energia, recaudo_energia,
       recaudo_corriente, recaudo_cartera, deuda_total, num_facturas
FROM dbanalitica.historico_balanza
WHERE cuenta = ANY(:cuentas) AND periodo >= :desde
""")
# El panel del servicio pide 12 meses antes del primer mes que se predice. El histórico de cobro
# empieza en 2026-01, así que la balanza se baja desde 2025-01.
DESDE_BALANZA = 202501
COBRA = ('Cobro total', 'Cobro parcial')
LOTE = 20000


def bajar_visitas(engine) -> pd.DataFrame:
    v = pd.read_sql(CONSULTA_VISITAS, engine)
    v['cuenta'] = v['cuenta'].str.strip()
    # Cuentas con letras o vacías no cruzan con la balanza (que es numérica): no hay con qué calcular.
    return v[v['cuenta'].str.fullmatch(r'\d+')].reset_index(drop=True)


def bajar_balanza(engine, cuentas: list[int]) -> pd.DataFrame:
    partes = []
    for i in range(0, len(cuentas), LOTE):
        partes.append(pd.read_sql(CONSULTA_BALANZA, engine,
                                  params={'cuentas': cuentas[i:i + LOTE], 'desde': DESDE_BALANZA}))
    return pd.concat(partes, ignore_index=True)


def _formato_servicio(visitas: pd.DataFrame, balanza: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Los nombres de columna que devuelven `consultar_visitas_cobro` y `consultar_balanza_cobro`."""
    v = visitas.drop(columns=['resultado_cobranza']).copy()
    v.columns = v.columns.str.upper()
    v = v.rename(columns={'FECHA_PAGO': 'FECHA_PAGO_GESTOR', 'DEUDA_ENERGIA': 'DEUDA_CAMPANA'})
    b = balanza.copy()
    b.columns = b.columns.str.upper()
    b = b.rename(columns={'FECHA_PAGO': 'F_APLICACION_PAGO', 'CON_PAGO': 'PAGA'})
    return v, b


def objetivo(visitas: pd.DataFrame, balanza: pd.DataFrame) -> pd.Series:
    """(CUENTA, PERIODO) -> 1 si pagó el día de la primera visita del mes o después, 0 si no.

    `resultado_cobranza` dice si cobró en el mes, y eso incluye pagos de ANTES de la visita: en
    octubre de 2026 fueron el 16 % de las que cobraron. Con ellos dentro, el modelo aprendía que una
    visita de fin de mes «cobra» porque encuentra cuentas que ya habían pagado. Esas filas quedan
    fuera: la visita no tenía nada que lograr. 'Sin facturacion' también: no hay cobro que acertar.
    """
    v = visitas[visitas['resultado_cobranza'].notna() & (visitas['resultado_cobranza'] != 'Sin facturacion')
                & visitas['gestion'].isin(GESTIONES_VISITA)].copy()
    v['CUENTA'] = v['cuenta'].astype('int64')
    v['fv'] = pd.to_datetime(v['fecha_gestion']).dt.normalize()
    v['PERIODO'] = v['fv'].dt.year * 100 + v['fv'].dt.month
    # resultado_cobranza es del mes (sale de la balanza): es el mismo en todas las gestiones del mes.
    m = v.groupby(['CUENTA', 'PERIODO']).agg(visita=('fv', 'min'), cobra=('resultado_cobranza',
                                                                           lambda s: s.isin(COBRA).any()))
    pago = (balanza.assign(CUENTA=balanza['cuenta'].astype('int64'), PERIODO=balanza['periodo'].astype('int64'),
                           fp=pd.to_datetime(balanza['fecha_pago']).dt.normalize())
            .drop_duplicates(['CUENTA', 'PERIODO'], keep='last').set_index(['CUENTA', 'PERIODO'])['fp'])
    m = m.join(pago)
    antes = m['cobra'] & (m['fp'] < m['visita'])
    return m.loc[~antes, 'cobra'].astype('int8')


def _por_lotes(visitas: pd.DataFrame, balanza: pd.DataFrame, fecha_corte: pd.Timestamp,
               periodo_objetivo: int | None, filtrar) -> pd.DataFrame:
    """El panel del servicio, por lotes de cuentas: tiene todos los meses de cada cuenta (no solo
    los gestionados) y entero no cabe en memoria. Cada cuenta se calcula con sus propios datos, así
    que partir por cuentas no cambia ningún número. `filtrar` deja solo las filas que se usan."""
    v, b = _formato_servicio(visitas, balanza)
    v['CUENTA'] = v['CUENTA'].astype('int64')
    b['CUENTA'] = b['CUENTA'].astype('int64')
    po = None if periodo_objetivo is None else (periodo_objetivo // 100) * 12 + periodo_objetivo % 100
    cuentas = np.sort(v['CUENTA'].unique())
    partes = []
    for i in range(0, len(cuentas), LOTE):
        c = cuentas[i:i + LOTE]
        df = calcular_variables_cobro(b[b['CUENTA'].isin(c)], v[v['CUENTA'].isin(c)], fecha_corte,
                                      periodo_orden_objetivo=po)
        if not df.empty:
            partes.append(filtrar(df))
    return pd.concat(partes, ignore_index=True)


def panel(visitas: pd.DataFrame, balanza: pd.DataFrame, fecha_corte: pd.Timestamp) -> pd.DataFrame:
    """Para entrenar: una fila por cuenta y mes con visita, con las variables del servicio."""
    return _por_lotes(visitas, balanza, fecha_corte, None,
                      lambda df: df.loc[df['TIENE_VISITA'].astype(bool), ['CUENTA', 'PERIODO'] + FEATURES])


# Lo que la corrida diaria necesita además de las variables: ubicación y deuda para la tabla, y el
# pago del mes para excluir a quien ya pagó.
COLUMNAS_HOY = ['DEUDA_TOTAL_M1', 'NUM_FACTURAS_M1', 'F_APLICACION_PAGO', 'NUM_VISITAS_PREVIAS',
                'ULT_RESULTADO_VISITA']


def panel_hoy(visitas: pd.DataFrame, balanza: pd.DataFrame, dia: pd.Timestamp) -> pd.DataFrame:
    """Para la matriz: una fila por cuenta en el mes de `dia`, como si la visitaran ese día.

    A la cuenta sin visita en el mes le faltan los datos de la campaña, y se estiman con las mismas
    reglas que usaba el servicio (`_completar_campana`, borrado en su v3): plan y línea de la última
    visita, y facturas y deuda del mes anterior; con esos datos se armaron las variables del
    entrenamiento cuando la visita no traía campaña.
    La fecha de visita es `dia` para todas, también para las ya visitadas en el mes: el % es el de
    la próxima visita, y el día pesa (la gente paga cerca de su fecha habitual).
    """
    periodo = dia.year * 100 + dia.month
    d = _por_lotes(visitas, balanza, dia, periodo,
                   lambda df: df.loc[df['PERIODO'] == periodo].copy())
    sin = ~d['TIENE_VISITA'].astype(bool)
    d.loc[sin, 'PLAN'] = d.loc[sin, 'PLAN_PREVIO']
    d.loc[sin, 'LINEA_ACCION'] = d.loc[sin, 'LINEA_ACCION_PREVIO']
    d.loc[sin, 'TOTAL_FACTURAS'] = d.loc[sin, 'NUM_FACTURAS_M1']
    d.loc[sin, 'DEUDA_CAMPANA'] = d.loc[sin, 'DEUDA_TOTAL_M1']
    d['FECHA_GESTION'] = dia
    calcular_variables_campana(d)
    return d[['CUENTA', 'PERIODO'] + FEATURES + [c for c in COLUMNAS_HOY if c not in FEATURES]]


def _preparar(d: pd.DataFrame, columnas: list[str], categoricas: list[str]) -> pd.DataFrame:
    """Las categóricas como las prepara el servicio (`_preparar_X`): CatBoost no acepta nulos ahí."""
    x = d[columnas].copy()
    for c in categoricas:
        x[c] = x[c].astype(object).where(x[c].notna(), 'SIN_VALOR').astype(str)
        x[c] = x[c].replace({'nan': 'SIN_VALOR', 'None': 'SIN_VALOR', '<NA>': 'SIN_VALOR'})
    for c in x.columns.difference(categoricas):
        x[c] = pd.to_numeric(x[c], errors='coerce')
    return x


def matriz_x(d: pd.DataFrame) -> pd.DataFrame:
    """Lo que ve el modelo de la matriz."""
    return _preparar(d, FEATURES, CATEGORICAS)


def cargar_entrenamiento(datos: Path) -> pd.DataFrame:
    """Lo que dejó `1_extraer.py`, como panel con objetivo.

    El panel se guarda en `datos/panel.pkl` porque armarlo tarda. El objetivo no: se calcula cada
    vez, para que cambiar su definición no obligue a rearmar el panel. Si cambian los datos o las
    variables, hay que borrar `panel.pkl`.
    """
    f = datos / 'panel.pkl'
    v, b = pd.read_pickle(datos / 'visitas.pkl'), pd.read_pickle(datos / 'balanza.pkl')
    if f.exists():
        d = pd.read_pickle(f)
    else:
        d = panel(v, b, pd.to_datetime(v['fecha_gestion']).max())
        d.to_pickle(f)
    d = d.join(objetivo(v, b).rename('y'), on=['CUENTA', 'PERIODO'])
    return d[d['y'].notna()].reset_index(drop=True)


PARAMS = dict(loss_function='Logloss', eval_metric='AUC', depth=6, learning_rate=0.06, l2_leaf_reg=6,
              random_seed=7, verbose=0, thread_count=-1)


def _orden(periodo: pd.Series | int):
    return periodo // 100 * 12 + periodo % 100


def pool(df: pd.DataFrame, ref: int | None = None) -> Pool:
    """Con `ref`, los meses recientes pesan más (vida media de 2 meses), como en Electrohuila."""
    x = matriz_x(df)
    w = None if ref is None else 0.5 ** ((_orden(ref) - _orden(df['PERIODO'])).values / 2.0)
    return Pool(x, df['y'], cat_features=[x.columns.get_loc(c) for c in CATEGORICAS], weight=w)


def entrenar(d: pd.DataFrame, validacion: int) -> tuple[CatBoostClassifier, int, float]:
    """Elige los árboles validando en `validacion` con los meses anteriores, y entrena con todo
    hasta `validacion` inclusive. Devuelve (modelo, árboles, AUC de validación)."""
    a, v = d[d['PERIODO'] < validacion], d[d['PERIODO'] == validacion]
    anterior = validacion - 1 if validacion % 100 > 1 else validacion - 89
    m0 = CatBoostClassifier(iterations=2000, od_type='Iter', od_wait=80, **PARAMS)
    m0.fit(pool(a, anterior), eval_set=pool(v))
    n = max(100, int(m0.get_best_iteration() * 1.1))
    m = CatBoostClassifier(iterations=n, **PARAMS).fit(pool(d[d['PERIODO'] <= validacion], validacion))
    return m, n, float(m0.get_best_score()['validation']['AUC'])
