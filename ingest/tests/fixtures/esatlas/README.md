# es-atlas 0.6.0 (copia local)

Los tres TopoJSON de `https://unpkg.com/es-atlas@0.6.0/es/` tal cual se descargaron el
2026-10-25 (sha256 abajo). Los usa `ingest-geo --desde-dir` para cargar las geometrías de
España sin red (CI y `db/bootstrap.sh --ci`), y pueden servir de caché a mano copiándolos a
`/app/_cache/esatlas/`.

- Código de es-atlas: MIT (Martín González, https://github.com/martgnz/es-atlas).
- Datos: IGN / CNIG, CC-BY 4.0 (la fuente `ign_cnig_lineas_limite` del catálogo).

| Fichero | sha256 |
|---|---|
| autonomous_regions.json | c99ec36ed214619ab680de4dca8c5aefe36753f20cfe3efe10051d4d1e10b6dc |
| provinces.json | 46006b08bc75c8c07caeadbd27cf2c7a526f77ec62966dca515498925db26e47 |
| municipalities.json | 5fbb353b1b8ef145d2c39d59bb93d9ac473b83fff299aec791c0b812a9924b1e |
