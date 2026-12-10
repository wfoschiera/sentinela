"""A field vs. the region: where its soy and second-crop peaks fall among all crop pixels in the reference region.

What the analyst did by hand (open the images, compare with the neighbors) as two numbers from Earth Engine:
- region = crop pixels in the reference box (config.REGIAO; default ~90 × 75 km around Sinop): bare soil/straw in Jul–Sep (NDVI p10 ≤ 0.35)
  and some crop in the season (soy-window p90 ≥ 0.5). Weak fields stay in, on purpose.
- metric = NDVI p90 in the soy window (Nov 15–Feb 1) and in the second-crop window (Mar 15–Jun 1), cloud-masked.
- the field's value = median of its pixels; its position = percentile in the regional distribution.
One season of regional distribution ≈ 45 s in EE (4.2 M pixels at 30 m), cached on disk; closed seasons never expire.

uv run sentinela regiao 2025/26     → every known field ranked, weakest first
"""

import json
import sys
from functools import partial
from pathlib import Path

import ee
import numpy as np

from sentinela import campo, config, sentinel2
from sentinela.delinear import SECO_MAX

PCTS = list(range(5, 100, 5))
JANELAS = {"pico_soja": ("11-15", "02-01", 1), "pico_segunda": ("03-15", "06-01", 1)}  # (start, end, end's year offset)
ABAIXO, ACIMA = 20, 80  # percentiles
SEM_CULTURA = 0.5  # p90 NDVI below this in the window = no crop there (fallow, off-season pivot), not a weak crop
PASTA = config.CACHE_REGIAO


def _ano(safra: str) -> int:
    return int(safra.split("/")[0])


def imagem_picos(geom: ee.Geometry, safra: str) -> ee.Image:
    a = _ano(safra)

    def p90(ini, fim):
        return sentinel2.colecao(geom, ini, fim).map(sentinel2.ndvi).reduce(ee.Reducer.percentile([90]))

    soja = p90(f"{a}-11-15", f"{a + 1}-02-01").rename("pico_soja")
    segunda = p90(f"{a + 1}-03-15", f"{a + 1}-06-01").rename("pico_segunda")
    return soja.addBands(segunda)


def mascara_regional(geom: ee.Geometry, safra: str) -> ee.Image:
    a = _ano(safra)
    seco = sentinel2.colecao(geom, f"{a}-07-01", f"{a}-10-01").map(sentinel2.ndvi).reduce(ee.Reducer.percentile([10]))
    return seco.lte(SECO_MAX).And(imagem_picos(geom, safra).select("pico_soja").gte(0.5))


IBGE = config.MUNICIPIOS
RAIO_ENTORNO_KM = 10


def distribuicao(safra: str, geom: ee.Geometry | None = None, chave: str = "regiao", pasta: Path = PASTA) -> dict:
    """{"pico_soja": [p5..p95], "pico_segunda": [...], "pixels": n} for crop pixels inside `geom` (default: the
    reference box, config.REGIAO). Cached per (season, chave); `chave` must identify the area (e.g. "municipio-5107925")."""
    arq = pasta / f"{chave}_{safra.replace('/', '-')}.json"
    if arq.exists():
        return json.loads(arq.read_text())
    antigo = pasta / f"{safra.replace('/', '-')}.json"  # first version cached the box without a key
    if chave == "regiao" and antigo.exists():
        return json.loads(antigo.read_text())
    R = geom or ee.Geometry.Rectangle(list(campo.REGIAO))
    red = ee.Reducer.percentile(PCTS).combine(ee.Reducer.count(), sharedInputs=True)
    r = (
        imagem_picos(R, safra)
        .updateMask(mascara_regional(R, safra))
        .reduceRegion(red, R, 30, maxPixels=1e9, tileScale=4)
        .getInfo()
    )
    if not r.get("pico_soja_count"):
        return {"pixels": 0, "safra": safra}
    d = {b: [r[f"{b}_p{p}"] for p in PCTS] for b in JANELAS} | {"pixels": r["pico_soja_count"], "safra": safra}
    pasta.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(d))
    return d


def municipio_de(geom_4326) -> dict | None:
    """IBGE municipality containing the area's center (shapely geometry in EPSG:4326): code, name, simplified shape."""
    import geopandas as gpd

    if not IBGE.exists():
        return None
    c = geom_4326.representative_point()
    m = gpd.read_file(IBGE, layer="municipios", bbox=(c.x - 0.01, c.y - 0.01, c.x + 0.01, c.y + 0.01)).to_crs(4326)
    m = m[m.contains(c)]
    if m.empty:
        return None
    linha = m.iloc[0]
    forma = gpd.GeoSeries([linha.geometry], crs=4326).to_crs(campo.CRS_METRICO).simplify(100).to_crs(4326).iloc[0]
    return {"codigo": str(linha["CD_MUN"]), "nome": linha["NM_MUN"], "geom": forma}


def posicao(valor: float | None, dist: dict, banda: str) -> dict:
    """Where a peak value falls in one reference distribution."""
    if valor is None:
        return {"erro": "sem imagem limpa nessa janela"}
    if valor < SEM_CULTURA:
        return {"ndvi": round(valor, 2), "situacao": "sem cultura nessa janela"}
    if not dist.get("pixels"):
        return {"erro": "sem lavoura de referência nessa área"}
    q = dist[banda]
    p = percentil(valor, q)
    situacao = "abaixo do esperado" if p < ABAIXO else "acima do esperado" if p > ACIMA else "dentro do esperado"
    return {
        "ndvi": round(valor, 2),
        "mediana": round(q[PCTS.index(50)], 2),
        "p10_p90": [round(q[PCTS.index(10)], 2), round(q[PCTS.index(90)], 2)],
        "percentil": round(p),
        "situacao": situacao,
    }


def percentil(valor: float, quantis: list[float]) -> float:
    """Position of `valor` in a distribution given by its p5..p95 (linear between them, clipped to 1–99)."""
    return float(np.clip(np.interp(valor, quantis, PCTS, left=1, right=99), 1, 99))


def valores_talhoes(talhoes: dict[str, ee.Geometry], safra: str) -> dict[str, dict]:
    """Median peak of each field, one EE call for all of them."""
    if not talhoes:
        return {}
    fc = ee.FeatureCollection([ee.Feature(g, {"nome": n}) for n, g in talhoes.items()])
    uniao = fc.geometry().bounds()
    r = imagem_picos(uniao, safra).reduceRegions(fc, ee.Reducer.median(), 10).getInfo()
    return {f["properties"]["nome"]: {b: f["properties"].get(b) for b in JANELAS} for f in r["features"]}


def comparar_regiao(nome: str, geom: ee.Geometry, safra: str) -> dict:
    dist = distribuicao(safra)
    vals = valores_talhoes({nome: geom}, safra)[nome]
    saida = {
        "talhao": nome,
        "safra": safra,
        "regiao": f"lavouras da região de referência, {config.REGIAO_NOME} ({dist['pixels'] * 0.09:,.0f} ha de pixels de lavoura)".replace(
            ",", "."
        ),
    }
    for b, rotulo in (("pico_soja", "soja (pico nov–jan)"), ("pico_segunda", "segunda safra (pico mar–mai)")):
        v = vals.get(b)
        if v is None:
            saida[b] = {"erro": "sem imagem limpa no talhão nessa janela"}
            continue
        q = dist[b]
        if v < SEM_CULTURA:
            saida[b] = {
                "fase": rotulo,
                "ndvi_talhao": round(v, 2),
                "situacao": "sem cultura nessa janela (pousio, entressafra ou plantio fora de época): não dá para comparar com a região",
            }
            continue
        p = percentil(v, q)
        situacao = (
            "abaixo do esperado para a região"
            if p < ABAIXO
            else "acima do esperado para a região"
            if p > ACIMA
            else "dentro do esperado para a região"
        )
        saida[b] = {
            "fase": rotulo,
            "ndvi_talhao": round(v, 2),
            "mediana_regiao": round(q[PCTS.index(50)], 2),
            "faixa_regiao_p10_p90": [round(q[PCTS.index(10)], 2), round(q[PCTS.index(90)], 2)],
            "percentil_na_regiao": round(p),
            "situacao": situacao,
        }
    return saida


def _celula(valores: dict, percentis: dict, banda: str) -> str:
    if percentis[banda] is not None:
        return f"{valores[banda]:.2f} (p{percentis[banda]:.0f})"
    return f"{valores[banda]:.2f} (sem cultura)" if valores[banda] is not None else "  —     "


def main():
    import sentinela
    from sentinela.agente import Registro

    sentinela.iniciar()
    safra = sys.argv[1] if len(sys.argv) > 1 else "2025/26"
    reg = Registro()
    reg.carregar_campo()
    lavouras = {n: t.geom for n, t in reg.talhoes.items() if t.uso_esperado not in ("pastagem", "floresta")}
    dist = distribuicao(safra)
    vals = valores_talhoes(lavouras, safra)
    linhas = []
    for n, v in vals.items():
        ps = {b: percentil(v[b], dist[b]) if v[b] is not None and v[b] >= SEM_CULTURA else None for b in JANELAS}
        linhas.append((n, v, ps))
    linhas.sort(key=lambda x: x[2]["pico_soja"] if x[2]["pico_soja"] is not None else 999)
    print(
        f"safra {safra} · region soy peak median {dist['pico_soja'][PCTS.index(50)]:.2f} · {len(linhas)} fields, weakest soy first"
    )
    for n, v, ps in linhas:
        f = partial(_celula, v, ps)
        print(f"  {n:24} soja {f('pico_soja')}   segunda {f('pico_segunda')}")


if __name__ == "__main__":
    main()
