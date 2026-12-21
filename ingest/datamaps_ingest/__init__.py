"""DataMaps ingest package.

ETL para datos electorales (Ministerio del Interior) y geometrías oficiales
(IGN — Líneas Límite). Idempotente: cada loader actualiza filas existentes
en vez de duplicarlas.
"""

__version__ = "0.1.0"
