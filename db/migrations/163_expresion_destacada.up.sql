-- 163 · Expresiones destacadas como dato, para cualquier indicador (fase 1, I3).
--
-- POR QUÉ. Los atajos del selector («PIB», «PIB PPA per cápita», «Densidad», «% 65 años o
-- más»…) son nueve entradas escritas en la app (web/lib/core/presetsIndicador.ts) y solo
-- existen para `pib` y `poblacion`. Dar atajos a otro indicador (la RNB per cápita Atlas,
-- el % de migrantes) exigía tocar código. Aquí pasan a ser una tabla del catálogo, y el
-- orden en que una ficha pública enseña los indicadores (web/lib/seo/destacados.ts,
-- `INDICADORES_PREFERIDOS`) pasa a ser una columna de `indicador`.
--
-- QUÉ ES UNA DESTACADA. Un punto concreto del espacio de expresiones de un indicador, con
-- nombre propio: (indicador, dimensiones) + rótulo, ayuda y orden entre las del mismo
-- indicador. El `id` es global (no por indicador) porque la app busca atajos por id
-- (inspectorFields.ts, vistasDefecto.ts) y los conserva en vistas guardadas: los nueve de
-- hoy mantienen el suyo.
--
-- DUEÑO. `ingest/catalogs/expresiones_destacadas.csv`, que carga `destacadas-load` (upsert y
-- borrado de lo que falte), como `traducciones_en.csv` con la 159. La migración no siembra
-- filas: crea la estructura, y bootstrap.sh (paso 5) las carga del CSV. Así el CSV es la
-- única copia, y añadir un atajo es una línea del CSV, no una migración. El inglés de
-- `rotulo` y `ayuda` va en meta.traduccion (ámbito `expresion_destacada`).
--
-- `orden_destacado` sí se siembra aquí: son tres valores que sustituyen a una lista de la
-- app, sin catálogo propio. NULL = el indicador no tiene preferencia (va por recencia).
--
-- No lee datos de la ingesta: pasa sobre el baseline vacío (db/baseline/README.md).

-- ── 1. La tabla ──────────────────────────────────────────────────────────────────────
CREATE TABLE indicadores.expresion_destacada (
    id           text PRIMARY KEY,
    indicador    text NOT NULL
                 REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE ON DELETE CASCADE,
    dimensiones  jsonb NOT NULL,
    rotulo       text NOT NULL,
    ayuda        text,
    orden        smallint NOT NULL,
    -- Una expresión, un atajo. DEFERRABLE para que `destacadas-load` pueda intercambiar
    -- las expresiones de dos ids en una sola carga (la comprobación espera al COMMIT).
    CONSTRAINT expresion_destacada_expresion_key UNIQUE (indicador, dimensiones)
        DEFERRABLE INITIALLY IMMEDIATE,
    -- El id viaja en URLs y en vistas guardadas: minúsculas, dígitos y `_`.
    CONSTRAINT expresion_destacada_id_check CHECK (id ~ '^[a-z0-9_]+$'),
    -- Un punto concreto: objeto no vacío, cada eje con un valor de texto (sin `null`, que en
    -- una expresión significa «eje ausente» y aquí no describe ningún punto).
    CONSTRAINT expresion_destacada_dimensiones_check
        CHECK (jsonb_typeof(dimensiones) = 'object' AND dimensiones <> '{}'::jsonb
               AND NOT jsonb_path_exists(dimensiones, '$.* ? (@.type() != "string")')),
    CONSTRAINT expresion_destacada_rotulo_check CHECK (btrim(rotulo) <> ''),
    CONSTRAINT expresion_destacada_ayuda_check CHECK (ayuda IS NULL OR btrim(ayuda) <> ''),
    CONSTRAINT expresion_destacada_orden_check CHECK (orden > 0)
);

COMMENT ON TABLE indicadores.expresion_destacada IS
    'Expresiones destacadas (atajos) de cada indicador (163). Dueño: '
    'ingest/catalogs/expresiones_destacadas.csv (destacadas-load). Inglés en meta.traduccion, '
    'ámbito expresion_destacada.';
COMMENT ON COLUMN indicadores.expresion_destacada.id IS
    'Id global del atajo: la app lo busca por id y lo guarda en vistas (163).';
COMMENT ON COLUMN indicadores.expresion_destacada.dimensiones IS
    'La expresión completa (eje → valor), validada contra dimension_valor (163).';
COMMENT ON COLUMN indicadores.expresion_destacada.orden IS
    'Orden entre las destacadas del mismo indicador (163); a igualdad, por id.';

-- ── 2. Vocabulario ───────────────────────────────────────────────────────────────────
-- Lo que un CHECK no puede mirar, como en la 097 y la 161.
CREATE FUNCTION indicadores.validar_expresion_destacada() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    PERFORM indicadores.validar_expresion(NEW.dimensiones,
                                          'la expresion destacada ' || NEW.id);
    RETURN NEW;
END $fn$;

CREATE TRIGGER trg_expresion_destacada_dimensiones
    BEFORE INSERT OR UPDATE OF dimensiones ON indicadores.expresion_destacada
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_expresion_destacada();

-- ── 3. Orden de los indicadores destacados ───────────────────────────────────────────
ALTER TABLE indicadores.indicador
    ADD COLUMN orden_destacado smallint,
    ADD CONSTRAINT indicador_orden_destacado_check CHECK (orden_destacado > 0),
    ADD CONSTRAINT indicador_orden_destacado_key UNIQUE (orden_destacado);

COMMENT ON COLUMN indicadores.indicador.orden_destacado IS
    'Posición del indicador entre los que una ficha pública enseña primero (163). '
    'NULL = sin preferencia: va detrás, por recencia.';

-- Los preferidos de web/lib/seo/destacados.ts, en su orden. `paro` estaba en la lista y no
-- es un indicador: no tiene fila (la app ya lo saltaba).
UPDATE indicadores.indicador AS i
   SET orden_destacado = s.orden
  FROM (VALUES
    ('poblacion', 1),
    ('pib', 2),
    ('ipc', 3)
  ) AS s (codigo, orden)
 WHERE i.codigo = s.codigo;

-- ── 4. Permisos de la web (148) ──────────────────────────────────────────────────────
-- Las DEFAULT PRIVILEGES de la 148 valen solo si migra el mismo rol: mejor explícito.
-- La web solo lee la tabla; `orden_destacado` entra en el SELECT que ya tiene `indicador`.
GRANT SELECT ON indicadores.expresion_destacada TO app_web;
