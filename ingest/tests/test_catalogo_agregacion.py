"""Todo indicador del catálogo tiene regla de agregación y tipo de magnitud (161-164).

Un indicador sin regla salía vacío en grupos y totales, o peor, se sumaba aunque fuera una
tasa. Desde la fase 1 de la generalización la regla es dato (161) y obligatoria (164), y
este test impide publicar un indicador sin ella ANTES de que llegue a ninguna BD.

Sin BD: reconstruye el catálogo a partir del repo.
  1. `COPY` de `indicadores.indicador`, `dimension` y `dimension_valor` (y de
     `regla_agregacion_expresion` si un baseline futuro la trae) en db/baseline/semillas.sql;
  2. las migraciones posteriores a db/baseline/VERSION, en orden: `INSERT … VALUES` y
     `DELETE … WHERE codigo …` sobre esas tablas, y los bloques canónicos marcados
     `-- reglas-agregacion:indicador`, `-- reglas-agregacion:dimension_valor` y
     `-- reglas-agregacion:expresion` (una tupla por línea, solo literales; ver la 162).
Lo que la reconstrucción no sabe leer (un `INSERT … SELECT`, un `UPDATE` de la regla fuera
de un bloque, un `DELETE` con otra forma, un renombrado de código) FALLA con un mensaje: el
test no se queda callado ante una migración que no entiende.

Comprueba:
  1. todo indicador tiene `magnitud` y `agregacion`;
  2. todo `indicador` de catalogs/series_catalog.csv existe y tiene regla;
  3. desde la 164 (NOT NULL), todo `INSERT INTO indicadores.indicador` de una migración
     posterior nombra `magnitud` y `agregacion` (la BD rechazaría el alta aunque un bloque
     le pusiera la regla después);
  4. validez: valores cerrados, media ponderada ⇔ peso, el peso existe y se SUMA, magnitud
     coherente (suma ⇒ extensiva, media ponderada ⇒ intensiva, índice ⇒ no agregable), ejes
     y valores del vocabulario;
  5. la regla del indicador coincide con la que la cascada da a su `expresion_defecto` (lo
     que se ve sin expresión y con la de por defecto es lo mismo);
  6. casos sintéticos con `tmp_path`: un alta sin regla falla; con media ponderada por
     población pasa; una 165 sin las columnas de la regla falla.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

# `categoria` y `heredar`, desde la 188 (el indicador `gobierno`).
AGREGACIONES = {"suma", "media_ponderada", "no_agregable", "heredar"}
MAGNITUDES = {"extensiva", "intensiva", "indice", "categoria"}
CAMPOS_REGLA = ("magnitud", "agregacion", "peso_indicador", "peso_dimensiones", "peso_hereda")
# La migración que pone el NOT NULL: desde ella, toda alta nombra la regla.
MIGRACION_NOT_NULL = 164
TABLAS = ("indicador", "dimension", "dimension_valor", "regla_agregacion_expresion")
# Una tabla del catálogo en una sentencia: `indicadores.x`, `"indicadores"."x"` o `x` sin
# esquema (tras un `SET search_path`). No casa con `otro.x` ni con `"otro"."x"`: el nombre
# no puede ir seguido de un punto. Grupo 1 = nombre entre comillas, grupo 2 = sin comillas.
_TABLA_SQL = r'(?:(?:indicadores|"indicadores")\s*\.\s*)?(?:"(\w+)"|(\w+)\b)(?!\s*\.)'


# ── Localización ────────────────────────────────────────────────────────────────────


def _db() -> Path:
    candidatos = [Path("/db"), Path(__file__).resolve().parents[2] / "db"]
    d = next((d for d in candidatos if (d / "baseline").is_dir()), None)
    assert d is not None, f"no encuentro db/baseline en {candidatos}"
    return d


def _numero(ruta: Path) -> int:
    return int(ruta.name.split("_", 1)[0])


def _migraciones(db: Path) -> list[Path]:
    return sorted((db / "migrations").glob("*.up.sql"), key=_numero)


def _version(db: Path) -> int:
    return int((db / "baseline/VERSION").read_text().strip())


# ── Lectura de SQL ──────────────────────────────────────────────────────────────────


def _tabla(m: re.Match[str]) -> str:
    """El nombre de la tabla que casó con `_TABLA_SQL` (sin comillas, en minúsculas)."""
    return m.group(1) if m.group(1) is not None else m.group(2).lower()


def _enmascarar(sql: str, cadenas: bool) -> str:
    """Comentarios → espacios (y, con `cadenas`, también el interior de los literales y de
    los cuerpos `$tag$ … $tag$`). Conserva longitud y saltos: las posiciones casan con
    el original."""
    out = list(sql)
    i, n = 0, len(sql)

    def blanco(a: int, b: int) -> None:
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        if sql.startswith("--", i):
            fin = sql.find("\n", i)
            fin = n if fin < 0 else fin
            blanco(i, fin)
            i = fin
        elif sql.startswith("/*", i):
            fin = sql.find("*/", i + 2)
            fin = n if fin < 0 else fin + 2
            blanco(i, fin)
            i = fin
        elif sql[i] == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and sql.startswith("''", j):
                    j += 2
                elif sql[j] == "'":
                    break
                else:
                    j += 1
            if cadenas:
                blanco(i + 1, j)
            i = j + 1
        elif m := re.compile(r"\$\w*\$").match(sql, i):
            fin = sql.find(m.group(0), m.end())
            fin = n if fin < 0 else fin
            if cadenas:
                blanco(m.end(), fin)
            i = fin + len(m.group(0))
        else:
            i += 1
    return "".join(out)


class _Lector:
    """Lee literales simples de un SQL ya sin comentarios, desde una posición."""

    def __init__(self, sql: str, pos: int, donde: str) -> None:
        self.sql, self.pos, self.donde = sql, pos, donde

    def _error(self, que: str) -> AssertionError:
        trozo = self.sql[self.pos : self.pos + 60].replace("\n", " ")
        return AssertionError(f"{self.donde}: {que} en «{trozo}»")

    def espacios(self) -> None:
        while self.pos < len(self.sql) and self.sql[self.pos].isspace():
            self.pos += 1

    def ver(self, texto: str) -> bool:
        self.espacios()
        return self.sql.startswith(texto, self.pos)

    def palabra(self, palabra: str) -> bool:
        self.espacios()
        m = re.compile(rf"{palabra}\b", re.IGNORECASE).match(self.sql, self.pos)
        if m:
            self.pos = m.end()
        return bool(m)

    def esperar(self, texto: str) -> None:
        if not self.ver(texto):
            raise self._error(f"esperaba «{texto}»")
        self.pos += len(texto)

    def identificadores(self) -> list[str]:
        self.esperar("(")
        fin = self.sql.index(")", self.pos)
        cols = [c.strip() for c in self.sql[self.pos : fin].split(",")]
        self.pos = fin + 1
        return cols

    def literal(self) -> str | None:
        self.espacios()
        if self.ver("'"):
            j, partes = self.pos + 1, []
            while True:
                k = self.sql.index("'", j)
                partes.append(self.sql[j:k])
                if self.sql.startswith("''", k):
                    partes.append("'")
                    j = k + 2
                else:
                    self.pos = k + 1
                    break
            valor: str | None = "".join(partes)
        elif self.palabra("NULL"):
            valor = None
        elif m := re.compile(r"-?\d+(?:\.\d+)?|true\b|false\b", re.I).match(self.sql, self.pos):
            valor = m.group(0).lower()
            self.pos = m.end()
        else:
            raise self._error("valor que no es un literal simple (usa '…', NULL o un número)")
        while m := re.compile(r"\s*::\s*[a-z_]+(?:\s*\[\])?", re.I).match(self.sql, self.pos):
            self.pos = m.end()
        return valor

    def tuplas(self) -> list[list[str | None]]:
        filas = []
        while True:
            self.esperar("(")
            fila = [self.literal()]
            while self.ver(","):
                self.pos += 1
                fila.append(self.literal())
            self.esperar(")")
            filas.append(fila)
            if not self.ver(","):
                return filas
            self.pos += 1


def _copy(semillas: str, tabla: str, obligatoria: bool = True) -> list[dict[str, str | None]]:
    m = re.search(rf"^COPY {re.escape(tabla)} \(([^)]*)\) FROM stdin;\n(.*?)^\\\.$", semillas,
                  re.MULTILINE | re.DOTALL)
    if not m:
        assert not obligatoria, f"semillas.sql no trae COPY {tabla}"
        return []
    cols = [c.strip() for c in m.group(1).split(",")]
    escapes = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\", "b": "\b", "f": "\f", "v": "\v"}

    def valor(campo: str) -> str | None:
        if campo == r"\N":
            return None
        return re.sub(r"\\(.)", lambda e: escapes.get(e.group(1), e.group(1)), campo)

    filas = []
    for linea in m.group(2).splitlines():
        campos = linea.split("\t")
        assert len(campos) == len(cols), f"COPY {tabla}: fila con {len(campos)} campos: {linea}"
        filas.append(dict(zip(cols, map(valor, campos), strict=True)))
    return filas


# ── Catálogo reconstruido ───────────────────────────────────────────────────────────


@dataclass
class Catalogo:
    indicadores: dict[str, dict] = field(default_factory=dict)
    dimensiones: dict[str, int] = field(default_factory=dict)  # clave → orden
    valores: dict[tuple[str, str], dict] = field(default_factory=dict)
    expresiones: dict[tuple[str, str], dict] = field(default_factory=dict)  # (indicador, cuando)
    # Tuplas de un bloque de reglas que no casan con nada (un UPDATE de SQL no se queja).
    huerfanas: list[str] = field(default_factory=list)
    # Altas posteriores a la 164 que no nombran la regla (punto 3).
    altas_sin_regla: list[str] = field(default_factory=list)


def _json(v: str | None) -> dict:
    return {} if v is None else json.loads(v)


def _array(v: str | None) -> tuple[str, ...]:
    if v is None or v.strip() in ("{}", ""):
        return ()
    assert v.startswith("{") and v.endswith("}"), f"array no literal: {v!r}"
    return tuple(x.strip().strip('"') for x in v[1:-1].split(","))


def _regla(fila: dict) -> dict:
    """Normaliza los campos de la regla (los que falten, como el DEFAULT de la 161)."""
    return {
        "magnitud": fila.get("magnitud"),
        "agregacion": fila.get("agregacion"),
        "peso_indicador": fila.get("peso_indicador"),
        "peso_dimensiones": _json(fila.get("peso_dimensiones")),
        "peso_hereda": _array(fila.get("peso_hereda")),
    }


def _alta(cat: Catalogo, tabla: str, fila: dict, donde: str) -> None:
    """Un INSERT … ON CONFLICT DO NOTHING (o uno simple sobre una clave nueva)."""
    if tabla == "indicador":
        codigo = fila["codigo"]
        if codigo not in cat.indicadores:
            cat.indicadores[codigo] = {
                "expresion_defecto": _json(fila.get("expresion_defecto")), **_regla(fila),
            }
    elif tabla == "dimension":
        cat.dimensiones.setdefault(fila["clave"], int(fila.get("orden") or 0))
    elif tabla == "dimension_valor":
        cat.valores.setdefault((fila["dimension"], fila["valor"]), _regla(fila))
    else:
        cuando = _json(fila["cuando"])
        clave = (fila["indicador"], json.dumps(cuando, sort_keys=True))
        if clave not in cat.expresiones:
            regla = _regla(fila)
            del regla["magnitud"]
            cat.expresiones[clave] = {
                "indicador": fila["indicador"], "cuando": cuando,
                "orden": int(fila["orden"]), **regla, "donde": donde,
            }


def _fin(mascara: str, pos: int) -> int:
    fin = mascara.find(";", pos)
    return len(mascara) if fin < 0 else fin


def _aplicar_migracion(cat: Catalogo, ruta: Path, tras_not_null: bool) -> None:
    sql = ruta.read_text(encoding="utf-8")
    limpio = _enmascarar(sql, cadenas=False)
    mascara = _enmascarar(sql, cadenas=True)
    eventos: list[tuple[int, str, re.Match[str] | None]] = []

    bloques = {}
    for m in re.finditer(r"^--\s*reglas-agregacion:(\S+)\s*$", sql, re.MULTILINE):
        destino = m.group(1)
        assert destino in ("indicador", "dimension_valor", "expresion"), (
            f"{ruta.name}: bloque desconocido «reglas-agregacion:{destino}»"
        )
        inicio = re.compile(r"\s*").match(mascara, m.end()).end()
        bloques[inicio] = destino
        if destino == "expresion":  # el INSERT lo lee el barrido general, como cualquier alta
            assert re.match(r"INSERT\s+INTO\s+indicadores\.regla_agregacion_expresion\b",
                            mascara[inicio:], re.I), (
                f"{ruta.name}: el bloque reglas-agregacion:expresion tiene que ser un "
                "«INSERT INTO indicadores.regla_agregacion_expresion (…) VALUES …»"
            )
        else:
            eventos.append((inicio, "bloque", None))

    for m in re.finditer(rf"\bINSERT\s+INTO\s+{_TABLA_SQL}", mascara, re.IGNORECASE):
        if _tabla(m) in TABLAS:
            eventos.append((m.start(), "insert", m))
    for m in re.finditer(rf"\bDELETE\s+FROM\s+{_TABLA_SQL}", mascara, re.IGNORECASE):
        if _tabla(m) in TABLAS:
            eventos.append((m.start(), "delete", m))
    for m in re.finditer(rf"\bUPDATE\s+{_TABLA_SQL}", mascara, re.IGNORECASE):
        if _tabla(m) not in ("indicador", "dimension_valor"):
            continue
        sentencia = mascara[m.start() : _fin(mascara, m.start())]
        set_ = re.split(r"\b(?:FROM|WHERE)\b", sentencia, maxsplit=1, flags=re.I)[0]
        if m.start() in bloques:
            continue
        donde = f"{ruta.name}: UPDATE de indicadores.{_tabla(m)}"
        assert not re.search(r"\bcodigo\s*=", set_, re.I), (
            f"{donde} renombra códigos: este test no sabe seguirlo"
        )
        assert not re.search(rf"\b({'|'.join(CAMPOS_REGLA)})\s*=", set_, re.I), (
            f"{donde} toca la regla fuera de un bloque «-- reglas-agregacion:{m.group(1)}»"
        )

    for pos, tipo, m in sorted(eventos, key=lambda e: e[0]):
        if tipo == "bloque":
            _bloque(cat, ruta, limpio, mascara, pos, bloques[pos])
        elif tipo == "insert":
            _insert(cat, ruta, limpio, m, tras_not_null)
        else:
            _delete(cat, ruta, limpio, mascara, m)


def _insert(cat: Catalogo, ruta: Path, limpio: str, m: re.Match[str], tras_not_null: bool) -> None:
    tabla = _tabla(m)
    donde = f"{ruta.name}: INSERT INTO indicadores.{tabla}"
    alias = re.compile(r"\s+AS\s+\w+", re.I).match(limpio, m.end())
    lector = _Lector(limpio, alias.end() if alias else m.end(), donde)
    assert lector.ver("("), f"{donde} sin lista de columnas"
    cols = lector.identificadores()
    assert lector.palabra("VALUES"), f"{donde}: solo se admite VALUES con literales"
    tuplas = lector.tuplas()
    if tabla == "indicador" and tras_not_null:
        faltan = {"magnitud", "agregacion"} - set(cols)
        if faltan:
            cat.altas_sin_regla.append(f"{ruta.name}: alta sin {sorted(faltan)}")
    for t in tuplas:
        assert len(t) == len(cols), f"{donde}: tupla de {len(t)} valores para {len(cols)} columnas"
        _alta(cat, tabla, dict(zip(cols, t, strict=True)), donde)


def _delete(cat: Catalogo, ruta: Path, limpio: str, mascara: str, m: re.Match[str]) -> None:
    tabla = _tabla(m)
    donde = f"{ruta.name}: DELETE FROM indicadores.{tabla}"
    sentencia = limpio[m.end() : _fin(mascara, m.end())]
    clave = {"indicador": "codigo", "regla_agregacion_expresion": "indicador"}.get(tabla)
    w = clave and re.fullmatch(rf"\s*WHERE\s+{clave}\s*(=|IN)\s*(.*?)\s*", sentencia,
                               re.I | re.DOTALL)
    assert w, f"{donde}: solo se sigue «WHERE {clave or 'codigo'} = …» o «IN (…)»"
    codigos = set(re.findall(r"'([^']*)'", w.group(2)))
    if tabla == "indicador":
        for c in codigos:
            cat.indicadores.pop(c, None)
        # ON DELETE CASCADE de la 161.
    for k in [k for k in cat.expresiones if k[0] in codigos]:
        del cat.expresiones[k]


def _bloque(cat: Catalogo, ruta: Path, limpio: str, mascara: str, pos: int, destino: str) -> None:
    donde = f"{ruta.name}: bloque reglas-agregacion:{destino}"
    sentencia = mascara[pos : _fin(mascara, pos)]
    assert re.match(rf"UPDATE\s+indicadores\.{destino}\b", sentencia, re.I), (
        f"{donde}: tiene que ser «UPDATE indicadores.{destino} … FROM (VALUES …) AS r (…)»"
    )
    v = re.search(r"\bFROM\s*\(\s*VALUES\b", sentencia, re.I)
    assert v, f"{donde}: sin «FROM (VALUES …)»"
    lector = _Lector(limpio, pos + v.end(), donde)
    tuplas = lector.tuplas()
    lector.esperar(")")
    a = re.compile(r"\s*AS\s+\w+\s*\(([^)]*)\)", re.I).match(limpio, lector.pos)
    assert a, f"{donde}: sin «AS r (columnas)» tras los VALUES"
    cols = [c.strip() for c in a.group(1).split(",")]
    for t in tuplas:
        assert len(t) == len(cols), f"{donde}: tupla de {len(t)} valores para {len(cols)} columnas"
        fila = dict(zip(cols, t, strict=True))
        if destino == "indicador":
            actual, nombre = cat.indicadores.get(fila["codigo"]), fila["codigo"]
        else:
            actual = cat.valores.get((fila["dimension"], fila["valor"]))
            nombre = f"{fila['dimension']}={fila['valor']}"
        if actual is None:
            cat.huerfanas.append(f"{donde}: {nombre} no existe")
            continue
        regla = _regla(fila)
        actual.update({k: regla[k] for k in CAMPOS_REGLA if k in fila})


def regla_not_null_en_esquema(esquema: Path) -> bool:
    """¿El esquema del baseline trae `magnitud` y `agregacion` NOT NULL en `indicador`?
    Falla si no encuentra la tabla o las columnas: entonces no se sabe."""
    texto = esquema.read_text(encoding="utf-8") if esquema.is_file() else ""
    m = re.search(r"^CREATE TABLE indicadores\.indicador \((.*?)^\);", texto, re.M | re.S)
    assert m, (
        f"no encuentro «CREATE TABLE indicadores.indicador» en {esquema}: no puedo saber si la "
        "regla de agregación es NOT NULL en el baseline, y sin eso el punto 3 no se comprueba"
    )
    cols = {c: "NOT NULL" in resto.upper()
            for c, resto in re.findall(r"^\s*(magnitud|agregacion)\s+(.*?),?$", m.group(1), re.M)}
    assert set(cols) == {"magnitud", "agregacion"}, (
        f"{esquema}: indicadores.indicador sin las columnas de la regla ({sorted(cols)}): no "
        "puedo saber si es NOT NULL en el baseline"
    )
    return all(cols.values())


def reconstruir(semillas: Path, version: int, migraciones: list[Path],
                esquema: Path | None = None) -> Catalogo:
    texto = semillas.read_text(encoding="utf-8")
    cat = Catalogo()
    for tabla in TABLAS:
        obligatoria = tabla != "regla_agregacion_expresion"
        for fila in _copy(texto, f"indicadores.{tabla}", obligatoria):
            _alta(cat, tabla, fila, "semillas.sql")
    nuevas = [r for r in migraciones if _numero(r) > version]
    if version >= MIGRACION_NOT_NULL:
        # Un baseline regenerado en la 164 o después ya trae el NOT NULL: el punto 3 vale
        # para toda migración posterior. Si el esquema no lo dice, no se apaga en silencio.
        esquema = esquema or semillas.parent / "esquema.sql"
        assert regla_not_null_en_esquema(esquema), (
            f"el baseline está en la {version} (≥ {MIGRACION_NOT_NULL}) pero {esquema} no trae "
            "magnitud y agregacion NOT NULL en indicadores.indicador: regenera el baseline"
        )
        desde = version
    else:
        con_164 = any(_numero(r) == MIGRACION_NOT_NULL for r in nuevas)
        desde = MIGRACION_NOT_NULL if con_164 else None
    for ruta in sorted(nuevas, key=_numero):
        _aplicar_migracion(cat, ruta, desde is not None and _numero(ruta) > desde)
    return cat


# ── Comprobaciones (devuelven la lista de problemas: vacía = bien) ──────────────────


def sin_regla(cat: Catalogo) -> list[str]:
    return sorted(c for c, f in cat.indicadores.items()
                  if f["magnitud"] is None or f["agregacion"] is None)


def _problemas_expresion(cat: Catalogo, expr: dict, que: str) -> list[str]:
    out = []
    for eje, valor in expr.items():
        if eje not in cat.dimensiones:
            out.append(f"{que}: eje desconocido {eje}")
        elif valor is not None and (eje, valor) not in cat.valores:
            out.append(f"{que}: valor desconocido {eje}={valor}")
    return out


def _problemas_regla(cat: Catalogo, quien: str, r: dict, magnitud_opcional: bool) -> list[str]:
    out = []
    agregacion, magnitud, peso = r["agregacion"], r.get("magnitud"), r["peso_indicador"]
    if agregacion not in AGREGACIONES:
        out.append(f"{quien}: agregacion {agregacion!r} fuera de {sorted(AGREGACIONES)}")
    if not (magnitud in MAGNITUDES or (magnitud is None and magnitud_opcional)):
        out.append(f"{quien}: magnitud {magnitud!r} fuera de {sorted(MAGNITUDES)}")
    if (agregacion == "media_ponderada") != (peso is not None):
        out.append(f"{quien}: media ponderada si y solo si hay peso ({agregacion}, {peso})")
    if agregacion != "media_ponderada" and (r["peso_dimensiones"] or r["peso_hereda"]):
        out.append(f"{quien}: peso_dimensiones/peso_hereda sin media ponderada")
    if peso is not None:
        pesado = cat.indicadores.get(peso)
        if pesado is None:
            out.append(f"{quien}: el peso {peso} no existe")
        elif pesado["agregacion"] != "suma":
            out.append(f"{quien}: el peso {peso} no se suma ({pesado['agregacion']})")
    if magnitud is not None:
        if agregacion == "suma" and magnitud != "extensiva":
            out.append(f"{quien}: suma sin ser extensiva ({magnitud})")
        if agregacion == "media_ponderada" and magnitud != "intensiva":
            out.append(f"{quien}: media ponderada sin ser intensiva ({magnitud})")
        if magnitud == "indice" and agregacion != "no_agregable":
            out.append(f"{quien}: un índice no se agrega ({agregacion})")
        if magnitud == "categoria" and agregacion not in ("heredar", "no_agregable"):
            out.append(f"{quien}: una categoría se hereda o no se agrega ({agregacion})")
        if agregacion == "heredar" and magnitud != "categoria":
            out.append(f"{quien}: solo una categoría se hereda ({magnitud})")
    out += _problemas_expresion(cat, r["peso_dimensiones"], f"{quien}, peso_dimensiones")
    out += [f"{quien}: peso_hereda con eje desconocido {e}"
            for e in r["peso_hereda"] if e not in cat.dimensiones]
    return out


def reglas_invalidas(cat: Catalogo) -> list[str]:
    out = []
    for codigo, f in sorted(cat.indicadores.items()):
        if f["agregacion"] is None and f["magnitud"] is None:
            continue  # lo cuenta sin_regla()
        out += _problemas_regla(cat, f"indicador {codigo}", f, magnitud_opcional=False)
        if f["peso_indicador"] == codigo:
            out.append(f"indicador {codigo}: se pondera por sí mismo")
    for (eje, valor), f in sorted(cat.valores.items()):
        if f["agregacion"] is None:
            if f["magnitud"] is not None or f["peso_indicador"] is not None:
                out.append(f"valor {eje}={valor}: magnitud o peso sin regla")
            continue
        out += _problemas_regla(cat, f"valor {eje}={valor}", f, magnitud_opcional=True)
    ordenes: dict[tuple[str, int], str] = {}
    for e in cat.expresiones.values():
        quien = f"regla de {e['indicador']} orden {e['orden']} ({e['donde']})"
        if e["indicador"] not in cat.indicadores:
            out.append(f"{quien}: indicador desconocido")
        if not e["cuando"] or any(v is None for v in e["cuando"].values()):
            out.append(f"{quien}: cuando vacío o con null")
        out += _problemas_expresion(cat, e["cuando"], f"{quien}, cuando")
        out += _problemas_regla(cat, quien, e, magnitud_opcional=True)
        if e["peso_indicador"] == e["indicador"]:
            out.append(f"{quien}: se pondera por sí misma")
        if (e["indicador"], e["orden"]) in ordenes:
            out.append(f"{quien}: orden repetido")
        ordenes[(e["indicador"], e["orden"])] = quien
    return out


def _efectiva(cat: Catalogo, codigo: str, dims: dict[str, str]) -> tuple[str, str | None, str]:
    """(agregacion, peso, magnitud) por la cascada del plan: regla por expresión (la
    primera por orden contenida en `dims`), veto `no_agregable` de un eje, regla del eje de
    menor `dimension.orden`, regla del indicador. La magnitud, igual sin el primer nivel."""
    f = cat.indicadores[codigo]
    ejes = sorted(((cat.dimensiones[d], cat.valores.get((d, v)) or {}) for d, v in dims.items()
                   if d in cat.dimensiones), key=lambda x: x[0])
    magnitud = next((r["magnitud"] for _, r in ejes if r.get("magnitud")), f["magnitud"])
    for e in sorted((e for e in cat.expresiones.values() if e["indicador"] == codigo),
                    key=lambda e: e["orden"]):
        if e["cuando"].items() <= dims.items():
            return e["agregacion"], e["peso_indicador"], magnitud
    if any(r.get("agregacion") == "no_agregable" for _, r in ejes):
        return "no_agregable", None, magnitud
    for _, r in ejes:
        if r.get("agregacion"):
            return r["agregacion"], r["peso_indicador"], magnitud
    return f["agregacion"], f["peso_indicador"], magnitud


def incoherentes_con_defecto(cat: Catalogo) -> list[str]:
    out = []
    for codigo, f in sorted(cat.indicadores.items()):
        dims = {k: v for k, v in f["expresion_defecto"].items() if v is not None}
        if not dims or f["agregacion"] is None:
            continue
        propia = (f["agregacion"], f["peso_indicador"], f["magnitud"])
        defecto = _efectiva(cat, codigo, dims)
        if propia != defecto:
            out.append(f"{codigo}: sin expresión {propia}, con la de por defecto {dims} {defecto}")
    return out


# ── Tests sobre el repo ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def db() -> Path:
    return _db()


@pytest.fixture(scope="module")
def catalogo(db: Path) -> Catalogo:
    return reconstruir(db / "baseline/semillas.sql", _version(db), _migraciones(db))


def test_la_reconstruccion_ve_el_catalogo(catalogo: Catalogo) -> None:
    # Cordura: si el parser dejara de leer el COPY, todo lo demás pasaría en vacío.
    assert len(catalogo.indicadores) >= 236
    assert {"poblacion", "pib", "superficie"} <= set(catalogo.indicadores)
    assert "normalizacion" in catalogo.dimensiones
    assert ("normalizacion", "per_capita") in catalogo.valores


def test_todo_indicador_tiene_regla_y_magnitud(catalogo: Catalogo) -> None:
    faltan = sin_regla(catalogo)
    assert not faltan, (
        f"{len(faltan)} indicadores sin regla de agregación o sin magnitud: {faltan}. "
        "Añádelos a un bloque «-- reglas-agregacion:indicador» o da el alta con las columnas."
    )


def test_los_bloques_de_reglas_no_apuntan_a_nada_inexistente(catalogo: Catalogo) -> None:
    assert not catalogo.huerfanas


def test_toda_serie_del_catalogo_tiene_indicador_con_regla(catalogo: Catalogo) -> None:
    ruta = Path(__file__).resolve().parents[1] / "catalogs/series_catalog.csv"
    with ruta.open(encoding="utf-8") as fh:
        codigos = {fila["indicador"] for fila in csv.DictReader(fh)}
    assert codigos
    desconocidos = sorted(codigos - set(catalogo.indicadores))
    assert not desconocidos, f"series de indicadores que no existen: {desconocidos}"
    sin = sorted(set(sin_regla(catalogo)) & codigos)
    assert not sin, f"series de indicadores sin regla: {sin}"


def test_tras_la_164_toda_alta_nombra_la_regla(catalogo: Catalogo) -> None:
    # Se activa sola cuando existe la 164; antes, ninguna alta cuenta.
    assert not catalogo.altas_sin_regla


def test_las_reglas_son_validas(catalogo: Catalogo) -> None:
    problemas = reglas_invalidas(catalogo)
    assert not problemas, "\n".join(problemas)


def test_la_regla_coincide_con_la_de_la_expresion_por_defecto(catalogo: Catalogo) -> None:
    problemas = incoherentes_con_defecto(catalogo)
    assert not problemas, "\n".join(problemas)


def test_las_reglas_de_la_162(catalogo: Catalogo) -> None:
    """Muestras de los tres niveles, tal como los aplica hoy la app."""
    ind = catalogo.indicadores
    assert ind["deuda_publica_bruta"]["peso_indicador"] == "pib"
    assert ind["deuda_publica_bruta"]["peso_hereda"] == ("frecuencia",)
    assert ind["deuda_pde"]["agregacion"] == "no_agregable"
    assert ind["deuda_pde"]["magnitud"] == "extensiva"
    assert catalogo.valores[("moneda", "LCU")]["agregacion"] == "no_agregable"
    assert catalogo.valores[("normalizacion", "pct_del_pib")]["peso_hereda"] == ("frecuencia",)
    assert sorted(e["orden"] for e in catalogo.expresiones.values()) == [1, 2, 3, 4, 5]
    # Todo peso pib hereda la frecuencia (la regla trimestral de la app).
    for quien, r in [*ind.items(), *catalogo.valores.items(), *catalogo.expresiones.items()]:
        if r["peso_indicador"] == "pib":
            assert r["peso_hereda"] == ("frecuencia",), quien


# ── Casos sintéticos ────────────────────────────────────────────────────────────────

ALTA_SIN_REGLA = """\
INSERT INTO indicadores.indicador (codigo, nombre, unidad_defecto, descripcion)
VALUES ('tasa_sintetica', 'Tasa sintética', '%', 'Prueba; con punto y coma')
ON CONFLICT DO NOTHING;
"""

ALTA_CON_REGLA = """\
INSERT INTO indicadores.indicador
    (codigo, nombre, unidad_defecto, descripcion, magnitud, agregacion, peso_indicador)
VALUES ('tasa_sintetica', 'Tasa sintética', '%', '', 'intensiva', 'media_ponderada', 'poblacion')
ON CONFLICT DO NOTHING;
"""

ALTA_Y_BLOQUE = ALTA_SIN_REGLA + """
-- reglas-agregacion:indicador
UPDATE indicadores.indicador AS i
   SET magnitud = r.magnitud, agregacion = r.agregacion, peso_indicador = r.peso_indicador,
       peso_dimensiones = r.peso_dimensiones::jsonb, peso_hereda = r.peso_hereda::text[]
  FROM (VALUES
    ('tasa_sintetica', 'intensiva', 'media_ponderada', 'poblacion', '{}', '{}')
  ) AS r (codigo, magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
 WHERE i.codigo = r.codigo;
"""

def _con(tmp_path: Path, db: Path, extra: dict[int, str], hasta: int = 10**6) -> Catalogo:
    rutas = [r for r in _migraciones(db) if _numero(r) < hasta]
    for numero, sql in extra.items():
        ruta = tmp_path / f"{numero}_sintetica.up.sql"
        ruta.write_text(sql, encoding="utf-8")
        rutas.append(ruta)
    return reconstruir(db / "baseline/semillas.sql", _version(db), rutas)


def test_un_alta_sin_regla_falla(tmp_path: Path, db: Path) -> None:
    cat = _con(tmp_path, db, {990: ALTA_SIN_REGLA})
    assert sin_regla(cat) == ["tasa_sintetica"]


@pytest.mark.parametrize("sql", [ALTA_CON_REGLA, ALTA_Y_BLOQUE], ids=["columnas", "bloque"])
def test_un_alta_con_media_ponderada_por_poblacion_pasa(
    tmp_path: Path, db: Path, sql: str
) -> None:
    cat = _con(tmp_path, db, {990: sql})
    assert cat.indicadores["tasa_sintetica"]["agregacion"] == "media_ponderada"
    assert sin_regla(cat) == []
    assert reglas_invalidas(cat) == []
    assert not cat.huerfanas


def test_un_peso_que_no_se_suma_es_invalido(tmp_path: Path, db: Path) -> None:
    cat = _con(tmp_path, db, {990: ALTA_CON_REGLA.replace("'poblacion'", "'tasa_paro'")})
    assert any("el peso tasa_paro no se suma" in p for p in reglas_invalidas(cat))


def test_un_update_de_la_regla_fuera_de_bloque_no_se_traga(tmp_path: Path, db: Path) -> None:
    sql = "UPDATE indicadores.indicador SET agregacion = 'suma' WHERE codigo = 'pib';\n"
    with pytest.raises(AssertionError, match="fuera de un bloque"):
        _con(tmp_path, db, {990: sql})


def test_la_164_pone_el_not_null_y_activa_el_punto_3(db: Path) -> None:
    """La 164 existe, aborta con la lista de códigos si falta alguna regla y pone el NOT
    NULL de las dos columnas; su down lo quita. Sin ella el punto 3 no se comprueba."""
    rutas = [r for r in _migraciones(db) if _numero(r) == MIGRACION_NOT_NULL]
    assert len(rutas) == 1, f"esperaba una sola {MIGRACION_NOT_NULL} .up.sql: {rutas}"
    up = _enmascarar(rutas[0].read_text(encoding="utf-8"), cadenas=False)
    for col in ("magnitud", "agregacion"):
        assert re.search(rf"ALTER\s+COLUMN\s+{col}\s+SET\s+NOT\s+NULL", up, re.I), col
    assert re.search(r"ALTER\s+TABLE\s+indicadores\.indicador\b", up, re.I)
    # La comprobación previa va antes del ALTER y lista los códigos.
    chk = re.search(r"IS\s+NULL\s+OR\s+agregacion\s+IS\s+NULL.*?RAISE\s+EXCEPTION", up,
                    re.I | re.DOTALL)
    assert chk and chk.start() < up.upper().index("ALTER TABLE"), "falta la comprobación previa"
    assert "string_agg(codigo" in up
    down = _enmascarar(rutas[0].with_name(rutas[0].name.replace(".up.", ".down."))
                       .read_text(encoding="utf-8"), cadenas=False)
    for col in ("magnitud", "agregacion"):
        assert re.search(rf"ALTER\s+COLUMN\s+{col}\s+DROP\s+NOT\s+NULL", down, re.I), col


@pytest.mark.parametrize(
    ("sql", "falla"),
    [(ALTA_SIN_REGLA, True), (ALTA_Y_BLOQUE, True), (ALTA_CON_REGLA, False)],
    ids=["sin-columnas", "alta-y-luego-bloque", "con-columnas"],
)
def test_tras_la_164_un_alta_sin_las_columnas_falla(
    tmp_path: Path, db: Path, sql: str, falla: bool
) -> None:
    # Las migraciones reales hasta la 164 (incluida) y una 165 sintética. Con el NOT NULL,
    # un alta sin las columnas revienta en la BD aunque un bloque le ponga la regla después.
    cat = _con(tmp_path, db, {165: sql}, hasta=165)
    if falla:
        assert cat.altas_sin_regla == ["165_sintetica.up.sql: alta sin ['agregacion', 'magnitud']"]
        with pytest.raises(AssertionError):
            test_tras_la_164_toda_alta_nombra_la_regla(cat)
    else:
        assert cat.altas_sin_regla == []
        assert sin_regla(cat) == []


def test_antes_de_la_164_un_alta_sin_las_columnas_no_cuenta(tmp_path: Path, db: Path) -> None:
    # Una alta anterior a la 164 puede apoyarse en un bloque de reglas (como la 162).
    cat = _con(tmp_path, db, {163: ALTA_Y_BLOQUE}, hasta=164)
    assert cat.altas_sin_regla == []
    assert sin_regla(cat) == []


@pytest.mark.parametrize(
    "alta",
    [
        'INSERT INTO "indicadores"."indicador" (codigo, nombre)',
        "INSERT INTO INDICADORES.INDICADOR (codigo, nombre)",
        "INSERT INTO indicadores . indicador AS i (codigo, nombre)",
        "SET search_path = indicadores, public;\nINSERT INTO indicador (codigo, nombre)",
        'SET search_path = indicadores;\nINSERT INTO "indicador" (codigo, nombre)',
    ],
    ids=["comillas", "mayusculas", "alias", "search-path", "search-path-comillas"],
)
def test_tras_la_164_el_alta_se_ve_en_cualquier_forma(tmp_path: Path, db: Path, alta: str) -> None:
    cat = _con(tmp_path, db, {165: f"{alta}\nVALUES ('tasa_sintetica', 'Tasa');\n"}, hasta=165)
    assert cat.altas_sin_regla == ["165_sintetica.up.sql: alta sin ['agregacion', 'magnitud']"]
    assert sin_regla(cat) == ["tasa_sintetica"]


@pytest.mark.parametrize(
    "alta",
    [
        "INSERT INTO otro.indicador (codigo, nombre)",
        'INSERT INTO "otro"."indicador" (codigo, nombre)',
        "INSERT INTO indicadores.indicador_x (codigo, nombre)",
    ],
    ids=["otro-esquema", "otro-esquema-comillas", "otra-tabla"],
)
def test_un_alta_en_otra_tabla_no_cuenta(tmp_path: Path, db: Path, alta: str) -> None:
    cat = _con(tmp_path, db, {165: f"{alta}\nVALUES ('tasa_sintetica', 'Tasa');\n"}, hasta=165)
    assert cat.altas_sin_regla == []
    assert "tasa_sintetica" not in cat.indicadores


ESQUEMA_164 = """\
CREATE TABLE indicadores.indicador (
    codigo text NOT NULL,
    nombre text NOT NULL,
    magnitud text{nn},
    agregacion text{nn},
    peso_indicador text
);
"""


def test_con_el_baseline_en_la_164_el_punto_3_sigue_activo(tmp_path: Path, db: Path) -> None:
    # Si el baseline se regenera en la 164 o después, la 164 ya no está entre las
    # migraciones que se leen: el NOT NULL lo dice el esquema del baseline.
    esquema = tmp_path / "esquema.sql"
    esquema.write_text(ESQUEMA_164.format(nn=" NOT NULL"), encoding="utf-8")
    alta = tmp_path / "165_sintetica.up.sql"
    alta.write_text(ALTA_SIN_REGLA, encoding="utf-8")
    cat = reconstruir(db / "baseline/semillas.sql", 164, [alta], esquema)
    assert cat.altas_sin_regla == ["165_sintetica.up.sql: alta sin ['agregacion', 'magnitud']"]


@pytest.mark.parametrize(
    ("esquema_sql", "mensaje"),
    [
        (ESQUEMA_164.format(nn=""), "no trae magnitud y agregacion NOT NULL"),
        ("CREATE TABLE indicadores.indicador (\n    codigo text NOT NULL\n);\n",
         "sin las columnas de la regla"),
        ("-- vacío\n", "no encuentro «CREATE TABLE indicadores.indicador»"),
    ],
    ids=["anulable", "sin-columnas", "sin-tabla"],
)
def test_con_el_baseline_en_la_164_sin_saberlo_falla(
    tmp_path: Path, db: Path, esquema_sql: str, mensaje: str
) -> None:
    esquema = tmp_path / "esquema.sql"
    esquema.write_text(esquema_sql, encoding="utf-8")
    with pytest.raises(AssertionError, match=mensaje):
        reconstruir(db / "baseline/semillas.sql", 164, [], esquema)


def test_el_esquema_del_baseline_actual_se_lee(db: Path) -> None:
    # El baseline de hoy (143) no tiene las columnas: la función lo dice en vez de adivinar.
    if _version(db) >= MIGRACION_NOT_NULL:
        assert regla_not_null_en_esquema(db / "baseline/esquema.sql")
    else:
        with pytest.raises(AssertionError, match="sin las columnas de la regla"):
            regla_not_null_en_esquema(db / "baseline/esquema.sql")
