-- 165 · Tipo de escenario como columna: `escenario` o `vista` (fase 2, E19).
--
-- POR QUÉ. `analysis.escenario` guarda dos cosas: los escenarios de siempre (el workspace
-- versionado de la 032) y, desde la tarea 15, las vistas guardadas. Hasta aquí las distinguía
-- una marca en un campo de texto libre, `descripcion = 'datamaps:vista'` (MARCA_VISTA_BD en
-- web/lib/queries.ts y MARCA_VISTA en web/lib/core/vistas.ts), que la app filtraba con
-- `descripcion IS DISTINCT FROM …`. Con la columna, el tipo es un dato con su CHECK y la
-- app filtra y escribe por `tipo`; la marca deja de hacer falta.
--
-- BACKFILL. Las filas con la marca pasan a `vista`; el resto se queda en el defecto,
-- `escenario`. La marca NO se borra de `descripcion`: la app de antes de E19 sigue leyéndola
-- hasta que se despliegue la nueva (esta migración va ANTES que la app), y así no pierde sus
-- vistas en ese intervalo. Una vista que la app de antes guarde en ese intervalo entra como
-- `escenario`: repetir el UPDATE de abajo tras desplegar la app nueva la reclasifica.
--
-- `ADD COLUMN … DEFAULT` constante no reescribe la tabla (PG ≥ 11); el CHECK sí la recorre
-- para validarse, y el ALTER toma ACCESS EXCLUSIVE el tiempo de ese recorrido (la tabla es
-- pequeña: decenas de filas).
--
-- PERMISOS. `app_web` tiene INSERT, UPDATE y DELETE de tabla en todo `analysis` (148, § 2),
-- sin permisos por columna en `escenario`: la columna nueva queda cubierta y no hace falta
-- ningún GRANT.
--
-- No lee datos de la ingesta: pasa sobre el baseline vacío (db/baseline/README.md).

ALTER TABLE analysis.escenario
    ADD COLUMN tipo text NOT NULL DEFAULT 'escenario',
    ADD CONSTRAINT escenario_tipo_check CHECK (tipo IN ('escenario', 'vista'));

COMMENT ON COLUMN analysis.escenario.tipo IS
    'Qué guarda la fila (165): escenario (workspace versionado, el defecto) o vista (vista '
    'guardada). Sustituye a la marca descripcion = ''datamaps:vista''.';

UPDATE analysis.escenario SET tipo = 'vista' WHERE descripcion = 'datamaps:vista';

-- Las listas de la app piden siempre un tipo entre las filas vivas (como ix_escenario_active).
CREATE INDEX ix_escenario_tipo ON analysis.escenario (tipo) WHERE deleted_at IS NULL;
