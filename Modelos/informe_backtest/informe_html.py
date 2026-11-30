"""Informe HTML del backtest de la matriz de alcance: lo que dijo el modelo en un mes que no vio.

    cd Modelos && "Recomendacion Alcance/.venv/Scripts/python.exe" informe_backtest/informe_html.py [2026-10]

Un solo HTML con todos los proyectos (salidas/informe_backtest_<mes>.html) y un selector para pasar de
uno a otro. Lo único propio de cada proyecto es cómo se cargan sus datos (`cargar_aire`,
`cargar_electrohuila`); bandas, tablas, casos e historial se calculan igual para todos, para que se
lean de la misma forma. Un proyecto nuevo es una función más en CARGADORES.

El modelo de producción ya vio todos los meses, así que en los dos proyectos se entrena una copia
con su misma receta solo con lo anterior al mes de prueba, y se puntúa ese mes con ella. Las bandas
y sus % salen siempre de ese histórico. Queda guardada en modelos/ para no reentrenar en cada corrida.

El HTML lleva NICs (datos de clientes): queda solo como archivo local en informe_backtest/salidas/.
"""
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, Pool
from dotenv import load_dotenv
from sklearn.metrics import roc_auc_score
from sqlalchemy import create_engine, text

MODELOS = Path(__file__).resolve().parents[1]
CARPETAS = {'aire': MODELOS / 'Recomendacion Alcance', 'electrohuila': MODELOS / 'Recomendacion Alcance ELECTROHUILA'}
TOP = 10
POCO_HISTORIAL = 3
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
         'octubre', 'noviembre', 'diciembre']


@dataclass
class Backtest:
    """Lo que cada proyecto le entrega al informe, ya en columnas comunes.

    `tr` (histórico) y `te` (mes de prueba) traen: nic, fecha, municipio, zona, y (1 = efectiva),
    previas, ef_previas, tasa_prev, facturas, deuda, brigada, causa (nula si fue efectiva) y las
    variables del modelo con su nombre original. `te` trae además `p`, lo que dijo el modelo.
    `hist`: nic, fecha, efectiva, causa, brigada, facturas, deuda — todas las órdenes de esos NICs.
    """
    titulo: str
    universo: str
    corte: str
    tr: pd.DataFrame
    te: pd.DataFrame
    importancia: pd.Series
    categoricas: set[str]
    hist: pd.DataFrame
    descripciones: dict[str, dict[str, str]] = field(default_factory=dict)


# Cómo se llama y en qué unidad se muestra cada variable. Las LOG_ se muestran deshaciendo el log1p:
# el logaritmo no le dice nada a quien lee el informe.
NOMBRES = {
    # Aire
    'CANASTA': 'Alcance de la orden', 'tipo_os': 'Tipo de orden', 'territorio': 'Territorio',
    'zona': 'Zona', 'municipio': 'Municipio', 'localidad_barrio': 'Barrio', 'SEGMENTO': 'Segmento tarifa',
    'RESULTADO_ANTERIOR': 'Resultado anterior', 'TIPO_OS_ANTERIOR': 'Tipo de orden anterior',
    'CANASTA_ANTERIOR': 'Alcance anterior', 'ESTRATO': 'Estrato', 'deuda_act': 'Deuda',
    'LOG_DEUDA': 'Deuda', 'cant_factura_act': 'Facturas adeudadas', 'DEUDA_POR_FACTURA': 'Deuda por factura',
    'ORDENES_PREVIAS': 'Órdenes previas', 'EFECTIVAS_PREVIAS': 'Efectivas previas',
    'FALLIDAS_PREVIAS': 'Fallidas previas', 'PERDIDAS_PREVIAS': 'Perdidas previas',
    'IMPOSIB_PREVIAS': 'Imposibilidades previas', 'PAGOS_CLIENTE_PREVIOS': 'Pagos en la visita previos',
    'RESISTENCIAS_PREVIAS': 'Resistencias previas', 'SUSP_PREVIAS': 'Suspensiones previas',
    'SUSP_EFECTIVAS_PREVIAS': 'Suspensiones efectivas previas', 'TASA_EF_HIST': 'Efectividad previa del NIC',
    'TASA_EF_SUSP_HIST': 'Efectividad previa en suspensión', 'DIAS_DESDE_ANTERIOR': 'Días desde la orden anterior',
    'SIN_ORDEN_90D': 'Sin orden en 90 días', 'DELTA_DEUDA': 'Cambio de deuda',
    'ORDENES_PREVIAS_CANASTA': 'Órdenes previas con este alcance',
    'EF_PREVIAS_CANASTA': 'Efectivas previas con este alcance',
    'TASA_EF_CANASTA_NIC': 'Efectividad previa del NIC con este alcance',
    'ORDENES_PREV_BARRIO': 'Órdenes previas del barrio', 'TASA_EF_BARRIO': 'Efectividad del barrio',
    'TASA_EF_MUNICIPIO': 'Efectividad del municipio', 'ORDENES_PREV_BARRIO_CANASTA': 'Órdenes del barrio con este alcance',
    'TASA_EF_BARRIO_CANASTA': 'Efectividad del barrio con este alcance',
    'TASA_EF_MUNICIPIO_CANASTA': 'Efectividad del municipio con este alcance',
    'ORDENES_PREV_TRAFO': 'Órdenes previas del transformador', 'TASA_EF_TRAFO': 'Efectividad del transformador',
    'TASA_EF_CIRCUITO': 'Efectividad del circuito', 'ORDENES_PREV_TRAFO_CANASTA': 'Órdenes del trafo con este alcance',
    'TASA_EF_TRAFO_CANASTA': 'Efectividad del trafo con este alcance',
    'TASA_AGRESIVO_TRAFO': 'Agresividad en el transformador', 'TASA_IMPOSIB_TRAFO': 'Imposibilidad en el transformador',
    'TASA_PAGO_VISITA_TRAFO': 'Pago en la visita en el transformador',
    'PROB_PAGO_SIN_INTERVENCION': 'Propensión de pago sin intervención',
    'PROB_PAGO_CON_INTERVENCION': 'Propensión de pago con intervención',
    # Electrohuila
    'LOG_FACT': 'Facturas vencidas', 'MESES_DESDE_ULT_FALLA': 'Meses desde la última falla',
    'FALLAS_ULT3': 'Fallas en las últimas 3 órdenes', 'ubicacion': 'Ubicación (U/R)', 'estrato': 'Estrato',
    'clase_servicio': 'Clase de servicio', 'CAUSAL_ANTERIOR': 'Causal de la orden anterior',
    'BRIGADA_ANTERIOR': 'Brigada de la orden anterior', 'INSTALACION_PREVIA': 'Instalación conocida (pin/gabinete/poste)',
    'N_NIC_CAN': 'Órdenes del NIC con esa brigada', 'EF_NIC_CAN': 'Efectivas del NIC con esa brigada',
    'PREV_CANDADO': 'Fallas previas por candado/reja', 'PREV_OPOSICION': 'Fallas previas por oposición',
    'PREV_SINMOTIVO': 'Visitas previas sin motivo escrito', 'PREV_SINACCESO': 'Fallas previas sin acceso',
    'PREV_DIFICIL': 'Fallas previas por difícil gestión', 'PREV_CERRADO': 'Fallas previas por predio cerrado',
    'PREV_ORDPUB': 'Fallas previas por orden público', 'PREV_PROTEGIDO': 'Fallas previas por usuario protegido',
    'MESES_DESDE_CANDADO': 'Meses desde el último candado', 'MESES_DESDE_OPOSICION': 'Meses desde la última oposición',
}
PESOS = {'deuda_act', 'DEUDA_POR_FACTURA', 'DELTA_DEUDA', 'LOG_DEUDA'}
LOGS = {'LOG_DEUDA', 'LOG_FACT'}


def unidad(var: str) -> str:
    if var in PESOS:
        return 'pesos'
    if var.startswith(('TASA_', 'PROB_')):
        return 'pct'
    if var == 'SIN_ORDEN_90D':
        return 'sino'
    return 'num'


def entrenar_o_cargar(ruta: Path, features: list[str], entrenar) -> CatBoostClassifier:
    """La copia del backtest tarda minutos: se guarda y se reusa mientras tenga las mismas variables."""
    m = CatBoostClassifier()
    if ruta.exists():
        m.load_model(str(ruta))
        if list(m.feature_names_) == features:
            return m
    m = entrenar()
    m.save_model(str(ruta))
    return m


def conexion(carpeta: Path):
    load_dotenv(CARPETAS['aire'] / '.env')  # los dos proyectos usan la conexión de la matriz de Aire
    load_dotenv(carpeta / '.env')
    return create_engine(os.environ['SCR_DATABASE_URL'])


def cargar_aire(mes: str) -> Backtest:
    carpeta = CARPETAS['aire']
    meta = json.load(open(carpeta / 'modelos/Metadata_Modelo_Alcance.json', encoding='utf-8'))
    # Sin las 4 del técnico: en el mes de prueba no se sabe quién va a ir, y usar al que fue es fuga.
    # CANASTA sí entra: el alcance se decide al despachar y es justo lo que la matriz compara.
    features = [f for f in meta['features'] if 'TECNICO' not in f]
    categoricas = [c for c in meta['categoricas'] if c in features]
    df = pd.read_parquet(carpeta / 'datos/df_universo_alcance.parquet')
    df['nic'] = df['nic'].astype(str)
    X = df[features].copy()
    for c in categoricas:
        X[c] = X[c].astype(str)
    es_tr = (df['PERIODO'] < mes).values

    def entrenar() -> CatBoostClassifier:
        m = CatBoostClassifier(iterations=meta['iteraciones'], verbose=200, thread_count=-1, **meta['params'])
        return m.fit(Pool(X[es_tr], df.loc[es_tr, 'EFECTIVA'], cat_features=categoricas))

    modelo = entrenar_o_cargar(carpeta / f'modelos/backtest_hasta_antes_de_{mes}.cbm', features, entrenar)
    es_te = (df['PERIODO'] == mes).values
    df['p'] = np.nan
    df.loc[es_te, 'p'] = modelo.predict_proba(X[es_te])[:, 1]

    comun = pd.DataFrame({
        'nic': df['nic'], 'fecha': df['fecha_cierre'], 'municipio': df['municipio'], 'zona': df['zona'],
        'y': df['EFECTIVA'].astype(int), 'previas': df['ORDENES_PREVIAS'], 'ef_previas': df['EFECTIVAS_PREVIAS'],
        'tasa_prev': df['TASA_EF_HIST'], 'facturas': df['cant_factura_act'], 'deuda': df['deuda_act'],
        'brigada': df['CANASTA'], 'p': df['p'],
        # Fallido = no efectiva: la causa dice si fue Fallida o Perdida (las perdidas no se cobran).
        'causa': np.where(df['estado_norm'] == 'EFECTIVA', None,
                          df['estado_norm'].str.capitalize() + ' · ' + df['subaccion_homologada'].fillna('—'))})
    # zona y municipio son a la vez columnas comunes y variables del modelo: van una sola vez.
    todo = pd.concat([comun, df[[f for f in features if f not in comun.columns]]], axis=1)

    # Historial completo de los NICs del mes: todas sus órdenes, también reconexiones y revisiones.
    cache = carpeta / f'datos/historial_nics_{mes}.parquet'
    te = todo[es_te]
    if cache.exists():
        h = pd.read_parquet(cache)
    else:
        with conexion(carpeta).connect() as c:
            h = pd.read_sql(text("""
                SELECT orden, nic, fecha_cierre, descripcion_de_tipo_os, brigada_homologada, estado_norm,
                       subaccion_homologada, av_resultado, deuda_act, cant_factura_act
                FROM dbanalitica.historico_mo
                WHERE nic = ANY(:nics) AND estado_osf IS DISTINCT FROM 'Anulada'"""),
                c, params={'nics': te['nic'].unique().tolist()})
        h.to_parquet(cache, index=False)
    h['nic'] = h['nic'].astype(str)
    est = h['estado_norm'].str.upper()
    hist = pd.DataFrame({
        'nic': h['nic'], 'fecha': pd.to_datetime(h['fecha_cierre']), 'efectiva': est == 'EFECTIVA',
        # La causa lleva el tipo de orden: aquí hay reconexiones, no solo suspensiones.
        'causa': h['descripcion_de_tipo_os'].fillna('—') + ' · ' + np.where(
            est == 'EFECTIVA', h['subaccion_homologada'].fillna('—'),
            est.str.capitalize().fillna('Sin estado') + ' · ' + h['subaccion_homologada'].fillna('—')),
        'brigada': h['brigada_homologada'], 'facturas': h['cant_factura_act'], 'deuda': h['deuda_act']})
    # «Resultado anterior» viene como código (ON201): se le pega la causa que más se registra con él.
    desc = (h.dropna(subset=['av_resultado', 'subaccion_homologada'])
             .assign(av=lambda x: x['av_resultado'].str.upper().str.strip())
             .groupby('av')['subaccion_homologada'].agg(lambda s: s.value_counts().index[0]))
    return Backtest(
        titulo='AIRE SCR', universo=f"suspensiones SCR ({', '.join(sorted(df.loc[es_te, 'tipo_os'].astype(str).unique()))})",
        corte=str(df.loc[es_tr, 'fecha_cierre'].max().date()), tr=todo[es_tr], te=te,
        importancia=pd.Series(modelo.get_feature_importance(), index=features), categoricas=set(categoricas),
        hist=hist, descripciones={'RESULTADO_ANTERIOR': {k: f'{k} · {v}' for k, v in desc.items()}})


def cargar_electrohuila(mes: str) -> Backtest:
    carpeta = CARPETAS['electrohuila']
    sys.path.insert(0, str(carpeta))
    import comun as C  # noqa: PLC0415 — el comun.py de Electrohuila, no el de Aire
    from entrenar_final import P, pesos  # noqa: PLC0415 — la misma receta del modelo de producción

    # Datos de hoy de la base, los mismos que ve la corrida diaria (no los .pkl del 18-nov).
    d = C.variables(C.preparar(C.leer_campo(conexion(carpeta))))
    ent = d[d['CANASTA'].notna()].reset_index(drop=True)
    X = C.matriz_x(ent)
    ci = [C.FEATURES.index(c) for c in C.CATEGORICAS]
    previo = str(pd.Period(mes, 'M') - 1)
    es_tr = (ent['periodo'] < mes).values

    def entrenar() -> CatBoostClassifier:
        # Igual que entrenar_final.py: árboles por validación en el último mes antes del corte.
        a, v = (ent['periodo'] < previo).values, (ent['periodo'] == previo).values
        m0 = CatBoostClassifier(iterations=1500, od_type='Iter', od_wait=80, **P).fit(
            Pool(X[a], ent.loc[a, 'y'], cat_features=ci, weight=pesos(ent[a], previo)),
            eval_set=Pool(X[v], ent.loc[v, 'y'], cat_features=ci))
        arboles = max(100, int(m0.get_best_iteration() * 1.1))
        return CatBoostClassifier(iterations=arboles, **P).fit(
            Pool(X[es_tr], ent.loc[es_tr, 'y'], cat_features=ci, weight=pesos(ent[es_tr], previo)))

    modelo = entrenar_o_cargar(carpeta / f'modelos/backtest_hasta_antes_de_{mes}.cbm', C.FEATURES, entrenar)
    es_te = (ent['periodo'] == mes).values
    p = np.full(len(ent), np.nan)
    p[es_te] = modelo.predict_proba(Pool(X[es_te], cat_features=ci))[:, 1]
    comun = pd.DataFrame({
        'nic': ent['nic'].astype(str), 'fecha': ent['fecha_accion'], 'municipio': ent['nombre_muni'],
        'zona': ent['nombre_zona'], 'y': ent['y'], 'previas': ent['ORDENES_PREVIAS'],
        'ef_previas': ent['EFECTIVAS_PREVIAS'], 'tasa_prev': ent['TASA_EF_HIST'], 'facturas': ent['facturas'],
        'deuda': ent['deuda'], 'brigada': ent['CANASTA'],
        'causa': np.where(ent['y'] == 1, None, ent['causal_no_efectiva'].fillna('Sin causal')), 'p': p})
    # Las de la canasta (N_NIC_CAN...) salen de matriz_x: dependen de la brigada de la orden.
    todo = pd.concat([comun, X.drop(columns=[c for c in X.columns if c in comun.columns])], axis=1)
    te = todo[es_te]
    h = d[d['nic'].isin(set(te['nic']))]
    hist = pd.DataFrame({'nic': h['nic'].astype(str), 'fecha': h['fecha_accion'], 'efectiva': h['y'] == 1,
                         'causa': h['causal_no_efectiva'], 'brigada': h['tipo_brigada'],
                         'facturas': h['facturas'], 'deuda': h['deuda']})
    return Backtest(
        titulo='ELECTROHUILA SCR', universo='suspensiones de campo', corte=str(ent.loc[es_tr, 'fecha_accion'].max().date()),
        tr=todo[es_tr], te=te, importancia=pd.Series(modelo.get_feature_importance(), index=C.FEATURES),
        categoricas=set(C.CATEGORICAS), hist=hist)


CARGADORES = {('aire', 'scr'): cargar_aire, ('electrohuila', 'scr'): cargar_electrohuila}

Banda = tuple[float, float, bool, bool]  # desde, hasta, incluye desde, incluye hasta


def bandas_numericas(entreno: pd.Series) -> list[Banda]:
    """Quintiles del histórico. Un valor que se repite en varios cortes (el 0 de «fallidas previas»
    ocupa el 60 %) se vuelve una banda propia: si no, los cortes repetidos se funden y quedan 2
    bandas que no dicen nada. Con 6 valores distintos o menos, cada valor es su banda."""
    v = entreno.dropna()
    if v.nunique() <= 6:
        return [(x, x, True, True) for x in sorted(v.unique())]
    bordes, veces = np.unique(np.quantile(v, [0, .2, .4, .6, .8, 1]), return_counts=True)
    puntual = dict(zip(bordes, veces >= 2))
    entero = bool((v % 1 == 0).all())
    bandas: list[Banda] = []
    for k, x in enumerate(bordes):
        if puntual[x]:
            bandas.append((x, x, True, True))
        if k + 1 < len(bordes):
            banda = (x, bordes[k + 1], k == 0 and not puntual[x], not puntual[bordes[k + 1]])
            # Entre dos enteros consecutivos excluidos no cabe nada: (0, 1) en un conteo.
            if not (entero and banda[1] - banda[0] <= 1 and not banda[2] and not banda[3]):
                bandas.append(banda)
    return bandas


def asignar_numerica(x: pd.Series, bandas: list[Banda]) -> pd.Series:
    # Lo que se salga del rango del histórico cae en la banda del extremo: el mes de prueba puede
    # traer valores que el histórico no vio. Los nulos quedan en -1 («sin dato»).
    xc = x.clip(bandas[0][0], bandas[-1][1])
    out = np.full(len(x), -1)
    for i, (a, b, ia, ib) in enumerate(bandas):
        m = (((xc > a) | (ia & (xc == a))) & ((xc < b) | (ib & (xc == b)))).values
        out[(out == -1) & m] = i
    return pd.Series(out, index=x.index)


def fmt(x: float, unid: str) -> str:
    """Número en formato es-CO: punto de miles, coma decimal."""
    miles = lambda n, d: f'{n:,.{d}f}'.replace(',', '#').replace('.', ',').replace('#', '.')  # noqa: E731
    if unid == 'pesos':
        return '$' + miles(x, 0)
    if unid == 'pct':
        return miles(x * 100, 1) + ' %'
    if unid == 'sino':
        return 'Sí' if x else 'No'
    return miles(x, 0) if float(x).is_integer() else miles(x, 2)


def mostrar(var: str, x: float) -> str:
    return fmt(round(float(np.expm1(x))) if var in LOGS else x, unidad(var))


def etiqueta(banda: Banda, var: str, entero: bool) -> str:
    a, b, ia, ib = banda
    if a == b:
        return mostrar(var, a)
    if entero:
        a, b = (a if ia else a + 1), (b if ib else b - 1)
        return mostrar(var, a) if a == b else f'{mostrar(var, a)} – {mostrar(var, b)}'
    return f"{'' if ia else '> '}{mostrar(var, a)} – {'' if ib else '< '}{mostrar(var, b)}"


def texto(x, vacio: str | None = None) -> str | None:
    return vacio if x is None or pd.isna(x) else str(x)


def entero_o_none(x) -> int | None:
    return None if pd.isna(x) else int(round(float(x)))


def armar_datos(bt: Backtest) -> dict:
    tr, te = bt.tr, bt.te.sort_values(['fecha', 'nic']).reset_index(drop=True)
    te['nivel'] = np.select([te['previas'] == 0, te['previas'] < POCO_HISTORIAL], ['sin', 'poco'], 'con')
    con_hist = te['nivel'] != 'sin'
    top = bt.importancia.sort_values(ascending=False).head(TOP)

    vars_d, posiciones = [], {}
    for var, peso in top.items():
        cat = var in bt.categoricas
        desc = bt.descripciones.get(var, {})
        if cat:
            cats = tr[var].astype(str).value_counts().index[:8].tolist()
            etiquetas = [desc.get(c, c) for c in cats] + ['(otros)']
            def banda(s: pd.Series, cats=cats) -> pd.Series:
                s = s.astype(str)
                return pd.Series(np.where(s.isin(cats), s.map({c: i for i, c in enumerate(cats)}), len(cats)),
                                 index=s.index).astype(int)
        else:
            bandas = bandas_numericas(tr[var])
            entero = bool((tr[var].dropna() % 1 == 0).all())
            etiquetas = [etiqueta(b, var, entero) for b in bandas]
            banda = lambda s, bs=bandas: asignar_numerica(s, bs)  # noqa: E731
        btr, bte = banda(tr[var]), banda(te[var])
        filas, pos = [], {}
        for i in list(range(len(etiquetas))) + [-1]:
            mt, me = btr == i, bte == i
            if not (mt.any() or me.any()):  # «(otros)» o «sin dato» vacíos no se muestran
                continue
            mh = me & con_hist
            pos[i] = len(filas)
            filas.append({'k': 'sin dato' if i == -1 else etiquetas[i],
                          'h_ef': int(tr.loc[mt, 'y'].sum()), 'h_n': int(mt.sum()),
                          'o_ef': int(te.loc[me, 'y'].sum()), 'o_n': int(me.sum()),
                          'o_p': round(float(te.loc[mh, 'p'].mean()), 4) if mh.any() else None})
        te[f'_b_{var}'] = bte.values
        posiciones[var] = pos
        vars_d.append({'var': var, 'nombre': NOMBRES.get(var, var), 'imp': round(float(peso), 2),
                       'cat': cat, 'desc': desc, 'bands': filas})

    def valor(v: dict, x) -> str:
        if pd.isna(x):
            return '—'
        return v['desc'].get(str(x), str(x)) if v['cat'] else mostrar(v['var'], x)

    rows = []
    for r in te.to_dict('records'):
        sin = r['nivel'] == 'sin'
        dijo = r['p'] >= .5
        rows.append([
            r['nic'], pd.Timestamp(r['fecha']).strftime('%Y-%m-%d'), texto(r['municipio'], 'SD'), texto(r['zona'], 'SD'),
            None if sin else round(float(r['p']) * 100, 1), 'EFECTIVA' if r['y'] == 1 else 'FALLIDA', texto(r['causa']),
            int(r['ef_previas']), int(r['previas'] - r['ef_previas']),
            None if sin or pd.isna(r['tasa_prev']) else int(round(r['tasa_prev'] * 100)),
            entero_o_none(r['facturas']), entero_o_none(r['deuda']), texto(r['brigada'], '—'),
            None if sin else ('OK' if dijo == (r['y'] == 1) else 'FP' if dijo else 'FN'),
            [[valor(v, r[v['var']]), posiciones[v['var']][r[f"_b_{v['var']}"]]] for v in vars_d],
            int(r['previas'])])

    hist_d: dict[str, list] = {}
    for h in bt.hist.sort_values(['nic', 'fecha']).to_dict('records'):
        hist_d.setdefault(h['nic'], []).append([
            pd.Timestamp(h['fecha']).strftime('%Y-%m-%d'), bool(h['efectiva']), texto(h['causa']),
            texto(h['brigada'], '—'), entero_o_none(h['facturas']), entero_o_none(h['deuda'])])

    h, poco = te[con_hist], te[te['nivel'] == 'poco']
    kpi = {
        'desde': str(pd.Timestamp(te['fecha'].min()).date()), 'hasta': str(pd.Timestamp(te['fecha'].max()).date()),
        'corte': bt.corte, 'universo': bt.universo,
        'n': len(h), 'nics': int(h['nic'].nunique()), 'sin_hist': int((~con_hist).sum()),
        'ef': int(h['y'].sum()), 'fa': int((h['y'] == 0).sum()),
        'real': round(float(h['y'].mean()), 4), 'modelo': round(float(h['p'].mean()), 4),
        'auc': round(float(roc_auc_score(h['y'], h['p'])), 3), 'h_n': len(tr), 'h_ef': int(tr['y'].sum()),
        'lh': {'n': len(poco), 'modelo': round(float(poco['p'].mean()), 4) if len(poco) else None,
               'real': round(float(poco['y'].mean()), 4) if len(poco) else None},
    }
    return {'kpi': kpi, 'vars': [{k: v[k] for k in ('nombre', 'imp', 'bands')} for v in vars_d],
            'rows': rows, 'hist': hist_d}


def main() -> None:
    mes = sys.argv[1] if len(sys.argv) > 1 else '2026-10'
    # Un solo HTML con todos los proyectos: el selector de arriba cambia de uno a otro sin salir de
    # la página. Un proyecto sin órdenes ese mes se deja fuera y se avisa.
    todos: dict[str, dict] = {}
    for (proyecto, actividad), cargar in CARGADORES.items():
        bt = cargar(mes)
        if bt.te.empty:
            print(f'{proyecto}/{actividad}: sin órdenes de {mes}, queda fuera del informe.')
            continue
        todos[f'{proyecto}/{actividad}'] = {'titulo': bt.titulo, **armar_datos(bt)}
        del bt  # el de Aire pesa varios GB en memoria: se suelta antes de cargar el siguiente
    if not todos:
        raise SystemExit(f'Ningún proyecto tiene órdenes de {mes}: elige otro mes.')

    anio, m = map(int, mes.split('-'))
    previo = MESES[m - 2]  # con m=1 da el índice -1, diciembre: el mes anterior a enero
    textos = {'__MES_ISO__': mes, '__MES_MIN__': MESES[m - 1], '__MES_ABR__': MESES[m - 1][:3].capitalize() + '.',
              '__MES__': f'{MESES[m - 1].capitalize()} {anio}', '__PREV_ABR__': previo[:3] + '.', '__PREV__': previo}
    html = Path(__file__).with_name('plantilla_informe.html').read_text(encoding='utf-8')
    for k, v in textos.items():
        html = html.replace(k, v)
    html = html.replace('/*DATOS*/', 'const TODOS=' + json.dumps(todos, ensure_ascii=False, separators=(',', ':')) + ';')
    salida = Path(__file__).with_name('salidas') / f'informe_backtest_{mes}.html'
    salida.parent.mkdir(exist_ok=True)
    salida.write_text(html, encoding='utf-8')
    print(json.dumps({'archivo': str(salida), 'mb': round(salida.stat().st_size / 1e6, 1),
                      **{k: {c: v['kpi'][c] for c in ('n', 'sin_hist', 'auc', 'modelo', 'real')} for k, v in todos.items()}},
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
