"""The `sentinela` command: one entry point for the bot and the tools around it."""

import sys

AJUDA = """uso: sentinela <comando> [opções]

Comandos:
  doctor [--local]               confere a instalação passo a passo e diz o que fazer quando algo falha
  login [--sem-navegador]        faz login no Earth Engine (uma vez por máquina)
  bot                            liga o bot do Telegram (Ctrl+C para parar)
  perguntar "texto"              faz uma pergunta ao agente pelo terminal, sem Telegram
  analisar <arquivo> [opções]    curva, fenologia e comparação de safras de um talhão, sem o agente
  campo [arquivo.gpkg]           valida o seu GeoPackage de talhões e amostras
  regiao [safra]                 ranqueia os talhões conhecidos contra a região (ex.: 2025/26)
  delinear <contorno> [opções]   desenha os talhões de lavoura dentro do contorno de cada fazenda
  mapa-base                      URLs XYZ do Sentinel-2 para usar de fundo no QGIS

`sentinela <comando> --help` mostra as opções de cada um."""

SCOPES = ["https://www.googleapis.com/auth/earthengine", "https://www.googleapis.com/auth/cloud-platform"]


def login(argv: list[str]) -> int:
    """Earth Engine login that saves only ~/.config/earthengine/credentials.

    A plain ee.Authenticate() picks gcloud mode when gcloud is installed, which replaces the machine's
    application-default credentials (a work account, say) and asks for a Drive scope Google now blocks.
    """
    import argparse

    import ee

    p = argparse.ArgumentParser(prog="sentinela login", description="Login no Earth Engine (abre o navegador).")
    p.add_argument("--sem-navegador", action="store_true", help="máquina sem navegador: mostra um link e pede o código")
    a = p.parse_args(argv)
    ee.Authenticate(auth_mode="notebook" if a.sem_navegador else "localhost", scopes=SCOPES, force=True)
    print("Login feito. Agora rode: uv run sentinela doctor")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "ajuda"):
        print(AJUDA)
        return 0
    comando, resto = sys.argv[1], sys.argv[2:]
    sys.argv = [f"sentinela {comando}", *resto]  # the modules below read sys.argv or parse it with argparse

    if comando == "doctor":
        from sentinela import doctor

        return doctor.main(resto)
    if comando == "login":
        return login(resto)
    if comando == "bot":
        from sentinela import bot

        bot.main()
        return 0
    if comando == "perguntar":
        from sentinela import agente

        agente.main()
        return 0
    if comando == "analisar":
        from sentinela import __main__ as analisar

        analisar.main()
        return 0
    if comando == "campo":
        from sentinela import campo

        return campo.main(resto)
    if comando == "regiao":
        from sentinela import regiao

        regiao.main()
        return 0
    if comando == "delinear":
        from sentinela import delinear

        delinear.main()
        return 0
    if comando == "mapa-base":
        from sentinela import basemap

        basemap.main()
        return 0
    print(f"comando desconhecido: {comando}\n\n{AJUDA}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
