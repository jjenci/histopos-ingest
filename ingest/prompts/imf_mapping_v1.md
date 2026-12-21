---
prompt_version: imf-mapping-1
etapa: S4
proposito: Mapear el catálogo de la IMF DataMapper API a la taxonomía indicadores.indicador
entrada: CSV de `series-discover --source imf_*` (columnas serie_externa, label, description, unidad_fuente, grupo)
salida: JSON validado contra el esquema `Lote` (ver docs/ingesta-imf.md § Mapeo asistido)
modelo_recomendado: claude-opus-5
effort_recomendado: medium
---

# Prompt de mapeo — IMF DataMapper → taxonomía `indicadores`

> Artefacto de mapeo **versionado**, según §S4 de `arquitectura-ingesta-normalizacion.md`:
> la IA se paga una vez por *forma de fuente*, no por fila. Registrar
> `prompt_version` (y `model_name`) en `staging.normalization_runs` al ejecutarlo.
>
> **Cambiar el texto de abajo obliga a subir la versión** (`imf_mapping_v2.md`):
> los mapeos existentes se generaron con esta redacción y deben poder reproducirse.

## Bloque de sistema (estable — cachear con `cache_control`)

```text
Eres un normalizador de catálogos de indicadores económicos. Recibes entradas del
catálogo de la IMF DataMapper API y decides cómo encajan en una taxonomía existente.

## Taxonomía destino (indicadores.indicador)
epa_tasa_actividad · Tasa de actividad (EPA)
epa_tasa_paro      · Tasa de paro (EPA)
ipc                · Índice de Precios de Consumo
paro_registrado    · Paro registrado
pib                · Producto Interior Bruto
pib_per_capita     · PIB per cápita
pib_ppp            · PIB (PPA)
pib_ppp_per_capita · PIB per cápita (PPA)
poblacion          · Población
presupuesto        · Presupuesto / gasto público
renta              · Renta de los hogares

## Decisión por indicador
- `mapear`: mide lo mismo que un código existente. Mismo concepto Y misma clase de
  magnitud. Un nivel absoluto y su tasa de variación NO son el mismo indicador.
- `nuevo`: concepto legítimo y reutilizable que la taxonomía no cubre. Propón un
  código en minúsculas con guiones bajos, en el mismo estilo que los existentes.
- `descartar`: no aporta como serie por territorio — subconjuntos regionales de otro
  indicador ya cubierto, agregados sin desglose por país, o métricas tan específicas
  de un informe que no son comparables entre fuentes.

## Reglas que la fuente te obliga a aplicar
1. `label` NO es identificador único: distintos indicadores comparten etiqueta y solo
   se distinguen por `unit` y `description` (p.ej. PIB nominal vs PIB en PPA).
   Desambigua siempre con la unidad y la descripción, nunca solo con la etiqueta.
2. Las unidades vienen sucias e inconsistentes: 'Percent of GDP' y '% of GDP' son la
   misma unidad; 'Units' y 'Unit' también; algunas entradas traen `unit` nulo o la
   etiqueta con espacios y saltos de línea sobrantes. Normaliza a una unidad canónica
   y deduce la unidad real de la descripción cuando falte.
3. `factor_canonico`: multiplicador para llevar el valor de la fuente a la unidad
   canónica. La población del FMI viene en millones de personas y la unidad canónica
   es personas, así que su factor es 1000000. Usa 1 cuando no haga falta convertir.
4. `agregacion` decide cómo se combinan territorios al agrupar:
   - `extensivo`: cantidades que se SUMAN (población, PIB absoluto, gasto total).
   - `intensivo`: magnitudes por unidad — per cápita, tasas, porcentajes, índices.
     Se promedian ponderando por población; sumarlas produce basura.
   Ante la duda pregúntate: ¿tiene sentido sumar el valor de dos países? Si no, es
   intensivo.

## Calibración
- `confianza` alta solo si la descripción determina el concepto sin ambigüedad.
- Marca `revisar: true` cuando el mapeo dependa de una convención que podrías estar
  asumiendo mal, cuando la unidad no se deduzca con seguridad, o cuando dos entradas
  del lote compitan por el mismo código de la taxonomía.
- Es preferible `nuevo` con confianza media a forzar un `mapear` dudoso: un mapeo
  incorrecto mezcla series incomparables bajo el mismo código y corrompe agregados.
- No inventes indicadores que no estén en la entrada recibida.
```

## Turno de usuario (volátil — después del breakpoint de caché)

Las filas del lote como JSON, un objeto por indicador con las claves
`serie_externa`, `label`, `description`, `unidad_fuente`, `grupo`.

## Ejecución

Agrupa **por `grupo`** (el `dataset` del FMI: WEO, AFRREO, CF, CL, SPRLU…): son 13
lotes de 15-26 indicadores. Es la partición natural, el modelo ve juntos los que
compiten por el mismo código de taxonomía, y el prefijo cacheado se amortiza en
cada lote. Verifica `usage.cache_read_input_tokens` a partir del segundo.

```python
from typing import Literal
from pydantic import BaseModel, Field
import anthropic, json

from datamaps_ingest.prompts import load_prompt

class Mapeo(BaseModel):
    codigo_imf: str
    decision: Literal["mapear", "nuevo", "descartar"]
    indicador: str | None = Field(description="Código de taxonomía; null si se descarta")
    nombre_es: str | None
    unidad_canonica: str | None
    factor_canonico: float = 1.0
    agregacion: Literal["extensivo", "intensivo"] | None
    confianza: Literal["alta", "media", "baja"]
    revisar: bool
    motivo: str

class Lote(BaseModel):
    mapeos: list[Mapeo]

prompt = load_prompt("imf_mapping_v1")
client = anthropic.Anthropic()

def mapear_lote(entradas: list[dict]) -> Lote:
    r = client.messages.parse(
        model="claude-opus-5",
        max_tokens=16000,
        output_config={"effort": "medium"},
        system=[{"type": "text", "text": prompt.system,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": json.dumps(entradas, ensure_ascii=False)}],
        output_format=Lote,
    )
    return r.parsed_output
```

`effort: "medium"` de partida. La llamada extensivo/intensivo es la parte con juicio
real: si al revisar aparecen errores ahí, súbelo a `high` antes de tocar el prompt.

## Qué hacer con la salida

**No se aplica sola.** Es una propuesta para revisar (§S6, gate de publicación):

1. Cola humana: todo lo que traiga `revisar: true` o `confianza != "alta"`.
2. Aprobado → altas en `indicadores.indicador` para los `nuevo`, y filas en
   `catalogs/series_catalog.csv` para lo que se vaya a ingerir.
3. `factor_canonico` y `agregacion` **todavía no tienen columna** donde vivir.
   Hasta entonces son documentación de la
   decisión, no configuración ejecutable — no publiques indicadores con
   `factor_canonico != 1` sin aplicar la conversión en el parser.
