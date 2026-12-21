-- El esquema `hist`: entidades politicas y territorios A LO LARGO DEL TIEMPO.
--
-- POR QUE ESTA MIGRACION. DataMaps ya es temporal en casi todo —la pertenencia
-- (`relationships.valid_from/valid_to`), el nombre y color de un partido
-- (`partido_historia`, por trigger), la ideologia (`espectro`), los escaños
-- (`escanos_circunscripcion`) y por supuesto el dato (`observacion`, que con el Maddison
-- llega al año 1)— MENOS en la geografia. Una ubicacion tiene UNA columna `geom` que la
-- ingesta sobrescribe (`load.py`: `ON CONFLICT ... DO UPDATE SET geom = EXCLUDED.geom`), y
-- `geo.municipio` ni siquiera tiene trigger de auditoria: la frontera anterior no queda en
-- ningun sitio. `world.country_boundary` admite varias geometrias por pais, pero su PK
-- `(country_id, source_id)` dice que la unica dimension de variacion es la FUENTE, nunca
-- el TIEMPO.
--
-- Y eso ya cuesta datos: la ingesta del Maddison DESCARTA `CSK`, `SUN` y `YUG`
-- (Checoslovaquia, URSS, Yugoslavia) porque no tienen frontera en `world.country`, e
-- International IDEA pierde 22 filas de Yugoslavia y Kosovo. No es una funcionalidad
-- nueva: es reparar algo que ya esta roto.
--
-- QUE NO SE TOCA. Nada. `geo.*`, `world.*`, `elections.*` e `indicadores.*` quedan
-- exactamente igual. Este esquema vive al lado y los referencia; no los sustituye.
--
-- LAS TRES DECISIONES QUE SOSTIENEN EL DISEÑO
--
-- 1. LA UNIDAD DE PROCEDENCIA ES LA AFIRMACION, NO EL DATO. Cada fila de hecho lleva
--    `assertion_id NOT NULL`: quien lo dice, con que fuente y con cuanta confianza. Dos
--    fuentes que se contradicen son DOS FILAS, no un conflicto que haya que arbitrar. Para
--    que esto no sea inconsultable, las consultas normales van contra vistas filtradas por
--    INTERPRETACION (un conjunto nombrado y coherente de afirmaciones); solo el analisis
--    de contradicciones baja al detalle. Se descarta a proposito el modelo de tripletas
--    (EAV): es maximamente flexible y practicamente inconsultable —pierde los tipos, los
--    indices y las claves foraneas—.
--
-- 2. LA INCERTIDUMBRE ES UN PAR MINIMO/MAXIMO, IGUAL EN EL TIEMPO QUE EN EL ESPACIO. Una
--    fecha historica no es un punto ni un intervalo: es un intervalo cuyos extremos son a
--    su vez inciertos. De ahi cuatro fechas por hecho y dos rangos derivados: `certain`
--    (el nucleo que ninguna lectura discute) y `possible` (la extension maxima
--    compatible). En el espacio, lo mismo: `geom_core` y `geom_max`. Un solo concepto que
--    aprender, dos dimensiones donde aplicarlo.
--
-- 3. NINGUNA RELACION TERRITORIAL ES EXCLUSIVA. No hay ni un UNIQUE ni un EXCLUDE que
--    impida dos `controls` solapados sobre el mismo territorio. Es DELIBERADO y es el
--    corazon del modelo: es lo que permite representar un territorio reclamado por tres
--    Estados, un control militar que no coincide con la soberania juridica, o un
--    condominio. Que en 1943 tres actores tengan filas solapadas no es una inconsistencia:
--    es el dato. La exclusividad, cuando exista, es una propiedad de una INTERPRETACION y
--    se comprueba por consulta.
--
-- NOTA DE VOCABULARIO. En este proyecto «frontera» YA significa otra cosa —el corte del
-- arbol de niveles de detalle (`componerFrontera`, `FronteraToolbar`,
-- `saved_view kind='frontera'`)—. Aqui el limite politico se llama LINDE, y en el codigo
-- `boundary`. No es purismo: es evitar que dos conceptos distintos compartan palabra.

CREATE EXTENSION IF NOT EXISTS btree_gist;   -- EXCLUDE que combine un id con un rango
CREATE EXTENSION IF NOT EXISTS pg_trgm;      -- busqueda por nombre historico

CREATE SCHEMA IF NOT EXISTS hist;

-- ── 0. Utilidades temporales ──────────────────────────────────────────────────
--
-- `daterange(a, b)` REVIENTA si a > b, y con datos inciertos eso pasa: una entidad de la
-- que se sabe que empezo «en algun momento de 1951» y acabo «en algun momento de 1951»
-- tiene un nucleo seguro VACIO, que es una respuesta legitima —«no hay ningun instante en
-- el que con certeza existiera»— y no un error de carga. Esta funcion la convierte en
-- `empty` en vez de abortar. Es IMMUTABLE para poder usarla en columnas generadas.

CREATE OR REPLACE FUNCTION hist.rango(a date, b date) RETURNS daterange
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE
        WHEN a IS NOT NULL AND b IS NOT NULL AND a > b THEN 'empty'::daterange
        ELSE daterange(a, b, '[)')
    END
$$;
COMMENT ON FUNCTION hist.rango(date, date) IS
'daterange tolerante: devuelve empty en vez de fallar cuando el limite inferior supera al superior. NULL = infinito.';

-- ── 1. Vocabularios ───────────────────────────────────────────────────────────
--
-- En TABLA y no en CHECK, siguiendo lo que ya hace `meta.tipo_relacion`: añadir
-- «condominio» o «protectorado» debe ser un INSERT, no una migracion de esquema. Un
-- dominio historico que se cierra con un CHECK esta mal cerrado.

CREATE TABLE hist.vocab (
    kind          text    NOT NULL,
    key           text    NOT NULL,
    label         text    NOT NULL,
    label_inversa text,
    descripcion   text    NOT NULL DEFAULT '',
    orden         integer NOT NULL DEFAULT 100,
    activo        boolean NOT NULL DEFAULT true,
    PRIMARY KEY (kind, key),
    CONSTRAINT vocab_key_check CHECK (key ~ '^[a-z][a-z0-9_]*$')
);
COMMENT ON TABLE hist.vocab IS 'Vocabularios abiertos: polity_kind, tie_type, event_kind, succession_kind, tenure_role, source_kind.';

-- ── 2. Fuentes, afirmaciones e interpretaciones ───────────────────────────────

CREATE TABLE hist.source (
    entity_id      uuid PRIMARY KEY REFERENCES public.entities(id),
    source_kind    text NOT NULL DEFAULT 'dataset',
    title          text NOT NULL,
    author         text,
    published_year integer,
    url            text,
    license        text NOT NULL,
    attribution    text NOT NULL DEFAULT '',
    raw_source_id  text REFERENCES raw.raw_sources(source_id),
    note           text NOT NULL DEFAULT '',
    creado_en      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT source_license_check CHECK (btrim(license) <> '' AND license !~* 'pendiente|unknown|desconocid')
);
COMMENT ON COLUMN hist.source.raw_source_id IS
'Puente al linaje que ya existe. Cuando la fuente historica es un dataset ingerido, apunta a raw.raw_sources y hereda su licencia y su estado; no se duplica el registro de fuentes.';
COMMENT ON CONSTRAINT source_license_check ON hist.source IS
'Misma puerta de licencia que raw.raw_sources: no se guarda geometria historica sin licencia trazable.';

CREATE TABLE hist.assertion (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id      uuid REFERENCES hist.source(entity_id),
    locator        text,
    evidence_kind  text NOT NULL DEFAULT 'known',
    confidence     text NOT NULL DEFAULT 'probable',
    confidence_num numeric CHECK (confidence_num IS NULL OR confidence_num BETWEEN 0 AND 1),
    asserted_on    date,
    note           text NOT NULL DEFAULT '',
    creado_en      timestamptz NOT NULL DEFAULT now(),
    creado_por     text NOT NULL DEFAULT current_user
);
CREATE INDEX ix_assertion_source ON hist.assertion (source_id);
COMMENT ON COLUMN hist.assertion.source_id IS 'NULL = afirmacion editorial nuestra, no respaldada por una fuente externa. Es una respuesta valida y hay que poder distinguirla.';
COMMENT ON COLUMN hist.assertion.evidence_kind IS
'known | reconstructed | estimated | interpretation | contested. Mismo vocabulario que el eje `Calculo` de web/lib/core/linaje.ts, extendido: un vocabulario, no dos.';
COMMENT ON COLUMN hist.assertion.asserted_on IS 'Cuando lo dice la fuente. Distinto de cuando ocurrio el hecho, y distinto de cuando lo cargamos.';

CREATE TABLE hist.interpretation (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key         text UNIQUE NOT NULL CHECK (key ~ '^[a-z][a-z0-9_]*$'),
    label       text NOT NULL,
    description text NOT NULL DEFAULT '',
    is_default  boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX ux_interpretation_default ON hist.interpretation ((true)) WHERE is_default;
COMMENT ON TABLE hist.interpretation IS
'Un punto de vista coherente: el conjunto de afirmaciones que se aceptan a la vez. Es lo que hace consultable un modelo con contradicciones — las consultas normales van contra la interpretacion por defecto y ven un mundo consistente.';

CREATE TABLE hist.interpretation_assertion (
    interpretation_id uuid NOT NULL REFERENCES hist.interpretation(id) ON DELETE CASCADE,
    assertion_id      uuid NOT NULL REFERENCES hist.assertion(id) ON DELETE CASCADE,
    PRIMARY KEY (interpretation_id, assertion_id)
);
CREATE INDEX ix_interp_assertion_rev ON hist.interpretation_assertion (assertion_id);

-- ── 3. Entidades politicas y personas ─────────────────────────────────────────
--
-- La identidad es un uuid en `public.entities` y NADA MAS. Nombre, lindes, gobernantes y
-- relaciones son hechos fechados SOBRE esa identidad, nunca columnas suyas. Corolario que
-- importa: cambiar de nombre NO crea una entidad nueva, y por eso `hist.entity_name`
-- existe como tabla aparte.

CREATE TABLE hist.polity (
    entity_id      uuid PRIMARY KEY REFERENCES public.entities(id),
    polity_kind    text NOT NULL DEFAULT 'state',
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_polity_possible ON hist.polity USING gist (possible);
CREATE INDEX ix_polity_kind     ON hist.polity (polity_kind);
COMMENT ON TABLE hist.polity IS
'Entidad politica: reino, imperio, republica, dinastia, tribu, confederacion, potencia ocupante... Se unifican «entidad politica» y «agente» a proposito: separarlas obligaria a un UNION en cada consulta de «quien controlaba esto», y toda entidad politica es un agente. Lo que las distingue es polity_kind.';
COMMENT ON COLUMN hist.polity.start_earliest IS 'No pudo empezar antes de. Los cuatro puntos permiten decir «existe desde algun momento entre 718 y 722» sin obligar a elegir un año.';

CREATE TABLE hist.person (
    entity_id      uuid PRIMARY KEY REFERENCES public.entities(id),
    birth_earliest date, birth_latest date,
    death_earliest date, death_latest date,
    precision      text NOT NULL DEFAULT 'year',
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
COMMENT ON TABLE hist.person IS
'Persona. Separada de polity porque tiene atributos propios y participa de otro modo (gobierna, reclama, firma), pero las relaciones apuntan a entities.id para que un pretendiente pueda reclamar un territorio a titulo personal.';

-- ── 4. Nombres ────────────────────────────────────────────────────────────────
--
-- UNA tabla para todo lo que tiene identidad —entidades politicas, personas y
-- territorios—, apoyada en que `public.entities` es la espina dorsal comun. Con esto los
-- tres requisitos salen sin casos especiales: nombres distintos a lo largo del tiempo
-- (intervalos distintos), simultaneos en varios idiomas (mismo intervalo, `lang` distinto)
-- y simultaneos segun la fuente (mismo intervalo e idioma, `assertion_id` distinto).

CREATE TABLE hist.entity_name (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id      uuid NOT NULL REFERENCES public.entities(id) ON DELETE CASCADE,
    name           text NOT NULL CHECK (btrim(name) <> ''),
    lang           text,
    script         text,
    name_kind      text NOT NULL DEFAULT 'common',
    is_primary     boolean NOT NULL DEFAULT false,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest)) STORED,
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_name_entity   ON hist.entity_name (entity_id);
CREATE INDEX ix_name_possible ON hist.entity_name USING gist (possible);
CREATE INDEX ix_name_trgm     ON hist.entity_name USING gin (name gin_trgm_ops);
COMMENT ON COLUMN hist.entity_name.name_kind IS 'official | common | endonym | exonym | historiographic | regnal.';

-- ── 5. Territorios y geometrias fechadas ──────────────────────────────────────
--
-- LA SEPARACION DECISIVA. Un territorio es un referente estable y nombrado —Silesia,
-- Alsacia-Lorena— que existe como objeto de disputa aunque su dibujo cambie o se
-- desconozca. La geometria es COMO lo dibuja una fuente concreta para una epoca concreta.
-- Sin esta separacion, «tres Estados reclaman lo mismo» es irrepresentable: cada uno
-- dibujaria su poligono y nada diria que hablan del mismo sitio.

CREATE TABLE hist.territory (
    entity_id         uuid PRIMARY KEY REFERENCES public.entities(id),
    territory_kind    text NOT NULL DEFAULT 'region',
    is_ad_hoc         boolean NOT NULL DEFAULT false,
    modern_country_id smallint REFERENCES world.country(id),
    note              text NOT NULL DEFAULT ''
);
COMMENT ON COLUMN hist.territory.is_ad_hoc IS
'Territorio sin nombre propio (la zona de ocupacion de un ejercito). Existe para que TODA relacion apunte siempre a un territorio y las consultas tengan una sola forma.';
COMMENT ON COLUMN hist.territory.modern_country_id IS
'Ancla orientativa al pais actual, para navegar. NO es identidad ni continuidad: afirmar que un Estado moderno continua a una entidad historica es una fila de hist.succession con su fuente.';

CREATE TABLE hist.territory_shape (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    territory_id   uuid NOT NULL REFERENCES hist.territory(entity_id) ON DELETE CASCADE,
    geom_core      geometry(MultiPolygon, 4326) NOT NULL,
    geom_max       geometry(MultiPolygon, 4326),
    geom_simple    geometry(MultiPolygon, 4326)
        GENERATED ALWAYS AS (ST_Multi(ST_SimplifyPreserveTopology(geom_core, 0.05))::geometry(MultiPolygon, 4326)) STORED,
    certainty      text NOT NULL DEFAULT 'approximate',
    boundary_kind  text NOT NULL DEFAULT 'linear',
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    src_ref        text,
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_shape_geom      ON hist.territory_shape USING gist (geom_core);
CREATE INDEX ix_shape_possible  ON hist.territory_shape USING gist (possible);
CREATE INDEX ix_shape_territory ON hist.territory_shape (territory_id);
CREATE INDEX ix_shape_geom_time ON hist.territory_shape USING gist (geom_core, possible);
COMMENT ON COLUMN hist.territory_shape.geom_max IS
'Extension maxima compatible con las fuentes. NULL = igual que geom_core (sin duda). La banda de incertidumbre es ST_Difference(geom_max, geom_core) y es lo que el mapa dibuja tramado.';
COMMENT ON COLUMN hist.territory_shape.boundary_kind IS
'linear | frontier_zone. Distingue la linde-linea (moderna) de la linde-franja (marca, desierto, zona tribal). Dibujarlo todo como poligono nitido pierde una distincion historiograficamente real.';
COMMENT ON COLUMN hist.territory_shape.geom_simple IS
'Columna generada, mismo patron que world.country_boundary (migracion 031): simplificar en vivo costaba ~30 s por peticion.';
COMMENT ON INDEX hist.ix_shape_geom_time IS 'Indice combinado espacio-tiempo para la consulta estrella: quien controlaba ESTE punto en TAL fecha.';

-- ── 6. Relaciones territoriales ───────────────────────────────────────────────
--
-- Una sola tabla con `tie_type` en vocabulario, en vez de una tabla por tipo de vinculo.
-- Es lo que hace que «todas las relaciones que existen sobre este territorio en 1450» sea
-- UNA consulta y no doce.
--
-- OBSERVESE LO QUE NO HAY: ni un UNIQUE ni un EXCLUDE que impida dos vinculos solapados.
-- Ver la decision 3 de la cabecera.

CREATE TABLE hist.tie (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id     uuid NOT NULL REFERENCES public.entities(id),
    territory_id   uuid NOT NULL REFERENCES hist.territory(entity_id) ON DELETE CASCADE,
    tie_type       text NOT NULL,
    via_polity_id  uuid REFERENCES public.entities(id),
    exclusive      boolean NOT NULL DEFAULT false,
    start_earliest date, start_latest date,
    end_earliest   date, end_latest   date,
    precision      text NOT NULL DEFAULT 'year',
    certain  daterange GENERATED ALWAYS AS (hist.rango(start_latest,   end_earliest)) STORED,
    possible daterange GENERATED ALWAYS AS (hist.rango(start_earliest, end_latest))   STORED,
    note           text NOT NULL DEFAULT '',
    assertion_id   uuid NOT NULL REFERENCES hist.assertion(id)
);
CREATE INDEX ix_tie_subject   ON hist.tie (subject_id, tie_type);
CREATE INDEX ix_tie_territory ON hist.tie (territory_id, tie_type);
CREATE INDEX ix_tie_possible  ON hist.tie USING gist (possible);
CREATE INDEX ix_tie_terr_time ON hist.tie USING gist (territory_id, possible);
COMMENT ON COLUMN hist.tie.exclusive IS
'Lo AFIRMA la fuente, no lo impone el esquema. Sirve para detectar contradicciones por consulta, no para prohibir la coexistencia.';
COMMENT ON COLUMN hist.tie.via_polity_id IS 'El intermediario en un vasallaje o protectorado: quien administra en nombre de quien.';

-- ── 7. Vistas: el mundo segun la interpretacion por defecto ───────────────────
--
-- Por cada complejidad que se añade al modelo se añade una vista que la esconde para el
-- caso comun. Una consulta normal NO menciona nunca una afirmacion: usa la vista y ve un
-- mundo consistente. Cambiar de punto de vista es cambiar un parametro, no reescribir.

CREATE VIEW hist.v_tie AS
SELECT t.*, a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.tie t
JOIN hist.assertion a ON a.id = t.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

CREATE VIEW hist.v_shape AS
SELECT sh.*, a.evidence_kind, a.confidence, s.title AS fuente, s.license AS licencia
FROM hist.territory_shape sh
JOIN hist.assertion a ON a.id = sh.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

CREATE VIEW hist.v_name AS
SELECT n.*, a.evidence_kind, a.confidence, s.title AS fuente
FROM hist.entity_name n
JOIN hist.assertion a ON a.id = n.assertion_id
JOIN hist.interpretation_assertion ia ON ia.assertion_id = a.id
JOIN hist.interpretation i ON i.id = ia.interpretation_id AND i.is_default
LEFT JOIN hist.source s ON s.entity_id = a.source_id;

-- ── 8. Semillas ───────────────────────────────────────────────────────────────

INSERT INTO hist.interpretation (key, label, description, is_default) VALUES
 ('estandar', 'Vision estandar', 'Las afirmaciones aceptadas por defecto. Es lo que ve una consulta que no pide otra cosa.', true);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('polity_kind','state','Estado','', 10),
 ('polity_kind','kingdom','Reino','', 20),
 ('polity_kind','empire','Imperio','', 30),
 ('polity_kind','republic','Republica','', 40),
 ('polity_kind','principality','Principado','', 50),
 ('polity_kind','duchy','Ducado','', 60),
 ('polity_kind','city_state','Ciudad-Estado','', 70),
 ('polity_kind','caliphate','Califato','', 80),
 ('polity_kind','khanate','Kanato','', 90),
 ('polity_kind','dynasty','Dinastia','Puede ser sujeto de una relacion territorial, por eso es una polity y no una tabla aparte.', 100),
 ('polity_kind','tribe','Tribu','', 110),
 ('polity_kind','confederation','Confederacion','', 120),
 ('polity_kind','league','Liga','', 130),
 ('polity_kind','military_order','Orden militar','', 140),
 ('polity_kind','revolutionary_government','Gobierno revolucionario','', 150),
 ('polity_kind','government_in_exile','Gobierno en el exilio','', 160),
 ('polity_kind','occupying_power','Potencia ocupante','', 170),
 ('polity_kind','colony','Colonia','', 180),
 ('polity_kind','protectorate','Protectorado','', 190),
 ('polity_kind','international_organization','Organizacion internacional','', 200),
 ('polity_kind','unrecognized_state','Estado no reconocido','', 210);

INSERT INTO hist.vocab (kind, key, label, label_inversa, descripcion, orden) VALUES
 ('tie_type','sovereign_of','es soberano de','tiene por soberano a','Soberania juridica. Puede NO coincidir con el control efectivo: esa es justamente la distincion que el modelo existe para representar.', 10),
 ('tie_type','controls','controla','esta controlado por','Control efectivo, de facto.', 20),
 ('tie_type','administers','administra','esta administrado por','Administracion, que puede recaer en un tercero distinto del soberano y del que controla.', 30),
 ('tie_type','occupies','ocupa','esta ocupado por','Ocupacion militar, normalmente temporal y sin soberania.', 40),
 ('tie_type','claims','reclama','es reclamado por','Reclamacion. Varias simultaneas sobre el mismo territorio son normales, no un error.', 50),
 ('tie_type','vassal_of','es vasallo de','tiene por vasallo a','', 60),
 ('tie_type','tributary_to','paga tributo a','recibe tributo de','', 70),
 ('tie_type','protectorate_of','es protectorado de','protege a','', 80),
 ('tie_type','condominium_with','comparte soberania con','comparte soberania con','Soberania compartida. Es representable porque el esquema nunca asumio exclusividad.', 90),
 ('tie_type','disputes','disputa','es disputado por','', 100);

INSERT INTO hist.vocab (kind, key, label, descripcion, orden) VALUES
 ('evidence_kind','known','Dato conocido','Atestiguado directamente por la fuente.', 10),
 ('evidence_kind','reconstructed','Reconstruido','Derivado de otros datos por una regla explicita. Mismo sentido que el rollup de abajo a arriba de la app.', 20),
 ('evidence_kind','estimated','Estimado','', 30),
 ('evidence_kind','interpretation','Interpretacion','Lectura historiografica, no hecho bruto.', 40),
 ('evidence_kind','contested','Controvertido','Las fuentes no coinciden.', 50),
 ('confidence','certain','Cierto','', 10),
 ('confidence','probable','Probable','', 20),
 ('confidence','possible','Posible','', 30),
 ('confidence','doubtful','Dudoso','', 40),
 ('certainty','exact','Exacta','', 10),
 ('certainty','approximate','Aproximada','', 20),
 ('certainty','schematic','Esquematica','', 30),
 ('certainty','unknown','Desconocida','', 40),
 ('precision','day','Dia','', 10),
 ('precision','month','Mes','', 20),
 ('precision','year','Año','', 30),
 ('precision','decade','Decada','', 40),
 ('precision','century','Siglo','', 50),
 ('precision','unknown','Desconocida','', 60);

-- La fuente OHM en el registro que ya existe, para que herede la puerta de licencia y el
-- linaje. CC0: pasa sin discusion. Se catalogo tras descartar CShapes 2.0 —CC BY-NC, y su
-- servidor ni siquiera responde desde este VPS— y GeaCron —propietaria—.
INSERT INTO raw.raw_sources
 (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url,
  access_method, license, attribution_required, update_frequency, raw_format, priority,
  notes, ingestion_status)
VALUES
 ('ohm_openhistoricalmap', 'OpenHistoricalMap', 'territorio', 'lindes historicas', 'pais',
  'OpenHistoricalMap contributors', 'https://www.openhistoricalmap.org',
  'overpass', 'CC0-1.0', false, 'continua', 'json', 2,
  'Lindes politicas historicas con vigencia (start_date/end_date). Se consulta por Overpass: la API REST /api/0.6/* la corta Cloudflare con 403. Hay que urlencodear la consulta o la respuesta viene vacia.',
  'active')
ON CONFLICT (source_id) DO NOTHING;
