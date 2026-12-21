# Fixture: índice de procedencia de ejemplo

`indice_sintetico.csv` es un índice **escrito a mano para los tests**, con la misma
cabecera que espera `datamaps_ingest.elecciones_catalogo.load_indice`:

- Una o dos filas por cada jurisdicción que el proyecto modela (`MAPA_JUR`), con la URL
  oficial de la fuente que el propio proyecto usa (`official_url` de
  `ingest/catalogs/phase1_spain_sources.csv`).
- Una jurisdicción inventada (`XX-GEN`, dominio `example.org`) para cubrir las columnas
  numéricas y las categorías restantes.

No procede de ningún índice de terceros ni contiene datos de resultados. Licencia: CC0 1.0.
