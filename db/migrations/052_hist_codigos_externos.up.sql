-- Codigos externos de las entidades historicas: el puente hacia los datos que ya tenemos.
--
-- POR QUE. La carga de OpenHistoricalMap (migracion 051) trae 1.633 entidades politicas
-- identificadas SOLO por su QID de Wikidata: OHM no publica codigos ISO —medido: de los
-- tags de identificacion, 3.551 relaciones traen `wikidata` y ninguna trae ISO—. Pero los
-- datos que ya estan en la base hablan otro idioma: `indicadores.observacion.codigo_ine`
-- guarda ISO 3166-1 alpha-3 cuando el nivel es `pais`, y es por ahi por donde el Maddison
-- Project mete `CSK`, `SUN` y `YUG` —Checoslovaquia, la URSS y Yugoslavia— que hoy se
-- DESCARTAN en la ingesta por no tener ninguna geometria a la que unirse.
--
-- Sin esta tabla, las lindes historicas y las series historicas viven en la misma base sin
-- poder mirarse: unas identificadas por QID, otras por ISO-3.
--
-- POR QUE UNA TABLA Y NO UNA COLUMNA. Porque una entidad historica tiene VARIOS codigos en
-- varios sistemas, y algunos con vigencia propia: Yugoslavia es `YUG` en ISO 3166-1 y
-- `YUCS` en ISO 3166-3 (el estandar de paises que ya no existen), y el alpha-2 `CS` se
-- REUTILIZO despues para Serbia y Montenegro. Un codigo, por tanto, no identifica: es una
-- afirmacion fechada de que tal sistema llamo asi a tal entidad durante tal periodo. Con
-- una columna `iso_a3` eso seria irrepresentable, y la reutilizacion de `CS` produciria
-- exactamente el error que este modelo existe para evitar.
--
-- El `scheme` es abierto a proposito (wikidata, iso_3166_1_alpha3, iso_3166_1_alpha2,
-- iso_3166_3, cow, gleditsch_ward, ohm_relation...): cada corpus historico usa el suyo.

CREATE TABLE hist.entity_code (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id      uuid NOT NULL REFERENCES public.entities(id) ON DELETE CASCADE,
    scheme         text NOT NULL,
    code           text NOT NULL CHECK (btrim(code) <> ''),
    is_primary     boolean NOT NULL DEFAULT false,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'unknown',
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id),
    CONSTRAINT entity_code_scheme_check CHECK (scheme ~ '^[a-z][a-z0-9_]*$')
);

-- Buscar «quien es ESP» y «que codigos tiene esta entidad» son las dos direcciones, y las
-- dos son camino caliente: una la usa la ingesta al resolver una serie, la otra la ficha.
CREATE INDEX ix_entity_code_lookup ON hist.entity_code (scheme, code);
CREATE INDEX ix_entity_code_entity ON hist.entity_code (entity_id);
CREATE INDEX ix_entity_code_possible ON hist.entity_code USING gist (possible);

-- NO hay UNIQUE (scheme, code): seria un error. `CS` en ISO 3166-1 alpha-2 designo a
-- Checoslovaquia y despues a Serbia y Montenegro; `hist.entity_code` tiene que poder
-- decirlo, y quien resuelva un codigo debe hacerlo CON UNA FECHA. Tampoco hay UNIQUE
-- (entity_id, scheme): una entidad puede tener dos codigos del mismo sistema si las
-- fuentes discrepan, y eso se resuelve por interpretacion, no por constraint.

COMMENT ON TABLE hist.entity_code IS
'Codigos externos de una entidad historica, fechados y con fuente. Es el puente entre el modelo historico (QID de Wikidata) y los datos que ya existen (ISO-3 en indicadores.observacion, ISO-2 en world.country).';
COMMENT ON COLUMN hist.entity_code.scheme IS
'Sistema de codificacion. Abierto: wikidata | iso_3166_1_alpha3 | iso_3166_1_alpha2 | iso_3166_3 | ohm_relation | cow | gleditsch_ward.';
COMMENT ON COLUMN hist.entity_code.possible IS
'Vigencia del CODIGO, no de la entidad: un pais puede cambiar de codigo sin dejar de existir, y un codigo puede reasignarse a otra entidad.';

-- Vista de resolucion: la interpretacion por defecto, para no repetir el join en la app.
CREATE VIEW hist.v_entity_code AS
SELECT c.*, a.evidence_kind, a.confidence, s.title AS fuente
FROM hist.entity_code c
JOIN hist.assertion a ON a.id = c.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;
