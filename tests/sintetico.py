"""Synthetic soy + second-crop field with Sinop-like cloud gaps. No real or third-party data involved."""

import numpy as np
import pandas as pd

BASE = 0.25  # straw / bare soil between crops

# (greenup inflection, senescence inflection, amplitude) relative to the season's start year
SOJA = ("10-25", "02-05", 0.63)  # senescence falls in the next calendar year
MILHO = ("02-28", "06-20", 0.55)  # both in the next calendar year

# probability that a 5-day revisit is clear, by month (shape of the real 2023–2026 counts at Sinop)
P_LIMPO = {1: 0.15, 2: 0.15, 3: 0.35, 4: 0.6, 5: 0.85, 6: 0.85, 7: 0.9, 8: 0.9, 9: 0.85, 10: 0.4, 11: 0.3, 12: 0.15}


def _logistica(t, centro, largura):
    return 1 / (1 + np.exp(-(t - centro) / largura))


def curva_verdadeira(inicio="2023-08-01", fim="2026-08-31", quebra: dict[int, float] | None = None) -> pd.Series:
    """quebra: {season start year: amplitude factor}, e.g. {2025: 0.7} = a 30% weaker 2025/26 season (drought)."""
    quebra = quebra or {}
    dias = pd.date_range(inicio, fim, freq="D")
    t = dias.to_numpy().astype("datetime64[D]").astype(float)
    v = np.full(len(dias), BASE)
    for ano in range(dias[0].year - 1, dias[-1].year + 1):
        for verde, seca, amp, ano_verde in ((SOJA[0], SOJA[1], SOJA[2], ano), (MILHO[0], MILHO[1], MILHO[2], ano + 1)):
            a = np.datetime64(f"{ano_verde}-{verde}").astype(float)
            b = np.datetime64(f"{ano + 1}-{seca}").astype(float)
            v += quebra.get(ano, 1.0) * amp * (_logistica(t, a, 8) - _logistica(t, b, 6))
    return pd.Series(np.clip(v, 0, 0.95), index=dias)


def observacoes(
    semente=7, inicio="2023-08-01", fim="2026-08-31", quebra: dict[int, float] | None = None
) -> pd.DataFrame:
    """Same shape as sentinel2.para_dataframe: index data, columns valor, n, frac_validos."""
    rng = np.random.default_rng(semente)
    verdade = curva_verdadeira(inicio, fim, quebra)
    datas = verdade.index[::5]
    limpas = [d for d in datas if rng.random() < P_LIMPO[d.month]]
    valor = verdade[limpas].to_numpy() + rng.normal(0, 0.02, len(limpas))
    contaminada = rng.random(len(limpas)) < 0.1  # residual cloud the mask missed
    valor[contaminada] -= rng.uniform(0.2, 0.4, contaminada.sum())
    idx = pd.DatetimeIndex(limpas, name="data")
    return pd.DataFrame({"valor": valor, "n": 100, "frac_validos": 1.0}, index=idx)
