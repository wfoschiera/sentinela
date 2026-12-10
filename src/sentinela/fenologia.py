"""Start, peak and end of each crop cycle in a season, estimated from the smoothed curve.

Rules (amplitude thresholds, as in TIMESAT):
- inicio: the curve rises past 20% of the trough→peak amplitude (≈ crop emergence, a few days after sowing)
- pico: middle of the plateau above 90% of the amplitude (a single maximum wanders along a flat top)
- fim: the curve falls past 50% of the peak→trough amplitude (≈ desiccation/harvest)
These are estimates without field data; each comes with a confidence based on clear observations nearby.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.signal import find_peaks

from sentinela.suavizacao import Curva

LIMIAR_INICIO = 0.2
LIMIAR_FIM = 0.5
LIMIAR_PLATO = 0.9
RAIO_CONFIANCA_DIAS = 15
LACUNA_VALE_DIAS = 15  # max gap allowed between a transition and its trough
DURACAO_MAXIMA_DIAS = 170  # soy ~100–130 d, second crop ~120 d: longer is not a single crop cycle
PICO_LAVOURA = 0.8  # a long cycle peaking below this is pasture/perennial greening with the rains, not merged crops
MIN_DIAS_CICLO_COMPLETO = 90
MIN_DIAS_EM_ANDAMENTO = 30
POSICOES = ["primeira safra", "segunda safra", "terceira safra", "quarta safra"]


@dataclass
class Data:
    data: pd.Timestamp
    confianca: str  # alta / media / baixa
    obs_proximas: int  # clear observations within ±15 days

    def para_dict(self) -> dict:
        return {"data": self.data.date().isoformat(), "confianca": self.confianca, "obs_proximas": self.obs_proximas}


@dataclass
class Ciclo:
    posicao: str  # "primeira safra" (starts Aug–Dec), then "segunda safra", "terceira safra" (irrigated pivots)
    inicio: Data
    pico: Data | None  # None while the cycle is still in progress
    fim: Data | None
    valor_pico: float  # in progress: the highest value so far

    @property
    def em_andamento(self) -> bool:
        return self.fim is None

    def para_dict(self) -> dict:
        d = {
            "posicao": self.posicao,
            "estado": "em andamento" if self.em_andamento else "concluído",
            "inicio": self.inicio.para_dict(),
            "pico": self.pico.para_dict() if self.pico else None,
            "fim": self.fim.para_dict() if self.fim else None,
            "valor_pico" if not self.em_andamento else "maior_valor_ate_agora": round(self.valor_pico, 2),
        }
        if not self.em_andamento:
            d["duracao_dias"] = (self.fim.data - self.inicio.data).days
        return d


def janela_safra(safra: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """ "2025/26" → Aug 1 2025 … Aug 31 2026 (soy sown Sep–Dec, second crop harvested by ~Aug in MT)."""
    ano = int(safra.split("/")[0])
    return pd.Timestamp(f"{ano}-08-01"), pd.Timestamp(f"{ano + 1}-08-31")


def _confianca(curva: Curva, data: pd.Timestamp, ate_o_vale: pd.Timestamp | None = None) -> Data:
    """alta: ≥3 clear obs within ±15 days, a close obs, and (for inicio/fim) the trough itself was observed.

    The thresholds are measured from the trough, so an interpolated trough shifts the date even with dense obs around it.
    """
    perto = curva.obs.index[abs(curva.obs.index - data) <= pd.Timedelta(days=RAIO_CONFIANCA_DIAS)]
    lacuna = curva.lacuna_dias.get(data, np.inf)
    vale_ok = True
    if ate_o_vale is not None:
        a, b = sorted((data, ate_o_vale))
        vale_ok = curva.lacuna_dias[a:b].max() <= LACUNA_VALE_DIAS
    if len(perto) >= 3 and lacuna <= 10 and vale_ok:
        nivel = "alta"
    elif len(perto) >= 1:
        nivel = "media"
    else:
        nivel = "baixa"
    return Data(data=data, confianca=nivel, obs_proximas=len(perto))


def fenologia(curva: Curva, safra: str) -> list[Ciclo]:
    inicio_janela, fim_janela = janela_safra(safra)
    x = curva.suave[inicio_janela:fim_janela]
    if len(x) < MIN_DIAS_EM_ANDAMENTO:
        return []
    v = x.to_numpy()
    # a short window (the current season in October) can only hold a cycle in progress
    picos = find_peaks(v, height=0.5, prominence=0.2, distance=60)[0] if len(x) >= MIN_DIAS_CICLO_COMPLETO else []

    ciclos = []
    for i, p in enumerate(picos):
        esq = picos[i - 1] if i > 0 else 0
        dir_ = picos[i + 1] if i + 1 < len(picos) else len(v) - 1
        vale_esq = esq + int(np.argmin(v[esq : p + 1]))
        vale_dir = p + int(np.argmin(v[p : dir_ + 1]))

        # last crossing before the peak (scanning back from it), so early bumps after the trough don't win
        abaixo = np.flatnonzero(v[vale_esq : p + 1] < v[vale_esq] + LIMIAR_INICIO * (v[p] - v[vale_esq]))
        i_ini = vale_esq + (int(abaixo[-1]) + 1 if len(abaixo) else 0)
        descida = v[p : vale_dir + 1]
        i_fim = p + int(np.argmax(descida <= v[vale_dir] + (1 - LIMIAR_FIM) * (v[p] - v[vale_dir])))

        plato = max(v[vale_esq], v[vale_dir]) + LIMIAR_PLATO * (v[p] - max(v[vale_esq], v[vale_dir]))
        a, b = p, p
        while a > vale_esq and v[a - 1] >= plato:
            a -= 1
        while b < vale_dir and v[b + 1] >= plato:
            b += 1
        i_pico = (a + b) // 2

        d_ini = x.index[i_ini]
        ciclos.append(
            Ciclo(
                posicao="",  # set by order below
                inicio=_confianca(curva, d_ini, ate_o_vale=x.index[vale_esq]),
                pico=_confianca(curva, x.index[i_pico]),
                fim=_confianca(curva, x.index[i_fim], ate_o_vale=x.index[vale_dir]),
                valor_pico=float(v[p]),
            )
        )
    # only a season whose window holds the end of the data can have a cycle still in progress
    if x.index[-1] == curva.suave.index[-1]:
        andamento = _ciclo_em_andamento(curva, x, v, ciclos)
        if andamento:
            ciclos.append(andamento)
    return _nomear(ciclos)


def _nomear(ciclos: list[Ciclo]) -> list[Ciclo]:
    """In order: the first cycle is "primeira safra" if it starts Aug–Dec (soy window), else "segunda safra"."""
    if ciclos:
        i = 0 if ciclos[0].inicio.data.month >= 8 else 1
        for c in ciclos:
            c.posicao = POSICOES[min(i, len(POSICOES) - 1)]
            i += 1
    return ciclos


def _ciclo_em_andamento(curva: Curva, x: pd.Series, v: np.ndarray, ciclos: list[Ciclo]) -> Ciclo | None:
    """A crop that has emerged but not yet peaked and declined at the end of the data (e.g. soy in November)."""
    comeco = int(np.searchsorted(x.index, ciclos[-1].fim.data)) if ciclos else 0
    resto = v[comeco:]
    if len(resto) < 15:
        return None
    vale = int(np.argmin(resto))
    topo = float(resto[vale:].max())
    if topo - resto[vale] < 0.2 or resto[-1] < topo - 0.2:  # not risen enough, or already declining (a finished cycle)
        return None
    abaixo = np.flatnonzero(resto[vale:] < resto[vale] + LIMIAR_INICIO * (topo - resto[vale]))
    i_ini = comeco + vale + (int(abaixo[-1]) + 1 if len(abaixo) else 0)
    d_ini = x.index[i_ini]
    return Ciclo(
        posicao="",
        inicio=_confianca(curva, d_ini, ate_o_vale=x.index[comeco + vale]),
        pico=None,
        fim=None,
        valor_pico=topo,
    )


def padrao_perene(c: Ciclo) -> bool:
    """One long greening with the rains and a modest peak: pasture or other perennial cover, not a crop."""
    return (
        not c.em_andamento and (c.fim.data - c.inicio.data).days > DURACAO_MAXIMA_DIAS and c.valor_pico < PICO_LAVOURA
    )


def verificar(ciclos: list[Ciclo]) -> list[str]:
    """Automatic consistency check. Returns warnings in Portuguese, for the agent to relay."""
    if not ciclos:
        return ["nenhum ciclo de cultura detectado (pastagem, mata ou nuvens demais?)"]
    if len(ciclos) == 1 and padrao_perene(ciclos[0]):
        c = ciclos[0]
        return [
            (
                f"um único ciclo longo ({(c.fim.data - c.inicio.data).days} dias, pico {c.valor_pico:.2f}) acompanhando as chuvas: "
                "padrão de pastagem ou vegetação perene, não de lavoura"
            )
        ]
    avisos = []
    fundido = (
        len(ciclos) == 1
        and not ciclos[0].em_andamento
        and (ciclos[0].fim.data - ciclos[0].inicio.data).days > DURACAO_MAXIMA_DIAS
    )
    if len(ciclos) == 1 and not ciclos[0].em_andamento and not fundido:  # a merged cycle already holds the second crop
        avisos.append("só um ciclo na safra: sem segunda safra (pousio ou cultura de cobertura?)")
    if len(ciclos) == 3:
        avisos.append("3 ciclos na safra: típico de pivô irrigado (ou rebrota / cultura de cobertura)")
    if len(ciclos) > 3:
        avisos.append(f"{len(ciclos)} ciclos na safra: mais do que lavoura costuma ter, conferir nas imagens")
    for c in ciclos:
        if c.em_andamento:
            continue
        duracao = (c.fim.data - c.inicio.data).days
        if duracao > DURACAO_MAXIMA_DIAS:
            if padrao_perene(c):
                avisos.append(
                    f"{c.posicao}: ciclo de {duracao} dias com pico {c.valor_pico:.2f}: parece pastagem/vegetação perene"
                )
            else:
                avisos.append(
                    f"{c.posicao}: ciclo de {duracao} dias, longo demais; provavelmente soja e segunda safra se fundiram numa lacuna de nuvens"
                )
        elif c.valor_pico < 0.75:
            avisos.append(f"{c.posicao}: pico de {c.valor_pico:.2f}, abaixo do esperado para lavoura (~0.8)")
    return avisos
