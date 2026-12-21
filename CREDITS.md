# Créditos y licencias de los datos

## Qué cubre cada licencia

- El **código** de este repositorio es MIT ([`LICENSE`](LICENSE)).
- Los **datos de terceros** no son MIT: conservan la licencia de su fuente. Esto vale para
  lo que la ingesta descarga y carga en la base de datos (el repositorio no lo contiene) y
  para lo poco de terceros que sí viaja en el repositorio, que se lista abajo.
- La licencia y las condiciones de cada fuente que se ingiere están en
  `ingest/catalogs/phase1_spain_sources.csv` (y, ya cargadas, en `raw.raw_sources` y
  `raw.raw_license_evidence`). Una fuente sin licencia clasificada no se sirve.

## Datos de terceros incluidos en este repositorio

Son **recortes mínimos para los tests** (unas pocas filas o entidades por fuente; no sirven
como dataset) y algunos catálogos derivados. En los recortes electorales, los datos
personales de los candidatos están sustituidos por valores de relleno. Rutas relativas a `ingest/tests/fixtures/`
salvo que se diga otra cosa.

### Con condiciones propias (léelas antes de reutilizarlos)

| Ruta | Fuente | Licencia | Atribución y cambios |
|---|---|---|---|
| `cshapes/` | [CShapes 2.0](https://icr.ethz.ch/data/cshapes/) | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): **no comercial**, compartir igual | Schvitz et al. (2022), cita completa abajo. 33 filas; geometría simplificada. Detalle en `cshapes/README.md` |
| `historical_basemaps/` | [Historical Basemaps](https://github.com/aourednik/historical-basemaps), commit `4b5039e` | [GPL-3.0](LICENSES/GPL-3.0.txt), copyleft; el autor pide no usarlo comercialmente | «Historical Basemaps, A. Ourednik et al., GPL-3.0». Solo las features de Fiji y Tuvalu son reales; el resto es sintético. Detalle en `historical_basemaps/README.md` |
| `cliopatria/` | [Cliopatria](https://github.com/Seshat-Global-History-Databank/cliopatria) v0.2.1 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | «Cliopatria, Seshat Global History Databank, v0.2.1, CC BY 4.0»; Bennett et al., *Scientific Data* 12, 247 (2025). 33 filas; geometría simplificada. Detalle en `cliopatria/README.md` |
| `esatlas/`; el contorno de España de `geo.nacion` en `db/baseline/semillas.sql` | Límites administrativos del [IGN/CNIG](https://centrodedescargas.cnig.es/), empaquetados por [es-atlas](https://github.com/martgnz/es-atlas) 0.6.0 | Datos: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Empaquetado es-atlas: [MIT](LICENSES/es-atlas-MIT.txt) | «© Instituto Geográfico Nacional de España»; es-atlas © Martín González. Los tres TopoJSON, sin cambios (sha256 en `esatlas/README.md`); `geo.nacion` es la unión de las comunidades autónomas |

### Datos públicos con atribución

| Ruta | Fuente | Condiciones | Atribución |
|---|---|---|---|
| `mir_congreso_recorte/`, `mir_es_2019_recorte/` | Ministerio del Interior, [Infoelectoral](https://infoelectoral.interior.gob.es/) | Reutilización de información del sector público (Ley 37/2007) | «Fuente: Ministerio del Interior». Recortes de los ficheros `.DAT`; los nombres de candidatos están sustituidos |
| `ine_tabla_sample.json` | Instituto Nacional de Estadística | Condiciones de reutilización del INE | «Fuente: INE, www.ine.es» |
| `bde_*_recorte.csv` | Banco de España | Política de reutilización del Banco de España | «Fuente: Banco de España» |
| `sepe_paro_*` | Servicio Público de Empleo Estatal | Ley 37/2007 y RD 1495/2011 | «Fuente: SEPE» |
| `hacienda_presupuestos_*` | Ministerio de Hacienda | Ley 37/2007 | «Fuente: Ministerio de Hacienda» |
| `eurostat_*_recorte.json` | Eurostat | Reutilización autorizada con mención de la fuente (Decisión 2011/833/UE) | «Fuente: Eurostat» |
| `ecb_exr_recorte.csv` | Banco Central Europeo | Reutilización con cita y sin modificar las estadísticas | «Fuente: BCE». Recorte de filas; valores sin modificar |
| `bis_cbpol_recorte.csv` | Bank for International Settlements | Condiciones de uso de las estadísticas del BIS | «Fuente: BIS» |
| `ilo_une_recorte.csv` | OIT, ILOSTAT | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | «Fuente: OIT, ILOSTAT» |
| `ember_monthly_recorte.csv` | [Ember](https://ember-energy.org/) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | «Fuente: Ember» |
| `worldbank_wdi_gini_paginas.json` | Banco Mundial, World Development Indicators | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | «Fuente: Banco Mundial, WDI» |
| `imf_weo_sample.json`, `imf_sdmx_weo_recorte.xml`, `vigilancia/imf_indicators.json` | Fondo Monetario Internacional | Condiciones de uso de los datos del FMI: reutilización con atribución; **uso comercial solo con permiso** | «Fuente: FMI». Muestras de pocas series y metadatos de la API |
| `eia_intl_recorte.zip` | U.S. Energy Information Administration | Dominio público (obra del Gobierno federal de EE. UU.) | «Fuente: U.S. EIA» |
| `de_kerg2_2021_recorte.csv` | Die Bundeswahlleiterin | [dl-de/by-2-0](https://www.govdata.de/dl-de/by-2-0) | «© Die Bundeswahlleiterin, Wiesbaden 2021». Recorte |
| `fr_legislatives_*` | Ministère de l'Intérieur, vía data.gouv.fr | [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/) | «Source : Ministère de l'Intérieur». Recorte; nombres de candidatos sustituidos |
| `cz_ps2025_recorte/` | Český statistický úřad (volby.cz) | Datos abiertos con atribución | «Zdroj: ČSÚ». Recorte; nombre, título, edad, profesión y residencia de los candidatos sustituidos |
| `it_camera_2018_recorte/`, `it_camera_2022_recorte/` | Ministero dell'Interno, Eligendo | Datos abiertos del Ministerio. La licencia exacta está **inferida** (IODL 2.0 / CC BY) y pendiente de confirmar | «Fonte: Ministero dell'Interno». Recorte; nombre, fecha y lugar de nacimiento de los candidatos sustituidos |
| `pt_resultados_legislativas_recorte.csv` | [Central de Dados](https://github.com/centraldedados/eleicoes-legislativas) (datos de la CNE) | Resultados electorales oficiales republicados; licencia del repositorio **pendiente de confirmar** | «Fonte: CNE, vía Central de Dados». Recorte |
| `pt_mai_2024_recorte/` | Secretaria-Geral do MAI, [eleicoes.mai.gov.pt](https://www.eleicoes.mai.gov.pt/) | Resultados electorales oficiales; condiciones de reutilización **pendientes de confirmar** | «Fonte: SGMAI». Tres territorios |

### Dominio público o CC0

| Ruta | Fuente | Licencia |
|---|---|---|
| `gobiernos/`, `relaciones_hist/`; `ingest/catalogs/cliopatria_wikidata.csv`; los QID y fechas citados en `ingest/catalogs/hist_*.csv` y `gobierno_unidades.csv` | [Wikidata](https://www.wikidata.org/) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| `ingest/catalogs/hist_lindes/chile_1898_puna.geojson` | Derivada de [OpenHistoricalMap](https://www.openhistoricalmap.org) (procedimiento en `docs/ingesta-ohm.md`) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| `chronoatlas/` | Instantánea **sintética** con la forma de [ChronoAtlas](https://github.com/chronoatlas-org/chronoatlas) | CC0 1.0 |

### Elaboración propia

`elecciones_indice/`, `familias_sigla_app.json`, `fecha_de_periodo.tsv`,
`reparto_proxy_casos.json`, `vigilancia/dataverse_mpd.json` (respuesta de juguete con la forma
de la API de Dataverse) y los catálogos editoriales de `ingest/catalogs/` (fuentes, series,
calendario, traducciones, colores, soberanía, lindes y relaciones editoriales) son del
proyecto. Los catálogos citan nombres, códigos y condiciones de licencia de las fuentes; las
semillas de `db/baseline/semillas.sql` incluyen además citas literales breves de avisos
legales, cada una con su URL, como evidencia de licencia.

### Lo que no se redistribuye

El índice de fuentes electorales de [Poliwave](https://www.poliwave.com/about/sources)
(«all rights reserved») **no está en este repositorio**. El cargador
`elecciones-fuentes-load` espera una copia que aporta quien lo use, respetando las
condiciones de su autor (`docs/ingesta-elecciones.md`).

Si eres titular de alguno de estos datos y crees que su uso aquí no respeta tus
condiciones, abre una *issue* en el repositorio y se corrige o se retira.

## Fuentes de fronteras históricas

Cada fuente vive en su propia interpretación de `hist.*`. No se mezclan entre sí ni con OpenHistoricalMap, y solo la
interpretación por defecto alimenta derivados (espejo `geo.*`, cobertura, reparto, lindes editoriales). Lo que hay que
enseñar lo dice `hist.v_interpretacion_licencia`, que es lo que lee la web.

| Fuente | Versión fijada | Licencia | Condiciones | Atribución que se enseña |
|---|---|---|---|---|
| [OpenHistoricalMap](https://www.openhistoricalmap.org) | sincronización continua | CC0 1.0 | Ninguna; interpretación por defecto | OpenHistoricalMap contributors |
| [Cliopatria](https://github.com/Seshat-Global-History-Databank/cliopatria) ([DOI](https://doi.org/10.5281/zenodo.23128623)) | tag v0.2.1, commit `5f43337`, sha256 `e10a4e42…` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Atribución, enlace a la licencia e indicar los cambios | Cliopatria, Seshat Global History Databank, v0.2.1, CC BY 4.0 — modificado: simplificado y fechas convertidas |
| [CShapes 2.0](https://icr.ethz.ch/data/cshapes/) ([artículo](https://doi.org/10.1177/00220027211013563)) | sha256 `384b1ea9…`; paquete R de CRAN, sha256 `7a269742…` | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) | **No comercial** y compartir igual. Aislada. Apagada salvo `DATAMAPS_PERMITIR_NO_COMERCIAL=true`. Las columnas `status`, `owner` y `b_def` salen del paquete R, que declara GPL (>= 2): se tratan como CC BY-NC-SA 4.0 y la ambigüedad sigue abierta | CShapes 2.0 (Schvitz et al. 2022, Journal of Conflict Resolution), CC BY-NC-SA 4.0, uso no comercial |
| [Historical Basemaps](https://github.com/aourednik/historical-basemaps) | commit `4b5039e`, con el sha256 de cada fichero | [GPL-3.0](https://www.gnu.org/licenses/gpl-3.0.html) | Copyleft. El autor pide no usarlo comercialmente ([issue 76](https://github.com/aourednik/historical-basemaps/issues/76)), así que se trata como **no comercial**. Aislada. Apagada salvo `DATAMAPS_PERMITIR_NO_COMERCIAL=true`. `world_1492` no se carga: procedencia sin verificar (posible Native Land) | Historical Basemaps, A. Ourednik et al., GPL-3.0 |
| [ChronoAtlas](https://github.com/chronoatlas-org/chronoatlas) | commit `4df9d52` | Datos propios [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/); código MIT | Solo se ingiere lo propio. Sus cruces (`staging.hist_cruce`) heredan la licencia de su carpeta: CC BY 4.0 los de Cliopatria y CC BY-NC-SA 4.0 los de CShapes | ChronoAtlas, datos propios CC0 1.0 |

Cita que piden los autores de CShapes: Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and
Kristian Skrede Gleditsch. 2022. "Mapping The International System, 1886-2017: The CShapes 2.0 Dataset." *Journal of
Conflict Resolution* 66(1): 144–61.

Las evidencias de licencia (URL, texto literal y fecha de lectura) están en `raw.raw_license_evidence`.
