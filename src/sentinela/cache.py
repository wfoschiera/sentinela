"""Disk cache for Earth Engine series: a cold query takes 5–20 s, a chat answer can't wait for that every time.

Key = hash of the serialized EE expression (same geometry + parameters → same key).
Ranges ending in the last 30 days expire after 6 h (new scenes keep arriving); closed ranges never expire.
Lives under SENTINELA_ESTADO (see config.py): delete the folder to start cold.
"""

import hashlib
import json
import time
from pathlib import Path

import ee
import pandas as pd

from sentinela import config, sentinel2

PASTA = config.CACHE_SERIES
RECENTE_DIAS = 30
VALIDADE_RECENTE_S = 6 * 3600


def _chave(geom: ee.Geometry, inicio: str, fim: str, indice: str) -> str:
    texto = json.dumps([geom.serialize(), inicio, fim, indice, sentinel2.LIMIAR_CS])
    return hashlib.sha256(texto.encode()).hexdigest()[:32]


def _expirado(criado: float, fim: str, agora: float) -> bool:
    recente = pd.Timestamp(fim) >= pd.Timestamp.now() - pd.Timedelta(days=RECENTE_DIAS)
    return recente and agora - criado > VALIDADE_RECENTE_S


def serie(geom: ee.Geometry, inicio: str, fim: str, indice: str = "NDVI", pasta: Path = PASTA) -> dict:
    """sentinel2.serie_bruta with a disk cache. Adds "_cache": "hit" | "miss" and "_segundos" for the logs."""
    arq = pasta / f"{_chave(geom, inicio, fim, indice)}.json"
    agora = time.time()
    if arq.exists():
        salvo = json.loads(arq.read_text())
        if not _expirado(salvo["criado"], fim, agora):
            return {**salvo["bruto"], "_cache": "hit", "_segundos": 0.0}
    t0 = time.perf_counter()
    bruto = sentinel2.serie_bruta(geom, inicio, fim, indice)
    segundos = round(time.perf_counter() - t0, 1)
    pasta.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps({"criado": agora, "bruto": bruto}))
    return {**bruto, "_cache": "miss", "_segundos": segundos}
