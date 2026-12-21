# Ingesta Banco Mundial — World Development Indicators (por país)

Trae al esquema canónico `indicadores` los datos **demográficos y sociales** del
**World Development Indicators** del Banco Mundial para países soberanos,
reutilizando el mismo pipeline, raw-lake y gate de licencia que la
[ingesta INE](./ingesta-ine.md) y la [ingesta FMI](./ingesta-imf.md).

Es la fuente por la que el nivel `pais` deja de ser solo macro-fiscal: antes de
esto tenía 198 países con geometría y 23 indicadores, **todos** del FMI, así que
el mapa mundial solo sabía pintar dinero. El WDI usa la MISMA clave territorial
(ISO 3166-1 alpha-3 → `world.country.iso_a3`), así que entra sin tocar geometría
ni modelo de datos.

## Qué se carga

13 series (migración `044_indicadores_wdi`), anuales, 1960→último año publicado:

| Código WDI | Indicador (`indicadores.indicador`) | Unidad | Agregación |
|---|---|---|---|
| `SP.POP.TOTL` | `poblacion` *(ya existía)* | personas | suma |
| `AG.LND.TOTL.K2` | `superficie` | km² | **suma** |
| `EN.POP.DNST` | `densidad` | hab./km² | media ponderada por `superficie` |
| `SP.DYN.LE00.IN` | `esperanza_vida` | años | media ponderada por población |
| `SP.DYN.TFRT.IN` | `fecundidad` | hijos por mujer | media ponderada por población |
| `SP.POP.65UP.TO.ZS` | `poblacion_65_mas_pct` | % de la población | media ponderada por población |
| `SP.URB.TOTL.IN.ZS` | `poblacion_urbana_pct` | % de la población | media ponderada por población |
| `IT.NET.USER.ZS` | `uso_internet_pct` | % de la población | media ponderada por población |
| `SI.POV.GINI` | `gini` | índice 0-100 | media ponderada por población |
| `SL.UEM.TOTL.ZS` | `tasa_paro_oit` | % de la población activa | media ponderada por población |
| `EN.GHG.CO2.PC.CE.AR5` | `co2_per_capita` | t per cápita | media ponderada por población |
| `SE.XPD.TOTL.GD.ZS` | `gasto_educacion_pct_pib` | % del PIB | media ponderada por **PIB** |
| `SH.XPD.CHEX.GD.ZS` | `gasto_sanitario_pct_pib` | % del PIB | media ponderada por **PIB** |

**`superficie` es el único sumable de la tanda.** El resto son tasas, porcentajes
o ratios; la regla de cada uno está en `INDICADOR_AGG`
(`web/lib/core/indicadores.ts` de la app), y los que no aparezcan ahí se suman por
defecto — que para un porcentaje es una cifra falsa y silenciosa.

Dos avisos de taxonomía que no conviene deshacer:

- **`tasa_paro_oit` NO es `epa_tasa_paro`.** Aquel es la EPA del INE (encuesta,
  nivel CCAA); este es la estimación modelizada de la OIT por país. Mezclarlos
  repetiría el choque que la migración 035 deshizo en `pib`.
- **`EN.ATM.CO2E.PC` está muerto** (el código clásico de CO2 devuelve sin datos).
  La serie viva es `EN.GHG.CO2.PC.CE.AR5`.

## Origen, licencia y gate

Fuente: **World Bank API v2** — `https://api.worldbank.org/v2` — pública, **sin
API key**, HTTP 200 con el UA identificable de `net.PoliteSession`. Licencia
**CC-BY 4.0 con atribución al World Bank**, que viaja hasta la capa de
explotación (`atribucion_requerida=true`).

Una fuente **por vintage**: `source_id = wb_wdi_2026_07`, tomado del
`lastupdated` que declara la propia base (`2026-07-13`). El dataset estable es
`wb_wdi` y su edición vigente se da de alta en la migración 044 (ver más abajo).

## La diferencia real con el FMI: esta API PAGINA

El DataMapper del FMI devuelve un indicador entero en una petición. El Banco
Mundial devuelve **50 filas por página** por defecto — 350 páginas para un
indicador con todos los países y todos los años — y declara
`page`/`pages`/`per_page`/`total` en el **primer elemento** de la respuesta,
que es un array `[metadatos, filas]`.

`sources/worldbank.py` recorre las páginas con `PoliteSession` y `per_page` alto
(`PER_PAGE_DEFAULT = 5000`: ~4 peticiones por indicador en vez de 350) y produce
**un solo blob por indicador**, no una petición por país. El raw lake lo exige:
un `raw_snapshots` es una captura completa y verificable, no 200 fragmentos.

Tres decisiones del cliente que conviene conocer:

1. **El blob es estable byte a byte** (`sort_keys`), así que el `snapshot_hash`
   solo cambia si cambian los datos. Reingerir sin novedades no crea snapshot.
2. **Una captura incompleta no se publica.** Si las filas recibidas no cuadran
   con el `total` declarado, se lanza: un indicador a medias es indistinguible
   de «estos países no tienen dato» mirando la coropleta.
3. **Se reintenta el 400 esporádico.** Medido el 2026-08-12: 1 de ~160
   peticiones idénticas devolvió 400, y las 104 siguientes fueron 200 — no es ni
   el `per_page` ni el ritmo, es un fallo del proveedor. Sin reintento, ese 400
   aislado aborta el indicador entero, y como ocurre en la CAPTURA no queda ni
   `normalization_run` al que colgarlo. Se acota a esta fuente en vez de tocar
   `net.RETRY_STATUS`, compartida con el INE y el FMI, donde un 400 sí es un
   error real.

Los agregados (World, Euro area, regiones, grupos de renta…) se **filtran** por
no estar en `world.country`. Los cinco grupos de renta llegan además sin
`countryiso3code`, y el parser los descarta antes: sin clave territorial no hay
serie que publicar ni nada que investigar.

## Cómo ejecutar

```bash
# 0) Migraciones (códigos nuevos + alta del dataset en el Gestor de datos activos)
docker compose --profile tools run --rm migrate up

# 1) Cargar la fuente en raw.raw_sources (gate de licencia)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli catalog-load

# 2) Ingesta (las 13 series, o filtra con --serie/--indicador)
docker compose --profile tools run --rm ingest \
    python -m datamaps_ingest.cli series-ingest --source wb_wdi_2026_07
```

Idempotente: repetir no duplica (snapshot por hash; observación por
`(serie, nivel, codigo_ine, periodo)`). Medido en la BD de dev: **184.470
observaciones**, 215 países admitidos, 45 agregados filtrados, 0 huérfanas.

## El alta en el Gestor de datos activos (fácil de olvidar)

La migración 043 sembró `indicadores.dataset` y `dataset_version` como **backfill
de una sola vez**, y **ningún código las crea después**. Una fuente nueva que no
se dé de alta ahí ingiere y publica datos pero no aparece en el Gestor, y sus
observaciones salen de `v_observacion` con `dataset` a NULL.

Por eso la 044 crea `dataset('wb_wdi')` y su `dataset_version` vigente. Y como
`dataset_version.source_id` tiene FK contra `raw.raw_sources` —que puebla
`catalog-load`, no una migración— la 044 siembra antes una fila **mínima** de la
fuente con `ON CONFLICT DO NOTHING`, para que el alta funcione se aplique la
migración antes o después del `catalog-load`. El CSV sigue siendo la fuente de
verdad: el `catalog-load` posterior la actualiza.

## `poblacion`: dos datasets, sin ambigüedad

El WDI también publica población (`SP.POP.TOTL`, en personas). A nivel `pais`
pasan a servirla dos datasets, pero **no es ambiguo**: la 043 ya fijó
`preferencia_dato('poblacion','pais') = imf_weo`, así que el número por defecto
no cambia y el WDI queda como alternativa explícita.

Conviene saber que **la serie del WEO sigue almacenada en millones** (se ingirió
antes de que existieran `unidad_canonica`/`factor_canonico` y no se ha
reingerido), mientras que la del WDI está en personas, que es la unidad canónica
declarada. Cambiar la preferencia —o reingerir el WEO— es una decisión de
política de dato pendiente, no un efecto colateral de esta ingesta: tocarla
mueve también el `factorEsperado` de las identidades `pib = población × PIB pc`
de la app, calibradas hoy sobre millones.

## Descubrir todo lo que publica el WDI (S0)

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-discover --source wb_wdi_2026_07 --solo-nuevas
```

Enumera los **~1.500 indicadores de la base WDI** vía `/v2/source/2/indicator`.
Se pide por base, no el catálogo completo de la API (~29.500 entradas de 71
bases): las otras bases tienen otra licencia y otra atribución, así que
proponerlas aquí sería proponer publicar algo cuyo permiso no se ha comprobado.

## Añadir otro vintage

Nueva fila en `phase1_spain_sources.csv` con `source_id = wb_wdi_2027_01`, su
`WorldBankSource(...)` en `indicadores.py`, las filas del nuevo `source_id` en
`series_catalog.csv` y una migración que dé de alta la `dataset_version` nueva
marcando la anterior como `historico` (el índice único parcial
`ux_dataset_version_vigente` impide que haya dos vigentes a la vez).
