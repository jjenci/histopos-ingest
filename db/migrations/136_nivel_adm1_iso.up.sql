-- Datos a nivel de division de pais (`adm1`) con clave ISO 3166-2 (136).
--
-- POR QUE. Ampliacion de series por pais (decision del 2026-10-07): los datos por
-- estado de EE. UU. (BLS, BEA, CDC, Census) entran en un nivel GENERICO `adm1` con el codigo
-- ISO 3166-2 (`US-CA`), valido para cualquier pais, y no en un nivel propio `estado_usa`.
--
-- La 131 ya registro `adm1`..`adm5` en `nivel_esquema` con el esquema `world_admin_area` (codigo =
-- id de `world.admin_area`): es como el mapa nombra sus divisiones (`ADM:<id>`) y como el explorador
-- y la gestion de territorios llegan a su entidad. Ese uso se queda. Pero un id de `admin_area` no
-- sirve de clave de DATO: depende de la cartografia (California es la 151 en CGAZ y la 6911 en
-- Natural Earth) y cambia al recargarla. Las fuentes publican por estado, y el codigo estable de un
-- estado es el ISO 3166-2. Tres piezas:
--
--   1. `observacion` y `fuente_serie` admiten `adm1`..`adm5` en su CHECK de nivel.
--   2. `nivel_esquema.esquema_alterno`: un SEGUNDO esquema con el que resolver un codigo del nivel
--      cuando el primero no lo conoce. `adm1` lleva `iso_3166_2`; los dos espacios no se pisan (un
--      id es un numero, un ISO 3166-2 lleva guion). `resolver_entidad` lo prueba despues del
--      primario, asi que `ADM:<id>`/id siguen resolviendo igual que antes.
--   3. `world.admin_area.iso_3166_2` de las 56 divisiones de EE. UU. de CGAZ, la cartografia por
--      defecto: venia NULL en sus 3.224 filas, y sin el la app no podria casar el dato `US-CA` con
--      el poligono que pinta. Por NOMBRE, con una tabla explicita (los nombres de CGAZ son los
--      oficiales en ingles), y comprobado contra Natural Earth: un punto de cada division CGAZ cae
--      dentro de la division de Natural Earth con el mismo ISO. Los cinco territorios (Samoa,
--      Guam, Marianas, Puerto Rico, Islas Virgenes) llevan su codigo de ISO 3166-2:US.
--      Generalizarlo a todos los paises de CGAZ queda fuera: el primer nivel de CGAZ y el de
--      ISO 3166-2 no coinciden en muchos paises (Francia: 13 regiones frente a regiones +
--      departamentos), y eso es una decision aparte.

-- ── 1. Niveles adm en los CHECK ──────────────────────────────────────────────
ALTER TABLE indicadores.observacion DROP CONSTRAINT observacion_nivel_check;
ALTER TABLE indicadores.observacion ADD CONSTRAINT observacion_nivel_check
    CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo',
                              'adm1', 'adm2', 'adm3', 'adm4', 'adm5'])) NOT VALID;
ALTER TABLE indicadores.observacion VALIDATE CONSTRAINT observacion_nivel_check;

ALTER TABLE indicadores.fuente_serie DROP CONSTRAINT fuente_serie_nivel_check;
ALTER TABLE indicadores.fuente_serie ADD CONSTRAINT fuente_serie_nivel_check
    CHECK (nivel = ANY (ARRAY['nacional', 'ccaa', 'provincia', 'municipio', 'pais', 'mundo', 'desconocido',
                              'adm1', 'adm2', 'adm3', 'adm4', 'adm5']));

-- ── 2. Esquema alterno del nivel y su resolucion ─────────────────────────────
ALTER TABLE indicadores.nivel_esquema ADD COLUMN IF NOT EXISTS esquema_alterno text;
COMMENT ON COLUMN indicadores.nivel_esquema.esquema_alterno IS
    'Segundo esquema de geo.entidad_codigo con el que resolver un codigo del nivel cuando el '
    'primario no lo conoce (136: adm1 -> iso_3166_2, la clave de los datos por division).';

UPDATE indicadores.nivel_esquema
   SET esquema_alterno = 'iso_3166_2',
       nota = 'Division mundial de nivel 1: el codigo es el id de world.admin_area (mapa) o, en los '
              'datos, su ISO 3166-2 (US-CA)'
 WHERE nivel = 'adm1';

CREATE OR REPLACE FUNCTION indicadores.resolver_entidad(p_nivel text, p_codigo text, p_fecha date DEFAULT NULL::date)
 RETURNS bigint
 LANGUAGE sql
 STABLE
AS $function$
    SELECT COALESCE(
        CASE WHEN p_codigo ~ '^entidad:id:[0-9]{1,15}$'
             THEN geo.entidad_por_referencia(p_codigo, p_fecha) END,
        (SELECT COALESCE(ne.entidad_fija_id,
                         CASE WHEN p_codigo IS NULL THEN NULL
                              ELSE COALESCE(geo.entidad_por_codigo(ne.esquema, p_codigo, p_fecha),
                                            CASE WHEN ne.esquema_alterno IS NOT NULL
                                                 THEN geo.entidad_por_codigo(ne.esquema_alterno, p_codigo, p_fecha) END)
                         END)
           FROM indicadores.nivel_esquema ne
          WHERE ne.nivel = p_nivel))
$function$;

-- ── 3. ISO 3166-2 de las divisiones de EE. UU. en CGAZ ───────────────────────
CREATE TEMP TABLE tmp_iso_us (nombre text PRIMARY KEY, iso text NOT NULL UNIQUE) ON COMMIT DROP;
INSERT INTO tmp_iso_us VALUES
    ('Alabama', 'US-AL'), ('Alaska', 'US-AK'), ('Arizona', 'US-AZ'), ('Arkansas', 'US-AR'),
    ('California', 'US-CA'), ('Colorado', 'US-CO'), ('Connecticut', 'US-CT'), ('Delaware', 'US-DE'),
    ('District of Columbia', 'US-DC'), ('Florida', 'US-FL'), ('Georgia', 'US-GA'), ('Hawaii', 'US-HI'),
    ('Idaho', 'US-ID'), ('Illinois', 'US-IL'), ('Indiana', 'US-IN'), ('Iowa', 'US-IA'),
    ('Kansas', 'US-KS'), ('Kentucky', 'US-KY'), ('Louisiana', 'US-LA'), ('Maine', 'US-ME'),
    ('Maryland', 'US-MD'), ('Massachusetts', 'US-MA'), ('Michigan', 'US-MI'), ('Minnesota', 'US-MN'),
    ('Mississippi', 'US-MS'), ('Missouri', 'US-MO'), ('Montana', 'US-MT'), ('Nebraska', 'US-NE'),
    ('Nevada', 'US-NV'), ('New Hampshire', 'US-NH'), ('New Jersey', 'US-NJ'), ('New Mexico', 'US-NM'),
    ('New York', 'US-NY'), ('North Carolina', 'US-NC'), ('North Dakota', 'US-ND'), ('Ohio', 'US-OH'),
    ('Oklahoma', 'US-OK'), ('Oregon', 'US-OR'), ('Pennsylvania', 'US-PA'), ('Rhode Island', 'US-RI'),
    ('South Carolina', 'US-SC'), ('South Dakota', 'US-SD'), ('Tennessee', 'US-TN'), ('Texas', 'US-TX'),
    ('Utah', 'US-UT'), ('Vermont', 'US-VT'), ('Virginia', 'US-VA'), ('Washington', 'US-WA'),
    ('West Virginia', 'US-WV'), ('Wisconsin', 'US-WI'), ('Wyoming', 'US-WY'),
    ('American Samoa', 'US-AS'), ('Guam', 'US-GU'),
    ('Commonwealth of the Northern Mariana Islands', 'US-MP'), ('Puerto Rico', 'US-PR'),
    ('United States Virgin Islands', 'US-VI');

UPDATE world.admin_area a
   SET iso_3166_2 = t.iso
  FROM tmp_iso_us t, world.country c
 WHERE c.id = a.country_id AND c.iso_a3 = 'USA'
   AND a.source_id = 'geoboundaries_cgaz' AND a.level = 1
   AND a.name = t.nombre;

DO $$
DECLARE n int; malos text;
BEGIN
    SELECT count(*) INTO n
      FROM world.admin_area a JOIN world.country c ON c.id = a.country_id
     WHERE c.iso_a3 = 'USA' AND a.source_id = 'geoboundaries_cgaz' AND a.level = 1
       AND a.iso_3166_2 LIKE 'US-%';
    ASSERT n = 56, format('Migracion 136: %s divisiones CGAZ de EE. UU. con ISO (esperadas 56)', n);

    -- Cada division CGAZ cae dentro de la de Natural Earth con el mismo codigo (las 51 que tiene
    -- Natural Earth, mas Puerto Rico, que alli cuelga de PRI): la tabla de nombres no se equivoca.
    SELECT string_agg(cg.name, ', ') INTO malos
      FROM world.admin_area cg
      JOIN world.admin_area ne ON ne.source_id = 'natural_earth' AND ne.level = 1
                              AND ne.iso_3166_2 = cg.iso_3166_2
     WHERE cg.source_id = 'geoboundaries_cgaz' AND cg.level = 1 AND cg.iso_3166_2 LIKE 'US-%'
       AND NOT ST_Intersects(ne.geom, ST_PointOnSurface(COALESCE(cg.geom_simplificada, cg.geom)));
    ASSERT malos IS NULL, format('Migracion 136: no casan con Natural Earth: %s', malos);

    SELECT count(*) INTO n FROM indicadores.nivel_esquema
     WHERE nivel = 'adm1' AND esquema = 'world_admin_area' AND esquema_alterno = 'iso_3166_2';
    ASSERT n = 1, 'Migracion 136: adm1 sin esquema alterno iso_3166_2';

    ASSERT indicadores.resolver_entidad('adm1', 'US-CA') IS NOT NULL,
        'Migracion 136: US-CA no resuelve a entidad en adm1';
END $$;
