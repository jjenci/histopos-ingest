-- Indice de procedencia de las elecciones del mundo (119).
--
-- POR QUE. Poliwave (poliwave.com) publica en /about/sources la lista de las fuentes
-- primarias (autoridades electorales, oficinas de estadistica, archivos academicos,
-- ficheros de fronteras) de las 68 jurisdicciones y 5.861 elecciones de su base: 1.552
-- enlaces clasificados en resultados, circunscripciones, fronteras y contrastes. Es el
-- mejor mapa que existe de "donde esta el dato oficial de cada pais". NO se copia
-- ningun dato de Poliwave (web tras Cloudflare, "all rights reserved", el autor sufrio
-- scrapers masivos): se guardan los ENLACES, y los datos se traen de las fuentes
-- primarias que esos enlaces senalan.
--
-- QUE HACE. Una tabla con el indice (una fila por jurisdiccion x enlace), la fuente
-- `poliwave_sources_index` en `raw.raw_sources` para acreditar el indice como tal
-- (redistribuible=false: no es un dato, es una referencia), y los enlaces que SI se
-- han adoptado como fuente propia apuntan a su `raw_sources.source_id`.
-- Lo llena `cli elecciones-fuentes-load` desde ingest/catalogs/elecciones_fuentes_indice.csv.

INSERT INTO raw.raw_sources (
    source_id, name, entity_scope, data_scope, territorial_level, provider,
    official_url, access_method, license, attribution_required,
    update_frequency, raw_format, priority, notes,
    redistribuible, derivable, comercial, copyleft, licencia_clasificacion
) VALUES
    ('poliwave_sources_index', 'Poliwave: indice de fuentes electorales (about/sources)',
     'elecciones', 'enlaces a las fuentes primarias de resultados, circunscripciones y fronteras '
     'de 68 jurisdicciones', 'circunscripcion', 'Poliwave',
     'https://www.poliwave.com/about/sources', 'manual',
     'Todos los derechos reservados; se usa unicamente como indice de procedencia '
     '(enlaces a fuentes primarias), sin copiar datos', true,
     'irregular', 'HTML (lista de enlaces)', 5,
     'No se descarga nada de poliwave.com: la web esta tras un reto de Cloudflare y su robots.txt '
     'restringe los bots masivos. El indice se leyo una vez (2026-06, copia de Wayback) y vive en '
     'ingest/catalogs/elecciones_fuentes_indice.csv. Credito en la app: "Indice de procedencia: Poliwave".',
     false, false, false, false, 'manual')
ON CONFLICT (source_id) DO NOTHING;

CREATE TABLE elections.jurisdiccion_fuente (
    id                   bigserial PRIMARY KEY,
    jurisdiccion_codigo  text NOT NULL,                 -- 'DE-FED', 'PT-GEN', 'FED' (Canada)…
    jurisdiccion_nombre  text NOT NULL,
    n_elecciones         smallint,
    anios                text,                          -- '1949–2025'
    sistema              text,                          -- 'MMP', 'CLOSED_LIST'… (vocabulario del indice)
    categoria            text NOT NULL
                         CHECK (categoria IN ('Results & vote data', 'Constituency / district',
                                              'Boundaries / shapefiles', 'Cross-checks & misc')),
    url                  text NOT NULL CHECK (url ~* '^https?://'),
    dominio              text NOT NULL,
    citado_por           smallint,                      -- elecciones que citan el enlace
    anios_enlace         text,
    etiqueta             text,
    -- Rellena solo para los enlaces adoptados como fuente propia (kerg2, volby.cz…).
    source_id            text REFERENCES raw.raw_sources(source_id),
    indice_source_id     text NOT NULL DEFAULT 'poliwave_sources_index'
                         REFERENCES raw.raw_sources(source_id),
    -- Rellena para las jurisdicciones que modelamos (117).
    jurisdiccion_id      text REFERENCES elections.jurisdiccion(id),
    -- Un mismo enlace puede ser resultado Y contraste de la misma jurisdiccion.
    UNIQUE (jurisdiccion_codigo, categoria, url)
);

CREATE INDEX jurisdiccion_fuente_dominio_idx ON elections.jurisdiccion_fuente (dominio);
CREATE INDEX jurisdiccion_fuente_jurisdiccion_idx ON elections.jurisdiccion_fuente (jurisdiccion_id);

COMMENT ON TABLE elections.jurisdiccion_fuente IS
    'Indice de procedencia: que fuente primaria tiene los resultados, circunscripciones y fronteras de cada '
    'jurisdiccion del mundo. Solo enlaces; los datos se ingieren desde las fuentes, no desde el indice.';
COMMENT ON COLUMN elections.jurisdiccion_fuente.source_id IS
    'raw_sources.source_id si este enlace se adopto como fuente propia; NULL si es solo referencia.';
