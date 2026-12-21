-- Semilla mínima de partidos con colores oficiales / convencionales.
-- El ingest puede añadir más; ON CONFLICT lo deja idempotente.

INSERT INTO elections.partido (sigla, nombre, color_hex) VALUES
    ('PSOE',      'Partido Socialista Obrero Español',          '#E30613'),
    ('PP',        'Partido Popular',                            '#1F8FE2'),
    ('VOX',       'VOX',                                        '#5AC035'),
    ('SUMAR',     'Sumar',                                      '#D6376B'),
    ('ERC',       'Esquerra Republicana de Catalunya',          '#F5C518'),
    ('JUNTS',     'Junts per Catalunya',                        '#3D9F8D'),
    ('EH-BILDU',  'Euskal Herria Bildu',                        '#A3C72A'),
    ('EAJ-PNV',   'Eusko Alderdi Jeltzalea — Partido Nacionalista Vasco', '#4D8C40'),
    ('BNG',       'Bloque Nacionalista Galego',                 '#7FB2D9'),
    ('CCa',       'Coalición Canaria',                          '#FFD700'),
    ('UPN',       'Unión del Pueblo Navarro',                   '#005AA7'),
    ('CUP',       'Candidatura d''Unitat Popular',              '#FFEC1A'),
    ('PACMA',     'Partido Animalista contra el Maltrato Animal','#A4D34A'),
    ('OTROS',     'Otros / sin clasificar',                     '#888888')
ON CONFLICT (sigla) DO UPDATE
SET nombre = EXCLUDED.nombre,
    color_hex = EXCLUDED.color_hex;
