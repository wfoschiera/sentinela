# AGENTS.md

Guia para agentes de código (Claude Code, Gemini CLI, Codex, Cursor) que vão configurar, rodar ou alterar este projeto.
Fale com a pessoa em português do Brasil, salvo se ela usar outra língua.

## O projeto

SentinelaBot: um bot do Telegram que monitora lavouras pelo satélite Sentinel-2. Python 3.12+, `uv`,
`python-telegram-bot`, `earthengine-api`, `google-genai` (Gemini com function calling), `geopandas`. Código em
`src/sentinela/`, testes em `tests/`, dados de exemplo em `data/`. Visão geral para pessoas: `README.md`; dados:
`data/README.md`.

## Configurar o projeto para alguém

1. `uv sync` (instala tudo; precisa de `uv`: https://docs.astral.sh/uv/getting-started/installation/).
2. Se não existir `.env`: `cp .env.example .env`.
3. `uv run sentinela doctor`. Cada linha é um passo; numa falha, a linha "O que fazer" diz como resolver.
4. Resolva o que for local você mesmo e rode o `doctor` de novo.
5. **Quando só faltar o que depende da pessoa, pare e peça tudo de uma vez** (não fique repetindo o `doctor`). Diga
   exatamente o que criar, onde, e em qual variável do `.env` colar; ela mesma edita o `.env`:
   - `EE_PROJECT`: projeto do Google Cloud registrado no Earth Engine para uso não comercial
     (https://developers.google.com/earth-engine/guides/access). É o ID do projeto, não o nome.
   - `GEMINI_API_KEY`: https://aistudio.google.com/apikey
   - `TELEGRAM_BOT_TOKEN`: @BotFather no Telegram, comando `/newbot`.
   - Login no Earth Engine: a pessoa roda `uv run sentinela login` (abre o navegador; ela entra com a conta Google dona
     do projeto). Sem navegador: `uv run sentinela login --sem-navegador`. Se o passo "Login Earth Engine" já está OK,
     isso só quer dizer que existe um arquivo de credenciais nesta máquina: quem confirma que ele é da conta certa é o
     passo "Earth Engine", quando o `EE_PROJECT` estiver preenchido. Se esse passo falhar por permissão, peça o login.
6. Quando a pessoa avisar que terminou, rode o `doctor` de novo. Com ele limpo, **peça para a pessoa ligar o bot** num
   terminal dela (`uv run sentinela bot`, fica rodando até Ctrl+C) e mandar `/start`. Sem chats liberados, o bot só
   responde com o ID do chat e mais nada; esse número vai em `ALLOWED_CHAT_IDS` no `.env`, e ela reinicia o bot.

Antes de ter as chaves, `uv run sentinela doctor --local` confere só o que não usa a rede. É normal ele falhar no passo
`.env` até as chaves serem preenchidas.

## Regras

- **Nunca mostre, imprima, registre em log nem faça commit do `.env`** ou de qualquer chave. Não peça para a
  pessoa colar chaves no chat: ela mesma edita o `.env`. Para conferir as chaves, use `sentinela doctor`, que esconde
  os valores.
- **Nunca rode `ee.Authenticate()` puro.** Em máquinas com `gcloud`, ele troca as credenciais padrão da máquina (que
  podem ser de outra conta, como a do trabalho). Use `uv run sentinela login`, que grava só
  `~/.config/earthengine/credentials`.
- **O LLM é o intérprete, não a calculadora.** Todo número que o bot responde vem de uma ferramenta que consulta o Earth
  Engine (`src/sentinela/agente.py`, `FERRAMENTAS`). Não faça o modelo calcular, estimar ou completar números.
- **Testes não usam a rede nem o `.env`.** `tests/conftest.py` aponta `SENTINELA_ENV` para um arquivo vazio; use os
  dados sintéticos de `tests/sintetico.py` e clientes falsos.
- **Os dados públicos não têm códigos do CAR.** `tests/test_dados_publicos.py` falha se algum `.gpkg` em `data/`
  tiver `cod_imovel`. Não adicione dados de produtores nem limites de imóveis do CAR ao repositório.
- Código, comentários, docstrings e mensagens de commit em inglês; o que o usuário do bot lê, em português do Brasil.

## Comandos

```bash
uv sync                          # instala
uv run pytest -q                 # testes (offline)
uv run ruff check                # lint
uv run sentinela doctor          # confere a instalação
uv run sentinela bot             # liga o bot (um por token: o Telegram não aceita dois ao mesmo tempo)
uv run sentinela perguntar "..." # testa o agente sem o Telegram
```

## Mapa do código (`src/sentinela/`)

| Módulo | O que faz |
|---|---|
| `config.py` | todos os caminhos e a região de referência, a partir do ambiente e do `.env` |
| `cli.py` | o comando `sentinela` e seus subcomandos |
| `doctor.py` | `sentinela doctor`: confere a instalação passo a passo |
| `bot.py` | bot do Telegram: comandos, arquivos, pinos de localização, autorização de chats |
| `agente.py` | agente Gemini: instruções, ferramentas, cadeia de modelos com prazo, registro de talhões |
| `relatorio.py` | `/relatorio` de fazenda ou talhão, com referências (entorno, município, região) |
| `sentinel2.py` | coleção Sentinel-2 com máscara de nuvens Cloud Score+, NDVI, série temporal |
| `suavizacao.py` | curva diária suavizada a partir das cenas limpas |
| `fenologia.py` | início, pico e fim de cada ciclo, com confiança |
| `comparacao.py` | safra atual contra as safras anteriores do mesmo talhão |
| `regiao.py` | distribuição regional dos picos e o percentil de um talhão |
| `grafico.py` | gráficos PNG da safra e da posição na região |
| `imagem.py` | imagens do satélite (cor verdadeira, falsa cor, faixas antes/depois) |
| `cache.py` | cache em disco das séries do Earth Engine |
| `campo.py`, `geometria.py` | leitura e validação de talhões (GeoPackage, KML, KMZ, GeoJSON) |
| `delinear.py` | talhões desenhados pelo satélite dentro do contorno de uma fazenda (AlphaEarth + k-means) |
| `basemap.py` | URLs XYZ do Sentinel-2 para o QGIS |
| `__main__.py` | `sentinela analisar`: curva e fenologia de um talhão, sem o agente |
