# Mini-instantánea de ChronoAtlas (para `tests/test_chronoatlas*.py`)

Reproduce la estructura de <https://github.com/chronoatlas-org/chronoatlas> (commit
`4df9d52a523d0140815959902db25170844ed01f`) con **datos sintéticos**: los eventos, las fichas, las
polities, las relaciones de OHM y los cruces son inventados, con códigos que no existen (Q9009…,
relaciones 900…). Sirven para probar el adaptador y nada más.

**Licencia y atribución**

- Todo lo sintético de esta carpeta: CC0 1.0, escrito para estas pruebas.
- `data/LICENSE` es la copia literal del fichero del commit fijado (el texto legal de CC0 1.0, de
  Creative Commons): `hist_fuentes_versiones.csv` fija su sha256 y `ejecuta` lo comprueba.
- Los `LICENSE.md` de `data/imports/cliopatria` y `data/imports/cshapes-2-0` son sintéticos: solo
  dicen el nombre de la licencia que simulan, porque el adaptador lo comprueba.

**No hay aquí ningún cruce real.** Los cruces de ChronoAtlas son CC BY 4.0 (Cliopatria, Seshat
Global History Databank) y CC BY-NC-SA 4.0 (CShapes 2.0, Schvitz et al. 2022), y esos no pueden
mezclarse con este repositorio; por eso sus ficheros aquí son inventados, con la misma forma.
