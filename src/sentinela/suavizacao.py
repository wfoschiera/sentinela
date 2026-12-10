"""Turn the raw cloud-gapped series into a daily, smooth curve."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.signal import savgol_filter


@dataclass
class Curva:
    suave: pd.Series  # daily, smoothed index value
    obs: pd.Series  # the clear observations actually used (outliers removed)
    lacuna_dias: pd.Series  # daily: days to the nearest used observation


def remover_quedas(obs: pd.Series, queda: float = 0.15, raio_dias: int = 20) -> pd.Series:
    """Drop points more than `queda` below the median of the observations within ±raio_dias.

    Residual cloud/shadow lowers NDVI for a date or two; a crop can't lose its canopy and regrow within ~3 weeks.
    A lone point inside a long cloud gap has fewer than 3 neighbors in the window and is kept: there it is signal.
    """
    mediana = obs.rolling(f"{2 * raio_dias + 1}D", center=True, min_periods=3).median()
    return obs[~(obs < mediana - queda)]


def suavizar(df: pd.DataFrame, frac_minima: float = 0.8, janela_dias: int = 31) -> Curva:
    """df from sentinel2.para_dataframe → daily curve: outliers out, time interpolation, Savitzky-Golay."""
    obs = remover_quedas(df.loc[df["frac_validos"] >= frac_minima, "valor"].sort_index())
    diario = obs.resample("D").mean().interpolate(method="time", limit_area="inside").dropna()
    suave = pd.Series(savgol_filter(diario.to_numpy(), janela_dias, polyorder=2), index=diario.index)

    datas = obs.index.to_numpy()
    pos = np.searchsorted(datas, suave.index.to_numpy())
    antes = datas[np.clip(pos - 1, 0, len(datas) - 1)]
    depois = datas[np.clip(pos, 0, len(datas) - 1)]
    dist = np.minimum(abs(suave.index.to_numpy() - antes), abs(depois - suave.index.to_numpy()))
    lacuna = pd.Series(dist / np.timedelta64(1, "D"), index=suave.index)
    return Curva(suave=suave, obs=obs, lacuna_dias=lacuna)
