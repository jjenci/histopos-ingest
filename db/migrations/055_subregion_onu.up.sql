-- Nivel superior del mapa mundial: la subregión ONU (M49).
--
-- El mapa de países no tenía nada por encima, así que «Agrupar con su nivel superior»
-- salía apagada: la frontera de detalle (`componerFrontera`) compone sobre un nivel base
-- arbitrario, pero necesita que `parentLevel`/`parentOf` respondan. Esta migración pone
-- las dos puntas: el nivel en el catálogo y la pertenencia país→subregión.
--
-- Por qué M49 y no «continente»: 23 subregiones dan una granularidad que se puede
-- analizar (y es como publican sus agregados la ONU y el Banco Mundial), mientras que
-- 6 continentes son casi un rótulo. `componerFrontera` solo compone UN nivel padre sobre
-- la base, así que hay que elegir uno: se elige el útil.
--
-- El código es el M49 (`char(3)`), NO el nombre: «Western Europe» es texto de una fuente
-- concreta y cambia con ella; 155 es estable. Las columnas `continent`/`region_un`/
-- `subregion` de `world.country` existían vacías desde la 025 y se rellenan aquí.
--
-- El modelo electoral (`geo.*`) NO se toca, igual que en la 054: la pertenencia
-- país→subregión se lee de `world.country`, no de `entities`/`relationships`. Los dos
-- árboles siguen separados; solo el resolver de jerarquía del cliente los ve juntos.

-- ── Catálogo de subregiones ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS world.subregion (
    code        char(3) PRIMARY KEY,
    name_en     text    NOT NULL,
    name_es     text    NOT NULL,
    region_code char(3) NOT NULL,
    region_en   text    NOT NULL,
    region_es   text    NOT NULL
);

INSERT INTO world.subregion (code, name_en, name_es, region_code, region_en, region_es) VALUES
    ('011', 'Western Africa', 'África Occidental', '002', 'Africa', 'África'),
    ('014', 'Eastern Africa', 'África Oriental', '002', 'Africa', 'África'),
    ('015', 'Northern Africa', 'África Septentrional', '002', 'Africa', 'África'),
    ('017', 'Middle Africa', 'África Central', '002', 'Africa', 'África'),
    ('018', 'Southern Africa', 'África Meridional', '002', 'Africa', 'África'),
    ('005', 'South America', 'América del Sur', '019', 'Americas', 'América'),
    ('013', 'Central America', 'América Central', '019', 'Americas', 'América'),
    ('021', 'Northern America', 'América del Norte', '019', 'Americas', 'América'),
    ('029', 'Caribbean', 'Caribe', '019', 'Americas', 'América'),
    ('030', 'Eastern Asia', 'Asia Oriental', '142', 'Asia', 'Asia'),
    ('034', 'Southern Asia', 'Asia Meridional', '142', 'Asia', 'Asia'),
    ('035', 'South-Eastern Asia', 'Sudeste Asiático', '142', 'Asia', 'Asia'),
    ('143', 'Central Asia', 'Asia Central', '142', 'Asia', 'Asia'),
    ('145', 'Western Asia', 'Asia Occidental', '142', 'Asia', 'Asia'),
    ('039', 'Southern Europe', 'Europa Meridional', '150', 'Europe', 'Europa'),
    ('151', 'Eastern Europe', 'Europa Oriental', '150', 'Europe', 'Europa'),
    ('154', 'Northern Europe', 'Europa Septentrional', '150', 'Europe', 'Europa'),
    ('155', 'Western Europe', 'Europa Occidental', '150', 'Europe', 'Europa'),
    ('053', 'Australia and New Zealand', 'Australia y Nueva Zelanda', '009', 'Oceania', 'Oceanía'),
    ('054', 'Melanesia', 'Melanesia', '009', 'Oceania', 'Oceanía'),
    ('057', 'Micronesia', 'Micronesia', '009', 'Oceania', 'Oceanía'),
    ('061', 'Polynesia', 'Polinesia', '009', 'Oceania', 'Oceanía'),
    ('010', 'Antarctica', 'Antártida', '010', 'Antarctica', 'Antártida')
ON CONFLICT (code) DO NOTHING;

-- ── Pertenencia país → subregión ───────────────────────────────────────────
ALTER TABLE world.country
    ADD COLUMN IF NOT EXISTS subregion_code char(3) REFERENCES world.subregion(code);

-- Fuente de la clasificación: Natural Earth 1:10m ADM0 (dominio público), que publica
-- CONTINENT / REGION_UN / SUBREGION por país, completada con los territorios que NE
-- pliega dentro de su metrópoli pero M49 clasifica aparte (Guadalupe, Reunión, Mayotte,
-- Guayana Francesa, Martinica, Bonaire, Svalbard, Tokelau, Navidad, Cocos y el TBIO).
--
-- Quedan 5 sin subregión a propósito: ATF, BVT, HMD, SGS y UMI son territorios
-- deshabitados que M49 no clasifica. Solo Natural Earth los dibuja (CGAZ, la fuente por
-- defecto, no trae ninguno) y no tienen dato de nada: inventarles un padre sería peor
-- que dejarlos sin agrupar. La interfaz ya sabe decir «no se sabe a qué unidad superior
-- pertenece».
WITH m(iso3, sub, cont) AS (VALUES

    ('ABW', '029', 'North America'),
    ('AFG', '034', 'Asia'),
    ('AGO', '017', 'Africa'),
    ('AIA', '029', 'North America'),
    ('ALA', '154', 'Europe'),
    ('ALB', '039', 'Europe'),
    ('AND', '039', 'Europe'),
    ('ARE', '145', 'Asia'),
    ('ARG', '005', 'South America'),
    ('ARM', '145', 'Asia'),
    ('ASM', '061', 'Oceania'),
    ('ATA', '010', 'Antarctica'),
    ('ATG', '029', 'North America'),
    ('AUS', '053', 'Oceania'),
    ('AUT', '155', 'Europe'),
    ('AZE', '145', 'Asia'),
    ('BDI', '014', 'Africa'),
    ('BEL', '155', 'Europe'),
    ('BEN', '011', 'Africa'),
    ('BES', '029', NULL),
    ('BFA', '011', 'Africa'),
    ('BGD', '034', 'Asia'),
    ('BGR', '151', 'Europe'),
    ('BHR', '145', 'Asia'),
    ('BHS', '029', 'North America'),
    ('BIH', '039', 'Europe'),
    ('BLM', '029', 'North America'),
    ('BLR', '151', 'Europe'),
    ('BLZ', '013', 'North America'),
    ('BMU', '021', 'North America'),
    ('BOL', '005', 'South America'),
    ('BRA', '005', 'South America'),
    ('BRB', '029', 'North America'),
    ('BRN', '035', 'Asia'),
    ('BTN', '034', 'Asia'),
    ('BWA', '018', 'Africa'),
    ('CAF', '017', 'Africa'),
    ('CAN', '021', 'North America'),
    ('CCK', '053', NULL),
    ('CHE', '155', 'Europe'),
    ('CHL', '005', 'South America'),
    ('CHN', '030', 'Asia'),
    ('CIV', '011', 'Africa'),
    ('CMR', '017', 'Africa'),
    ('COD', '017', 'Africa'),
    ('COG', '017', 'Africa'),
    ('COK', '061', 'Oceania'),
    ('COL', '005', 'South America'),
    ('COM', '014', 'Africa'),
    ('CPV', '011', 'Africa'),
    ('CRI', '013', 'North America'),
    ('CUB', '029', 'North America'),
    ('CUW', '029', 'North America'),
    ('CXR', '053', NULL),
    ('CYM', '029', 'North America'),
    ('CYP', '145', 'Asia'),
    ('CZE', '151', 'Europe'),
    ('DEU', '155', 'Europe'),
    ('DJI', '014', 'Africa'),
    ('DMA', '029', 'North America'),
    ('DNK', '154', 'Europe'),
    ('DOM', '029', 'North America'),
    ('DZA', '015', 'Africa'),
    ('ECU', '005', 'South America'),
    ('EGY', '015', 'Africa'),
    ('ERI', '014', 'Africa'),
    ('ESH', '015', 'Africa'),
    ('ESP', '039', 'Europe'),
    ('EST', '154', 'Europe'),
    ('ETH', '014', 'Africa'),
    ('FIN', '154', 'Europe'),
    ('FJI', '054', 'Oceania'),
    ('FLK', '005', 'South America'),
    ('FRA', '155', 'Europe'),
    ('FRO', '154', 'Europe'),
    ('FSM', '057', 'Oceania'),
    ('GAB', '017', 'Africa'),
    ('GBR', '154', 'Europe'),
    ('GEO', '145', 'Asia'),
    ('GGY', '154', 'Europe'),
    ('GHA', '011', 'Africa'),
    ('GIB', '039', 'Europe'),
    ('GIN', '011', 'Africa'),
    ('GLP', '029', NULL),
    ('GMB', '011', 'Africa'),
    ('GNB', '011', 'Africa'),
    ('GNQ', '017', 'Africa'),
    ('GRC', '039', 'Europe'),
    ('GRD', '029', 'North America'),
    ('GRL', '021', 'North America'),
    ('GTM', '013', 'North America'),
    ('GUF', '005', NULL),
    ('GUM', '057', 'Oceania'),
    ('GUY', '005', 'South America'),
    ('HKG', '030', 'Asia'),
    ('HND', '013', 'North America'),
    ('HRV', '039', 'Europe'),
    ('HTI', '029', 'North America'),
    ('HUN', '151', 'Europe'),
    ('IDN', '035', 'Asia'),
    ('IMN', '154', 'Europe'),
    ('IND', '034', 'Asia'),
    ('IOT', '014', 'Seven seas (open ocean)'),
    ('IRL', '154', 'Europe'),
    ('IRN', '034', 'Asia'),
    ('IRQ', '145', 'Asia'),
    ('ISL', '154', 'Europe'),
    ('ISR', '145', 'Asia'),
    ('ITA', '039', 'Europe'),
    ('JAM', '029', 'North America'),
    ('JEY', '154', 'Europe'),
    ('JOR', '145', 'Asia'),
    ('JPN', '030', 'Asia'),
    ('KAZ', '143', 'Asia'),
    ('KEN', '014', 'Africa'),
    ('KGZ', '143', 'Asia'),
    ('KHM', '035', 'Asia'),
    ('KIR', '057', 'Oceania'),
    ('KNA', '029', 'North America'),
    ('KOR', '030', 'Asia'),
    ('KWT', '145', 'Asia'),
    ('LAO', '035', 'Asia'),
    ('LBN', '145', 'Asia'),
    ('LBR', '011', 'Africa'),
    ('LBY', '015', 'Africa'),
    ('LCA', '029', 'North America'),
    ('LIE', '155', 'Europe'),
    ('LKA', '034', 'Asia'),
    ('LSO', '018', 'Africa'),
    ('LTU', '154', 'Europe'),
    ('LUX', '155', 'Europe'),
    ('LVA', '154', 'Europe'),
    ('MAC', '030', 'Asia'),
    ('MAF', '029', 'North America'),
    ('MAR', '015', 'Africa'),
    ('MCO', '155', 'Europe'),
    ('MDA', '151', 'Europe'),
    ('MDG', '014', 'Africa'),
    ('MDV', '034', 'Seven seas (open ocean)'),
    ('MEX', '013', 'North America'),
    ('MHL', '057', 'Oceania'),
    ('MKD', '039', 'Europe'),
    ('MLI', '011', 'Africa'),
    ('MLT', '039', 'Europe'),
    ('MMR', '035', 'Asia'),
    ('MNE', '039', 'Europe'),
    ('MNG', '030', 'Asia'),
    ('MNP', '057', 'Oceania'),
    ('MOZ', '014', 'Africa'),
    ('MRT', '011', 'Africa'),
    ('MSR', '029', 'North America'),
    ('MTQ', '029', NULL),
    ('MUS', '014', 'Seven seas (open ocean)'),
    ('MWI', '014', 'Africa'),
    ('MYS', '035', 'Asia'),
    ('MYT', '014', NULL),
    ('NAM', '018', 'Africa'),
    ('NCL', '054', 'Oceania'),
    ('NER', '011', 'Africa'),
    ('NFK', '053', 'Oceania'),
    ('NGA', '011', 'Africa'),
    ('NIC', '013', 'North America'),
    ('NIU', '061', 'Oceania'),
    ('NLD', '155', 'Europe'),
    ('NOR', '154', 'Europe'),
    ('NPL', '034', 'Asia'),
    ('NRU', '057', 'Oceania'),
    ('NZL', '053', 'Oceania'),
    ('OMN', '145', 'Asia'),
    ('PAK', '034', 'Asia'),
    ('PAN', '013', 'North America'),
    ('PCN', '061', 'Oceania'),
    ('PER', '005', 'South America'),
    ('PHL', '035', 'Asia'),
    ('PLW', '057', 'Oceania'),
    ('PNG', '054', 'Oceania'),
    ('POL', '151', 'Europe'),
    ('PRI', '029', 'North America'),
    ('PRK', '030', 'Asia'),
    ('PRT', '039', 'Europe'),
    ('PRY', '005', 'South America'),
    ('PSE', '145', 'Asia'),
    ('PYF', '061', 'Oceania'),
    ('QAT', '145', 'Asia'),
    ('REU', '014', NULL),
    ('ROU', '151', 'Europe'),
    ('RUS', '151', 'Europe'),
    ('RWA', '014', 'Africa'),
    ('SAU', '145', 'Asia'),
    ('SDN', '015', 'Africa'),
    ('SEN', '011', 'Africa'),
    ('SGP', '035', 'Asia'),
    ('SHN', '011', 'Seven seas (open ocean)'),
    ('SJM', '154', NULL),
    ('SLB', '054', 'Oceania'),
    ('SLE', '011', 'Africa'),
    ('SLV', '013', 'North America'),
    ('SMR', '039', 'Europe'),
    ('SOM', '014', 'Africa'),
    ('SPM', '021', 'North America'),
    ('SRB', '039', 'Europe'),
    ('SSD', '014', 'Africa'),
    ('STP', '017', 'Africa'),
    ('SUR', '005', 'South America'),
    ('SVK', '151', 'Europe'),
    ('SVN', '039', 'Europe'),
    ('SWE', '154', 'Europe'),
    ('SWZ', '018', 'Africa'),
    ('SXM', '029', 'North America'),
    ('SYC', '014', 'Seven seas (open ocean)'),
    ('SYR', '145', 'Asia'),
    ('TCA', '029', 'North America'),
    ('TCD', '017', 'Africa'),
    ('TGO', '011', 'Africa'),
    ('THA', '035', 'Asia'),
    ('TJK', '143', 'Asia'),
    ('TKL', '061', NULL),
    ('TKM', '143', 'Asia'),
    ('TLS', '035', 'Asia'),
    ('TON', '061', 'Oceania'),
    ('TTO', '029', 'North America'),
    ('TUN', '015', 'Africa'),
    ('TUR', '145', 'Asia'),
    ('TUV', '061', 'Oceania'),
    ('TWN', '030', 'Asia'),
    ('TZA', '014', 'Africa'),
    ('UGA', '014', 'Africa'),
    ('UKR', '151', 'Europe'),
    ('URY', '005', 'South America'),
    ('USA', '021', 'North America'),
    ('UZB', '143', 'Asia'),
    ('VAT', '039', 'Europe'),
    ('VCT', '029', 'North America'),
    ('VEN', '005', 'South America'),
    ('VGB', '029', 'North America'),
    ('VIR', '029', 'North America'),
    ('VNM', '035', 'Asia'),
    ('VUT', '054', 'Oceania'),
    ('WLF', '061', 'Oceania'),
    ('WSM', '061', 'Oceania'),
    ('YEM', '145', 'Asia'),
    ('ZAF', '018', 'Africa'),
    ('ZMB', '014', 'Africa'),
    ('ZWE', '014', 'Africa')
)
UPDATE world.country c
   SET subregion_code = m.sub,
       continent      = COALESCE(m.cont, c.continent),
       region_un      = s.region_en,
       subregion      = s.name_en
  FROM m
  JOIN world.subregion s ON s.code = m.sub
 WHERE trim(c.iso_a3) = m.iso3;

CREATE INDEX IF NOT EXISTS ix_country_subregion ON world.country (subregion_code);

-- ── Geometría de cada subregión, POR FUENTE ────────────────────────────────
-- Se materializa porque es un ST_Union de hasta 238 multipolígonos: en vivo es
-- exactamente el coste que la 031 quitó del nivel país. Va por fuente a propósito —
-- CGAZ (198 países) y Natural Earth (238) no dibujan la misma Europa, y elegir fuente
-- tiene que seguir cambiando qué territorios existen también al agrupar.
CREATE MATERIALIZED VIEW IF NOT EXISTS world.subregion_boundary AS
SELECT c.subregion_code,
       cb.source_id,
       ST_Multi(ST_UnaryUnion(ST_Collect(cb.geom)))::geometry(MultiPolygon, 4326)        AS geom,
       ST_Multi(ST_UnaryUnion(ST_Collect(cb.geom_simple)))::geometry(MultiPolygon, 4326) AS geom_simple,
       count(*)::int                                                                     AS n_paises
  FROM world.country c
  JOIN world.country_boundary cb ON cb.country_id = c.id
 WHERE c.subregion_code IS NOT NULL
 GROUP BY c.subregion_code, cb.source_id;

CREATE UNIQUE INDEX IF NOT EXISTS uq_subregion_boundary
    ON world.subregion_boundary (subregion_code, source_id);
CREATE INDEX IF NOT EXISTS ix_subregion_boundary_geom
    ON world.subregion_boundary USING GIST (geom_simple);

-- ── El nivel en el catálogo ────────────────────────────────────────────────
-- `geo.nivel.depth` es UNIQUE y el −2 lo ocupaba `supranacional`, que es otra cosa
-- (andamiaje para UE/OCDE: organizaciones, no una partición del mundo) y sigue inactivo
-- y sin filas. Se aparta al −3 para dejar el escalón inmediatamente superior a país.
UPDATE geo.nivel SET depth = -3 WHERE key = 'supranacional';

INSERT INTO geo.nivel (key, depth, entity_type, label_sing, label_plur, activo, tiene_geom, geom_source_id)
VALUES ('subregion', -2, 'subregion', 'Subregión', 'Subregiones', true, true, NULL)
ON CONFLICT (key) DO UPDATE
    SET depth = EXCLUDED.depth, activo = EXCLUDED.activo, tiene_geom = EXCLUDED.tiene_geom;
