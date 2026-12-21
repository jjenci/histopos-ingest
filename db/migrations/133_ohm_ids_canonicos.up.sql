-- Los identificadores de OpenHistoricalMap en una sola grafia (133; era la 111 de la
-- rama sin publicar feat/ohm-ids-canonicos, renumerada al entrar en feat/ohm-sync).
--
-- ORDEN DE DESPLIEGUE — LEER ANTES DE APLICAR. La web antigua (la que lee `hist.polity.note`)
-- busca las polities por su nota (`p.note = 'OHM/' || codigo`, `replace(note, 'OHM/',
-- '')` en web/lib/queries.ts). Esta migracion reescribe esas notas: aplicada con esa web
-- desplegada, el mapa historico y las fichas dejan de encontrar las 1.632 entidades.
-- Primero se despliega la web (que funciona antes y despues de la 133) y despues se
-- aplica esto, y a continuacion la 134 y `datamaps-ingest hist-ohm-sync`.
--
-- PRECONDICION DE `migrate up` (2026-10-11): la BD de dev esta en la 123 y origin/main
-- tiene ficheros hasta la 131; `migrate up` aplica 124..134 en orden. Ninguna de esas
-- migraciones depende de esta ni esta de ellas.
--
-- POR QUE. Una relacion de OHM se escribia de cuatro formas: `OHM/Q123` y `OHM/ohm:4567`
-- en `hist.polity.note` / `hist.territory.note`, `ohm:relation/4567` en
-- `hist.territory_shape.src_ref`, y `('ohm_relation','4567')` en `hist.entity_code` y
-- `geo.entidad_codigo`. La web tenia que adivinar cual tocaba en cada sitio, y lo que
-- usaba como clave (la nota) era justo lo que no es identidad. Medido en dev
-- (2026-10-05): 1.218 notas `OHM/QN` y 414 `OHM/ohm:N` en polity y en territory, 3.745
-- `src_ref` `ohm:relation/N`, cero vistas o funciones que dependan de ese texto.
--
-- LA CONVENCION. La identidad vive SOLO en las tablas de codigos, como par
-- (esquema, codigo) = ('wikidata','Q123') u ('ohm_relation','4567'), numero pelado.
-- Donde se escribe como texto va `<esquema>:<codigo>`: nota `wikidata:Q123` /
-- `ohm_relation:4567`, src_ref `ohm_relation:4567`. La nota pasa a ser procedencia:
-- nada la busca.
--
-- QUE HACE.
--   1. Reescribe notas y src_ref a la grafia nueva, por patron (reejecutar no hace nada).
--   2. Rellena los codigos que falten en hist.entity_code y geo.entidad_codigo a partir
--      de las notas. Hoy no inserta nada (medido: 0 y 0); esta para una BD cargada por la
--      carga inicial antigua sin `load_ohm_codes.py`.
--   3. Documenta la convencion en los COMMENT de las columnas.
--   4. `geo.entidad_por_referencia(ref, fecha)`: resuelve `entidad:id:N` y
--      `[entidad:]<esquema>:<codigo>`. Las grafias viejas NO se aceptan en SQL; la web y
--      los cargadores las traducen antes.
--   5. `indicadores.resolver_entidad` acepta ademas `entidad:id:N` en cualquier nivel
--      (`pais` incluido: es el ID que la web da a las 1.422 entidades historicas sin
--      ISO-3). Misma firma: el trigger `trg_observacion_entidad` no cambia. Solo esa forma
--      entra por la puerta nueva; un codigo con dos puntos de otro nivel no cambia de
--      significado (hoy ningun codigo_ine los lleva).
--
-- LA EXCEPCION CONOCIDA. La polity 5634d7c1-94fb-479c-9040-1e18f41f8733 (nota
-- `OHM/none exists`, entidad 282701) la creo el cargador tomando como QID un tag
-- `wikidata=none exists` y funde cuatro relaciones sin relacion entre si. No se toca:
-- separarla es otra migracion. El cargador ya valida el QID y no puede repetirlo.
-- `scripts/verify_ohm_ids.sql` la lista como unica excepcion.
--
-- COSTE. `hist.territory_shape.geom_simple` es una columna generada STORED
-- (`ST_SimplifyPreserveTopology(geom_core, 0.05)`) y Postgres la recalcula en CUALQUIER
-- UPDATE de la fila, aunque solo cambie `src_ref`. Medido en dev: ~48 s para las 3.745
-- lindes, sobre una tabla de 1,47 GB. Solo bloquea filas (los lectores siguen). Despues
-- conviene `VACUUM (ANALYZE) hist.territory_shape`, que no puede ir aqui porque la
-- migracion corre dentro de una transaccion. No hay triggers en estas tres tablas.
--
-- Sobre una BD vacia no hace nada mas que crear la funcion y los comentarios.

-- ── 1. Grafia unica ───────────────────────────────────────────────────────────

UPDATE hist.polity    SET note = 'wikidata:'     || substr(note, 5) WHERE note ~ '^OHM/Q[0-9]+$';
UPDATE hist.polity    SET note = 'ohm_relation:' || substr(note, 9) WHERE note ~ '^OHM/ohm:[0-9]+$';
UPDATE hist.territory SET note = 'wikidata:'     || substr(note, 5) WHERE note ~ '^OHM/Q[0-9]+$';
UPDATE hist.territory SET note = 'ohm_relation:' || substr(note, 9) WHERE note ~ '^OHM/ohm:[0-9]+$';
UPDATE hist.territory_shape
   SET src_ref = 'ohm_relation:' || substr(src_ref, 14)
 WHERE src_ref ~ '^ohm:relation/[0-9]+$';

-- ── 2. Codigos que falten ─────────────────────────────────────────────────────
-- Mismas columnas que escribe scripts/load_ohm_codes.py (wikidata primario, afirmacion
-- de OHM), para que un relleno de aqui y una carga de alli no se dupliquen. Sin la
-- afirmacion de OHM no hay nada que rellenar.

INSERT INTO hist.entity_code (entity_id, scheme, code, is_primary, assertion_id)
SELECT p.entity_id, x.esquema, x.codigo, x.esquema = 'wikidata', a.id
  FROM hist.polity p
  CROSS JOIN LATERAL (SELECT split_part(p.note, ':', 1) AS esquema,
                             split_part(p.note, ':', 2) AS codigo) x
  CROSS JOIN LATERAL (SELECT a.id
                        FROM hist.assertion a
                        JOIN hist.source s ON s.entity_id = a.source_id
                       WHERE s.raw_source_id = 'ohm_openhistoricalmap'
                       ORDER BY a.creado_en LIMIT 1) a
 WHERE p.note ~ '^(wikidata:Q[0-9]+|ohm_relation:[0-9]+)$'
   AND NOT EXISTS (SELECT 1 FROM hist.entity_code ec
                    WHERE ec.entity_id = p.entity_id
                      AND ec.scheme = x.esquema AND ec.code = x.codigo);

-- La entidad del modelo unico de cada polity es la que lleva su codigo `hist_polity`
-- (081). Sin conflicto de destino: cubre la PK y la exclusion por vigencia.
INSERT INTO geo.entidad_codigo (entidad_id, esquema, codigo, primario, vigencia)
SELECT hp.entidad_id, ec.scheme, ec.code, false, '(,)'::daterange
  FROM hist.entity_code ec
  JOIN hist.polity p ON p.entity_id = ec.entity_id
  JOIN geo.entidad_codigo hp ON hp.esquema = 'hist_polity' AND hp.codigo = p.entity_id::text
 WHERE ec.scheme IN ('wikidata', 'ohm_relation')
   AND NOT EXISTS (SELECT 1 FROM geo.entidad_codigo c
                    WHERE c.entidad_id = hp.entidad_id
                      AND c.esquema = ec.scheme AND c.codigo = ec.code)
ON CONFLICT DO NOTHING;

-- ── 3. La convencion, escrita donde se mira ──────────────────────────────────

COMMENT ON COLUMN hist.polity.note IS
'Procedencia en texto libre, NO identidad. Para las entidades de OpenHistoricalMap, la referencia `<esquema>:<codigo>` con la que se cargaron (wikidata:Q123 u ohm_relation:4567, migracion 133). La identidad se busca en hist.entity_code.';
COMMENT ON COLUMN hist.territory.note IS
'Procedencia en texto libre, NO identidad. Para los territorios de OpenHistoricalMap, la misma referencia `<esquema>:<codigo>` que la nota de su polity (migracion 133).';
COMMENT ON COLUMN hist.territory_shape.src_ref IS
'Clave natural de la linde en su fuente, como `<esquema>:<codigo>`: ohm_relation:4567 para OpenHistoricalMap (hasta la 133 era ohm:relation/4567). Es lo que usa hist-ohm-sync para encontrarla.';
COMMENT ON COLUMN hist.entity_code.scheme IS
'Sistema de codificacion. Abierto: wikidata | iso_3166_1_alpha3 | iso_3166_1_alpha2 | iso_3166_3 | ohm_relation | cow | gleditsch_ward | superseded_by (134: el code es el uuid de la polity o territorio que absorbio a esta). El codigo va sin prefijo (wikidata: Q123; ohm_relation: el numero de la relacion, 4567). Como texto, en notas o src_ref, el par se escribe `<scheme>:<code>` (133).';

-- ── 4. Resolver una referencia de texto ──────────────────────────────────────

CREATE OR REPLACE FUNCTION geo.entidad_por_referencia(p_ref text, p_fecha date DEFAULT NULL)
RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT CASE
    WHEN p_ref ~ '^entidad:id:[0-9]{1,15}$'
      THEN (SELECT e.id FROM geo.entidad e WHERE e.id = substr(p_ref, 12)::bigint)
    WHEN p_ref ~ '^(entidad:)?[a-z][a-z0-9_]*:.+$'
      THEN geo.entidad_por_codigo(
             split_part(regexp_replace(p_ref, '^entidad:', ''), ':', 1),
             regexp_replace(regexp_replace(p_ref, '^entidad:', ''), '^[^:]+:', ''),
             p_fecha)
  END
$$;
COMMENT ON FUNCTION geo.entidad_por_referencia(text, date) IS
'Resuelve una referencia de texto a geo.entidad.id: `entidad:id:N`, o `[entidad:]<esquema>:<codigo>` (wikidata:Q142, ohm_relation:4567, hist_polity:<uuid>) via geo.entidad_por_codigo con la fecha dada. Las grafias viejas de OHM (OHM/Q1, ohm:relation/1, Q1) NO se aceptan (133).';

-- ── 5. resolver_entidad acepta `entidad:id:N` ────────────────────────────────

CREATE OR REPLACE FUNCTION indicadores.resolver_entidad(
    p_nivel text, p_codigo text, p_fecha date DEFAULT NULL
) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        CASE WHEN p_codigo ~ '^entidad:id:[0-9]{1,15}$'
             THEN geo.entidad_por_referencia(p_codigo, p_fecha) END,
        (SELECT COALESCE(ne.entidad_fija_id,
                         CASE WHEN p_codigo IS NULL THEN NULL
                              ELSE geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha) END)
           FROM indicadores.nivel_esquema ne
          WHERE ne.nivel = p_nivel))
$$;

ANALYZE hist.polity;
ANALYZE hist.territory;
ANALYZE hist.territory_shape;
