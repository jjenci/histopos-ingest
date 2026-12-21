-- El nivel `nacional` lleva su codigo, como cualquier otro nivel (105).
--
-- POR QUE. Desde la 019, una observacion de nivel `nacional` se guardaba con
-- `codigo_ine` NULL, y NULL significaba «Espana» por convenio implicito (la trampa
-- T3 del plan de ubicacion unica). Medido el 2026-10-04: 960.382 filas (BdE y la
-- parte nacional del INE), el 17 % del almacen. Cada consumidor tenia que
-- acordarse de traducir NULL -> 'ES': el rollup de la web lo hacia con un
-- COALESCE, pero la consulta del mapa exige `codigo_ine IS NOT NULL` y por eso
-- NADA nacional llegaba al mapa, la Tabla ni Series a nivel `nacion`.
--
-- QUE HACE.
--   1. Escribe el codigo de la raiz de geo.* (ISO 3166-1 alpha-2, hoy 'ES') en
--      todas las observaciones nacionales. Es el mismo espacio de codigos que el
--      nivel `nacion` de la app (`geo.nacion.codigo_iso`), asi que el dato se
--      empareja con su ubicacion sin traduccion.
--   2. `nivel_esquema`: `nacional` deja de ser una entidad fija y pasa a
--      resolverse por su codigo en `iso_3166_1_alpha2`, como `nacion`. Un segundo
--      pais con datos nacionales seria otra fila de observacion con su codigo, no
--      otro convenio.
--   3. `codigo_ine` pasa a NOT NULL para TODOS los niveles (sustituye a
--      `observacion_check`, que hacia la excepcion de `nacional`).
--   4. Trigger de compatibilidad: un cargador que todavia mande NULL en nacional
--      (codigo de otra rama, una ingesta en vuelo) recibe el codigo de la raiz en
--      vez de fallar. Corre ANTES que `trg_observacion_entidad` (orden alfabetico)
--      para que la entidad se resuelva con el codigo ya puesto, y antes del
--      arbitraje del ON CONFLICT, asi que el upsert casa con la fila existente.
--
-- NO CAMBIA NINGUN VALOR: solo el codigo de las filas nacionales; `entidad_id` ya
-- apuntaba a Espana (082) y sigue igual.

-- La raiz de geo.*: exactamente una nacion viva. Si hubiera cero o varias, NULL ya
-- no significaba nada concreto y es mejor parar que adivinar.
DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM geo.nacion WHERE deleted_at IS NULL;
    IF n <> 1 AND EXISTS (SELECT 1 FROM indicadores.observacion
                           WHERE nivel = 'nacional' AND codigo_ine IS NULL) THEN
        RAISE EXCEPTION 'geo.nacion tiene % filas vivas: no se puede saber que significa nacional/NULL', n;
    END IF;
END $$;

CREATE OR REPLACE FUNCTION indicadores.codigo_raiz() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT trim(codigo_iso) FROM geo.nacion WHERE deleted_at IS NULL ORDER BY id LIMIT 1
$$;
COMMENT ON FUNCTION indicadores.codigo_raiz() IS
    'Codigo ISO-2 de la raiz de geo.* (hoy ES). Solo para traducir el NULL heredado de nivel nacional (105).';

-- ── 1. Los datos ──────────────────────────────────────────────────────────────
-- `entidad_id` no es NULL en ninguna fila nacional, asi que el trigger de entidad
-- (que salta en UPDATE OF codigo_ine) no recalcula nada.
UPDATE indicadores.observacion
   SET codigo_ine = indicadores.codigo_raiz()
 WHERE nivel = 'nacional' AND codigo_ine IS NULL;

-- ── 2. El diccionario nivel -> esquema ────────────────────────────────────────
-- `nacion` (prioridad 10) sigue ganando a `nacional` (90) cuando el explorador
-- busca con que par se abre Espana en el mapa.
UPDATE indicadores.nivel_esquema
   SET esquema = 'iso_3166_1_alpha2',
       entidad_fija_id = NULL,
       nota = 'codigo ISO 3166-1 alpha-2 de la nacion (ES), el mismo que el nivel nacion del mapa; hasta la 105 era NULL'
 WHERE nivel = 'nacional';

-- ── 3. Ningun nivel sin codigo ────────────────────────────────────────────────
ALTER TABLE indicadores.observacion DROP CONSTRAINT IF EXISTS observacion_check;
ALTER TABLE indicadores.observacion ALTER COLUMN codigo_ine SET NOT NULL;

COMMENT ON COLUMN indicadores.observacion.codigo_ine IS
    'Código del territorio: ISO 3166-1 alpha-2 para nacional (ES); INE 2/2/5 díg para ccaa/provincia/municipio; '
    'ISO 3166-1 alpha-3 para nivel pais (join a world.country.iso_a3); WLD para nivel mundo.';

-- ── 4. Compatibilidad con cargadores que aun mandan NULL ─────────────────────
CREATE OR REPLACE FUNCTION indicadores.observacion_codigo_legado()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.codigo_ine IS NULL AND NEW.nivel = 'nacional' THEN
        NEW.codigo_ine := indicadores.codigo_raiz();
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_observacion_codigo_legado ON indicadores.observacion;
CREATE TRIGGER trg_observacion_codigo_legado
    BEFORE INSERT OR UPDATE OF nivel, codigo_ine ON indicadores.observacion
    FOR EACH ROW EXECUTE FUNCTION indicadores.observacion_codigo_legado();
