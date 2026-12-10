"""Season chart (PNG) for Telegram: this season vs. the field's own history."""

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import patheffects
from matplotlib.lines import Line2D

from sentinela.comparacao import ate_a_data, comparar_safras, historico, por_dia_da_safra
from sentinela.fenologia import fenologia, janela_safra
from sentinela.suavizacao import Curva

# reference palette (dataviz skill): one series + neutral context + status colors for confidence
SUPERFICIE = "#fcfcfb"
TEXTO = "#0b0b0b"
TEXTO_2 = "#52514e"
GRADE = "#e4e3df"
SERIE = "#2a78d6"
CONTEXTO = "#b9b8b2"
CONFIANCA = {"alta": "#0ca30c", "media": "#fab219", "baixa": "#d03b3b"}
ROTULO_CONFIANCA = {"alta": "alta", "media": "média", "baixa": "baixa"}
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
FASES = {"inicio": ("^", "início"), "pico": ("o", "pico"), "fim": ("v", "fim")}


def grafico_safra(curva: Curva, safra: str, nome: str, ate: pd.Timestamp | None = None, indice: str = "NDVI") -> bytes:
    hist = historico(curva, safra)
    if ate is not None:
        curva = ate_a_data(curva, pd.Timestamp(ate))
    ini, fim = janela_safra(safra)
    atual = por_dia_da_safra(curva, safra)
    comp = comparar_safras(curva, safra)

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=200, facecolor=SUPERFICIE)
    ax.set_facecolor(SUPERFICIE)
    data = lambda dias: ini + pd.to_timedelta(dias, unit="D")

    if not hist.empty:
        ax.fill_between(data(hist.index), hist.min(axis=1), hist.max(axis=1), color=CONTEXTO, alpha=0.35, lw=0)
        ax.plot(data(hist.index), hist.mean(axis=1), color=TEXTO_2, lw=1.2, ls=(0, (4, 3)))
    obs = curva.obs[ini:fim]
    ax.scatter(obs.index, obs, s=9, color=SERIE, alpha=0.45, lw=0, zorder=3)
    ax.plot(data(atual.index), atual, color=SERIE, lw=2, zorder=4, solid_capstyle="round")
    if len(atual):
        ax.annotate(
            safra,
            (data(atual.index[-1:])[0], atual.iloc[-1]),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            color=TEXTO,
            fontsize=9,
            fontweight="bold",
            path_effects=[patheffects.withStroke(linewidth=3, foreground=SUPERFICIE)],
            zorder=6,
        )

    for c in fenologia(curva, safra):
        for fase, (marca, _) in FASES.items():
            d = getattr(c, fase)
            if d is None:
                continue
            y = curva.suave.get(d.data)
            ax.scatter(
                d.data, y, marker=marca, s=60, color=CONFIANCA[d.confianca], edgecolor=SUPERFICIE, lw=1.5, zorder=5
            )

    ax.set_xlim(ini, fim)
    ax.set_ylim(0, 1)
    ticks = pd.date_range(ini, fim, freq="MS")
    ax.set_xticks(ticks, [MESES[t.month - 1] for t in ticks])
    ax.set_ylabel(indice, color=TEXTO_2)
    ax.grid(axis="y", color=GRADE, lw=0.8)
    ax.tick_params(colors=TEXTO_2, length=0)
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color(GRADE)

    fig.suptitle(f"{nome} · safra {safra}", x=0.06, ha="left", fontsize=13, fontweight="bold", color=TEXTO)
    if "erro" not in comp:
        resumo = (
            f"{comp['data']}: {indice} {comp['valor_atual']:.2f} · normal {comp['normal_na_data']:.2f} "
            f"({comp['diferenca_pct']:+.0f}%) · {comp['situacao']}"
        )
    else:
        resumo = comp["erro"]
    ax.set_title(resumo, loc="left", fontsize=9.5, color=TEXTO_2, pad=8)

    legenda = (
        [
            Line2D([], [], color=SERIE, lw=2, label=f"safra {safra}"),
            Line2D(
                [], [], color=TEXTO_2, lw=1.2, ls=(0, (4, 3)), label=f"média de {len(hist.columns)} safras anteriores"
            ),
            plt.Rectangle((0, 0), 1, 1, color=CONTEXTO, alpha=0.35, label="faixa histórica"),
        ]
        + [Line2D([], [], ls="", marker=m, color=TEXTO_2, label=n) for m, n in FASES.values()]
        + [
            Line2D([], [], ls="", marker="s", color=cor, label=f"confiança {ROTULO_CONFIANCA[nivel]}")
            for nivel, cor in CONFIANCA.items()
        ]
    )
    ax.legend(
        handles=legenda, loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False, fontsize=8, labelcolor=TEXTO_2
    )
    fig.text(0.06, 0.01, "Sentinel-2 + Cloud Score+ · Google Earth Engine", fontsize=7, color=TEXTO_2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=SUPERFICIE)
    plt.close(fig)
    return buf.getvalue()


def grafico_posicao(posicao: dict, nome: str, safra: str) -> bytes:
    """Where the area's peaks fall among the crops of its surroundings, municipality and region.
    Gray bar = middle 80% of the crop pixels (p10–p90), tick = median, blue dot = the area."""
    bandas = [
        (b, r)
        for b, r in (("pico_soja", "Soja · pico nov–jan"), ("pico_segunda", "Segunda safra · pico mar–mai"))
        if b in posicao
    ]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, eixos = plt.subplots(
        1, len(bandas), figsize=(8, 3.4), dpi=200, facecolor=SUPERFICIE, sharey=True, squeeze=False
    )
    for ax, (banda, rotulo) in zip(eixos[0], bandas):
        ax.set_facecolor(SUPERFICIE)
        refs = list(posicao[banda].values())
        for i, p in enumerate(refs):
            y = len(refs) - 1 - i
            if "p10_p90" in p:
                a, b = p["p10_p90"]
                ax.plot([a, b], [y, y], color=CONTEXTO, lw=9, solid_capstyle="round", alpha=0.7)
                ax.plot([p["mediana"]] * 2, [y - 0.22, y + 0.22], color=TEXTO_2, lw=1.5)
            if "ndvi" in p:
                ax.scatter(p["ndvi"], y, s=70, color=SERIE, edgecolor=SUPERFICIE, lw=1.5, zorder=5)
                txt = f"p{p['percentil']}" if "percentil" in p else "sem cultura"
                ax.annotate(
                    txt,
                    (p["ndvi"], y),
                    xytext=(0, 9),
                    textcoords="offset points",
                    ha="center",
                    fontsize=8.5,
                    color=TEXTO,
                    fontweight="bold",
                    path_effects=[patheffects.withStroke(linewidth=3, foreground=SUPERFICIE)],
                )
        ax.set_yticks(range(len(refs)), [p["referencia"] for p in refs][::-1], color=TEXTO_2)
        ax.set_ylim(-0.7, len(refs) - 0.3)
        ax.set_xlim(0.5, 1.0)
        ax.set_title(rotulo, loc="left", fontsize=10, color=TEXTO)
        ax.grid(axis="x", color=GRADE, lw=0.8)
        ax.tick_params(colors=TEXTO_2, length=0)
        for lado in ("top", "right", "left"):
            ax.spines[lado].set_visible(False)
        ax.spines["bottom"].set_color(GRADE)
        ax.set_xlabel("NDVI", color=TEXTO_2)
    fig.suptitle(
        f"{nome} · safra {safra}: posição entre as lavouras",
        x=0.02,
        ha="left",
        fontsize=12,
        fontweight="bold",
        color=TEXTO,
    )
    fig.text(
        0.02,
        0.01,
        "barra = 80% das lavouras (p10–p90) · traço = mediana · ponto = esta área (percentil)",
        fontsize=7,
        color=TEXTO_2,
    )
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=SUPERFICIE)
    plt.close(fig)
    return buf.getvalue()
