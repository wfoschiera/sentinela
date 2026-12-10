"""Command line: field → chart + phenology + comparison, without the bot.

uv run sentinela analisar data/exemplo/campo.gpkg            # every field in the file
uv run sentinela analisar data/exemplo/campo.gpkg --nome sm1 --faixas
uv run sentinela analisar --ponto=-55.35,-11.95 --raio 150   # point + radius (the = is needed: the value starts with '-')
"""

import argparse
import json
from pathlib import Path

import ee
import pandas as pd

import sentinela
from sentinela import cache, config, geometria, imagem, sentinel2
from sentinela.comparacao import comparar_safras
from sentinela.fenologia import fenologia, verificar
from sentinela.grafico import grafico_safra
from sentinela.suavizacao import suavizar

INICIO_HISTORICO = "2019-08-01"  # Sentinel-2 L2A covers Brazil from ~2019: up to 6 past seasons


def safra_de(data: pd.Timestamp) -> str:
    ano = data.year if data.month >= 8 else data.year - 1
    return f"{ano}/{str(ano + 1)[-2:]}"


def campos(arquivo: str | None, ponto: str | None, raio: float) -> list[tuple[str, ee.Geometry]]:
    if arquivo:
        return [(n, ee.Geometry(g)) for n, g in geometria.carregar_arquivo(arquivo)]
    lon, lat = (float(v) for v in ponto.split(","))
    return [(f"ponto_{lat:.4f}_{lon:.4f}", geometria.de_ponto(lon, lat, raio))]


def processar(nome: str, geom: ee.Geometry, safras: list[str], pasta: Path, faixas: bool) -> dict:
    hoje = pd.Timestamp.now().normalize().date().isoformat()
    bruto = cache.serie(geom, INICIO_HISTORICO, hoje)
    curva = suavizar(sentinel2.para_dataframe(bruto))
    resumo = {
        "talhao": nome,
        "consulta": {"cache": bruto["_cache"], "segundos": bruto["_segundos"], "cenas": len(bruto["linhas"])},
        "safras": {},
    }
    pasta.mkdir(parents=True, exist_ok=True)
    for safra in safras:
        ciclos = fenologia(curva, safra)
        resumo["safras"][safra] = {
            "ciclos": [c.para_dict() for c in ciclos],
            "avisos": verificar(ciclos),
            "comparacao": comparar_safras(curva, safra),
        }
        arq = pasta / f"{safra.replace('/', '-')}.png"
        arq.write_bytes(grafico_safra(curva, safra, nome))
        if faixas:
            for c in ciclos:
                for fase in ("inicio", "fim"):
                    d = getattr(c, fase)
                    if d is None:
                        continue
                    titulo = f"{nome} · {c.posicao} · {fase} estimado {d.data.date()} (confiança {d.confianca})"
                    destino = pasta / f"faixa_{safra.replace('/', '-')}_{c.posicao.replace(' ', '-')}_{fase}.png"
                    destino.write_bytes(imagem.faixa_validacao(geom, d.data.date().isoformat(), titulo))
    (pasta / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2))
    return resumo


def main() -> None:
    p = argparse.ArgumentParser(
        prog="sentinela analisar", description="Monitor de talhão: curva, fenologia e comparação."
    )
    p.add_argument("arquivo", nargs="?", help="GeoJSON / KML / KMZ / GeoPackage file")
    p.add_argument("--ponto", help="lon,lat instead of a file (write --ponto=-55.35,-11.95)")
    p.add_argument("--nome", help="only this field (by name)")
    p.add_argument("--raio", type=float, default=100, help="radius in m for --ponto")
    p.add_argument("--safra", action="append", help="season like 2025/26 (repeatable); default: last and current")
    p.add_argument("--faixas", action="store_true", help="also render before/after image strips for each date")
    p.add_argument("--saida", default=str(config.SAIDA), help="output folder")
    a = p.parse_args()
    if bool(a.arquivo) == bool(a.ponto):
        p.error("give a file or --ponto (one of them)")

    sentinela.iniciar()
    atual = safra_de(pd.Timestamp.now())
    anterior = f"{int(atual[:4]) - 1}/{atual[2:4]}"
    safras = a.safra or [anterior, atual]
    for nome, geom in campos(a.arquivo, a.ponto, a.raio):
        if a.nome and nome != a.nome:
            continue
        r = processar(nome, geom, safras, Path(a.saida) / nome, a.faixas)
        q = r["consulta"]
        print(f"\n== {nome}  (EE: {q['cenas']} scenes, cache {q['cache']}, {q['segundos']} s)")
        for safra, s in r["safras"].items():
            print(f"  {safra}")
            for c in s["ciclos"]:
                datas = " → ".join(
                    f"{f} {c[f]['data']} ({c[f]['confianca']})" for f in ("inicio", "pico", "fim") if c[f]
                )
                print(f"    {c['posicao']} [{c['estado']}]: {datas}")
            for aviso in s["avisos"]:
                print(f"    ⚠ {aviso}")
            comp = s["comparacao"]
            if "erro" not in comp:
                print(
                    f"    {comp['data']}: {comp['valor_atual']} vs normal {comp['normal_na_data']} ({comp['diferenca_pct']:+}%) → {comp['situacao']}"
                )
        print(f"  → {Path(a.saida) / nome}/")


if __name__ == "__main__":
    main()
