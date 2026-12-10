"""`sentinela doctor`: checks the setup one step at a time and says what to do when a step fails.

Checks, in order: the .env file and its keys, the field data, the Earth Engine login, Earth Engine itself, each Gemini
model, and the Telegram bot. Each step has a time limit and prints one line; a failure adds an "O que fazer" line.
`--local` skips the network steps (useful before you have the keys). Exit code: 0 = no failure (warnings allowed).
Never prints a key: every message is scrubbed of the values in .env.
"""

import argparse
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from sentinela import config

CHAVES = ("EE_PROJECT", "GEMINI_API_KEY", "TELEGRAM_BOT_TOKEN")
LINKS = {
    "ee": "https://developers.google.com/earth-engine/guides/access",
    "gemini": "https://aistudio.google.com/apikey",
    "telegram": "https://t.me/BotFather",
}
COR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
ESTILO = {
    "ok": ("✓", "OK", "32"),
    "aviso": ("!", "AVISO", "33"),
    "falha": ("✗", "FALHA", "31"),
    "pulado": ("-", "PULADO", "90"),
}


class Problema(Exception):
    """A failed step, with what the user should do about it."""

    def __init__(self, msg: str, dica: str | None = None):
        super().__init__(msg)
        self.dica = dica


class Aviso(Problema):
    """The step works, but something deserves a look (yellow, not red)."""


class Doutor:
    def __init__(self):
        self.contagem = Counter()
        self.travou = False  # a step timed out: its thread may still run, so exit with os._exit
        self.segredos = sorted(
            (os.environ.get(k, "").strip() for k in (*CHAVES, "ALLOWED_CHAT_IDS")), key=len, reverse=True
        )
        self.segredos = [s for s in self.segredos if len(s) >= 6]

    def limpar(self, texto: str) -> str:
        for s in self.segredos:
            texto = texto.replace(s, "***")
        return texto

    def linha(self, estado: str, segundos: float | None, rotulo: str, detalhe: str, dica: str | None = None):
        simbolo, palavra, ansi = ESTILO[estado]
        marca = f"{simbolo} {palavra:6}"
        if COR:
            marca = f"\033[{ansi}m{marca}\033[0m"
        tempo = f"{segundos:5.1f} s" if segundos is not None else " " * 7
        print(f"{marca} {tempo}  {rotulo:20} {self.limpar(detalhe)}", flush=True)
        if dica:
            print(f"{'':16}  O que fazer: {self.limpar(dica)}", flush=True)
        self.contagem[estado] += 1

    def passo(self, rotulo: str, fn, limite_s: float = 60, requisito: bool = True):
        """Run fn() with a time limit and print one line. fn returns the detail text, or (detail, value).
        Returns the value (True when fn returned only text), or None if the step failed or was skipped."""
        if not requisito:
            self.linha("pulado", None, rotulo, "depende de um passo anterior que falhou")
            return None
        saida = {}

        def alvo():
            try:
                saida["valor"] = fn()
            except BaseException as e:  # noqa: BLE001 - reported as the step's result
                saida["erro"] = e

        t0 = time.perf_counter()
        fio = threading.Thread(target=alvo, daemon=True)
        fio.start()
        fio.join(limite_s)
        segundos = time.perf_counter() - t0
        if fio.is_alive():
            self.travou = True
            self.linha(
                "falha", segundos, rotulo, f"sem resposta em {limite_s:.0f} s", "confira a internet e rode de novo"
            )
            return None
        erro = saida.get("erro")
        if isinstance(erro, Aviso):
            self.linha("aviso", segundos, rotulo, str(erro), erro.dica)
            return True
        if isinstance(erro, Problema):
            self.linha("falha", segundos, rotulo, str(erro), erro.dica)
            return None
        if erro is not None:
            self.linha("falha", segundos, rotulo, f"{type(erro).__name__}: {erro}"[:300])
            return None
        valor = saida.get("valor")
        detalhe, retorno = valor if isinstance(valor, tuple) else (valor, True)
        self.linha("ok", segundos, rotulo, detalhe or "")
        return retorno


def checar_env():
    if not config.ENV.exists():
        raise Problema(f"{config.ENV} não existe", "cp .env.example .env e preencha as chaves (veja o README)")
    faltando = [k for k in CHAVES if not os.environ.get(k, "").strip()]
    if faltando:
        onde = {"EE_PROJECT": LINKS["ee"], "GEMINI_API_KEY": LINKS["gemini"], "TELEGRAM_BOT_TOKEN": LINKS["telegram"]}
        dica = "crie e cole no .env (README, passo 2): " + "; ".join(f"{k} → {onde[k]}" for k in faltando)
        raise Problema(f"vazias no .env: {', '.join(faltando)}", dica)
    from sentinela.bot import _ids

    try:
        ids = _ids(os.environ.get("ALLOWED_CHAT_IDS", ""))
    except ValueError:
        raise Problema("ALLOWED_CHAT_IDS não é uma lista de números separados por vírgula") from None
    if not ids:
        raise Aviso(
            "as 3 chaves estão lá; ALLOWED_CHAT_IDS está vazio",
            "rode `uv run sentinela bot` e mande /start: sem chats liberados, ele só responde com o ID do chat; "
            "cole esse número em ALLOWED_CHAT_IDS e reinicie o bot",
        )
    return f"as 3 chaves estão lá; {len(ids)} chat(s) autorizado(s)"


def checar_dados():
    import geopandas as gpd

    from sentinela import campo

    if not config.CAMPO.exists():
        raise Problema(
            f"{config.CAMPO} não existe", "aponte SENTINELA_CAMPO para o seu GeoPackage de talhões (data/README.md)"
        )
    erros = [msg for nivel, msg in campo.validar(config.CAMPO) if nivel == "ERRO"]
    if erros:
        raise Problema(
            f"{config.CAMPO.name}: {'; '.join(erros)[:200]}", "corrija no QGIS e rode de novo (data/README.md)"
        )
    talhoes = len(gpd.read_file(config.CAMPO, layer="talhoes", ignore_geometry=True))
    fazendas = 0
    if config.FAZENDAS.exists():
        camadas = set(gpd.list_layers(config.FAZENDAS)["name"])
        if "talhoes_fazendas" in camadas:
            talhoes += len(gpd.read_file(config.FAZENDAS, layer="talhoes_fazendas", ignore_geometry=True))
        if "fazendas" in camadas:
            fazendas = len(gpd.read_file(config.FAZENDAS, layer="fazendas", ignore_geometry=True))
    resumo = f"{talhoes} talhões, {fazendas} fazenda(s)"
    if not config.MUNICIPIOS.exists():
        raise Aviso(
            f"{resumo}; sem a malha de municípios ({config.MUNICIPIOS})",
            "sem ela, o /relatorio não compara com o município; veja data/README.md",
        )
    return f"{resumo}; municípios em {config.MUNICIPIOS.name}"


def checar_login_ee():
    import ee

    credenciais = Path(ee.oauth.get_credentials_path())
    if not credenciais.exists():
        raise Problema("você ainda não fez login no Earth Engine nesta máquina", "rode `uv run sentinela login`")
    return f"credenciais em {credenciais} (o passo Earth Engine confirma se são da conta dona do projeto)"


def checar_ee():
    import ee

    import sentinela

    try:
        sentinela.iniciar()
        if ee.Number(1).add(1).getInfo() != 2:
            raise Problema("o Earth Engine respondeu, mas 1 + 1 não deu 2")
    except ee.EEException as e:
        texto = str(e)
        if "not registered" in texto.lower() or "permission" in texto.lower() or "not found" in texto.lower():
            raise Problema(
                texto[:200], f"registre o projeto EE_PROJECT no Earth Engine para uso não comercial: {LINKS['ee']}"
            ) from None
        if "credentials" in texto.lower() or "authenticate" in texto.lower():
            raise Problema(texto[:200], "rode `uv run sentinela login`") from None
        raise
    return f"projeto {os.environ['EE_PROJECT']} respondeu"


def checar_gemini(agente, modelo: str, principal: bool):
    try:
        inter = agente._chamar(modelo, {"input": "Responda apenas com a palavra: ok"})
    except Exception as e:  # noqa: BLE001 - turned into a message with what to do
        codigo = getattr(e, "status_code", None) or getattr(e, "code", None)
        texto = str(e)
        if codigo in (400, 401, 403) or "API key" in texto or "API_KEY" in texto:
            motivo, dica = (
                f"chave recusada ({codigo})",
                f"confira GEMINI_API_KEY no .env (crie uma em {LINKS['gemini']})",
            )
        elif codigo == 429 or "RESOURCE_EXHAUSTED" in texto or "quota" in texto.lower():
            motivo, dica = (
                "cota esgotada (429)",
                "cota gratuita esgotada por hoje ou muitas chamadas seguidas: espere e tente de novo",
            )
        elif codigo == 404:
            motivo, dica = "modelo não encontrado (404)", "esse modelo não existe mais: ajuste GEMINI_MODELOS no .env"
        elif isinstance(e, TimeoutError):
            motivo = f"sem resposta em {agente.prazo_s:g} s"
            dica = "costuma ser demanda alta no Gemini: tente de novo; ou aumente GEMINI_TIMEOUT_S"
        else:
            motivo, dica = f"{type(e).__name__} {codigo or ''} {texto[:160]}", None
        msg = f"{modelo}: {motivo}"
        raise (Problema if principal else Aviso)(msg, dica) from None
    resposta = (inter.output_text or "").strip().replace("\n", " ")
    return f"{modelo} ({'principal' if principal else 'reserva'}) respondeu “{resposta[:20]}”"


def checar_telegram():
    import requests

    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    r = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=(30, 30))
    d = r.json()
    if not d.get("ok"):
        raise Problema(
            f"o Telegram respondeu {d.get('error_code')} {d.get('description')}",
            f"confira TELEGRAM_BOT_TOKEN no .env (o @BotFather mostra o token: {LINKS['telegram']})",
        )
    return f"bot @{d['result'].get('username', '?')}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sentinela doctor", description="Confere a instalação passo a passo.")
    p.add_argument("--local", action="store_true", help="só os passos locais (.env, dados, login), sem chamar a rede")
    a = p.parse_args(argv)

    print(f"sentinela doctor · .env: {config.ENV}\n")
    d = Doutor()
    env_ok = d.passo(".env", checar_env, limite_s=30)
    d.passo("Dados", checar_dados, limite_s=60)
    login_ok = d.passo("Login Earth Engine", checar_login_ee, limite_s=30)
    if not a.local:
        d.passo("Earth Engine", checar_ee, limite_s=60, requisito=bool(env_ok and login_ok))
        agente = None
        if env_ok:
            from sentinela.agente import Agente, Registro

            agente = Agente(registro=Registro())
        for i, modelo in enumerate(agente.modelos if agente else ["Gemini"]):
            d.passo(
                f"Gemini {'principal' if i == 0 else 'reserva'}",
                lambda m=modelo, i=i: checar_gemini(agente, m, i == 0),
                limite_s=(agente.prazo_s + 15) if agente else 30,
                requisito=agente is not None,
            )
        d.passo("Telegram", checar_telegram, limite_s=60, requisito=bool(env_ok))

    c = d.contagem
    print(f"\n{c['ok']} ok · {c['aviso']} aviso(s) · {c['falha']} falha(s) · {c['pulado']} pulado(s)")
    if not c["falha"]:
        print("Tudo certo" + (" nos passos locais." if a.local else ". Rode: uv run sentinela bot"))
    codigo = 1 if c["falha"] else 0
    if d.travou:
        sys.stdout.flush()
        os._exit(codigo)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
