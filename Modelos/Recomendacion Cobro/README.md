# Matriz de recomendación de cobro (Aire)

Para cada cuenta, el % de que **pague si se la visita**, con un CatBoost propio sobre
`dbanalitica.historico_aire_cobros` y la balanza. Mismo diseño que la matriz de alcance de SCR, con una
diferencia: en cobro no hay alcance que elegir. El `plan` haría ese papel, pero el 94 % de las cuentas
nunca cambia de plan, así que el modelo solo aprendería qué cliente paga más, no qué plan lo hace pagar.
El plan entra como variable y la matriz da un solo %.

## Archivos

| Archivo | Qué hace |
|---|---|
| `comun.py` | Objetivo, panel, lista de variables y entrenamiento. |
| `variables_cobro.py` | Arma las 45 variables. Vino del servicio de propensión el 2026-11-30, cuando su v3 lo borró; ahora es de la matriz. Cambiarlo obliga a reentrenar. |
| `1_extraer.py` | Baja gestiones y balanza a `datos/` (solo lectura, ~22 min). Los `.pkl` llevan cuentas: no van a git. |
| `2_entrenar_y_probar.py` | Entrena hasta septiembre de 2026 y prueba con octubre → `salidas/backtest_202610.json` (~15 min). |
| `entrenar_final.py` | Modelo de producción con todos los meses cerrados → `modelos/` (~20 min). **Mensual, a mano.** |
| `correr_matriz.py` | **Diario**: el % de hoy de cada cuenta → `matriz_alcance` (`aire/cobros`). ~28 min, casi todo bajando la balanza. |
| `test_comun.py`, `test_correr_matriz.py` | Pruebas (`-m pytest -q`). |

Todo corre con el entorno y el `.env` de la matriz de Aire SCR:

```bash
cd "Modelos/Recomendacion Cobro"
../"Recomendacion Alcance"/.venv/Scripts/python.exe 1_extraer.py && rm datos/panel.pkl   # mensual
../"Recomendacion Alcance"/.venv/Scripts/python.exe entrenar_final.py                    # mensual
../"Recomendacion Alcance"/.venv/Scripts/python.exe correr_matriz.py                     # diario
```

**Pendiente:** el cron en el servidor, igual que las otras matrices. Allá también hace falta el `.env`.
No depende del servicio de propensión.

## La corrida diaria

- **Universo:** toda cuenta con alguna gestión de cobro (233.741 el 2026-11-27). Una cuenta que nunca
  se gestionó no tiene plan ni historia de visitas, y el modelo nunca vio un caso así.
- **El % supone que la visita es hoy.** A la cuenta sin visita en el mes se le estiman los datos de la
  campaña con las reglas que usaba el servicio (plan de la última visita, facturas y deuda del mes
  anterior), en `panel_hoy`.
- **Excluidas:** las que ya pagaron este mes, igual que en el entrenamiento, y las que no tienen
  balanza. Quedan en la tabla sin % y con `motivo_exclusion`. El 27 de noviembre de 2026 fueron
  101.990 las que ya habían pagado: a fin de mes son muchas.
- **Columnas:** `pct_recomendado` (el %), `pronostico`, ubicación de la última gestión,
  `ordenes_previas` (visitas previas), `resultado_ultima_orden`, y en `pct_por_alcance` el plan, la
  deuda y las facturas del mes anterior. Las columnas de alcance de SCR quedan vacías.

## El objetivo

**Pagó el día de la primera visita del mes o después.** `resultado_cobranza` dice si cobró en el mes, pero
eso incluye pagos de antes de la visita: en octubre de 2026 fueron el 16 % de las que cobraron, y con
ellos el modelo aprendía que una visita de fin de mes «cobra» porque encuentra cuentas que ya pagaron.
Esas filas quedan fuera, igual que «Sin facturacion». Noviembre no entra: el mes no ha cerrado.

No se verificó si la `fecha_pago` de la balanza es el primer o el último pago del mes. Si es el último,
quedan dentro algunos pagos de antes de la visita.

## Resultado en meses que el modelo no vio

Cada mes se mide con un modelo entrenado solo con los meses anteriores (`2_entrenar_y_probar.py AAAAMM`).

| Mes | Cuentas | Pagó desde la visita | AUC | Acierto a 50 % | Dijo vs. real |
|---|---|---|---|---|---|
| Septiembre 2026 | 58.002 | 45,8 % | 0,902 | 82,1 % | 45,8 % vs 45,8 % |
| Octubre 2026 | 55.894 | 45,1 % | 0,915 | 83,4 % | 43,5 % vs 45,1 % |

Por plan, los dos meses dan el mismo orden: Persuasivo 0,88–0,89, Multifamiliar 0,84–0,86 y
Personalizada 0,77–0,81, el más difícil. Está calibrada: en septiembre, donde dice 94 % pagó el 95 %;
en octubre, donde dice 95 % pagó el 97 % y en la mitad de la tabla se queda unos 3 puntos corta.

Contra el antiguo modelo de cobro del servicio de propensión (CatBoost «con intervención», retirado en
su v3) ganó los dos meses: AUC 0,902 contra 0,829 en septiembre y 0,915 contra 0,860 en octubre. Contra
la propensión de cobros que reemplazó a ese modelo (el LightGBM del proyecto de Propensión de Pagos)
no se ha medido.

**El % depende del día de la visita.** `DIA_VISITA` es la variable que más pesa: la gente paga más cerca
de su fecha habitual de pago (`DIAS_A_PAGO_HABITUAL` es la segunda). No es la fuga de antes: el modelo
acierta en cada tramo del mes (días 1–5: dijo 52 %, fue 55 %; días 15–20: dijo 28 %, fue 27 %).

**Las probabilidades de propensión no entran como variable.** Se probó el 2026-11-27, con el objetivo
anterior: AUC 0,915 con ellas y 0,913 sin ellas, con el triple de árboles. Además, aquel modelo se
entrenó con meses de 2026 hasta junio-agosto, así que para esos meses sus probabilidades acertaban de más.

El modelo de producción (2026-11-27) se entrenó con 570.438 cuentas-mes de enero a octubre de 2026:
546 árboles, AUC de validación 0,915 en octubre.

## Dónde queda

- `dbanalitica.matriz_alcance`, filas `aire/cobros`.
- La vista `dbanalitica.aire_recomendacion_cobro` (`Backend/migraciones/006_…sql`), con nombres de
  cobro: `probabilidad_pago`, `pronostico`, `plan`, `visitas_previas`… Sus seis primeras columnas son las
  de la vista original. `imposibilidad_tecnica` y `causal_no_efectiva` salen de SCR, así que son nulas
  para las cuentas que no están ahí.
- `GET/POST /api/v1/matriz-alcance?proyecto=aire&actividad=cobros` del backend: devuelve el % en
  `pct_recomendado`.

Antes del 2026-11-27 esas filas tuvieron, una sola vez, la predicción de noviembre del proyecto de
Propensión de Pagos (LightGBM) copiada de sus CSV: así era el primer diseño, antes de decidir que la
matriz de cobro fuera como la de SCR.
