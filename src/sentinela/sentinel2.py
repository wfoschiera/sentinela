"""Sentinel-2 with the Cloud Score+ mask, vegetation indices and the raw zonal time series."""

import ee
import pandas as pd

S2 = "COPERNICUS/S2_SR_HARMONIZED"
CLOUD_SCORE_PLUS = "GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"
# cs_cdf >= 0.60 is the threshold Google suggests for "clear" pixels
LIMIAR_CS = 0.60


def colecao(geom: ee.Geometry, inicio: str, fim: str, limiar_cs: float = LIMIAR_CS) -> ee.ImageCollection:
    """Surface reflectance (0–1) with cloudy pixels masked by Cloud Score+."""

    def mascarar(img):
        limpo = img.select("cs_cdf").gte(limiar_cs)
        refl = img.select(["B2", "B3", "B4", "B8"]).divide(10000).updateMask(limpo)
        return ee.Image(refl.copyProperties(img, ["system:time_start"]))

    return (
        ee.ImageCollection(S2)
        .filterBounds(geom)
        .filterDate(inicio, fim)
        .linkCollection(ee.ImageCollection(CLOUD_SCORE_PLUS), ["cs_cdf"])
        .map(mascarar)
    )


def ndvi(img: ee.Image) -> ee.Image:
    return img.normalizedDifference(["B8", "B4"]).rename("NDVI")


def evi(img: ee.Image) -> ee.Image:
    return img.expression(
        "2.5 * (N - R) / (N + 6 * R - 7.5 * B + 1)",
        {"N": img.select("B8"), "R": img.select("B4"), "B": img.select("B2")},
    ).rename("EVI")


INDICES = {"NDVI": ndvi, "EVI": evi}


def serie_bruta(geom: ee.Geometry, inicio: str, fim: str, indice: str = "NDVI", escala: int = 10) -> dict:
    """One getInfo() for the whole series: {"total": pixels in the field, "linhas": [[t_ms, mean, n_valid], ...]}.

    Fully cloudy scenes have a null mean and are dropped by reduceColumns.
    """
    calc = INDICES[indice]
    redutor = ee.Reducer.mean().combine(ee.Reducer.count(), sharedInputs=True)
    total = ee.Image.constant(1).reduceRegion(ee.Reducer.count(), geom, escala).get("constant")

    def reduzir(img):
        stats = calc(img).reduceRegion(redutor, geom, escala, maxPixels=1e9)
        return ee.Feature(
            None,
            {
                "t": img.get("system:time_start"),
                "valor": stats.get(f"{indice}_mean"),
                "n": stats.get(f"{indice}_count"),
            },
        )

    linhas = (
        colecao(geom, inicio, fim).map(reduzir).reduceColumns(ee.Reducer.toList(3), ["t", "valor", "n"]).get("list")
    )
    return ee.Dictionary({"total": total, "linhas": linhas}).getInfo()


def para_dataframe(bruto: dict, frac_minima: float = 0.0) -> pd.DataFrame:
    """Raw series → DataFrame indexed by date, with columns valor, n, frac_validos.

    Fields on a tile overlap get 2 scenes on the same day: merge them with an n-weighted mean.
    """
    total = bruto["total"]
    df = pd.DataFrame(bruto["linhas"], columns=["t", "valor", "n"])
    if df.empty:
        return pd.DataFrame(columns=["valor", "n", "frac_validos"], index=pd.DatetimeIndex([], name="data"))
    df["data"] = pd.to_datetime(df["t"], unit="ms").dt.normalize()
    df = df[df["n"] > 0]
    df["peso"] = df["valor"] * df["n"]
    dia = df.groupby("data").agg(peso=("peso", "sum"), n=("n", "sum"))
    dia["valor"] = dia["peso"] / dia["n"]
    dia["frac_validos"] = (dia["n"] / total).clip(upper=1.0)
    return dia.loc[dia["frac_validos"] >= frac_minima, ["valor", "n", "frac_validos"]]
