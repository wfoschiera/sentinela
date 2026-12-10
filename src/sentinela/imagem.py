"""Field thumbnails: the closest clear Sentinel-2 image to a date, and before/after strips to check dates by eye."""

import io
from concurrent.futures import ThreadPoolExecutor

import ee
import matplotlib

matplotlib.use("Agg")
import matplotlib.image as mpimg
import matplotlib.pyplot as plt
import pandas as pd
import requests

from sentinela import sentinel2

VIS = {
    "cor verdadeira": {"bands": ["B4", "B3", "B2"], "min": 0, "max": 0.3, "gamma": 1.3},
    "falsa cor": {"bands": ["B8", "B4", "B3"], "min": 0, "max": 0.45, "gamma": 1.3},  # vegetation = red
}
LIMPO_MINIMO = 0.9  # share of the field's pixels that must be clear
CONTORNO = "ffff00"


def cenas_mais_proximas(geom: ee.Geometry, datas: list[str], janela_dias: int = 20) -> list[dict | None]:
    """For each target date, the closest date with ≥ 90% of the field clear. One getInfo for all dates."""
    cs = ee.ImageCollection(sentinel2.CLOUD_SCORE_PLUS)

    def melhor(alvo):
        alvo = ee.Date(alvo)
        col = (
            ee.ImageCollection(sentinel2.S2)
            .filterBounds(geom)
            .filterDate(alvo.advance(-janela_dias, "day"), alvo.advance(janela_dias + 1, "day"))
            .linkCollection(cs, ["cs_cdf"])
            .map(
                lambda img: img.set(
                    {
                        "limpo": img.select("cs_cdf")
                        .gte(sentinel2.LIMIAR_CS)
                        .reduceRegion(ee.Reducer.mean(), geom, 20)
                        .get("cs_cdf"),
                        "dist": ee.Number(img.get("system:time_start")).subtract(alvo.millis()).abs(),
                    }
                )
            )
            .filter(ee.Filter.gte("limpo", LIMPO_MINIMO))
            .sort("dist")
        )
        return ee.Algorithms.If(
            col.size().gt(0), ee.Date(col.first().get("system:time_start")).format("YYYY-MM-dd"), None
        )

    achadas = ee.List([melhor(d) for d in datas]).getInfo()
    return [{"alvo": d, "data": a} if a else None for d, a in zip(datas, achadas)]


def miniatura(
    geom: ee.Geometry, data: str, tipo: str = "cor verdadeira", margem_m: int = 300, largura: int = 384
) -> bytes:
    """PNG of the field on that exact date (same-day tiles mosaicked), field outline in yellow."""
    dia = ee.Date(data)
    img = ee.ImageCollection(sentinel2.S2).filterBounds(geom).filterDate(dia, dia.advance(1, "day")).mosaic()
    rgb = img.select(["B2", "B3", "B4", "B8"]).divide(10000).visualize(**VIS[tipo])
    contorno = ee.Image().byte().paint(ee.FeatureCollection([ee.Feature(geom)]), 1, 2).visualize(palette=[CONTORNO])
    url = rgb.blend(contorno).getThumbURL(
        {"region": geom.buffer(margem_m).bounds(), "dimensions": largura, "format": "png"}
    )
    resposta = requests.get(url, timeout=120)
    resposta.raise_for_status()
    return resposta.content


def montar_faixa(linhas: dict[str, list[tuple[str, bytes | None]]], titulo: str) -> bytes:
    """Grid PNG: one row per visualization, one column per date. Missing images show as 'sem imagem limpa'."""
    tipos = list(linhas)
    n = max(len(v) for v in linhas.values())
    fig, eixos = plt.subplots(
        len(tipos), n, figsize=(2.4 * n, 2.6 * len(tipos)), dpi=150, squeeze=False, facecolor="#fcfcfb"
    )
    for i, tipo in enumerate(tipos):
        for j, (rotulo, png) in enumerate(linhas[tipo]):
            ax = eixos[i][j]
            ax.set_xticks([]), ax.set_yticks([])
            if png:
                ax.imshow(mpimg.imread(io.BytesIO(png), format="png"))
            else:
                ax.text(0.5, 0.5, "sem imagem\nlimpa", ha="center", va="center", color="#52514e", fontsize=9)
            if i == 0:
                ax.set_title(rotulo, fontsize=8.5, color="#0b0b0b")
            if j == 0:
                ax.set_ylabel(tipo, fontsize=9, color="#52514e")
    fig.suptitle(titulo, x=0.01, ha="left", fontsize=11, fontweight="bold")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="#fcfcfb")
    plt.close(fig)
    return buf.getvalue()


def faixa_validacao(geom: ee.Geometry, data: str, titulo: str, deslocamentos=(-30, -15, 0, 15, 30)) -> bytes:
    """Before/after strip around an estimated date (bare soil → emergence → closed canopy)."""
    centro = pd.Timestamp(data)
    alvos = [(centro + pd.Timedelta(days=d)).date().isoformat() for d in deslocamentos]
    cenas = cenas_mais_proximas(geom, alvos, janela_dias=7)
    pedidos = [(tipo, c["data"]) for tipo in VIS for c in cenas if c]
    with ThreadPoolExecutor(max_workers=8) as pool:  # thumbnails are independent: ~26 s serial → ~5 s
        pngs = dict(zip(pedidos, pool.map(lambda p: miniatura(geom, p[1], p[0]), pedidos)))
    linhas = {
        tipo: [
            (f"{d:+d} d · {c['data']}" if c else f"{d:+d} d", pngs[(tipo, c["data"])] if c else None)
            for d, c in zip(deslocamentos, cenas)
        ]
        for tipo in VIS
    }
    return montar_faixa(linhas, titulo)
