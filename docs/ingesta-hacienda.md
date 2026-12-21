# Ingesta Hacienda — presupuestos municipales (CONPREL)

Fuente que llena `presupuesto` (`Presupuesto / gasto público`), un código que ya existía,
ya estaba clasificado como `suma` en la app y tenía cero observaciones. Es la primera
fuente de **finanzas públicas** del catálogo, y la única magnitud fiscal a nivel
`municipio`: provincia, CCAA y nacional se llenan solo por rollup de abajo a arriba, sin
ingerir un solo dato a esos niveles.

## Dónde está el dato (y por qué el catálogo apuntaba a otro sitio)

`hacienda_datos_abiertos`, la entrada que traía el catálogo, es la landing RISP del
Ministerio: política de reutilización y un catálogo DCAT (`Catalog.zip`) cuyos 217
`dcat:Distribution` tienen **cero `dcat:downloadURL`** — solo páginas HTML. Verificado el
2026-08-20.

El dato de verdad —presupuesto por ayuntamiento, en euros— vive en **CONPREL**
(«Consulta Presupuestos y Liquidaciones de EELL»), aplicación de la Secretaría General de
Financiación Autonómica y Local. Es la fuente `hacienda_central_informacion`, que el CSV
ya tenía dada de alta pero con el nivel territorial y el formato equivocados (decía
`nacional ccaa provincia municipio entidad local` / `CSV XLSX`; el dato real es solo
`municipio`, en `.xls`/`.xlsx` según el ejercicio). Corregido en
`catalogs/phase1_spain_sources.csv`.

Endpoint de descarga (un fichero por CCAA y ejercicio):

```
https://serviciostelematicosext.hacienda.gob.es/SGFAL/CONPREL/Consulta/DescargaFichero
    ?CCAA={1..17}
    &TipoDato=Presupuestos
    &Ejercicio={2010..2025}
    &TipoPublicacion=Definitiva
```

## Qué se carga

| Recurso (`serie_externa`) | Aporta |
|---|---|
| `2010:1` … `2025:17` (16 ejercicios × 17 CCAA = 272 recursos) | gasto municipal, 2010-2025 |

Todo va a `presupuesto`, unidad `euros`, periodicidad `anual`, nivel `municipio`.

**Por qué empieza en 2010 y no en 2005.** La propia fuente documenta una ruptura
metodológica de la serie en ese punto (cambio de criterio contable); mezclar los dos
tramos compararía cosas distintas bajo el mismo indicador.

**Por qué no se ingiere el agregado nacional/CCAA que CONPREL también publica
(`CCAA=0`/vacío).** Son cifras **elevadas por población**, no una suma de las
observaciones municipales reales — publicarlas daría un número distinto al que sale de
sumar los municipios de la comunidad, sin forma de distinguir uno de otro en el mapa.

**Por qué Ceuta y Melilla (`CCAA=18`/`19`) no se catalogan.** Sus ficheros no traen hoja de
detalle por entidad: el libro tiene 6 hojas en vez de ~21, y la última es la clasificación
por cuentas de la propia ciudad autónoma, no un listado de municipios (comprobado
descargando los dos ficheros).

**Qué columna se publica: "Total gastos", no "Total ingresos".** Los dos difieren — un
ayuntamiento puede cerrar con déficit o superávit — y el indicador es "gasto público", así
que se publica el gasto total consolidado (créditos iniciales).

## Las cuatro trampas de parseo

Las cuatro fallan **en silencio**: no lanzan, publican un dato equivocado o pierden filas.

1. **`Tip != 'A00'` cuela diputaciones y mancomunidades.** Cada hoja mezcla ayuntamientos
   con diputaciones (`D00`), mancomunidades (`M00`), entidades menores (`E01`…),
   consorcios (`R00`)… Sin filtrar, `Pr`+`Cor` colisiona con un municipio real de otra fila.
2. **El código de tipo cambia de forma entre ejercicios.** 2010-2013 lo publican como `A` a
   secas; 2014 en adelante, como `A00`. Se compara sin los ceros finales
   (`tip.rstrip("0") == "A"`) para cubrir las dos formas sin una lista por año.
3. **`Estado Inf. = 'N'` son ceros FALSOS.** 600-900 filas por ejercicio (643 en 2024,
   entre ellas Vitoria-Gasteiz) traen todas las columnas económicas a `0.0` con
   `Estado Inf.='N'`: es "esta entidad no ha informado todavía", no un presupuesto nulo.
4. **Las columnas de total no están en una posición fija.** El desglose de columnas cambia
   de un ejercicio a otro (2020 añade "Fondo de contingencia", 2010 no la tiene), así que
   `Total ingresos`/`Total gastos` se localizan por el TEXTO de la cabecera, no por índice.
   `Pr`/`Cor`/`Tip`/`Nombre`/`Pobla`/`Estado Inf.` sí son estables por posición (columnas
   0-5 en todos los ejercicios comprobados).

## El código de municipio: `Pr` + `Cor`

Verificado contra `geo.municipio`: `Pr=8, Cor=1` → `08001` (Abrera, Barcelona). Misma
composición que usa el INE (provincia de 2 dígitos + correlativo de 3): no hace falta
tabla de traducción, solo rellenar cada parte a su ancho.

## El blob es una transcripción, y solo de la hoja que hace falta

Mismo motivo que el SEPE y el Maddison: un `.xls` BIFF empieza por la cabecera OLE2 (con
NUL) y un `.xlsx` es un ZIP; ninguno de los dos es admisible en
`raw_snapshots.content_sample`, que es `text`. Se transcribe **solo la hoja de detalle por
entidad** (la última del libro — no las ~20 hojas de tablas agregadas que trae cada
fichero y que esta fuente no usa), con el nombre de la hoja, la URL, el tamaño y el
SHA-256 del original dentro.

## El fichero cambia de formato a mitad de década

2010-2024 son BIFF (`.xls` legacy, como el SEPE); **2025 en adelante es OOXML (`.xlsx`)**.
Los dos formatos se leen con lectores distintos —`xlrd` para BIFF,
`sources/xlsx.py` (stdlib, sin `openpyxl`) para OOXML— pero se transcriben al MISMO
documento JSON, así que el parser no sabe ni le importa cuál fue. `sources/xlsx.py` es
compartido con el Maddison, que ya leía un `.xlsx` con el mismo mecanismo: se promovió a
módulo propio en vez de duplicarlo, tal y como dejaba anotado su comentario.

La hoja de detalle se localiza por **posición** (la última del libro), no por nombre: el
nombre de esa hoja es el de la propia comunidad autónoma (`'Cataluña'`, `'Andalucía'`…) y
cambia con cada descarga.

## Cómo ejecutar

```bash
# 0) Migración (alta del dataset en el Gestor + política de dato)
docker compose run --rm migrate up

# 1) Cargar la fuente en raw.raw_sources (gate de licencia)
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load
docker compose run --rm ingest python -m datamaps_ingest.cli adapters-sync

# 2) Ingesta (los 272 recursos)
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-ingest --source hacienda_central_informacion

# ... o un solo ejercicio/CCAA
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-ingest --source hacienda_central_informacion --serie 2024:9
```

## Mantenimiento: ejercicios nuevos

Al publicarse un ejercicio nuevo hay que **añadir 17 filas** a `series_catalog.csv`
(`{ejercicio}:1` … `{ejercicio}:17`). Es a mano y a propósito: el catálogo es curado, no
generado. Antes de añadirlas conviene comprobar con `ExisteFichero` que CONPREL ya
publicó la edición `Definitiva` (la `Avance` da error 500 y no debe usarse):

```bash
curl -X POST '.../SGFAL/CONPREL/Consulta/ExisteFichero' \
    -d 'CCAA=&TipoDato=Presupuestos&Ejercicio=2026&TipoPublicacion=Definitiva'
```
