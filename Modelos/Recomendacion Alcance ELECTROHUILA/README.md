# Matriz de recomendación de alcance — ELECTROHUILA (versión sin propensión de pago)

Mismo diseño que la de Air-E (`mapa-de-calor_SCR/Modelos/Recomendacion Alcance`): para cada NIC, el % de que la orden
salga **efectiva** con cada canasta (tipo de brigada) y cuál conviene. CatBoost sobre `dbanalitica.historico_electrohuila`.

| Archivo | Qué hace |
|---|---|
| `comun.py` | Consulta, preparación y variables con corte en el tiempo; **aquí se activa la propensión** (`PROPENSION_COLS`) |
| `1_extraer.py` | Baja el histórico (solo lectura, `SCR_DATABASE_URL`; no se guardan credenciales) |
| `2_entrenar_y_probar.py` | Entrena hasta sep-2026 y prueba con octubre; guarda `datos/Modelo_Alcance_ELECTROHUILA.cbm` |
| `3_excel_octubre.py` | Excel `octubre_2026_matriz_alcance_ELECTROHUILA.xlsx` |
| `../informe_backtest/informe_html.py 2026-10` | Informe HTML del backtest, el mismo archivo que el de Aire (selector de proyecto): copia de la receta de `entrenar_final.py` hasta el mes anterior, con los datos de hoy → `../informe_backtest/salidas/` |
| `entrenar_final.py` | Modelo de producción con TODO el histórico → `modelos/`. Mensual, a mano |
| `correr_matriz.py` | Corrida diaria: % de hoy de cada NIC → `dbanalitica.matriz_alcance` (proyecto `electrohuila`, actividad `scr`) |

## Cómo se adaptó
- **Canastas** = `tipo_brigada`: MOTO, CAMIONETA, DOBLE MOTO. (`alcance_orden` de la orden actual se llena al ejecutar y delata el resultado: no se usa.)
- **Universo**: órdenes de campo (`canal_baja` vacío). Las bajas por web service (100 % «efectivas», sin brigada) quedan fuera.
- **Elegibilidad**: una canasta solo compite si hay ≥300 órdenes históricas con esa ubicación. Hoy DOBLE MOTO solo en zona rural (en urbano casi no existe y el modelo extrapolaba).
- **Variables** (todas del pasado de la orden): historial del NIC, tasas de efectividad suavizadas de municipio, ruta y zona, las mismas por canasta, historial del NIC con cada canasta, deuda, facturas, ubicación, estrato, clase de servicio.

## Resultado en octubre de 2026 (el modelo no lo vio)
- AUC **0,792**; calibración: predijo 71,5 %, real 71,2 %. Acierto a 50 %: ~78 % frente a 71–73 % de decir siempre «efectiva».
- Por nivel (tercios): ALTA 91,3 %, MEDIA 77,9 %, BAJA 48,9 % de efectividad real.
- Recomienda Camioneta 62 %, Moto 27 %, Doble Moto 10 %.

## Propensión de pago (pendiente)
Cuando exista el modelo de ELECTROHUILA: llenar `PROPENSION_COLS` con `PROB_PAGO_SIN_INTERVENCION` y `PROB_PAGO_CON_INTERVENCION`, agregar la restricción
monótona negativa en CatBoost (`monotone_constraints`) y verificar que se cumpla antes de guardar, como hace Air-E. Un NIC sin propensión debe rellenarse con la mediana y marcarse (`SIN_PROPENSION`).

## Limitaciones
1. **Sesgo de asignación**: las brigadas no se asignan al azar; «brigada real ≠ recomendada» no prueba que la recomendación mejore el resultado.
2. **% recomendado optimista**: es el máximo de varias canastas (en octubre 75,8 % frente a 72,7 % real). Para comparar NICs entre sí, usar el nivel o el % de una canasta fija.
3. **Pocas observaciones recientes** de Doble Moto; sin técnico/funcionario (se llena al ejecutar).
4. **Sin exclusiones**: a diferencia de Air-E, no se excluye al NIC que pagó después de su última suspensión (decisión del 2026-11-24: no hay datos de pago de ELECTROHUILA). Se agrega cuando los haya.

## Historial por causal (candado/reja, oposición, etc.) — agregado
El modelo ahora ve cuántas veces cada NIC falló por cada causal (candado/reja, oposición, sin motivo, sin acceso, difícil gestión, predio cerrado, orden público, usuario protegido),
hace cuántos meses fue la última de candado y de oposición, y qué tan seguido pasan esas dos en su ruta y municipio (todo solo del pasado).
Efecto medido en octubre: AUC 0,7923 → 0,7889 (ruido), Brier 0,1574 → 0,1571. La señal ya estaba en la efectividad histórica del NIC y en las fallidas previas.
Verificación en octubre: NICs con candado previo, el modelo dice 45,4 % y real 45,6 %; con oposición previa, 60,8 % y 60,3 %.
Las fallas de octubre por candado/oposición recibieron en promedio 58,6 % del modelo (las efectivas, 78,7 %): las detecta en parte, pero no las anticipa del todo.
Respaldo de la versión anterior de `comun.py`: `datos/comun_v1_respaldo.py`.

## Observaciones previas y tipo de instalación — agregado
`1b_extraer_texto.py` baja `observaciones` y `suspension_en`. El modelo ve, solo de las órdenes ANTERIORES del NIC: cuántas veces el técnico escribió algo de
candado/reja, perro, agresivo/no permite, predio cerrado, pago/acuerdo, sin acceso y orden público (y si pasó en la última orden), y el tipo de instalación conocido
(PI pin, GA gabinete, PO poste, CA caja). `suspension_en` de la orden ACTUAL no se usa: se llena al ejecutar (PI/GA/PO = 97–99 % efectivas, NM = 12 %) y delata el resultado.
Efecto medido: AUC validación sep 0,8041 → 0,8088; AUC octubre 0,7889 → 0,7916 (≈ igual que antes del historial por causal, 0,7923). `INSTALACION_PREVIA` entra entre las 5 variables que más pesan; las marcas de texto pesan poco.
Fallas de octubre por candado/oposición: el modelo les da 59,2 % contra 79,3 % de las efectivas (antes 58,6 % / 78,7 %). 55 % de esas fallas tenían alguna señal previa; el 45 % restante son primeras veces.
Respaldo de la versión anterior: `datos/comun_v2_respaldo.py` (sin texto) y `datos/comun_v1_respaldo.py` (sin causales).

## Calibración (sesgo del %) — probada, NO aplicada
`5_calibrar.py` compara, mes a mes (jul–oct 2026, calibrador solo con meses anteriores): sin calibrar, Platt (1 y 2 meses) e isotónica.
Resultado: sin calibrar es la mejor (error de calibración 0,018 frente a 0,026–0,029; en octubre 0,016 frente a 0,025–0,046). Calibrar empeora.
El modelo actual está bien calibrado por rangos en octubre (85–92 %: dijo 88,6 %, real 88,9 %). El sesgo que se veía (dijo ~89 %, real 74 %) era de la versión anterior (`matriz_confianza`, regresión logística).
Única desviación visible: rango 60–75 % (+6 puntos, ~2,5 errores estándar, 360 órdenes).

## MODO «SOLO NIC» (vigente): cada NIC saca su % de su propio historial
Pedido: el % de cada NIC no debe salir de «NICs parecidos». Se quitaron las tasas de ruta, municipio y zona (y la geografía como variable) y el valor base de la efectividad histórica.
El modelo usa solo: historial del NIC (efectivas/fallidas previas, última orden y causal, fallas por causal, observaciones previas, brigadas con las que le fue bien/mal, instalación conocida, tiempos),
y sus datos actuales (deuda, facturas, ubicación, estrato, clase de servicio). Los NICs con 0 órdenes previas **no tienen %** («sin historial»).
Octubre (NICs con historial, n=1.526): AUC 0,816; el modelo dijo 74,5 %, real 73,5 %. Sobre todas las órdenes (incl. sin historial) el AUC es 0,785 (antes 0,792).
Respaldo de la versión con tasas de grupo: `respaldo_v3_con_grupo/` (código, modelo, Excel y HTML).

## En producción (desde el 2026-11-24)
El servicio `GET/POST /api/v1/matriz-alcance?proyecto=electrohuila&actividad=scr` del backend lee la tabla que deja `correr_matriz.py`.

```bash
cd "Modelos/Recomendacion Alcance ELECTROHUILA"
../"Recomendacion Alcance"/.venv/bin/python entrenar_final.py   # mensual
../"Recomendacion Alcance"/.venv/bin/python correr_matriz.py    # diario, ~1 minuto
```
- Usa el `.venv` y el `.env` (`SCR_DATABASE_URL`) de `Modelos/Recomendacion Alcance`; los scripts 1–5 siguen usando psycopg 3 y la variable de entorno.
- **Universo**: todo NIC con al menos una suspensión de campo (46.641 el 2026-11-24). Todos tienen historial, así que todos reciben %.
- **% de hoy**: a cada NIC se le agrega una orden «siguiente» justo después del último dato y pasa por las mismas `variables()` del entrenamiento.
  Verificado: en 5.586 NICs, el historial de esa orden ficticia coincide exactamente con el de su orden real siguiente.
  Deuda, facturas y ubicación son las de su última orden.
- **Elegibilidad**: la de `3_excel_octubre.py` (≥300 órdenes de esa canasta en la misma ubicación).
- **Ojo**: `historico_electrohuila` no se actualiza desde el **2026-10-14**. Mientras siga así, la matriz da lo mismo cada día (`calculado_al` = 2026-10-14).
- Modelo final (2026-11-24): 83.196 órdenes de ene-2025 a oct-2026, 140 árboles, AUC de validación (sep-2026) 0,81.
