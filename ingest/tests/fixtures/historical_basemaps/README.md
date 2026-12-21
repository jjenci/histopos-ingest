# Mini-instantánea de Historical Basemaps (solo para tests)

Lo usan `tests/test_historical_basemaps.py` y `tests/test_historical_basemaps_db.py`.

- **Fuente**: [Historical Basemaps](https://github.com/aourednik/historical-basemaps), A. Ourednik et
  al., commit `4b5039e50d8d2464b065bd76ad6086cd4597108d`.
- **Licencia**: GPL-3.0 (el `LICENSE` del repositorio de origen; texto completo en
  [`LICENSES/GPL-3.0.txt`](../../../../LICENSES/GPL-3.0.txt), en la raíz de este repositorio). El autor pide además no usarlo
  comercialmente (issue 76). Estos ficheros son una obra derivada y se reparten bajo la misma
  licencia, modificados como se dice abajo.
- **Atribución**: «Historical Basemaps, A. Ourednik et al., GPL-3.0».

## Qué hay

Solo son datos reales, copiados tal cual salvo porque se han quitado las demás propiedades, las
features de **Fiji** de `world_1900` (la parte más pequeña a cada lado del antimeridiano) y de
**Tuvalu** de `world_2000` y `world_2010`.

Lo demás es **sintético** y no describe nada histórico: cajas en el Atlántico Sur con rótulos de
juguete (Alfa, Beta...) o copiados de la fuente para reproducir sus rarezas (`Chinese Warlords` y
`Chinese warlords`, `Han` y `Hän`, `'?'`, un NAME de solo espacios, otro con NBSP, SUBJECTO `'3'`,
PARTOF `'true'`, BORDERPRECISION 0 y nulo, una feature de área cero, un anillo de dos puntos,
`French Indochina` y `French Indo-China`, `Maori`, `Māori` y el `M?ori` con la codificación rota, y
columnas que solo traen algunas fotos, como `TYPE`, `wikipedia` o `weblnks`). El `world_1492` y el
`world_bc5000` son también cajas: sirven para probar que esas fotos no se cargan. Las de `world_1492`
se repiten en `world_1600`, con el mismo nombre o con otra grafía de la fuente (`Yankton`, `Yup’ik/Cup’ik`,
`Beothuk`), para probar el aviso de parecido; no reproducen ningún polígono de ninguna de esas fotos.

`LICENSE` e `index.json` no se copian: los tests montan versiones de juguete con sus sha256.
