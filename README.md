# RecifeView · Dashboard

Painel analítico do projeto **RecifeView** (Projetos 5, CESAR School, 2026.2, Grupo 08, trilha AVD) sobre o desafio
"Fragmentação do Tratamento de Denúncias Recebidas via Conecta Recife", do Banco de Oportunidades da Prefeitura do
Recife. Começou na entrega **N4 (versão inicial)**, foi consolidado na **N6**, validado na **N7** e documentado na
**N9 (Documentação Final)**, com o classificador de desfecho como bônus de modelagem preditiva.

**Link do app:** https://dashboard-recifeview-p5-g8.streamlit.app/

## O que o painel mostra

A pergunta central vem do Plano de Análise (N1): onde, em quais serviços e em que etapa as demandas do cidadão se
repetem, demoram ou ficam sem resposta. A narrativa segue os insights da EDA (N3):

| Página | Mensagem | Principais visuais |
|---|---|---|
| Painel Geral (abre primeiro) | O retrato da cidade num dia, para bater o olho e saber por onde começar | placas do estoque, alertas, mapa do atraso, fila do dia e o movimento do 156, cada bloco com link para a página de detalhe; outro dia ou simulação de um mês (um dia a cada 2,5 s) |
| Achados | A porta de entrada funciona; a perda está depois dela | seis achados com o número de cada um e link para a página que o detalha, volume por fonte e ano (anos parciais tracejados) |
| Retorno e fragmentação | Quase tudo chega à Prefeitura, 1 em cada 5 volta com resposta | funil, resposta por canal de envio, mapa de calor categoria × órgão ligado a um Sankey, canais da Ouvidoria |
| Reincidência | Repetir não é duplicar: o problema volta | % em local repetido por categoria, intervalo entre pedidos, pontos crônicos |
| Prazos | Quem demora está demorando mais | mediana e p90 por ano, faixas de prazo, prazo por categoria, estoque aberto fora do prazo |
| Território | Serviço urbano e emergência apontam para bairros diferentes | dois mapas por habitante, detalhe do bairro clicado, vulnerabilidade × demanda |
| Prioridade (AHP) | Onde agir primeiro, com critérios explícitos | comparação par a par editável, pesos, RC, mapa e ranking, registros em aberto reais classificados (156, Câmara e Ouvidoria, por sorteio), sensibilidade; a vulnerabilidade tem dois subcritérios de mesmo peso, % em favela e renda média dos responsáveis (IBGE, Censo 2022) |
| Chuva e Carga (estudo) | Dá para avisar a gestão antes que o trabalho chegue? | aba do estudo: chuva semanal dos pluviômetros do Cemaden (abril a agosto) × pedidos, correlação por semanas de atraso, o que veio depois de cada temporal; aba Os Dois Avisos: animação de quatro temporais com os alertas oficiais de antes (Cemaden, Apac, Inmet) e a sobrecarga do 156 depois; fontes com links no fim da página; estudo em andamento, não é resultado |
| Classificador de Desfecho (bônus) | Com o que se sabe no cadastro, dá para prever se um pedido do 156 vai terminar no prazo, atrasado ou cancelado? | matrizes de confusão, métricas por desfecho, curvas ROC e precisão × recall, importância das variáveis, faixas de risco baixo/médio/alto, simulador com a auditoria da árvore de decisão (as perguntas que ela fez, da raiz à folha) e a análise "vai atrasar?"; árvore de decisão e random forest treinadas com os pedidos do sistema da Emlurb obtidos pela Lei de Acesso à Informação |
| Previsão de Reincidência | Este problema vai voltar ao mesmo lugar? (a pergunta do desafio da Prefeitura) | faixas de risco baixo/médio/alto com a taxa real de cada uma, a fila aberta de hoje classificada (contagens por bairro, serviço e RPA), comparação com a regra "já teve pedido", curvas ROC e precisão × recall, taxa real pelo histórico do endereço, importância das variáveis, simulador com a auditoria da árvore e perfis reais de 2024 sorteados, com o selo de acerto ou erro de cada modelo; árvore de decisão e random forest treinadas só com a base aberta do 156 |
| Testes e Validação | O que foi validado com a orientadora, o que foi corrigido no uso e o que ainda falta | validado, corrigido por uso, a refinar, fora do escopo e a prévia da tendência do bairro em relação à cidade |
| Sobre os dados | Fontes, cobertura, dicionário do dataset, cuidados, correções e privacidade | cobertura por fonte e ano, dicionário das 45 colunas com preenchimento por fonte, glossário |

Filtros globais na barra lateral: **período**, **RPA**, **bairro** e **categoria de serviço**. Cada página diz, logo
abaixo do título, como aplica cada filtro e por quê (a Ouvidoria não tem bairro, por exemplo). No Painel Geral, na Chuva
e Carga, nos dois classificadores, em Testes e Validação e em Sobre os Dados os filtros ficam travados: o painel mostra a
cidade inteira num dia, o estudo da chuva e os classificadores usam a cidade inteira e o dicionário descreve o dataset todo.

## Como rodar

Requer Python 3.11 a 3.13.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

O app lê só `data/clean/`, que já está no repositório.

## Como regerar os dados

As tabelas de `data/clean/` saem do dataset do grupo (camada ouro), que **não** fica no repositório.

1. Copie da pasta `Dados` do Drive do grupo para `data/raw/`:
   - `01_DATASET_PRINCIPAL_recifeview-dataset/recifeview_demandas_recife_2012_2026.csv.xz`
   - `02_fontes_separadas/bruto/referencia_bairros.zip`
2. Rode:

```bash
python -m pip install -r requirements-dev.txt
python -m pipeline.preparar_dados      # cerca de 30 segundos
python -m pipeline.dicionario          # dicionário de colunas (aba Sobre os Dados), cerca de 35 segundos
python -m pytest                       # testes do pipeline, do AHP, dos filtros e das páginas
```

O pipeline aplica as correções da EDA (N3) em `pipeline/correcoes.py` e gera os agregados em
`pipeline/agregados.py`. O resumo das correções fica em `data/clean/resumo_preparacao.json`.

### Classificador (dados da LAI)

Os resultados e os dois modelos da página Classificador de Desfecho saem das planilhas que a Emprel enviou em resposta
ao pedido de acesso à informação do grupo (13/11/2026). As planilhas **não** ficam no repositório; estão na pasta
privada do grupo.

1. Copie para `data/raw/lai/`: `PlanilhaDemandas2021-2025.xlsx` e `PlanilhaMovimentacoes2021-2025Parte1.xlsx`,
   `Parte2` e `Parte3`.
2. Rode:

```bash
python -m pipeline.classificador       # treino e avaliação, cerca de 2 minutos
```

O passo a passo comentado (rótulo, divisão temporal, encoding, métricas, faixas de risco e a auditoria da árvore em
três perfis reais de 2025) está em [`notebooks/classificador_desfecho.ipynb`](notebooks/classificador_desfecho.ipynb), que
chama as mesmas funções do pipeline e confere que os números batem com os do painel. Os modelos foram salvos com o
scikit-learn 1.9.1; o `requirements.txt` fixa essa versão para o app conseguir abri-los.

### Previsão de Reincidência (dados abertos)

Usa o mesmo dataset da preparação (`data/raw/recifeview_demandas_recife_2012_2026.csv.xz`) e não depende da LAI:

```bash
python -m pipeline.reincidencia        # rótulo, treino, avaliação e modelo final, cerca de 2 minutos
```

O rótulo é "outro pedido do mesmo serviço no mesmo endereço entre 30 e 365 dias depois", só para pedidos com número no
endereço. A chave usa o **nome** do serviço, porque os códigos da base aberta mudaram em 2024. Treino 2016–2022, teste
2024 e 2023 de intervalo (o rótulo de dezembro de 2023 só se conhece em dezembro de 2024). Depois da avaliação, o modelo
é retreinado com todos os pedidos rotulados e classifica a fila aberta. O passo a passo está em
[`notebooks/classificador_reincidencia.ipynb`](notebooks/classificador_reincidencia.ipynb).

### Vínculo entre a base aberta e a LAI (privado; publicados só totais)

```bash
python -m pipeline.vinculo_lai         # depois do pipeline.classificador; cerca de 2 minutos
```

A base aberta não tem o número da solicitação, e a LAI não tem endereço. O vínculo usa dia do cadastro + nome do
serviço + bairro e, onde há vários pedidos iguais, a data da última movimentação. Resultado: 43% da base aberta de
2021–2025 vinculada 1 para 1 (a data confere em 99,4% dos pares, contra 0,2% ao acaso) e 63% com tipo de entrada e quem
pediu. O vínculo pedido a pedido fica em `data/raw/lai/` (fora do Git). Publicados (`data/clean/vinculo_lai/`): cobertura,
validação, o classificador de desfecho na parte de 2025 da fila aberta (por RPA, categoria e faixa, células com 10
pedidos ou mais) e o experimento que junta as variáveis das duas bases (aba Na Base Aberta do Classificador de Desfecho).

### Triagem pelo texto (protótipo, só métricas)

```bash
python -m pipeline.triagem_texto       # menos de 1 minuto
```

O texto do chamado da SEDEC indica o tipo de ocorrência (imóvel com dano, deslizamento, árvore, muro, desabamento,
alagamento)? É o primeiro passo do reencaminhamento: o tipo leva ao órgão por uma tabela que a Prefeitura define. Treino
até 2021, teste de 2022 a 2024. Saem **só métricas e matrizes de confusão** (`data/clean/triagem_texto/`); o modelo e
o vocabulário ficam fora do repositório, porque saem do texto dos cidadãos. A Câmara não serve para isso: lá o órgão
foi inferido por palavra-chave na própria ementa, e o modelo só reaprenderia as palavras-chave.

## Privacidade

O repositório é público, então só tem **contagens e indicadores agregados** por ano, bairro, RPA, categoria e
órgão, a partir de dados abertos da Prefeitura, da Câmara e do IBGE. Ficam de fora: o texto da SEDEC (mascarado por
heurística, uso interno do grupo), as ementas, o pseudônimo de endereço (`id_local`), as coordenadas e a autoria das
indicações. O teste `test_nenhum_arquivo_publicado_tem_coluna_sensivel` falha se alguma tabela publicada tiver
essas colunas.

Três tabelas têm uma linha por registro em aberto, para o exemplo de classificação da página de Prioridade:
`ocorrencias_abertas_156`, `indicacoes_sem_resposta` (Câmara) e `manifestacoes_abertas_ouvidoria`. Elas levam só o
que as fontes já publicam nos dados abertos (datas, bairro, RPA, categoria ou assunto, órgão, canal e situação) e
números calculados no pipeline (idade, prazo típico e repetições), sem endereço, `id_local`, protocolo, ementa ou
autoria. A tabela do 156 leva a coordenada **arredondada a 3 casas (~110 m)**, que marca a quadra e não a casa de
quem fez o pedido; nunca a exata. A Ouvidoria não tem bairro nem coordenadas na base aberta.

Do classificador ficam no repositório só agregados: métricas, curvas, importâncias, faixas de risco, prazos típicos
por serviço, os dois modelos treinados (folhas com 50 pedidos ou mais) e 90 perfis de 2025 para a demonstração da
página. Um perfil é uma combinação das 8 variáveis do modelo (serviço, bairro, RPA, grupo, tipo de entrada, quem pediu,
mês e dia da semana) que se repete em pelo menos 10 pedidos, com a contagem de cada desfecho. Nenhuma saída tem um
pedido individual, o número da solicitação, endereço ou texto.

Da Previsão de Reincidência ficam só métricas, curvas, importâncias, faixas, a taxa por histórico do endereço, a fila
aberta **em contagens** por RPA, bairro, categoria, serviço e faixa, os dois modelos (folhas com 50 pedidos ou mais) e
60 perfis de 2024 para o sorteio da página. Um perfil é serviço + bairro + faixa de histórico do endereço com pelo menos
10 pedidos de 5 endereços diferentes; leva só contagens e um "pedido típico" (moda das categorias, mediana dos números
entre endereços).
O `id_local` só é usado dentro do pipeline para montar o histórico e o rótulo; não sai em nenhuma tabela.

## Estrutura

```
app.py                 navegação, filtros globais e rodapé
views/                 uma página por arquivo
src/                   configuração visual, leitura dos dados, filtros, métricas e AHP
pipeline/              correções, agregação e treino dos dois classificadores (roda fora do app)
notebooks/             passo a passo dos classificadores de desfecho e de reincidência
data/raw/              dataset do grupo e planilhas da LAI (não versionados)
data/clean/            agregados lidos pelo app (versionados)
entregas/              rascunho do layout, justificativa das métricas, julgamentos do AHP
relatorios/            relatório em PDF de cada entrega
prompts/               declaração de uso de IA
tests/                 pytest + AppTest do Streamlit
static/fonts/          Montserrat (licença OFL), servida pelo próprio app
assets/                marca RecifeView
```

## Identidade visual

RecifeView: azul `#0F62FE`, azul claro `#EAF2FF`, texto preto, fundo branco e tipografia Montserrat. Nos mapas,
uma rampa de azuis de um só matiz; laranja só para ênfase pontual.

O app tem **modo claro e escuro**: segue o sistema de quem abre, e dá para trocar no menu ⋮ do canto superior
direito (System, Light ou Dark). Textos, eixos e legendas dos gráficos acompanham o tema na hora; a cor
da série mais forte (p90, "com resposta") se ajusta na interação seguinte, por uma limitação do Streamlit.

## Uso de IA

Feito pelo grupo com auxílio do Claude (Anthropic). Detalhes em [prompts/declaracao-uso-ia.md](prompts/declaracao-uso-ia.md).
