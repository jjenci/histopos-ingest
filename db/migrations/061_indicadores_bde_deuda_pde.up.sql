-- Banco de España — ampliación de `bde_estadisticas` (migración 060) con la
-- deuda PDE (BDE-D-000033), tipos de interés de IFM (BDE-D-000007) y balanza
-- de pagos (BDE-D-000037). Verificado en vivo el 2026-09-10, mismo source_id
-- y misma licencia que la 060 (raw.raw_license_evidence ya la tiene poblada:
-- no hace falta una fila nueva).
--
-- ALCANCE DE ESTA MIGRACIÓN. El encargo pedía 8 códigos nuevos (deuda_pde,
-- deuda_pde_pib, tipo_interes, tipo_cambio, saldo_exterior, deuda_externa,
-- reservas_internacionales, competitividad). Los 8 se dan de alta como
-- indicador — es taxonomía, no cuesta nada tenerla — pero SOLO CUATRO tienen
-- datos ingeridos en esta pasada: `deuda_pde`/`deuda_pde_pib` (cal_uap_adp003,
-- nacional+ccaa+municipio) y `tipo_interes`/`saldo_exterior` (cal_umb_inf007 /
-- cal_uex_sce003, nacional). `tipo_cambio`, `deuda_externa`,
-- `reservas_internacionales` y `competitividad` quedan CATALOGADOS pero SIN
-- fuente ni serie: el recurso CSV concreto de cada uno (tipos de cambio,
-- posición de inversión internacional, reservas del Eurosistema, índices de
-- competitividad) no se verificó en vivo en esta sesión y se deja como
-- siguiente paso explícito.
--
-- QUÉ APORTA CADA RECURSO NUEVO, medido en vivo el 2026-09-10 sobre el CSV
-- real:
--   · `cal_uap_adp003` (Deuda PDE, 733 columnas, 129 periodos trimestrales
--     MAR 1994 → MAR 2026): la MISMA tabla trae el stock de deuda (miles de
--     euros → `deuda_pde`) y el ratio sobre el PIB (porcentaje →
--     `deuda_pde_pib`). El stock nacional es el subsector "AAPP" (y sus pares
--     Estado/Admón. Central/Seg. Social, sin desglose territorial propio);
--     "CCAA. <región real>" llena `ccaa`; "CCLL. Ayuntamiento de <ciudad
--     real>" llena `municipio` (13 ciudades: Alicante, Barcelona, Bilbao,
--     Córdoba, Las Palmas, Madrid, Málaga, Murcia, Palma [de Mallorca],
--     Sevilla, Valladolid, València, Zaragoza). El resto — Diputaciones,
--     Cabildos, Ayuntamientos agregados por tamaño, Universidades, Organismos
--     Autónomos, Empresas públicas, Administración General… — son agregados
--     institucionales legítimos de la fuente pero no una ubicación de `geo`:
--     se FILTRAN en `bde.parse_deuda_pde`, no se marcan no-mapeables.
--   · `cal_umb_inf007` (Tipos de interés de IFM, mensual): solo las 96
--     columnas en Porcentaje (TEDR/TAE) van a `tipo_interes`; las 89 en
--     Millones de euros son los saldos vivos que esos tipos remuneran (otro
--     concepto) y se filtran en `bde.parse_tipos_ifm`.
--   · `cal_uex_sce003` (Balanza de pagos, mensual): 77 de 79 columnas en
--     Millones de euros van a `saldo_exterior`; las 2 en Miles de euros se
--     filtran para no mezclar escala bajo el mismo `factor_canonico`.

-- ── 1. Los 8 códigos, con descripción honesta de qué tiene datos y qué no ──
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion) VALUES
    ('deuda_pde', 'Deuda según el Protocolo de Déficit Excesivo', 'euros',
     'Stock de deuda pública (Protocolo de Déficit Excesivo, SEC2010) del Banco de España: subsectores AAPP/Estado/Administración Central/Seguridad Social a nivel nacional, comunidades autónomas y 13 ayuntamientos capitales. INTENSIVA en el sentido de que cada subsector/territorio es una serie propia; no se suma sin más entre niveles (el propio BdE publica el total AAPP, no se deriva sumando CCAA+CCLL).'),
    ('deuda_pde_pib', 'Deuda PDE en % del PIB', '%',
     'Deuda según el Protocolo de Déficit Excesivo como porcentaje del PIB nominal (base 2016, acumulado de 4 trimestres), Banco de España. Nacional y por comunidad autónoma.'),
    ('tipo_interes', 'Tipos de interés de entidades de crédito y EFC', '%',
     'Tipos de interés aplicados por entidades de crédito y establecimientos financieros de crédito (TEDR/TAE) a hogares y sociedades no financieras, por operación y plazo. Banco de España, Boletín Estadístico, tabla de Tipos IFM. Solo nacional: no tiene desglose territorial en la fuente.'),
    ('tipo_cambio', 'Tipo de cambio del euro', 'euros por unidad',
     'Tipos de cambio de referencia del euro frente a otras divisas. Código dado de alta en el catálogo; SIN fuente ni serie todavía — pendiente de verificar en vivo el recurso CSV/API concreto del Banco de España.'),
    ('saldo_exterior', 'Balanza de pagos', 'euros',
     'Rúbricas de la balanza de pagos de España (cuenta corriente, cuenta financiera), Banco de España, mensual. Solo nacional.'),
    ('deuda_externa', 'Posición de deuda externa', 'euros',
     'Posición de deuda externa de España frente al resto del mundo. Código dado de alta en el catálogo; SIN fuente ni serie todavía — pendiente de verificar en vivo el recurso CSV/API concreto del Banco de España.'),
    ('reservas_internacionales', 'Reservas internacionales', 'euros',
     'Reservas internacionales y activos en divisas del Banco de España. Código dado de alta en el catálogo; SIN fuente ni serie todavía — pendiente de verificar en vivo el recurso CSV/API concreto del Banco de España.'),
    ('competitividad', 'Índices de competitividad', 'índice',
     'Índices de competitividad frente a la zona euro y la UE, Banco de España. Código dado de alta en el catálogo; SIN fuente ni serie todavía — pendiente de verificar en vivo el recurso CSV/API concreto del Banco de España.')
ON CONFLICT (codigo) DO NOTHING;

-- ── 2. Política de dato: mismo dataset que la 060 (`bde_estadisticas`) ─────
-- No hace falta un `dataset`/`dataset_version` nuevo: es el mismo proveedor y
-- la misma edición continua que dio de alta la 060 (INSERT ... ON CONFLICT
-- DO NOTHING por si esta migración se aplica antes que aquella).
INSERT INTO indicadores.dataset (codigo, nombre, proveedor, descripcion, prioridad)
VALUES (
    'bde_estadisticas',
    'Banco de España — crédito a AAPP y OSR',
    'Banco de España',
    'Crédito de entidades de depósito a Administraciones Públicas y Otros Sectores Residentes, por provincia, CCAA y total nacional. Tablas 4.28/4.29 del Boletín Estadístico, trimestral, en miles de euros. Es la primera fuente del catálogo que observa directamente los tres niveles territoriales españoles para el mismo concepto: el total nacional lo publica el propio BdE (columna "Total nacional" de la tabla 4.28), no es una suma nuestra.',
    2
)
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO indicadores.dataset_version (dataset, source_id, vintage, vigente_desde, estado)
VALUES ('bde_estadisticas', 'bde_estadisticas', 'continuo', NULL, 'vigente')
ON CONFLICT (dataset, vintage) DO NOTHING;

INSERT INTO indicadores.preferencia_dato (indicador, nivel, prioridad, dataset, nota)
SELECT v.indicador, v.nivel, v.prioridad, v.dataset, v.nota
  FROM (VALUES
        ('deuda_pde', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: subsector AAPP de cal_uap_adp003 (BDE-D-000033).'),
        ('deuda_pde', 'ccaa', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: columnas CCAA de cal_uap_adp003.'),
        ('deuda_pde', 'municipio', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: 13 ayuntamientos capitales de cal_uap_adp003; el resto de municipios no los publica esta fuente.'),
        ('deuda_pde_pib', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: subsector AAPP de cal_uap_adp003, columnas en Porcentaje.'),
        ('deuda_pde_pib', 'ccaa', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: columnas CCAA en Porcentaje de cal_uap_adp003.'),
        ('tipo_interes', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_umb_inf007 (BDE-D-000007), sin desglose territorial.'),
        ('saldo_exterior', 'nacional', 1::smallint, 'bde_estadisticas',
         'Unico proveedor: cal_uex_sce003 (BDE-D-000037), sin desglose territorial.')
       ) AS v(indicador, nivel, prioridad, dataset, nota)
  JOIN indicadores.indicador i ON i.codigo = v.indicador
  JOIN indicadores.dataset  d ON d.codigo = v.dataset
ON CONFLICT DO NOTHING;

DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n
      FROM indicadores.preferencia_dato
     WHERE indicador IN ('deuda_pde', 'deuda_pde_pib', 'tipo_interes', 'saldo_exterior');
    IF n <> 7 THEN
        RAISE EXCEPTION 'Migracion 061: se esperaban 7 filas de preferencia_dato, hay %', n;
    END IF;
END $$;
