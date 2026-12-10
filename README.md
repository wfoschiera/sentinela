# Sentinela 🛰️

[![CI](https://github.com/wfoschiera/sentinela/actions/workflows/ci.yml/badge.svg)](https://github.com/wfoschiera/sentinela/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

**Monitor de lavoura por satélite que responde no Telegram.** Você pergunta "como está o talhão?" e o SentinelaBot
consulta as imagens do Sentinel-2 no Google Earth Engine, compara com as safras anteriores e com as lavouras da região,
e responde em português, com gráfico.

> 🇺🇸 [English summary below](#english).

![Curva de NDVI do talhão sm1 na safra 2025/26: soja e milho segunda safra, comparados com a média das 6 safras anteriores](docs/img/safra_sm1_2025-26.png)

## O que ele responde

> **Você:** O talhão 20 da fazenda 1 ficou abaixo do esperado para a região na safra 2024/25?
>
> **SentinelaBot:** Sim, na safra 2024/25 o pico da soja (nov–jan) do Talhão 20 da Fazenda 1 ficou **abaixo do
> esperado para a região**, no percentil 11 (NDVI de 0,75, enquanto a mediana da região foi 0,90). Por outro lado, o
> pico da segunda safra (mar–mai) ficou **acima do esperado**, no percentil 99.

- **Como está a lavoura agora**, comparada com as safras anteriores do mesmo talhão.
- **Fenologia:** quando cada ciclo começou, chegou ao pico e terminou (estimado pelo NDVI, com a confiança de cada data).
- **Comparação com a região:** em que percentil o talhão ficou entre todas as lavouras do entorno, do município e da
  região.
- **Imagem do satélite** de uma data, em cor verdadeira ou falsa cor.
- **Relatório de uma fazenda inteira** (`/relatorio F1`), com os talhões mais fracos em destaque.
- Aceita **o contorno do talhão** (KML, KMZ, GeoJSON, GeoPackage) ou **um pino de localização** no próprio Telegram.

O que ele **não** faz: estimar produtividade, pragas, doenças ou preço. Ele diz isso em vez de inventar um número.

## Como funciona

```mermaid
flowchart LR
    U[Você no Telegram] -->|pergunta| B[SentinelaBot]
    B --> A[Agente Gemini]
    A -->|escolhe e chama| F[Ferramentas<br/>curva · fenologia · safras<br/>região · gráfico · imagem]
    F -->|consulta| EE[(Google Earth Engine<br/>Sentinel-2 + Cloud Score+)]
    EE -->|números| F
    F -->|números e gráficos| A
    A -->|explica em português| B
    B --> U
```

**O LLM é o intérprete, não a calculadora.** O Gemini só escolhe qual ferramenta chamar e explica o resultado. Todo
número da resposta (NDVI, datas, percentis) vem do Earth Engine, calculado em Python; se uma ferramenta não devolveu o
número, o bot diz que não sabe.

## Do zero ao bot respondendo (~20 minutos)

Mais, se o registro no Earth Engine pedir alguma verificação da sua conta.

Você vai precisar de: **Python 3.12+**, **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, **git**, uma
**conta Google** e uma **conta no Telegram**.

### 1. Baixar e instalar

```bash
git clone https://github.com/wfoschiera/sentinela.git
cd sentinela
uv sync
cp .env.example .env
```

### 2. Criar as três chaves (só você pode fazer isso)

| Chave no `.env` | Onde criar | O que copiar |
|---|---|---|
| `EE_PROJECT` | Crie um projeto no [Google Cloud](https://console.cloud.google.com/projectcreate) e registre-o no Earth Engine para **uso não comercial** ([passo a passo](https://developers.google.com/earth-engine/guides/access)). É gratuito. | o **ID** do projeto (ex.: `meu-monitor-123`), não o nome |
| `GEMINI_API_KEY` | [Google AI Studio → Get API key](https://aistudio.google.com/apikey) → *Create API key* | a chave |
| `TELEGRAM_BOT_TOKEN` | No Telegram, fale com o [@BotFather](https://t.me/BotFather): `/newbot`, escolha o nome e o usuário do bot | o token que ele devolve |

Cole as três no `.env`. Deixe `ALLOWED_CHAT_IDS` vazio por enquanto. O `.env` fica só na sua máquina; não compartilhe
essas chaves com ninguém.

### 3. Fazer login no Earth Engine (uma vez por máquina)

```bash
uv run sentinela login
```

Abre o navegador: entre com a mesma conta Google dona do projeto. Em servidor sem navegador, use
`uv run sentinela login --sem-navegador`.

### 4. Conferir tudo

```bash
uv run sentinela doctor
```

Cada linha é um passo (`.env`, dados, login, Earth Engine, Gemini, Telegram). Se algo falhar, a linha de baixo diz o que
fazer.

### 5. Ligar o bot e liberar o seu chat

```bash
uv run sentinela bot
```

Mande `/start` para o seu bot no Telegram. Como ninguém está liberado ainda, ele só responde com o **ID do chat** de
quem escreve, e mais nada:
cole esse número em `ALLOWED_CHAT_IDS` no `.env`, pare o bot (Ctrl+C) e ligue de novo. Pronto: pergunte
*"quais talhões eu tenho?"*.

O primeiro ID da lista é o administrador. Quando outra pessoa mandar mensagem, o bot avisa você, e você libera com
`/autorizar <id>` (ou tira com `/revogar <id>`), sem mexer no `.env`.

## Com um agente de código

Abra esta pasta no **Claude Code, Gemini CLI, Codex ou Cursor** e peça: *"configure o projeto para mim"*. O
[`AGENTS.md`](AGENTS.md) ensina o caminho: o agente instala, roda o `sentinela doctor`, resolve o que é local e para só
no que depende de você (criar as três chaves e fazer o login no navegador).

## Comandos

**No Telegram**

| Comando | O que faz |
|---|---|
| `/start` | o que o bot faz |
| `/listar_fazendas` | fazendas cadastradas, com área, município e número de talhões |
| `/listar_talhoes F1` | talhões de uma fazenda |
| `/relatorio F1` ou `/relatorio T20 F1 2024/25` | relatório da fazenda ou do talhão, com gráficos (safra opcional) |
| `/novo` | começa uma conversa nova (o bot esquece o contexto) |
| qualquer texto | pergunta livre: *"como está o pv1 agora?"*, *"me mostra a imagem de 11/12/2024 do talhão 20 em falsa cor"* |

**No terminal** (`uv run sentinela --help` mostra todos)

| Comando | O que faz |
|---|---|
| `sentinela doctor [--local]` | confere a instalação |
| `sentinela bot` | liga o bot |
| `sentinela perguntar "texto"` | pergunta ao agente sem Telegram |
| `sentinela analisar data/exemplo/campo.gpkg --nome sm1` | curva, fenologia e gráficos de um talhão, sem o Gemini |
| `sentinela campo [arquivo.gpkg]` | valida um GeoPackage de talhões |
| `sentinela delinear contorno.gpkg` | desenha os talhões de lavoura dentro de uma fazenda |
| `sentinela mapa-base` | imagens Sentinel-2 para usar de fundo no QGIS |

## Os seus talhões

O repositório vem com talhões de exemplo perto de Sinop e Sorriso (MT), para o bot funcionar logo de cara. Para usar
os seus, ver e desenhar talhões no **QGIS** (gratuito) e baixar contornos do **CAR**, veja **[data/README.md](data/README.md)**.

## Rodar com Docker

Para deixar o bot ligado num servidor, depois de criar o `.env` e fazer o login (passos 2 e 3):

```bash
docker compose up -d --build
docker compose logs -f
```

O `.env` e as credenciais do Earth Engine (`~/.config/earthengine`) entram no container só para leitura; nada disso vai
para dentro da imagem.

## Limites

- **Calendário de Mato Grosso:** soja de novembro a fevereiro, segunda safra de março a junho, safra começando em
  agosto. Para outra região, veja [data/README.md](data/README.md#outros-estados).
- **Nuvens:** na época das chuvas há menos imagens limpas; o bot informa a confiança de cada data.
- **Cotas gratuitas:** o Gemini tem limite diário no plano gratuito. O Earth Engine está registrado para uso **não
  comercial**: para uso comercial, é preciso uma licença do Google.
- **Datas são estimativas:** "início" é a emergência vista pelo satélite (alguns dias depois do plantio), não a data
  exata de plantio.

## Segurança

- O `.env` está no `.gitignore` e nunca entra no git nem na imagem do Docker. Os testes não leem o `.env`, e o
  `sentinela doctor` esconde os valores das chaves em tudo o que imprime.
- O [pre-commit](.pre-commit-config.yaml) e o CI rodam o [gitleaks](https://github.com/gitleaks/gitleaks), que barra
  chaves e tokens antes de chegarem ao repositório.
- **Vazou uma chave?** Revogue na hora, onde ela foi criada, e gere outra: token do bot no @BotFather
  (`/revoke`), chave do Gemini no [AI Studio](https://aistudio.google.com/apikey), login do Earth Engine em
  [Conta Google → Apps de terceiros](https://myaccount.google.com/connections) (depois, `uv run sentinela login`).
- Achou um problema de segurança no código? Abra uma issue descrevendo o problema, sem colar chaves nem dados.

## Desenvolvimento

```bash
uv run pytest          # roda sem internet e sem chaves
uv run ruff check
uvx pre-commit install # ruff e gitleaks antes de cada commit
```

O código fica em `src/sentinela/`. Os testes nunca leem o seu `.env` (`tests/conftest.py`). Para contribuir, veja o
[CONTRIBUTING.md](CONTRIBUTING.md); as mudanças de cada versão estão no [CHANGELOG.md](CHANGELOG.md).

## A palestra

Este projeto nasceu da palestra **"Do mapa em papel para o relatório via Telegram: construindo um monitor de lavoura
com Earth Engine e Gemini"**, apresentada no **DevFest Nortão 2026**, em Sinop (MT). Os slides em PDF estão na página
de [releases](https://github.com/wfoschiera/sentinela/releases).

## Licença e créditos

Código sob a licença [MIT](LICENSE). Imagens Sentinel-2 do programa Copernicus (ESA), embeddings AlphaEarth Foundations
(Google e Google DeepMind) e malha municipal do IBGE: fontes e termos em
[data/README.md](data/README.md#fontes-e-créditos).

---

## English

**Sentinela** is a satellite crop monitor that answers on Telegram. Ask how a field is doing and the bot queries
Sentinel-2 imagery on Google Earth Engine, compares the field with its own past seasons and with the surrounding
cropland, and replies with numbers and a chart. A Gemini agent picks the tools and explains the results; every number
comes from Earth Engine, never from the model.

This repository hosts the code behind a talk given in Portuguese at **DevFest Nortão 2026** in Sinop, Mato Grosso,
Brazil. Its audience is local, which is why the bot, the docs and the defaults (the region, the crop calendar) are in
Brazilian Portuguese and tuned to northern Mato Grosso. The code, comments and commit messages are in English.

Quickstart (you need Python 3.12+, [uv](https://docs.astral.sh/uv/), a Google account and a Telegram account):

```bash
git clone https://github.com/wfoschiera/sentinela.git && cd sentinela
uv sync && cp .env.example .env    # fill in EE_PROJECT, GEMINI_API_KEY, TELEGRAM_BOT_TOKEN
uv run sentinela login             # Earth Engine login, once per machine
uv run sentinela doctor            # checks every step and says what to fix
uv run sentinela bot               # send /start; the bot replies with your chat ID for ALLOWED_CHAT_IDS
```

Coding agents: see [AGENTS.md](AGENTS.md). License: MIT.
