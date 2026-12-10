import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from sentinela.imagem import montar_faixa


def _png(cor):
    fig, ax = plt.subplots(figsize=(1, 1))
    ax.set_facecolor(cor)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def test_strip_handles_missing_images():
    linhas = {
        "cor verdadeira": [("-15 d", _png("tan")), ("0 d", None), ("+15 d", _png("green"))],
        "falsa cor": [("-15 d", _png("gray")), ("0 d", None), ("+15 d", _png("red"))],
    }
    png = montar_faixa(linhas, "teste")
    assert png[:4] == b"\x89PNG"
