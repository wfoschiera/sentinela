# Changelog

Mudanças relevantes do projeto, no formato [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). As versões
seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [0.1.0] - não lançada

Primeira versão pública: o código da palestra do DevFest Nortão 2026, preparado para qualquer pessoa rodar.

### Adicionado

- **SentinelaBot no Telegram:** perguntas livres em português, `/relatorio` de fazenda ou talhão com gráficos,
  `/listar_fazendas`, `/listar_talhoes`, `/novo`; aceita contornos em KML, KMZ, GeoJSON e GeoPackage e pinos de
  localização; acesso restrito a chats liberados, com `/autorizar` e `/revogar` pelo administrador.
- **Agente Gemini com ferramentas:** curva de NDVI, fenologia (início, pico e fim com confiança), comparação com as
  safras anteriores, comparação com a região (percentil no entorno, no município e na região), gráfico da safra e
  imagem do satélite. Todo número vem do Earth Engine; o modelo só escolhe as ferramentas e explica.
- **Comando `sentinela`:** `doctor` (confere a instalação e diz o que fazer em cada falha), `login` (Earth Engine sem
  mexer nas credenciais do gcloud), `bot`, `perguntar`, `analisar`, `campo`, `regiao`, `delinear` e `mapa-base`.
- **`delinear`:** talhões de lavoura desenhados pelo satélite dentro de qualquer contorno de fazenda (máscara de
  lavoura pelo NDVI + agrupamento de embeddings AlphaEarth).
- **Configuração num lugar só** (`config.py`): caminhos, região de referência e sistema de coordenadas pelo `.env`.
- **Dados de exemplo:** 14 talhões desenhados à mão, 32 pontos de uso do solo e 58 talhões de 3 fazendas perto de
  Sinop e Sorriso (MT), sem códigos do CAR; municípios de Mato Grosso (IBGE 2025).
- **Documentação:** README (com resumo em inglês), guia de dados (QGIS, CAR pelo SICAR, outros estados), `AGENTS.md`
  para agentes de código.
- **Docker** e `compose.yaml`, com o `.env` e o login do Earth Engine montados só para leitura. Imagem de ~625 MB
  em três estágios (dependências, projeto e execução, sem o uv): mudar só o código refaz uma camada de ~1 MB.
- **Qualidade:** testes offline (sem rede e sem chaves), ruff, pre-commit com gitleaks, CI no GitHub Actions
  (Python 3.12 e 3.13) e um teste que impede dados com códigos do CAR.

[0.1.0]: https://github.com/wfoschiera/sentinela/releases/tag/v0.1.0
