# ADR-001 · Los registros de objetos nativos van en `jsonb`, no en EAV

- **Fecha:** 2026-08-04
- **Estado:** aceptado
- **Contexto:** migración `039_meta_metamodelo`, sección `/ingesta` de la app.

## Contexto

El metamodelo (`meta.objeto` / `meta.campo` / `meta.tipo_relacion`) describe dos clases
de Objeto:

- **mapeado** — describe una tabla física que ya existe (`geo.municipio`,
  `elections.partido`, `indicadores.indicador`). Sus registros son las filas de esa
  tabla; el metamodelo solo dice cómo leerlas, presentarlas y validarlas.
- **nativo** — creado desde la UI, sin tabla propia. Es el caso nuevo: alguien da de alta
  el Objeto "Convenio colectivo" con sus Campos y empieza a meter Registros sin que nadie
  escriba una migración.

Para los nativos hay que decidir **dónde viven los valores**. Las dos opciones reales son
EAV (una fila por par registro-campo) y un documento `jsonb` por registro.

## Decisión

Un registro nativo es **una fila** en `meta.registro`, con sus valores en una columna
`valores jsonb`:

```sql
CREATE TABLE meta.registro (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    objeto_id      bigint NOT NULL REFERENCES meta.objeto(id) ON DELETE RESTRICT,
    entity_id      uuid UNIQUE NOT NULL REFERENCES public.entities(id),
    clave_natural  text,
    valores        jsonb NOT NULL DEFAULT '{}',
    creado_en      timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    deleted_at     timestamptz
);
```

## Razones

1. **Un registro = una fila.** Soft delete, `entity_id`, auditoría vía
   `audit_log_trigger()`, paginación keyset y unicidad natural
   (`UNIQUE (objeto_id, clave_natural)`) salen gratis. En EAV cada una de esas cosas es
   un join pivotante: el soft delete hay que replicarlo en N filas, la auditoría registra
   N eventos por edición, y la clave natural no se puede expresar como constraint.
2. **Postgres sabe indexar jsonb.** GIN con `jsonb_path_ops` para búsqueda general, y
   para los campos que se filtren mucho basta un índice de expresión
   `((valores->>'clave'))` creado bajo demanda cuando `meta.campo.indexado = true`.
3. **Añadir un campo no es DDL en ninguno de los dos modelos**, pero EAV además obliga a
   N inserts por registro y a reconstruir el registro con un pivot en cada lectura.
4. **El grid y el formulario ya se generan desde `meta.campo`.** Leer un documento
   completo y proyectarlo es lo que el cliente necesita; EAV obligaría a pivotar en SQL
   para dar exactamente lo mismo.

## Coste aceptado

**No hay integridad referencial por campo dentro del `jsonb`.** Postgres no puede
garantizar que `valores->>'municipio_id'` apunte a un municipio existente, ni que un
campo `requerido` esté presente, ni que un `enum` respete sus valores.

Se compensa en la capa que en este repo ya es la autoridad de validación: **el zod
derivado del metamodelo**. `lib/ingesta/metamodelo.ts::objetoAZod()` construye el esquema
a partir de las filas de `meta.campo` y **la misma función corre en la API route
(autoritativa) y en el formulario (feedback inmediato)**. Los campos de tipo `referencia`
se verifican además con una consulta de existencia antes de escribir.

Es una compensación honesta, no equivalente: un `UPDATE` hecho por fuera de la API
(psql, Adminer) puede dejar un registro inválido. Se asume porque el mismo riesgo ya
existe hoy para `analysis.saved_view.payload` y `relationships.metadata`, que son jsonb
sin validación, y porque el alcance de un registro nativo inválido es una fila fea en un
grid, no un dato canónico corrupto.

## Alternativas descartadas

- **EAV (`meta.valor(registro_id, campo_id, texto, numero, fecha, …)`)** — da integridad
  por campo con FK y CHECK, a cambio de todo lo del punto 1. Se descarta porque el
  volumen esperado de registros nativos es bajo (cientos, no millones) y ahí EAV solo
  aporta complejidad.
- **Una tabla física por objeto nativo, creada con DDL desde la app** — daría integridad
  completa y el mejor rendimiento, pero pone DDL en manos de una API web sobre la BD de
  producción, y rompe el principio de que este repo es **el dueño único del esquema**.
  Descartada por eso, no por dificultad técnica.

## Consecuencias

- `meta.registro` lleva trigger `meta.registro_auto_register()` que da de alta la fila en
  `public.entities` con `entity_type = meta.objeto.clave`. Se necesita una función propia
  porque la existente `public.entities_auto_register()` recibe el tipo como constante en
  `TG_ARGV` y aquí depende de la fila.
- **`public.relationships` sigue siendo la única tabla de relaciones del sistema.** Un
  registro nativo se relaciona con un municipio o un partido sin maquinaria extra, porque
  ambos extremos son `entities.id`.
- Si algún objeto nativo creciera hasta necesitar integridad real o millones de filas, la
  salida está escrita: promoverlo a **mapeado** con una migración que cree su tabla y
  copie los valores. El metamodelo no cambia; solo cambia `clase`.
