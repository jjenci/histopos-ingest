-- Datos electorales: elecciones, partidos, candidaturas y resultados.
-- Diseño:
--   * `partido` es la entidad canónica (PSOE, PP, VOX, SUMAR, ERC, …).
--   * `candidatura` es cómo se presenta un partido (o coalición) en una
--     elección dada y un ámbito dado (todo el país, una CCAA, una provincia).
--     Esto absorbe variantes locales y coaliciones.
--   * Resultados están separados por nivel (provincia / municipio) para
--     evitar JOINs costosos en consultas frecuentes.

CREATE TABLE elections.eleccion (
    id              text         PRIMARY KEY,           -- slug: 'generales-2023-07-23'
    tipo            text         NOT NULL,              -- 'generales' | 'autonomicas' | 'europeas' | 'municipales'
    fecha           date         NOT NULL,
    denominacion    text         NOT NULL,              -- 'Generales 23J 2023'
    creado_en       timestamptz  NOT NULL DEFAULT now()
);

CREATE TABLE elections.partido (
    id          serial      PRIMARY KEY,
    sigla       text        NOT NULL UNIQUE,            -- 'PSOE', 'PP', 'SUMAR', …
    nombre      text        NOT NULL,                   -- 'Partido Socialista Obrero Español'
    color_hex   char(7)     NOT NULL DEFAULT '#888888', -- '#E30613'
    creado_en   timestamptz NOT NULL DEFAULT now()
);

-- Una candidatura representa cómo se presenta un partido en un ámbito concreto
-- (p. ej. SUMAR se presenta como "SUMAR" en Madrid, como "SUMAR-IU-PODEM" en Valencia, etc.).
CREATE TABLE elections.candidatura (
    id              serial      PRIMARY KEY,
    eleccion_id     text        NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    partido_id      integer     NOT NULL REFERENCES elections.partido(id),
    -- Ámbito: 'nacional' | 'provincia' (con ambito_ref_id = provincia_id) | 'ca' | …
    ambito_tipo     text        NOT NULL DEFAULT 'nacional',
    ambito_ref_id   integer,                            -- nullable si ámbito_tipo = 'nacional'
    sigla_local     text        NOT NULL,               -- la sigla con la que aparece en boletín
    UNIQUE (eleccion_id, partido_id, ambito_tipo, ambito_ref_id)
);

CREATE TABLE elections.resultado_provincia (
    eleccion_id     text        NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    provincia_id    smallint    NOT NULL REFERENCES geo.provincia(id),
    candidatura_id  integer     NOT NULL REFERENCES elections.candidatura(id) ON DELETE CASCADE,
    votos           integer     NOT NULL CHECK (votos >= 0),
    escanos         smallint    NOT NULL DEFAULT 0 CHECK (escanos >= 0),
    PRIMARY KEY (eleccion_id, provincia_id, candidatura_id)
);

CREATE TABLE elections.resultado_municipio (
    eleccion_id     text        NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    municipio_id    integer     NOT NULL REFERENCES geo.municipio(id),
    candidatura_id  integer     NOT NULL REFERENCES elections.candidatura(id) ON DELETE CASCADE,
    votos           integer     NOT NULL CHECK (votos >= 0),
    PRIMARY KEY (eleccion_id, municipio_id, candidatura_id)
);

-- Censo y participación: una fila por ámbito (provincia o municipio).
CREATE TABLE elections.censo_participacion (
    eleccion_id     text        NOT NULL REFERENCES elections.eleccion(id) ON DELETE CASCADE,
    ambito_tipo     text        NOT NULL,                -- 'provincia' | 'municipio'
    ambito_ref_id   integer     NOT NULL,
    censo           integer     NOT NULL CHECK (censo >= 0),
    votantes        integer     NOT NULL CHECK (votantes >= 0),
    votos_validos   integer     NOT NULL CHECK (votos_validos >= 0),
    votos_blancos   integer     NOT NULL DEFAULT 0 CHECK (votos_blancos >= 0),
    votos_nulos     integer     NOT NULL DEFAULT 0 CHECK (votos_nulos >= 0),
    PRIMARY KEY (eleccion_id, ambito_tipo, ambito_ref_id)
);

COMMENT ON TABLE elections.candidatura IS
    'Cómo se presenta un partido en una elección y ámbito; absorbe coaliciones y variantes locales.';
