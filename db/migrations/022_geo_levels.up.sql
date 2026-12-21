-- Niveles territoriales como DATO, no como literal hardcodeado en el frontend.
-- Hace explícito el orden de la jerarquía (ccaa → provincia → municipio) y enlaza
-- cada nivel con su `entities.entity_type`. El frontend lo lee por `/api/hierarchy`
-- junto con las aristas `belongs_to` del grafo (mig. 008), de modo que drill, frontera
-- y agregación dejan de codificar la escalera a mano.
CREATE TABLE geo.nivel (
    key         text     PRIMARY KEY,        -- clave usada por el frontend (Nivel)
    depth       smallint NOT NULL UNIQUE,    -- 0 = nivel más agregado
    entity_type text     NOT NULL,           -- entities.entity_type de este nivel
    label_sing  text     NOT NULL,
    label_plur  text     NOT NULL
);

COMMENT ON TABLE geo.nivel IS
    'Catálogo ordenado de niveles territoriales. depth crece hacia el detalle.';

INSERT INTO geo.nivel (key, depth, entity_type, label_sing, label_plur) VALUES
    ('ccaa',      0, 'ca',        'Comunidad autónoma', 'Comunidades autónomas'),
    ('provincia', 1, 'provincia', 'Provincia',          'Provincias'),
    ('municipio', 2, 'municipio', 'Municipio',          'Municipios');
