# CShapes 2.0: mini-instantánea para las pruebas

Un recorte de CShapes 2.0 para `tests/test_cshapes.py`. No es un dataset utilizable: sus 33 filas
son reales, pero la geometría está muy simplificada a propósito.

## Licencia y atribución

Estos ficheros son una obra derivada de CShapes 2.0 y se distribuyen bajo
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): uso no comercial y misma
licencia. El resto del repositorio no está bajo esta licencia.

> CShapes by Schvitz, Rüegger, Girardin, Cederman, Weidmann, Gleditsch is licensed under a Creative
> Commons Attribution-NonCommercial-ShareAlike 4.0 International License.
> <https://icr.ethz.ch/data/cshapes/>

Cita que piden los autores:

> Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and Kristian Skrede
> Gleditsch. 2022. "Mapping The International System, 1886-2017: The CShapes 2.0 Dataset." *Journal
> of Conflict Resolution* 66(1): 144–61. <https://doi.org/10.1177/00220027211013563>

`status`, `owner` y `b_def` salen del paquete R cshapes 2.0, cuyo `DESCRIPTION` declara
«GPL (>= 2)». Se tratan como CC BY-NC-SA 4.0: ver `docs/ingesta-cshapes.md`.

## Qué hay

- `mini.geojson`: filas de `CShapes-2.0.geojson` (sha256 `384b1ea9…`) con sus propiedades intactas,
  incluidas las cadenas de fecha desfasadas. Geometría: simplificada a 3°, solo el polígono mayor y
  dos decimales. **Modificado** respecto del original.
- `mini_topojson.json`: las mismas filas de `inst/extdata/cshapes_2_gw.topojson.xz` del paquete
  (CRAN, sha256 `7a269742…`), con sus propiedades intactas y **sin geometría** (`arcs` vacío), que el
  adaptador no lee. La prueba lo envuelve en un `.tar.gz` con la misma ruta interna.

## Por qué estas filas

| gwcode | Qué cubre |
|---|---|
| 710 China | Una unidad que atraviesa regímenes; `b_def=0`; 1 de enero como posible fecha por defecto (1899, 1913) |
| 51 Jamaica | Colonia y luego independiente, con la misma geometría |
| 340 Serbia | Ocupada (300); hueco de 1918 a 2006; un corte en el último día de los datos |
| 3461 Bosnia | Código propio de CShapes, ocupada desde el primer día de los datos |
| 291 Danzig | Mandato con `owner` 0, que no es un gwcode |
| 851 West Irian | Protectorado con `owner` 1, y después ocupada (850) |
| 600 Morocco | `status` N/A; protectorado (220) |
| 365 Russia | Alias entre paréntesis; 1 de diciembre como posible fecha por defecto |
| 678 Yemen | `DUDAS_CONOCIDAS` |
| 2, 200, 210, 220, 300, 850 | Los `owner` de las demás |
