# Dados

O bot precisa saber **onde ficam os talhões**: um polígono por talhão, num arquivo GeoPackage (`.gpkg`). Esta pasta
traz um exemplo pronto, para o bot funcionar no primeiro minuto, e explica como trocar pelos seus.

| Arquivo | Camadas | O que é |
|---|---|---|
| `exemplo/campo.gpkg` | `talhoes` (14 polígonos), `amostras` (32 pontos), `regiao` (1 retângulo) | talhões desenhados à mão perto de Sinop (MT): soja+milho (`s1`–`s3`, `sm1`–`sm3`), pivôs (`pv1`–`pv3`), pastagem (`p1`–`p3`) e mata (`mata1`, `mata2`); pontos de uso do solo; a caixa da região de referência |
| `exemplo/fazendas.gpkg` | `talhoes_fazendas` (58 polígonos), `fazendas` (3) | talhões de 3 fazendas de Sorriso (MT) desenhados pelo satélite (`sentinela delinear`) e revisados à mão; cada fazenda é a união dos seus talhões |
| `ibge/municipios_mt_2025.gpkg` | `municipios` (142) | municípios de Mato Grosso, da malha do IBGE de 2025, simplificados a ~20 m: o bot usa para comparar um talhão com o seu município |

Todos os polígonos de exemplo foram desenhados a partir de imagens públicas de satélite. Não há dados de produtores,
nomes, nem códigos do CAR.

## Nunca abriu um mapa? Comece pelo QGIS

O **[QGIS](https://qgis.org)** é o programa livre e gratuito para ver e editar esses arquivos (Windows, macOS, Linux).
Instale a versão LTR (a de longo prazo, mais estável).

1. Abra o QGIS e **arraste o arquivo `.gpkg`** para dentro da janela. Cada camada aparece já com cor, rótulo e formulário,
   porque os estilos vão salvos dentro do próprio GeoPackage.
2. Para ter uma imagem de satélite de fundo: *Navegador → XYZ Tiles → botão direito → Nova conexão*. Cole uma das URLs
   que este comando imprime (são as mesmas imagens Sentinel-2 que o bot analisa; as URLs expiram depois de algumas
   horas, é só rodar de novo):
   ```bash
   uv run sentinela mapa-base
   ```
3. Clique num talhão com a ferramenta *Identificar feições* para ver os atributos.

## Usar os seus talhões

**Pelo Telegram, sem arquivo nenhum:** mande a localização (📎 → Localização) e o bot usa um círculo de 150 m em volta
do ponto. Ou mande um arquivo KML, KMZ (do Google Earth), GeoJSON ou GeoPackage com o contorno.

**Para o bot conhecer seus talhões de forma permanente:**

1. No QGIS: *Camada → Criar camada → Nova camada GeoPackage*. Tipo de geometria **Polígono**, nome da tabela **`talhoes`**,
   e os campos de texto **`nome`** (obrigatório e único, ex.: `soja-norte`) e **`uso_esperado`** (um destes:
   `soja+milho`, `soja+algodao`, `soja`, `lavoura`, `pivo`, `pastagem`, `floresta`, `outro`).
2. *Alternar edição → Adicionar polígono*, desenhe, preencha os atributos, *Salvar edições*.
3. Aponte o bot para o arquivo, no `.env`:
   ```bash
   SENTINELA_CAMPO=data/meus/campo.gpkg
   ```
4. Confira:
   ```bash
   uv run sentinela campo data/meus/campo.gpkg
   ```

O bot relê o arquivo quando ele muda: dá para redesenhar no QGIS com o bot ligado.

**Como desenhar bem um talhão:**
- **Um talhão, não a fazenda inteira:** uma cultura e um manejo por polígono. Uma fazenda mistura plantios com
  semanas de diferença, e a curva média borra as datas.
- **20 a 30 m para dentro das bordas** (2 a 3 pixels do Sentinel-2): deixe de fora estradas, carreadores, quebra-ventos e
  cabeceiras de manobra.
- **30 a 300 ha** é o ideal. O validador avisa abaixo de 10 ha (a borda pesa demais) e acima de 500 ha.
- **Mesmo contorno nos últimos anos:** o bot compara safras, então evite talhões que foram divididos, unidos ou abertos
  recentemente.

## Usar o CAR para desenhar os talhões automaticamente

O **CAR** (Cadastro Ambiental Rural) é público: o limite de cada imóvel rural, declarado pelo próprio dono no
[SICAR](https://www.car.gov.br). O `sentinela delinear` usa um contorno desses (ou qualquer outro polígono) para desenhar
os talhões de lavoura lá dentro, com o satélite.

1. **Baixe os imóveis de uma área** pelo serviço WFS do SICAR. Troque `mt` pela sigla do seu estado e a caixa
   `bbox=lon_min,lat_min,lon_max,lat_max` pela sua região (comece pequeno: ~10 × 10 km):
   ```bash
   curl -o car.geojson "https://geoserver.car.gov.br/geoserver/sicar/wfs?service=WFS&version=2.0.0&request=GetFeature&typeNames=sicar:sicar_imoveis_mt&outputFormat=application/json&srsName=EPSG:4326&bbox=-55.60,-11.80,-55.50,-11.70,EPSG:4326"
   ```
   Use o `curl`: bibliotecas Python às vezes falham na conexão segura com esse servidor.
2. **Converta para GeoPackage**, se quiser abrir no QGIS ou guardar (o `ogr2ogr` vem com o GDAL, que o QGIS instala):
   ```bash
   ogr2ogr -f GPKG car.gpkg car.geojson -nln car_imoveis
   ```
3. **Escolha a fazenda** no QGIS: selecione o imóvel, *botão direito na camada → Exportar → Salvar feições selecionadas
   como…* → `minha_fazenda.gpkg`. Se quiser, crie um campo `nome` com o nome da fazenda.
4. **Desenhe os talhões** (leva alguns minutos por fazenda, no Earth Engine):
   ```bash
   uv run sentinela delinear minha_fazenda.gpkg --saida data/meus/fazendas.gpkg
   ```
   Abra o resultado no QGIS e revise: talhões vizinhos com a mesma cultura e a mesma data de plantio saem juntos, e é
   preciso separar à mão.

O CAR é **autodeclarado**: há imóveis sobrepostos e limites desatualizados. Use como ponto de partida, não como verdade.
E cuidado ao publicar: o código do imóvel (`cod_imovel`) identifica a propriedade de alguém.

## Outros estados

O padrão é o norte de Mato Grosso (região de referência, municípios e calendário de soja e segunda safra). Para outra
região:

1. Baixe a malha de municípios do IBGE
   ([BR_Municipios_2025.zip](https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/municipio_2025/Brasil/BR_Municipios_2025.zip))
   e recorte o seu estado:
   ```bash
   ogr2ogr -f GPKG data/ibge/municipios_go_2025.gpkg /vsizip/BR_Municipios_2025.zip/BR_Municipios_2025.shp -nln municipios -where "SIGLA_UF = 'GO'" -select CD_MUN,NM_MUN,SIGLA_UF -simplify 0.0002
   ```
2. No `.env`: `SENTINELA_MUNICIPIOS`, `SENTINELA_REGIAO`, `SENTINELA_REGIAO_NOME` e `SENTINELA_CRS_METRICO` (a zona
   UTM da região). Veja `.env.example`.

As janelas de safra (soja de meados de novembro a fevereiro, segunda safra de meados de março a junho, safra começando
em agosto) ainda são as de Mato Grosso, fixas no código.

## Fontes e créditos

| Dado | Fonte | Uso |
|---|---|---|
| Imagens Sentinel-2 (nível 2A) | [Copernicus / ESA](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S2_SR_HARMONIZED), via Earth Engine | NDVI, curvas de safra, imagens em falsa cor |
| Máscara de nuvens Cloud Score+ | [Google](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED), via Earth Engine | descartar pixels com nuvem |
| Embeddings AlphaEarth Foundations | [Google e Google DeepMind](https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_SATELLITE_EMBEDDING_V1_ANNUAL), via Earth Engine | desenhar talhões (`delinear`) |
| Malha municipal 2025 | [IBGE](https://www.ibge.gov.br/geociencias/organizacao-do-territorio/malhas-territoriais.html) | município de cada talhão |
| Cadastro Ambiental Rural | [SICAR](https://www.car.gov.br) | contornos para o `delinear` (não incluído aqui) |

Os termos de uso de cada fonte estão nas páginas acima. Ao publicar mapas ou números feitos com eles, cite a fonte
(ex.: "contém dados Copernicus Sentinel-2 modificados", "Fonte: IBGE, Malha Municipal 2025").
