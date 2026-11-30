-- La matriz de alcance deja de ser solo de Aire SCR: cada fila dice de qué proyecto y actividad es
-- (aire / electrohuila, scr / cobros), y un mismo NIC puede estar en varios.
--
-- Todo en una transacción: si algo falla, la tabla y la vista quedan como estaban y el servicio
-- desplegado sigue respondiendo.

BEGIN;

-- El default solo marca las filas que ya había, que son todas de Aire SCR. Se quita enseguida para
-- que ninguna corrida pueda escribir sin decir de qué proyecto es.
ALTER TABLE dbanalitica.matriz_alcance
    ADD COLUMN proyecto  text NOT NULL DEFAULT 'aire',
    ADD COLUMN actividad text NOT NULL DEFAULT 'scr';
ALTER TABLE dbanalitica.matriz_alcance
    ALTER COLUMN proyecto  DROP DEFAULT,
    ALTER COLUMN actividad DROP DEFAULT,
    ADD CONSTRAINT matriz_alcance_proyecto_valido  CHECK (proyecto  IN ('aire', 'electrohuila')),
    ADD CONSTRAINT matriz_alcance_actividad_valida CHECK (actividad IN ('scr', 'cobros'));

ALTER TABLE dbanalitica.matriz_alcance
    DROP CONSTRAINT matriz_alcance_pkey,
    ADD PRIMARY KEY (proyecto, actividad, nic);

-- Las reglas de "excluido sin cifras" se miraban en probabilidad_efectividad, que es el % con la
-- Brigada Pesada: una canasta que solo existe en Aire. Pasan a mirarse en pct_recomendado, que
-- tienen todos los proyectos.
ALTER TABLE dbanalitica.matriz_alcance
    DROP CONSTRAINT matriz_alcance_excluido_sin_cifras,
    DROP CONSTRAINT matriz_alcance_recomendado_con_cifras,
    ADD CONSTRAINT matriz_alcance_excluido_sin_cifras
        CHECK (motivo_exclusion IS NULL OR pct_recomendado IS NULL),
    ADD CONSTRAINT matriz_alcance_recomendado_con_cifras
        CHECK (motivo_exclusion IS NOT NULL OR pct_recomendado IS NOT NULL);

COMMENT ON COLUMN dbanalitica.matriz_alcance.probabilidad_efectividad IS
    'Con el alcance de referencia del proyecto (Aire: Brigada Pesada), para comparar NICs entre sí.';

-- La vista de Aire SCR: igual que en 003, pero el cruce ahora pide proyecto y actividad. Sin eso,
-- un NIC de Electrohuila con el mismo número duplicaría la fila de Aire.
-- Esta es la definición vigente: si recomendacion_aire_scr gana columnas, se recrea con este bloque,
-- no con el 003.
CREATE OR REPLACE VIEW dbanalitica.matriz_alcance_completa AS
SELECT
    v.*,
    m.calculado_al,
    m.generado_en,
    m.motivo_exclusion,
    m.barrio,
    m.probabilidad_efectividad,
    m.pronostico,
    m.alcance_recomendado,
    m.pct_recomendado,
    m.segundo_alcance,
    m.pct_segundo,
    m.ventaja_pp,
    m.ventaja_sobre_pesada_pp,
    m.pct_por_alcance,
    m.prob_pago_con_intervencion,
    m.prob_no_pago_con_intervencion,
    m.prob_pago_sin_intervencion,
    m.sin_propension,
    m.deuda_ultima_suspension,
    m.canasta_ultima_orden,
    m.resultado_ultima_orden,
    m.dias_sin_orden,
    m.ordenes_previas
FROM dbanalitica.recomendacion_aire_scr v
LEFT JOIN dbanalitica.matriz_alcance m
       ON m.nic = v.nic::text AND m.proyecto = 'aire' AND m.actividad = 'scr';

COMMIT;
