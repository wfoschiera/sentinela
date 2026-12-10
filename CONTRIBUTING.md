# Como contribuir

Obrigado pelo interesse! Issues e pull requests são bem-vindos, em português ou em inglês.

## Ambiente

```bash
git clone https://github.com/wfoschiera/sentinela.git && cd sentinela
uv sync                     # instala tudo, inclusive as ferramentas de desenvolvimento
uvx pre-commit install      # roda ruff e gitleaks antes de cada commit
```

Para rodar o bot de verdade, siga o [README](README.md#do-zero-ao-bot-respondendo-20-minutos). Para mexer no código,
não precisa de chave nenhuma: os testes rodam offline.

## Antes de abrir um pull request

```bash
uv run pytest -q
uv run ruff check
uv run ruff format --check
```

A `main` é protegida: toda mudança entra por pull request, e o merge só é liberado com a branch atualizada e os
quatro checks do CI verdes:

| Check | O que roda |
|---|---|
| `Lint and format` | `ruff check` e `ruff format --diff` |
| `Tests (Python 3.12)` e `Tests (Python 3.13)` | `pytest` |
| `Secrets (gitleaks)` | gitleaks em todo o histórico |

Um quinto check, `Vulnerabilities (osv-scanner, non-blocking)`, confere o `uv.lock` na base de vulnerabilidades do
[osv.dev](https://osv.dev) com a action oficial do [OSV-Scanner](https://github.com/google/osv-scanner). Ele **não
bloqueia o merge**: o que encontrar aparece como uma anotação no `uv.lock` do pull request (marcada como erro, que é
o formato do OSV-Scanner) e como tabela no resumo do job, com a versão que corrige cada pacote. Para rodar na sua
máquina (precisa de Docker):

```bash
docker run --rm -v "$PWD:/src" ghcr.io/google/osv-scanner:v2.7.1 scan source --recursive /src
```

## Regras do projeto

- **O LLM é o intérprete, não a calculadora.** Número novo na resposta do bot precisa vir de uma ferramenta que
  consulta o Earth Engine (`src/sentinela/agente.py`), nunca do modelo.
- **Testes não usam rede nem chaves.** Use os dados sintéticos de `tests/sintetico.py` e clientes falsos (veja
  `tests/test_agente.py`).
- **Sem dados de terceiros.** Nada de dados de produtores, limites de imóveis do CAR ou `cod_imovel` em `data/`
  (`tests/test_dados_publicos.py` confere).
- **Nunca faça commit do `.env`** nem cole chaves em issues e PRs. Se uma chave vazar, revogue na hora (veja
  [Segurança](README.md#segurança)).
- **Idiomas:** código, comentários, docstrings e mensagens de commit em inglês; o que a pessoa usuária lê (bot,
  `doctor`, README) em português do Brasil.
- **Commits** no estilo [Conventional Commits](https://www.conventionalcommits.org/pt-br/v1.0.0/): `feat:`, `fix:`,
  `docs:`, `test:`, `chore:`. Pull requests pequenos, um assunto por vez.

## Onde mexer

O mapa dos módulos está no [AGENTS.md](AGENTS.md#mapa-do-código-srcsentinela). Novidades vão no
[CHANGELOG](CHANGELOG.md), na seção da próxima versão.
