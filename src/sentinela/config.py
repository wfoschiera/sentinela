"""Where sentinela reads and writes, and which region it watches: resolved once, from the environment.

The `.env` file is loaded here, on import, without overriding variables already set in the environment, so every
setting below can live in `.env` or be exported in the shell. Relative paths are resolved against the repo root when
running from a clone (the usual case), or against the current directory when installed as a package.

| Variable                 | Default                                  | What it is |
|--------------------------|------------------------------------------|------------|
| `SENTINELA_ENV`          | `<raiz>/.env`                            | the secrets file (see .env.example) |
| `SENTINELA_CAMPO`        | `data/exemplo/campo.gpkg`                | your fields (layer `talhoes`); `fazendas.gpkg` next to it holds the farms |
| `SENTINELA_MUNICIPIOS`   | `data/ibge/municipios_mt_2025.gpkg`      | IBGE municipalities (layer `municipios`: CD_MUN, NM_MUN) |
| `SENTINELA_ESTADO`       | `.sentinela/`                            | cache, agent log, authorized chats, saved charts |
| `SENTINELA_REGIAO`       | `-55.9,-12.2,-55.1,-11.5`                | reference region box (lon_min, lat_min, lon_max, lat_max), EPSG:4326 |
| `SENTINELA_REGIAO_NOME`  | `norte de Mato Grosso, em volta de Sinop`| how the bot names that region |
| `SENTINELA_CRS_METRICO`  | `EPSG:31981` (SIRGAS 2000 / UTM 21S)     | metric CRS for areas and buffers; pick your UTM zone |
"""

import os
from pathlib import Path

from dotenv import load_dotenv


def _raiz() -> Path:
    clone = Path(__file__).resolve().parents[2]
    return clone if (clone / "pyproject.toml").exists() else Path.cwd()


RAIZ = _raiz()


def _caminho(variavel: str, padrao: Path) -> Path:
    valor = os.environ.get(variavel)
    p = Path(valor).expanduser() if valor else padrao
    return p if p.is_absolute() else RAIZ / p


ENV = _caminho("SENTINELA_ENV", RAIZ / ".env")
load_dotenv(ENV, override=False)

CAMPO = _caminho("SENTINELA_CAMPO", RAIZ / "data" / "exemplo" / "campo.gpkg")
FAZENDAS = CAMPO.with_name("fazendas.gpkg")
MUNICIPIOS = _caminho("SENTINELA_MUNICIPIOS", RAIZ / "data" / "ibge" / "municipios_mt_2025.gpkg")

ESTADO = _caminho("SENTINELA_ESTADO", RAIZ / ".sentinela")
CACHE_SERIES = ESTADO / "cache" / "series"
CACHE_REGIAO = ESTADO / "cache" / "regiao"
LOG_AGENTE = ESTADO / "agente.jsonl"
AUTORIZADOS = ESTADO / "autorizados.json"
SAIDA = ESTADO / "saida"


def _caixa(texto: str) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = (float(v) for v in texto.split(","))
    if not (x0 < x1 and y0 < y1):
        raise ValueError(f"SENTINELA_REGIAO must be lon_min,lat_min,lon_max,lat_max; got {texto!r}")
    return x0, y0, x1, y1


REGIAO = _caixa(os.environ.get("SENTINELA_REGIAO", "-55.9,-12.2,-55.1,-11.5"))
REGIAO_NOME = os.environ.get("SENTINELA_REGIAO_NOME", "norte de Mato Grosso, em volta de Sinop")
CRS_METRICO = os.environ.get("SENTINELA_CRS_METRICO", "EPSG:31981")
