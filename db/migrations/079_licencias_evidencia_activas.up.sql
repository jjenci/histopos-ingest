-- Bloque 5 · Paso 3b: evidencia citable de las doce fuentes ACTIVAS que no la
-- tenian (y de imf_afrreo_2026_04, que comparte terminos con las otras cinco del
-- FMI). Hasta hoy 12 de las 16 activas servian el 95 % de las series con una
-- clasificacion INFERIDA del texto libre de `license`; aqui pasan a `evidencia`
-- leyendo sus terminos y transcribiendolos LITERALMENTE (no parafraseados: la
-- gracia de raw_license_evidence es ser citable).
--
-- QUE CAMBIA RESPECTO A LA INFERENCIA DE LA 078. El FMI: sus terminos especiales
-- para datos ("The Use of IMF Data", efectivos desde el 11-oct-2024) permiten
-- "download, extract, copy, create derivative works, publish, distribute", pero
-- "For any potential commercial reuse of IMF Data, please email copyright@imf.org
-- to request permission". La escalera habia inferido `comercial=true` de
-- "reutilizacion con atribucion al FMI"; pasa a `comercial=false` en las seis
-- fuentes del FMI (4.331 series activas). Hoy no cambia nada al servir
-- (DATAMAPS_MONETIZA esta apagado); el dia que se monetice, la API devolvera 451
-- para esas series salvo permiso escrito del FMI. Las demas confirman la
-- inferencia: INE, SEPE y Hacienda (RD 1495/2011: fines comerciales y no
-- comerciales, con formula de cita propia), Banco Mundial (CC BY 4.0 con clausula
-- de arbitraje y excepcion de terceros), Eurostat (Decision 2011/833/UE; los datos
-- de paises fuera de UE/EFTA/candidatos no son de uso comercial, pero todo lo
-- ingerido es NUTS de Espana), Maddison (CC BY 4.0) y OHM (CC0 1.0).
--
-- COMO SE CAPTURO. curl en vivo el 2026-09-14 con UA de navegador, salvo el FMI:
-- imf.org devuelve 403 a este servidor y el texto sale del snapshot de Wayback
-- Machine del 2026-06-25 (URL en `metadata.wayback`). El aviso legal del MIR
-- (infoelectoral.interior.gob.es) NO respondio (timeout), asi que lo electoral
-- sigue `candidate` y sin clasificar, como preveia el plan.
--
-- Mismo patron que la 060 y la 071: semilla minima de raw_sources (FK de la
-- evidencia; el CSV es el dueno de esas columnas via catalog-load) e INSERT con
-- WHERE NOT EXISTS sobre (source_id, evidence_url), porque la tabla no tiene UNIQUE.
-- El UPDATE final rellena la BD dev; en una BD nueva lo escribe catalog-load
-- (el CSV ya lleva `evidencia` y `comercial=false` para el FMI).

-- ── 1. Semilla minima de raw_sources (bootstrap para BD nueva) ─────────────
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'ine_datos_abiertos',
    'INEbase y API datos abiertos',
    'territorios poblacion economia sociedad',
    'padron poblacion contabilidad regional IPC EPA indicadores',
    'nacional ccaa provincia municipio',
    'Instituto Nacional de Estadistica',
    'https://www.ine.es/datosabiertos/',
    'api',
    'Condiciones de reutilizacion INE datos abiertos con atribucion',
    true,
    'mensual trimestral anual',
    'API JSON CSV PC-Axis',
    1,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'sepe_paro_municipios',
    'Paro registrado por municipios',
    'territorios mercado laboral',
    'paro registrado por municipio sexo edad sector',
    'municipio',
    'Servicio Publico de Empleo Estatal',
    'https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos',
    'download',
    'RISP SEPE / Ley 37/2007 y RD 1495/2011 con atribucion',
    true,
    'mensual',
    'CSV cp1252 delimitado por ; y XLS legacy (BIFF)',
    1,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'hacienda_central_informacion',
    'Central de Informacion Economico-Financiera',
    'administraciones publicas',
    'presupuestos liquidaciones deuda estabilidad',
    'municipio',
    'Ministerio de Hacienda',
    'https://www.hacienda.gob.es/es-ES/CDI',
    'download',
    'RISP sector publico estatal / condiciones Ministerio de Hacienda',
    true,
    'mensual trimestral anual',
    'XLS',
    1,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'wb_wdi_2026_07',
    'World Development Indicators (July 2026)',
    'desarrollo mundial y paises',
    'demografia salud educacion empleo desigualdad medio ambiente y superficie por pais',
    'pais',
    'World Bank',
    'https://datatopics.worldbank.org/world-development-indicators/',
    'api',
    'CC-BY 4.0 con atribucion al World Bank (World Development Indicators)',
    true,
    'trimestral',
    'API JSON REST v2 paginada',
    2,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'eurostat_dissemination',
    'Eurostat — API de diseminacion (datos regionales NUTS)',
    'regiones europeas',
    'pib poblacion esperanza de vida paro y renta de los hogares por region NUTS',
    'ccaa provincia',
    'Eurostat (Comision Europea)',
    'https://ec.europa.eu/eurostat/web/main/data/database',
    'api',
    'Reutilizacion con atribucion a la Comision Europea (Decision 2011/833/UE)',
    true,
    'continua (cada dataset con su propio calendario)',
    'API JSON-stat 2.0 sin clave',
    2,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'ggdc_mpd_2023',
    'Maddison Project Database 2023',
    'paises',
    'pib per capita real y poblacion por pais desde el anio 1 dC hasta 2022',
    'pais',
    'Groningen Growth and Development Centre (University of Groningen)',
    'https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/maddison-project-database-2023',
    'download',
    'CC-BY 4.0 con atribucion a Bolt y Van Zanden (2024), Maddison Project Database version 2023',
    true,
    'por release (cada 3-5 anios)',
    'XLSX en Dataverse (DOI 10.34894/INZBF2)',
    2,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_weo_2026_04',
    'World Economic Outlook (April 2026)',
    'economia mundial y paises',
    'pib pib per capita ppp poblacion y proyecciones macro por pais',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/en/publications/weo/issues/2026/04/14/world-economic-outlook-april-2026',
    'api',
    'IMF WEO Database - reutilizacion con atribucion al FMI (World Economic Outlook Database April 2026)',
    true,
    'semestral',
    'API JSON DataMapper',
    2,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_fm_2026_04',
    'Fiscal Monitor (April 2026)',
    'finanzas publicas mundiales',
    'deuda publica saldo fiscal ingresos y gasto por pais',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/external/datamapper/datasets/FM',
    'api',
    'IMF FM Database - reutilizacion con atribucion al FMI (Fiscal Monitor (April 2026))',
    true,
    'semestral',
    'API JSON DataMapper',
    3,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_gdd_2025_09',
    'Global Debt Database (Sep 2025)',
    'deuda publica y privada mundial',
    'deuda de hogares empresas y gobierno por pais series largas',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/external/datamapper/datasets/GDD',
    'api',
    'IMF GDD Database - reutilizacion con atribucion al FMI (Global Debt Database (Sep 2025))',
    true,
    'anual',
    'API JSON DataMapper',
    3,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_ara_2026_05',
    'Assessing Reserve Adequacy (ARA)',
    'reservas internacionales',
    'metricas de adecuacion de reservas por pais',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/external/datamapper/datasets/ARA',
    'api',
    'IMF ARA Database - reutilizacion con atribucion al FMI (Assessing Reserve Adequacy (ARA))',
    true,
    'anual',
    'API JSON DataMapper',
    3,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_fpp_2025_12',
    'Public Finances in Modern History Database (Dec 2025)',
    'finanzas publicas historicas',
    'ingresos gasto y deuda publica en perspectiva historica por pais',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/external/datamapper/datasets/FPP',
    'api',
    'IMF FPP Database - reutilizacion con atribucion al FMI (Public Finances in Modern History Database (Dec 2025))',
    true,
    'anual',
    'API JSON DataMapper',
    3,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;
INSERT INTO raw.raw_sources (source_id, name, entity_scope, data_scope, territorial_level, provider, official_url, access_method, license, attribution_required, update_frequency, raw_format, priority, notes)
VALUES (
    'imf_afrreo_2026_04',
    'AFR Regional Economic Outlook (April 2026)',
    'economia de Africa subsahariana',
    'crecimiento inflacion fiscal y sector externo por pais africano',
    'pais',
    'International Monetary Fund',
    'https://www.imf.org/external/datamapper/datasets/AFRREO',
    'api',
    'IMF AFRREO Database - reutilizacion con atribucion al FMI (AFR Regional Economic Outlook (April 2026))',
    true,
    'semestral',
    'API JSON DataMapper',
    3,
    'Sembrada por la migracion 079 para poder registrar la evidencia de licencia. La fuente de verdad es catalogs/phase1_spain_sources.csv via cli catalog-load.'
)
ON CONFLICT (source_id) DO NOTHING;

-- ── 2. Evidencia citable ────────────────────────────────────────────────────
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'ine_datos_abiertos',
    'https://www.ine.es/ss/Satellite?L=es_ES&c=Page&cid=1254735849170&p=1254735849170&pagename=Ayuda%2FINELayout',
    'Aviso legal INE — Reutilización de la información contenida en este sitio web',
    $lic$Reutilización de la información contenida en este sitio web" de este aviso legal.
Los derechos de propiedad intelectual de esta web, su diseño gráfico y los códigos que la misma contiene son de titularidad del INE, a no ser que de forma específica se indique otra cosa diferente. Todos los signos y marcas distintivas están protegidos por la Ley y su uso no autorizado puede dar lugar al ejercicio de las acciones legales que procedan.
Calidad de la información
Los datos y otros materiales que aparecen en este servidor se han introducido siguiendo estrictos procedimientos de control de calidad; no obstante, pueden producirse errores por lo que las cifras ofrecidas en este sitio pueden en algún caso no ser correctas. Cuando se observa la existencia de datos erróneos, el INE procede a subsanarlos de inmediato y se advierte a los usuarios sobre la modificación realizada en la página más adecuada a cada caso. No obstante, no puede garantizarse que el contenido de este servidor web esté libre de errores. El usuario acepta expresamente conocer esta circunstancia.
El INE se reserva el derecho a realizar los cambios que procedan sin previo aviso, a fin de actualizar, corregir, añadir o modificar los contenidos alojados en este sitio web o su diseño.
La utilización de la información contenida en este sitio web se realizará por parte de los usuarios o agentes de la reutilización bajo su propia cuenta y riesgo, correspondiéndoles en exclusiva a ellos responder frente a terceros por daños que pudieran derivarse de ella.
Disponibilidad de la información
El INE no puede garantizar el funcionamiento de la red de comunicaciones y por tanto no asume responsabilidad alguna sobre la disponibilidad de este servidor. El servidor podrá ser desconectado sin previo aviso, aunque se intentará que las labores de mantenimiento programadas se realicen con el menor impacto posible y se procurará avisar del horario de ejecución de las mismas. El INE no se responsabiliza de ningún daño o perjuicio sufrido por el usuario que se derive del acceso a este servidor o del uso de información o aplicaciones en él contenidos.
Utilización de cookies
Este sitio web puede contener cookies u otros medios de naturaleza análoga que permitan o faciliten la navegación y que en ningún caso se utilizan para identificar la persona física usuaria del sitio web. Para más información puede consultar la Política de privacidad del INE.
Establecimiento de hiperenlaces
Los usuarios que se propongan establecer un hiperenlace entre su página web y la del INE deberán tener en cuenta lo siguiente:
La página web en la que se establezca el hiperenlace no podrá contener ninguna marca, denominación, logotipo, eslogan u otros signos distintivos pertenecientes al INE, excepto aquellos signos que formen parte del mismo hiperenlace.
La página web en la que se establezca el hiperenlace no contendrá informaciones o contenidos ilícitos, ni contrarios a cualesquiera derechos de terceros.
El establecimiento del hiperenlace no implica la existencia de relaciones entre el INE y el propietario de la página web en la que se establezca, ni la aceptación o aprobación por parte del INE de sus contenidos o servicios. Por lo tanto no se declarará ni se dará a entender que el INE ha autorizado expresamente el hiperenlace ni que supervisa o asume ninguno de los servicios ofrecidos.
El INE no se responsabiliza ni garantiza la calidad, exactitud, fiabilidad, corrección o moralidad de contenidos o servicios de la página desde la que se establece el hiperenlace. El usuario asume bajo su exclusiva responsabilidad las consecuencias, daños o acciones que pudieran derivarse del acceso a la página web del hiperenlace.
Reutilización de la información contenida en este sitio web
La información contenida en este sitio web procede de múltiples fuentes, por lo que el INE solo autoriza la reutilización de aquélla cuya fuente original sea el propio INE. Esta reutilización podrá tener objeto comercial o no comercial y se realizará siempre bajo las siguientes condiciones generales:
Se prohíbe expresamente desnaturalizar el sentido de la información.
Debe citarse la fuente de la información objeto de reutilización. Esta cita podrá realizarse de la siguiente manera: Fuente: Sitio web del INE: www.ine.es si no se realiza ningún tratamiento de los datos o bien: Elaboración propia con datos extraídos del sitio web del INE: www.ine.es en caso de que se realice tratamiento de los datos.
Debe mencionarse la fecha de la última actualización de la información objeto de reutilización, siempre y cuando estuviera incluida en el original.
No se podrá indicar, insinuar o sugerir que el INE participa, patrocina o apoya la reutilización que se lleve a cabo con la información.
El INE no será responsable del uso que de su información hagan los agentes reutilizadores. Tampoco será responsable de los daños materiales o sobre datos, ni de posibles perjuicios económicos provocados por el uso de la información reutilizada.
Esta licencia de uso se rige por las leyes españolas independientemente del entorno legal del usuario. Cualquier disputa que pueda surgir en la interpretación de este acuerdo se resolverá en los tribunales españoles.$lic$,
    'Elaboración propia con datos extraídos del sitio web del INE: www.ine.es',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "seccion": "Reutilización de la información contenida en este sitio web", "nota": "www.ine.es/aviso_legal es una SPA sin contenido servido; el texto vive en la pagina Satellite cid=1254735849170"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'ine_datos_abiertos'
      AND evidence_url = 'https://www.ine.es/ss/Satellite?L=es_ES&c=Page&cid=1254735849170&p=1254735849170&pagename=Ayuda%2FINELayout'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'sepe_paro_municipios',
    'https://www.sepe.es/HomeSepe/mas-informacion-contacto/aviso-legal.html',
    'Aviso legal SEPE — Condiciones generales para la reutilización (RD 1495/2011)',
    $lic$Obligatoriedad de las condiciones generales
Las presentes condiciones generales, disponibles con carácter permanente bajo http://www.datos.gob.es/avisolegal, vincularán a cualquier agente reutilizador por el mero hecho de hacer uso de los documentos sometidos a ellas.
Autorización de reutilización y cesión no exclusiva de derechos de propiedad intelectual.
Las presentes condiciones generales permiten la reutilización de los documentos sometidos a ellas para fines comerciales y no comerciales. Se entiende por reutilización el uso de documentos que obran en poder de los órganos de la Administración General del Estado y los demás organismos y entidades del sector público estatal referidos en el artículo 1.2 del Real Decreto 1495/2011, de 24 de octubre, por el que se desarrolla la Ley 37/2007, de 16 de noviembre, sobre reutilización de la información del sector público estatal, por personas físicas o jurídicas, con fines comerciales o no comerciales, siempre que dicho uso no constituya una actividad administrativa pública. La reutilización autorizada incluye, a modo ilustrativo, actividades como la copia, difusión, modificación, adaptación, extracción, reordenación y combinación de la información.
El concepto de documento es el establecido en el apartado 2 del artículo 3 de la Ley 37/2007, de 16 de noviembre, sobre reutilización de la información del sector público, por lo que comprende toda información cualquiera que sea su soporte material o electrónico así como su forma de expresión gráfica, sonora o en imagen utilizada, incluyendo, en consecuencia, también los datos en sus niveles más desagregados o “en bruto”.
Esta autorización conlleva, asimismo, la cesión gratuita y no exclusiva de los derechos de propiedad intelectual, en su caso, correspondientes a tales documentos, autorizándose la realización de actividades de reproducción, distribución, comunicación pública o transformación, necesarias para desarrollar la actividad de reutilización autorizada, en cualquier modalidad y bajo cualquier formato, para todo el mundo y por el plazo máximo permitido por la Ley.
De igual modo, el SEPE autoriza la descarga gratuita de los manuales, impresos, programas de ayuda y publicaciones informativas incluidos en la Web a efectos de su reproducción y distribución, salvo que se indique lo contrario de forma expresa en el propio sitio web.
Condiciones generales para la reutilización
Está prohibido desnaturalizar el sentido de la información.
Debe citarse la fuente de los documentos objeto de la reutilización. Esta cita podrá realizarse de la siguiente manera: "Origen de los datos: SEPE".
Debe mencionarse la fecha de la última actualización de los documentos objeto de la reutilización, siempre cuando estuviera incluida en el documento original.
No se podrá indicar, insinuar o sugerir que el SEPE, titular de la información reutilizada participa, patrocina o apoya la reutilización que se lleve a cabo con ella.
Deben conservarse, no alterarse ni suprimirse los metadatos sobre la fecha de actualización y las condiciones de reutilización aplicables incluidos, en su caso, en el documento puesto a disposición para su reutilización.$lic$,
    'Origen de los datos: SEPE',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "marco": "RD 1495/2011 y Ley 37/2007", "url_datos_verificada": "https://www.sepe.es/HomeSepe/que-es-el-sepe/estadisticas/datos-estadisticos/municipios.html"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'sepe_paro_municipios'
      AND evidence_url = 'https://www.sepe.es/HomeSepe/mas-informacion-contacto/aviso-legal.html'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'hacienda_central_informacion',
    'https://www.hacienda.gob.es/es-es/paginas/avisolegal.aspx',
    'Aviso legal Ministerio de Hacienda — Condiciones generales para la reutilización de información',
    $lic$Condiciones generales para la reutilización de información
 Obligatoriedad de las condiciones generales
Las presentes condiciones generales, disponibles con carácter permanente bajo www.datos.gob.es/avisolegal , vincularán a cualquier agente reutilizador por el mero hecho de hacer uso de los documentos sometidos a ellas. A estos efectos se entiende por agente reutilizador toda persona, física o jurídica que reutilice información del sector público, ya sea para fines comerciales o no comerciales.
 Autorización de reutilización y cesión no exclusiva de derechos de propiedad intelectual
Las presentes condiciones generales permiten la reutilización de los documentos sometidos a ellas para fines comerciales y no comerciales. Se entiende por reutilización el uso de documentos que obran en poder de los órganos de la Administración General del Estado y los demás organismos y entidades del sector público estatal referidos en el artículo 1.2 del Real Decreto 1495/2011, de 24 de octubre, por el que se desarrolla la Ley 37/2007, de 16 de noviembre, sobre reutilización de la información del sector público estatal, por personas físicas o jurídicas, con fines comerciales o no comerciales, siempre que dicho uso no constituya una actividad administrativa pública. La reutilización autorizada incluye, a modo ilustrativo, actividades como la copia, difusión, modificación, adaptación, extracción, reordenación y combinación de la información.
El concepto de documento es el establecido en el apartado 2 del artículo 3 de la Ley 37/2007, de 16 de noviembre, sobre reutilización de la información del sector público, por lo que comprende toda información cualquiera que sea su soporte material o electrónico así como su forma de expresión gráfica, sonora o en imagen utilizada, incluyendo, en consecuencia, también los datos en sus niveles más desagregados o "en bruto".
Esta autorización conlleva, asimismo, la cesión gratuita y no exclusiva de los derechos de propiedad intelectual, en su caso, correspondientes a tales documentos, autorizándose la realización de actividades de reproducción, distribución, comunicación pública o transformación, necesarias para desarrollar la actividad de reutilización autorizada, en cualquier modalidad y bajo cualquier formato, para todo el mundo y por el plazo máximo permitido por la Ley.
 Condiciones generales para la reutilización
Son de aplicación las siguientes condiciones generales para la reutilización de los documentos sometidos a ellas:
Está prohibido desnaturalizar el sentido de la información.
Debe citarse la fuente de los documentos objeto de la reutilización. Esta cita podrá realizarse de la siguiente manera: "Origen de los datos: Ministerio de Hacienda".
Debe mencionarse la fecha de la última actualización de los documentos objeto de la reutilización, siempre cuando estuviera incluida en el documento original.
No se podrá indicar, insinuar o sugerir que este Ministerio, titular de la información reutilizada participa, patrocina o apoya la reutilización que se lleve a cabo con ella. 
Deben conservarse, no alterarse ni suprimirse los metadatos sobre la fecha de actualización y las condiciones de reutilización aplicables incluidos, en su caso, en el documento puesto a disposición para su reutilización.
 Exclusión de responsabilidad 
La utilización de los conjuntos de datos se realizará por parte de los usuarios o agentes de la reutilización bajo su propia cuenta y riesgo, correspondiéndoles en exclusiva a ellos responder frente a terceros por daños que pudieran derivarse de ella.
Este Ministerio no será responsable del uso que de su información hagan los agentes reutilizadores ni tampoco de los daños sufridos o pérdidas económicas que, de forma directa o indirecta, produzcan o puedan producir perjuicios económicos, materiales o sobre datos, provocados por el uso de la información reutilizada.
Este Ministerio no garantiza la continuidad en la puesta a disposición de los documentos reutilizables, ni en contenido ni en forma, ni asume responsabilidades por cualquier error u omisión contenido en ellos.
 Responsabilidad del agente reutilizador
El agente reutilizador se halla sometido a la normativa aplicable en materia de reutilización de la información del sector público, incluyendo el régimen sancionador previsto en el artículo 11 de la Ley 37/2007, de 16 de noviembre, sobre reutilización de la información del sector público.$lic$,
    'Origen de los datos: Ministerio de Hacienda',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "marco": "RD 1495/2011 y Ley 37/2007", "nota": "las 217 dcat:Distribution del catalogo DCAT del Ministerio llevan dct:license vacio: la unica evidencia es el aviso legal del portal (verificado 2026-08-20)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'hacienda_central_informacion'
      AND evidence_url = 'https://www.hacienda.gob.es/es-es/paginas/avisolegal.aspx'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'wb_wdi_2026_07',
    'https://www.worldbank.org/ext/en/legal/terms-conditions/datasets',
    'World Bank — Terms of Use for Datasets (CC BY 4.0)',
    $lic$Licenses
You are encouraged to use the Datasets to benefit yourself and others in creative ways. You may extract, download, and make copies of the data contained in the Datasets, and you may share that data with third parties according to these terms of use.
Unless specifically labeled otherwise, these Datasets are provided to you under a Creative Commons Attribution 4.0 International License (CC BY 4.0), with the additional terms below. The basic terms may be accessed here. When you download or use the Datasets, you are agreeing to comply with the terms of a CC BY 4.0 license, and also agreeing to the following mandatory and binding addition:
Any and all disputes arising under this License that cannot be settled amicably shall be resolved in accordance with the following procedure:
Pursuant to a notice of mediation communicated by reasonable means by either You or the Licensor to the other, the dispute shall be submitted to non-binding mediation conducted in accordance with rules designated by the Licensor in the copyright notice published with the Work, or if none then in accordance with those communicated in the notice of mediation. The language used in the mediation proceedings shall be English unless otherwise agreed.
If any such dispute has not been settled within 45 days following the date on which the notice of mediation is provided, either You or the Licensor may, pursuant to a notice of arbitration communicated by reasonable means to the other, elect to have the dispute referred to and finally determined by arbitration. The arbitration shall be conducted in accordance with the rules designated by the Licensor in the copyright notice published with the Work, or if none then in accordance with the UNCITRAL Arbitration Rules as then in force. The arbitral tribunal shall consist of a sole arbitrator and the language of the proceedings shall be English unless otherwise agreed. The place of arbitration shall be where the Licensor has its headquarters. The arbitral proceedings shall be conducted remotely (e.g., via telephone conference or written submissions) whenever practicable
You agree to provide attribution to The World Bank and its data providers in the following format: The World Bank: Dataset name: Data source (if known). When sharing or facilitating access to the Datasets, you agree to include the same acknowledgment requirement in any sub-licenses of the data that you grant, and a requirement that any sub-licensees do the same. You may meet this requirement by providing the uniform resource locator (URL) of these terms of use.
You may use our application programming interfaces (“APIs”) to facilitate access to the Datasets, whether through a separate Web site or through another type of software application.

Exceptions for Some Third-Party Data
Some datasets and indicators are provided by third parties, and may not be redistributed or reused without the consent of the original data provider, or may be subject to terms and conditions that are different from those described above. Where applicable, these conditions are included in the dataset or indicator metadata.$lic$,
    'The World Bank: World Development Indicators',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "licencia": "CC BY 4.0 con clausula de mediacion/arbitraje", "nota": "excepcion de terceros: las MS.MIL.* (SIPRI/IISS) no se ingieren; VC.BTL.DETH es de UCDP (CC BY 4.0)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'wb_wdi_2026_07'
      AND evidence_url = 'https://www.worldbank.org/ext/en/legal/terms-conditions/datasets'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'eurostat_dissemination',
    'https://ec.europa.eu/eurostat/web/main/help/copyright-notice',
    'Eurostat — Copyright notice and free re-use of data (Decision 2011/833/EU)',
    $lic$General principles
The copyright for the editorial content of this website, which is owned by the EU, is licensed under the Creative Commons Attribution 4.0 International licence. 
 This means that you can re-use the content provided you acknowledge the source and indicate any changes you have made. You may be required to clear additional rights if certain content depicts identifiable private individuals or includes third-party works.
Reuse of statistical data, metadata, publications, and other dissemination tools published on this website for commercial or non-commercial purposes is authorised provided the source is acknowledged. The reuse policy of the European Commission is implemented by the Decision of 12 December 2011.
These general principles can be subject to conditions which may be specified in individual copyright notices. Therefore, users are advised to refer to the copyright information on the individual documents.
Exceptions to these general principles are listed below.
Exceptions
The permission granted above does not extend to any material whose copyright is identified as belonging to a third-party, such as photos or illustrations from copyright holders other than the European Union. In these circumstances, authorisation must be obtained from the relevant copyright holder(s).
Logos and trademarks are excluded from the above mentioned general permission, except if they are redistributed as an integral part of a Eurostat publication and if the publication is redistributed unchanged.
When reuse involves translations of publications or modifications to the data or text, this must be stated clearly to the end user of the information. A disclaimer regarding the non-responsibility of Eurostat shall be included.
When reuse involves translations of publications, the following copyright information and disclaimer shall be added:
First published in English (or other language) as ‘Title of the publication’
by Eurostat on the European Union's official website 'Europa'
 © European Union, year
 Translator: XXXXX
Xxxx (Language of the translation) translation: © copyrightholder (translator), year of the translation
 The translation is the sole responsibility of the author or authors of the translation. In the event of any discrepancy between the original work and the translation, only the text of original work shall be considered valid.
The following Eurostat data and documents may not be reused for commercial purposes, but non-commercial reuse is possible without restriction:
Data identified as belonging to sources other than Eurostat. All data published on Eurostat's website can be regarded as belonging to Eurostat for the purpose of their reuse, with the exceptions stated below, or if it is explicitly stated otherwise.
Publications or documents where the copyright belongs partly or fully to other organisations, for example concerning co-publications between Eurostat and other publishers.
Data for countries other than:
Member States of the European Union (EU)
Member States of the European Free Trade Association (EFTA)
official EU acceding and candidate countries.
Examples are data for the United States of America, Japan or China. In such cases, the user will need to eliminate these data from the tables before reusing them commercially.
Trade data originating from Liechtenstein and Switzerland (as declaring countries), from 1995 onwards, and concerning the following commodity classifications: HS, SITC, BEC, NSTR and national commodity classifications. Thus it is, for example, not allowed to sell export/import data declared by Switzerland (concerning the above named commodity classifications). However, it is allowed to sell Swiss export / import data declared by an EU Member State (but see below a similar exception for Austria).
Trade data originating from Austria (as a declaring country) for a level of detail of the Combined Nomenclature of 8 digits; again, it is not allowed to sell export/import declared by Austria (concerning the above named commodity classifications), but it is allowed to sell Austrian export / import data declared by another EU Member State.
How to re-use Eurostat material for commercial purposes
There is no special procedure or requirement for a written licence. Just download the material and use it, unless the material is listed in the exceptions above.

How to cite Eurostat products
Datasets
Source: [digital object identifier (DOI) number of the Eurostat dataset], [access date]$lic$,
    'Source: Eurostat',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "marco": "Commission Decision 2011/833/EU (EUR-Lex CELEX:32011D0833, art. 4: reuse for commercial or non-commercial purposes)", "nota": "los datos de paises que no sean UE/EFTA/candidatos NO son de uso comercial; todo lo ingerido son NUTS 2/3 de Espana"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'eurostat_dissemination'
      AND evidence_url = 'https://ec.europa.eu/eurostat/web/main/help/copyright-notice'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'ggdc_mpd_2023',
    'https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/maddison-project-database-2023',
    'Maddison Project Database 2023 — Creative Commons Attribution 4.0 International',
    $lic$Attribution requirement
All original papers must be cited when:
the data is shown in any graphical form
subsets of the full dataset that include less than a dozen (12) countries are used for statistical analysis or any other purposes
A list of original papers can be found in the source sheet of the database. When neither a) or b) apply, then the MPD as a whole should be cited.
MPD version 2023: Bolt, Jutta and Jan Luiten van Zanden (2024), "Maddison style estimates of the evolution of the world economy: A new 2023 update", Journal of Economic Surveys, 1–41. DOI: 10.1111/joes.12618”.
License and funding 
Maddison Project Database, version 2023 by Jutta Bolt and Jan Luiten van Zanden is licensed under a Creative Commons Attribution 4.0 International License.$lic$,
    'MPD version 2023: Bolt, Jutta and Jan Luiten van Zanden (2024), “Maddison style estimates of the evolution of the world economy: A new 2023 update”, Journal of Economic Surveys, 1–41. DOI: 10.1111/joes.12618',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo", "dataverse": "https://doi.org/10.34894/INZBF2", "dataverse_license": {"name": "CC-BY-4.0", "uri": "http://creativecommons.org/licenses/by/4.0"}, "nota": "la API de DataverseNL devuelve la licencia CC-BY-4.0 en latestVersion.license (version 1, 2024-04-26)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'ggdc_mpd_2023'
      AND evidence_url = 'https://www.rug.nl/ggdc/historicaldevelopment/maddison/releases/maddison-project-database-2023'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'ohm_openhistoricalmap',
    'https://www.openhistoricalmap.org/copyright',
    'OpenHistoricalMap — Copyright and License (CC0 1.0)',
    $lic$OpenHistoricalMap is a collection of open geospatial data.
Except where otherwise noted, OpenHistoricalMap data is dedicated to the public domain under a Creative Commons CC0 dedication.
To the extent that what you use is in the public domain, you are free to copy, distribute, transmit, and adapt it for any purpose, without any restrictions.
 The OpenHistoricalMap database incorporates some individual map features under copyright.
These features are available under an open license, such as Creative Commons Attribution (CC BY) or Creative Commons Attribution-ShareAlike (CC BY-SA), as noted in license=* tags on individual elements.
To the extent that you use any significant portion of the database that is covered by a “share alike” license, you should respect the terms of this license in your own adaptation.

How to credit OpenHistoricalMap
Map data courtesy of the OpenHistoricalMap project, in the public domain unless otherwise noted.$lic$,
    'Map data courtesy of the OpenHistoricalMap project, in the public domain unless otherwise noted.',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl en vivo (locale=en; la pagina avisa de que en caso de conflicto prevalece la version inglesa)", "nota": "CC0 a nivel de base de datos; elementos sueltos pueden llevar license=* CC BY o CC BY-SA. Este modelo clasifica la FUENTE; una excepcion por elemento no cabe en el (se anota, no se corta: es geometria)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'ohm_openhistoricalmap'
      AND evidence_url = 'https://www.openhistoricalmap.org/copyright'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_weo_2026_04',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, World Economic Outlook database (April 2026), https://www.imf.org/external/datamapper/datasets/WEO',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_weo_2026_04'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_fm_2026_04',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, Fiscal Monitor (April 2026), https://www.imf.org/external/datamapper/datasets/FM',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_fm_2026_04'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_gdd_2025_09',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, Global Debt Database (September 2025), https://www.imf.org/external/datamapper/datasets/GDD',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_gdd_2025_09'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_ara_2026_05',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, Assessing Reserve Adequacy (ARA), https://www.imf.org/external/datamapper/datasets/ARA',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_ara_2026_05'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_fpp_2025_12',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, Public Finances in Modern History Database (December 2025), https://www.imf.org/external/datamapper/datasets/FPP',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_fpp_2025_12'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);
INSERT INTO raw.raw_license_evidence (
    source_id, evidence_url, license_name, license_text, attribution_text, captured_by, metadata
)
SELECT
    'imf_afrreo_2026_04',
    'https://www.imf.org/en/About/copyright-and-terms',
    'IMF Copyright and Usage — The Use of IMF Data',
    $lic$Notwithstanding the general prohibition on the commercial use of IMF Content, with respect to published statistical data made available on IMF Sites, the following special terms shall govern. 
For the purposes of these special terms, the term “Data” refers to any published statistical data produced or curated by the IMF. In particular, “Data” refers to the following: 
IMF Statistical Data, including but not limited to, International Financial Statistics (IFS), Balance of Payments (BOP), Direction of Trade (DOT), and Government Finance Statistics (GFS); 
World Economic Outlook database; 
Primary Commodity Prices; 
IMF Financial Data; 
Exchange Rate Data; and 
Most statistical data available on www.IMF.org, www.data.IMF.org, or the iData Portal that explicitly identify the International Monetary Fund as the source. 
Note:
 Some statistical products may incorporate information from third parties and may have separate terms and conditions for usage. 
You may download, extract, copy, create derivative works, publish, distribute, and use Data obtained from IMF Sites, subject to the following conditions: 
Whether obtained directly from the IMF or another party, when Data is distributed or reproduced in any manner, it must appear accurately with attribution to the IMF as the source, e.g. “Source: International Monetary Fund, Database Name, <<link to the dataset>>.” 
Users shall not infringe upon the integrity of the Data and in particular shall refrain from any act of alteration of the Data that intentionally affects its nature or accuracy. If the Data is materially transformed by the User, this must be stated explicitly along with the required source citation. 
Users who make IMF Data available to other Users through any type of distribution or download environment agree to take reasonable efforts to communicate and promote compliance by their users with these terms. 
If IMF Data is sold by Users as a standalone product, sellers must inform purchasers that the Data is available free of charge from the IMF. 
The Data is provided to Users “as is” and without warranty of any kind, either express or implied, including, without limitation, warranties of merchantability, fitness for a particular purpose, and noninfringement. 
The policy of free access and free reuse of IMF Data does not imply a right to obtain confidential or any unpublished data, over which the IMF reserves all rights. 
Except as stated in this Section on Data Usage, all other terms set forth in the general terms and conditions shall continue to apply to use of IMF Data. 
For any potential commercial reuse of IMF Data, please email copyright@imf.org to request permission.$lic$,
    'Source: International Monetary Fund, Regional Economic Outlook: Sub-Saharan Africa (April 2026), https://www.imf.org/external/datamapper/datasets/AFRREO',
    'agente-dev/verificacion-2026-09-14',
    '{"metodo": "curl del snapshot de Wayback Machine (imf.org devuelve 403 a este servidor)", "wayback": "https://web.archive.org/web/20260625061819/https://www.imf.org/en/about/copyright-and-terms", "efectivo": "October 11, 2024", "seccion": "The Use of IMF Data", "conclusion": "redistribuir, derivar y publicar permitidos con atribucion; el uso COMERCIAL exige permiso escrito (copyright@imf.org)"}'::jsonb
WHERE NOT EXISTS (
    SELECT 1 FROM raw.raw_license_evidence
    WHERE source_id = 'imf_afrreo_2026_04'
      AND evidence_url = 'https://www.imf.org/en/About/copyright-and-terms'
);

-- ── 3. Clasificacion de la BD dev (idempotente; `manual` se respeta) ────────
UPDATE raw.raw_sources rs
   SET redistribuible = v.redistribuible,
       derivable      = v.derivable,
       comercial      = v.comercial,
       copyleft       = v.copyleft,
       licencia_clasificacion = 'evidencia',
       licencia_evidencia_id  = (SELECT max(e.id) FROM raw.raw_license_evidence e
                                  WHERE e.source_id = rs.source_id)
  FROM (VALUES
        ('ine_datos_abiertos', true, true, true, false),
        ('sepe_paro_municipios', true, true, true, false),
        ('hacienda_central_informacion', true, true, true, false),
        ('wb_wdi_2026_07', true, true, true, false),
        ('eurostat_dissemination', true, true, true, false),
        ('ggdc_mpd_2023', true, true, true, false),
        ('ohm_openhistoricalmap', true, true, true, false),
        ('imf_weo_2026_04', true, true, false, false),
        ('imf_fm_2026_04', true, true, false, false),
        ('imf_gdd_2025_09', true, true, false, false),
        ('imf_ara_2026_05', true, true, false, false),
        ('imf_fpp_2025_12', true, true, false, false),
        ('imf_afrreo_2026_04', true, true, false, false)
       ) AS v(source_id, redistribuible, derivable, comercial, copyleft)
 WHERE v.source_id = rs.source_id
   AND rs.licencia_clasificacion IS DISTINCT FROM 'manual'
   AND EXISTS (SELECT 1 FROM raw.raw_license_evidence e WHERE e.source_id = rs.source_id);

-- ── 4. Verificacion ─────────────────────────────────────────────────────────
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE ingestion_status = 'active' AND licencia_clasificacion IS DISTINCT FROM 'evidencia';
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 079: % fuentes activas siguen sin evidencia', n;
    END IF;
    SELECT count(*) INTO n FROM raw.raw_sources
     WHERE source_id LIKE 'imf\_%' AND comercial IS DISTINCT FROM false;
    IF n <> 0 THEN
        RAISE EXCEPTION 'Migracion 079: % fuentes del FMI sin comercial=false', n;
    END IF;
END $$;
