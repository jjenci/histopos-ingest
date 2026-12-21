# Mini-instantánea de Cliopatria

`cliopatria_mini.geojson`: 33 filas reales de Cliopatria v0.2.1, elegidas por lo que ponen a prueba
(`tests/test_cliopatria.py`): el año 0, los huecos de un mismo Name, los QID malos que se conocen y
las agrupaciones.

**Atribución.** Cliopatria, Seshat Global History Databank, v0.2.1. Bennett, J. S. et al.,
*Cliopatria – A geospatial database of world-wide political entities from 3400BCE to 2024CE*,
Scientific Data 12, 247 (2025), <https://doi.org/10.1038/s41597-025-04516-9>. Datos:
<https://doi.org/10.5281/zenodo.23128623>.

**Licencia.** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), la misma que el dataset.

**Cambios.** Las propiedades de cada fila son las originales. Las geometrías están muy simplificadas
para que el fichero pese poco (`set_precision` a 0,01° y `simplify(0.5)` de shapely): no sirven como
fronteras, solo para probar la lectura. No es un extracto representativo.

Salió de `cliopatria_polities_only_v021.geojson` (zip con sha256 `e10a4e42…`). Las filas rotas que
la fuente no tiene (anillos degenerados, fechas ilegibles, solapes) las construye el test en código.
