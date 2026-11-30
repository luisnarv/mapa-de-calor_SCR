-- La vista de la matriz de cobro de Aire pasa a mostrar el modelo propio de la matriz
-- (Modelos/Recomendacion Cobro/correr_matriz.py, diario): el % de que la cuenta pague si se la visita
-- hoy. La 005 mostraba la predicción del proyecto de Propensión de Pagos, que se copió una sola vez
-- mientras no existía la matriz; sus columnas (acción recomendada, bajar deuda, acuerdo, reacción)
-- eran de ese modelo y se van con él.
--
-- DROP y CREATE porque cambian columnas: CREATE OR REPLACE no puede quitarlas. Nada en la base
-- depende de esta vista (revisado el 2026-11-27). Todo en una transacción: si falla, queda la 005.
--
-- Universo: lo que dejó la última corrida, es decir, toda cuenta con alguna gestión de cobro.
-- Las seis primeras columnas son las de la vista original, con el mismo nombre:
--   cant_facturas_vencidas, deuda_actual   facturas y deuda del mes anterior, de la balanza
--   imposibilidad_tecnica, causal_no_efectiva   de SCR: nulas para las cuentas que no están ahí

BEGIN;

DROP VIEW IF EXISTS dbanalitica.aire_recomendacion_cobro;

CREATE VIEW dbanalitica.aire_recomendacion_cobro AS
WITH g AS (
    SELECT DISTINCT ON (h.cuenta, h.fecha_gestion) h.cuenta, h.fecha_gestion, h.gestor
    FROM dbanalitica.historico_aire_cobros h
    WHERE h.cuenta IS NOT NULL AND h.fecha_gestion IS NOT NULL
    ORDER BY h.cuenta, h.fecha_gestion, COALESCE(h.fecha_actualizacion_bd, h.fecha_cargue_bd) DESC, h.id DESC
), ant AS (
    -- El gestor de la penúltima gestión, igual que la vista original.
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
    (m.pct_por_alcance ->> 'facturas_mes_anterior')::integer AS cant_facturas_vencidas,
    r.imposibilidad_tecnica,
    a.gestor_orden_anterior,
    r.causal_no_efectiva,
    (m.pct_por_alcance ->> 'deuda_mes_anterior')::numeric     AS deuda_actual,

    m.zona,
    m.municipio,
    m.barrio,
    m.pct_por_alcance ->> 'plan'                              AS plan,
    -- El % supone que la visita es este día: el día pesa (la gente paga cerca de su fecha habitual).
    m.calculado_al                                            AS fecha_calculo,
    m.motivo_exclusion,
    m.pct_recomendado                                         AS probabilidad_pago,
    m.pronostico,
    m.ordenes_previas                                         AS visitas_previas,
    m.resultado_ultima_orden                                  AS resultado_ultima_visita,
    m.generado_en
FROM dbanalitica.matriz_alcance m
LEFT JOIN dbanalitica.recomendacion_aire_scr r ON r.nic::text = m.nic
LEFT JOIN ant a ON trim(a.cuenta::text) = m.nic
WHERE m.proyecto = 'aire' AND m.actividad = 'cobros';

COMMIT;
