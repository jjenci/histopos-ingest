-- Clasificación ideológica "del sistema" persistida en BD (canónica y temporal).
--
-- Se clasifica por FAMILIA de partido (clave normalizada: PSOE, IU, ERC…), NO por
-- fila de elections.partido, porque el catálogo histórico no está consolidado
-- (P.S.O.E., PSOE-PROGR., IU-LV…). Por eso no se usa el grafo entities/relationships
-- (relaciona filas partido, no familias). El frontend casa las familias con las
-- siglas reales vía normalizeSigla. valid_from/valid_to permiten que el espectro
-- de una familia cambie con el tiempo.

CREATE TABLE elections.bloque (
    id        text     PRIMARY KEY,
    label     text     NOT NULL,
    color_hex char(7)  NOT NULL,
    orden     smallint NOT NULL
);

CREATE TABLE elections.espectro (
    familia    text NOT NULL,
    bloque_id  text NOT NULL REFERENCES elections.bloque(id),
    valid_from date NOT NULL DEFAULT '1900-01-01',
    valid_to   date,
    PRIMARY KEY (familia, valid_from),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE INDEX ix_espectro_bloque ON elections.espectro (bloque_id);
CREATE INDEX ix_espectro_vig    ON elections.espectro (valid_from, valid_to);

-- Bloques (3 buckets). Decisión opinable, refinable; el usuario puede crear su
-- propia clasificación en el frontend.
INSERT INTO elections.bloque (id, label, color_hex, orden) VALUES
    ('izquierda', 'Izquierda', '#e11d48', 1),
    ('centro',    'Centro',    '#f59e0b', 2),
    ('derecha',   'Derecha',   '#2563eb', 3);

-- Semilla (equivalente a la constante del frontend lib/clasificacion/sistema.ts).
INSERT INTO elections.espectro (familia, bloque_id) VALUES
    ('PSOE','izquierda'),('SUMAR','izquierda'),('PODEMOS','izquierda'),('IU','izquierda'),
    ('ECP','izquierda'),('ENMAREA','izquierda'),('ERC','izquierda'),('BNG','izquierda'),
    ('BILDU','izquierda'),('CUP','izquierda'),('COMPROMIS','izquierda'),('MASPAIS','izquierda'),
    ('CHA','izquierda'),('EQUO','izquierda'),('EA','izquierda'),
    ('CS','centro'),('UPYD','centro'),('PNV','centro'),('CIU','centro'),('CC','centro'),
    ('PRC','centro'),('PA','centro'),('CDS','centro'),
    ('PP','derecha'),('VOX','derecha'),('UPN','derecha'),('NA+','derecha'),
    ('FAC','derecha'),('PAR','derecha');
