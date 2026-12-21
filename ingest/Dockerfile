FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Dependencias del sistema para geopandas / pyproj / shapely
RUN apt-get update && apt-get install -y --no-install-recommends \
        gdal-bin \
        libgdal-dev \
        libgeos-dev \
        libproj-dev \
        proj-bin \
        proj-data \
        curl \
        ca-certificates \
        unzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Instalamos sólo las dependencias (no el paquete) para no chocar con el bind mount.
# El código vive en /app (montado en compose) y se importa vía PYTHONPATH.
COPY pyproject.toml ./
RUN python -c "import tomllib, subprocess, sys; \
data = tomllib.load(open('pyproject.toml','rb')); \
deps = data['project']['dependencies'] + data['project']['optional-dependencies']['dev']; \
subprocess.check_call([sys.executable, '-m', 'pip', 'install', *deps])"

CMD ["bash", "-lc", "echo 'use: docker compose run --rm ingest python -m datamaps_ingest.cli <cmd>'; sleep infinity"]
