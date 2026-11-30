-- La matriz de recomendación de cobro de Aire, legible: una fila por cuenta del corte de cobro.
--
-- Antes esta vista salía de recomendacion_aire_scr, es decir, del universo de SCR: tenía 187.595 NICs y
-- dejaba fuera 138.390 cuentas gestionadas en cobro (de las 900.426 del corte de noviembre de 2026,
-- solo 187.594 están en SCR). Ahora el universo es lo que dejó la corrida mensual de
-- Modelos/Recomendacion Cobro/correr_matriz.py en matriz_alcance (aire/cobros).
--
-- Las seis primeras columnas son las de siempre, con el mismo nombre, tipo y orden: CREATE OR REPLACE
-- lo exige, y así se conservan los permisos y no se rompe quien ya la lea. Cambia de dónde salen:
--   cant_facturas_vencidas, deuda_actual  del Control OP del corte, lo que vio el modelo. De SCR
--                                         quedarían vacías para casi 4 de cada 5 cuentas.
--   imposibilidad_tecnica, causal_no_efectiva  siguen saliendo de SCR: no existen en cobro y quedan
--                                         nulas para las cuentas que no están en SCR.

CREATE OR REPLACE VIEW dbanalitica.aire_recomendacion_cobro AS
WITH g AS (
    SELECT DISTINCT ON (h.cuenta, h.fecha_gestion) h.cuenta, h.fecha_gestion, h.gestor
    FROM dbanalitica.historico_aire_cobros h
    WHERE h.cuenta IS NOT NULL AND h.fecha_gestion IS NOT NULL
    ORDER BY h.cuenta, h.fecha_gestion, COALESCE(h.fecha_actualizacion_bd, h.fecha_cargue_bd) DESC, h.id DESC
), ant AS (
    -- El gestor de la penúltima gestión, igual que la versión anterior de la vista.
    SELECT t.cuenta, t.gestor_ant AS gestor_orden_anterior
    FROM (
        SELECT g.cuenta, row_number() OVER w AS rn, lead(g.gestor) OVER w AS gestor_ant
        FROM g
        WINDOW w AS (PARTITION BY g.cuenta ORDER BY g.fecha_gestion DESC)
    ) t
    WHERE t.rn = 1
)
SELECT
    m.nic,
    (m.pct_por_alcance ->> 'facturas_vencidas')::integer   AS cant_facturas_vencidas,
    r.imposibilidad_tecnica,
    a.gestor_orden_anterior,
    r.causal_no_efectiva,
    (m.pct_por_alcance ->> 'deuda_corte')::numeric          AS deuda_actual,

    m.zona,
    m.territorio,
    m.municipio,
    m.barrio,
    m.calculado_al                                          AS fecha_corte,
    m.motivo_exclusion,
    m.pct_recomendado                                       AS probabilidad_pago,
    m.pronostico                                            AS predictor_pago,
    m.alcance_recomendado                                   AS accion_recomendada,
    (m.pct_por_alcance ->> 'prob_bajar_deuda')::numeric     AS probabilidad_bajar_deuda,
    m.pct_por_alcance ->> 'predictor_bajar_deuda'           AS predictor_bajar_deuda,
    (m.pct_por_alcance ->> 'prob_acuerdo')::numeric         AS probabilidad_acuerdo,
    m.pct_por_alcance ->> 'candidato_acuerdo'               AS candidato_acuerdo,
    (m.pct_por_alcance ->> 'nivel_reaccion')::numeric       AS nivel_reaccion,
    m.generado_en
FROM dbanalitica.matriz_alcance m
LEFT JOIN dbanalitica.recomendacion_aire_scr r ON r.nic::text = m.nic
LEFT JOIN ant a ON trim(a.cuenta::text) = m.nic
WHERE m.proyecto = 'aire' AND m.actividad = 'cobros';
