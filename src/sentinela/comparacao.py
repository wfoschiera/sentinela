"""This season vs. the same field's own history: "abaixo do normal para esta época"."""

import numpy as np
import pandas as pd

from sentinela.fenologia import fenologia, janela_safra
from sentinela.suavizacao import Curva

MARGEM = 0.05  # NDVI units outside the historical range before calling it abnormal
MIN_DIAS_SAFRA = 300  # a history season must be (almost) complete to count


def dia_da_safra(data: pd.Timestamp) -> int:
    """Days since Aug 1 of the season the date belongs to."""
    ano = data.year if data.month >= 8 else data.year - 1
    return (data - pd.Timestamp(f"{ano}-08-01")).days


def ate_a_data(curva: Curva, ate: pd.Timestamp) -> Curva:
    """The curve as it was known on `ate`: no peeking at later observations."""
    obs = curva.obs[:ate]
    return Curva(suave=curva.suave[:ate], obs=obs, lacuna_dias=curva.lacuna_dias[:ate])


def por_dia_da_safra(curva: Curva, safra: str) -> pd.Series:
    """Smoothed curve of one season, indexed by days since Aug 1 (so seasons line up)."""
    ini, fim = janela_safra(safra)
    trecho = curva.suave[ini:fim]
    return pd.Series(trecho.to_numpy(), index=(trecho.index - ini).days)


def safras_disponiveis(curva: Curva) -> list[str]:
    anos = range(curva.suave.index[0].year - 1, curva.suave.index[-1].year + 1)
    return [f"{a}/{str(a + 1)[-2:]}" for a in anos if len(por_dia_da_safra(curva, f"{a}/{str(a + 1)[-2:]}"))]


def historico(curva: Curva, safra: str) -> pd.DataFrame:
    """Columns = previous complete seasons, index = day of season."""
    ano = int(safra.split("/")[0])
    cols = {}
    for s in safras_disponiveis(curva):
        serie = por_dia_da_safra(curva, s)
        if int(s.split("/")[0]) < ano and len(serie) >= MIN_DIAS_SAFRA:
            cols[s] = serie
    return pd.DataFrame(cols)


def comparar_safras(curva: Curva, safra: str, ate: pd.Timestamp | None = None) -> dict:
    """Compare `safra` (up to `ate`, default: the last date with data) with the field's previous seasons.

    Returns plain numbers for the agent: it explains them, it never computes them.
    """
    hist = historico(curva, safra)  # previous seasons: complete, before `ate` by construction
    if ate is not None:
        curva = ate_a_data(curva, pd.Timestamp(ate))
    atual = por_dia_da_safra(curva, safra)
    ini, _ = janela_safra(safra)
    if atual.empty or hist.empty:
        return {"safra": safra, "erro": "sem dados suficientes (safra atual ou histórico vazio)"}

    dia = int(atual.index[-1])
    ref = hist.loc[dia] if dia in hist.index else hist.iloc[-1]
    valor, normal = float(atual.iloc[-1]), float(ref.mean())
    if valor < ref.min() - MARGEM:
        situacao = "abaixo do normal"
    elif valor > ref.max() + MARGEM:
        situacao = "acima do normal"
    else:
        situacao = "dentro do normal"

    resultado = {
        "safra": safra,
        "safras_historico": list(hist.columns),
        "data": (ini + pd.Timedelta(days=dia)).date().isoformat(),
        "valor_atual": round(valor, 2),
        "normal_na_data": round(normal, 2),
        "faixa_historica": [round(float(ref.min()), 2), round(float(ref.max()), 2)],
        "diferenca_pct": round(100 * (valor - normal) / normal, 1),
        "situacao": situacao,
        "fases": _comparar_fases(curva, safra, list(hist.columns)),
    }
    return resultado


def _comparar_fases(curva: Curva, safra: str, anteriores: list[str]) -> list[dict]:
    """Per cycle (primeira/segunda safra): peak and timing vs. the mean of the same cycle in previous seasons."""
    atuais = {c.posicao: c for c in fenologia(curva, safra)}
    saida = []
    for posicao, c in atuais.items():
        passados = [x for s in anteriores for x in fenologia(curva, s) if x.posicao == posicao and not x.em_andamento]
        if not passados:
            continue
        fase = {
            "posicao": posicao,
            "estado": "em andamento" if c.em_andamento else "concluído",
            "inicio_atraso_dias": round(
                dia_da_safra(c.inicio.data) - np.mean([dia_da_safra(x.inicio.data) for x in passados])
            ),
            "confianca_inicio": c.inicio.confianca,
            "safras_comparadas": len(passados),
        }
        pico_medio = float(np.mean([x.valor_pico for x in passados]))
        diferenca = round(100 * (c.valor_pico - pico_medio) / pico_medio, 1)
        if c.em_andamento:  # no peak yet: compare the highest value so far, never invent a peak
            fase |= {"maior_valor_ate_agora": round(c.valor_pico, 2), "maior_valor_diferenca_pct": diferenca}
        else:
            fase |= {"pico_atual": round(c.valor_pico, 2), "pico_diferenca_pct": diferenca}
        fase["pico_normal"] = round(pico_medio, 2)
        saida.append(fase)
    return saida
