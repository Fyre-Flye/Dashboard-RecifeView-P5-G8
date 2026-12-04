# Classificadores na Aplicação do RecifeView

Nota do painel para a aplicação (Mateus). É uma **proposta para depois do SR2**: nada aqui está decidido na
arquitetura da aplicação, e cada ponto pode virar ADR se o grupo concordar.

São três peças, em ordem de facilidade para a aplicação:

1. **Previsão de reincidência** (base aberta do 156): roda com o que a aplicação já carrega. Seção própria abaixo.
2. **Classificador de desfecho** (dados da LAI): precisa de tipo de entrada e de quem pediu, que a base aberta não tem.
3. **Triagem pelo texto** (protótipo, SEDEC): sugere o tipo de ocorrência a partir do texto; o órgão sai de uma tabela.

## O Que Já Existe no Painel

- **Página:** Classificador de Desfecho. **Passo a passo:** `notebooks/classificador_desfecho.ipynb`.
  **Código:** `pipeline/classificador.py` (treino e avaliação) e `src/classificador.py` (faixas e auditoria).
- **O que prevê:** com o que se sabe no cadastro de um pedido do 156, como ele vai terminar: *no prazo*, *atrasado ou
  parado* ou *cancelado*. Os rótulos vêm do sistema da Emlurb (dados da LAI, 13/11/2026), não do AHP.
- **Modelos:** `data/clean/classificador/arvore.joblib` (95 KB) e `floresta.joblib` (12 MB), salvos com o
  scikit-learn **1.9.1**. Cada arquivo é um `Pipeline` completo (encoding + modelo): entra um `DataFrame` com 8 colunas
  e sai a probabilidade de cada desfecho.

| Coluna | O que é | Exemplo |
|---|---|---|
| `tipo` | tipo de entrada no sistema da Emlurb | `APP`, `EXTERNA`, `INTERNA`, `WEB` |
| `demandante` | quem pediu | `CIDADAO`, `CAMARA DE VEREADORES`, `GOIC`, `NAO INFORMADO` |
| `rpa` | RPA | `"1"` a `"6"` |
| `grupo` | grupo de serviço | `ILUMINACAO PUBLICA` |
| `mes`, `dia_semana` | do cadastro, como texto | `"5"`; `"0"` = segunda |
| `servico` | código do serviço no sistema da Emlurb, como texto | `"41"` |
| `bairro` | bairro como o sistema da Emlurb escreve | `Boa Viagem` |

- **Faixas de risco:** `resumo.json` → `limites_faixas` (corte de *médio* e de *alto* para atraso e para cancelamento) e
  `faixa_de_risco()` em `src/classificador.py`. **Auditoria:** `caminho_na_arvore()` devolve as perguntas que a árvore
  fez, da raiz à folha, em português.
- **Resultado no teste (2025):** AUC média 0,81; a random forest encontra 71% dos cancelados; dos pedidos na faixa alta
  de cancelamento, 55% foram cancelados de fato (5% na faixa baixa).

## A Condição: Tipo de Entrada e Quem Pediu

A base aberta do 156, que é a que a aplicação carrega hoje, **não tem** `tipo` nem `demandante`. Sem essas duas
colunas, a AUC do "vai atrasar?" cai de 0,82 para 0,65: não vale a pena ligar o modelo na base aberta. O classificador
só faz sentido onde o pedido chega com esses campos:

1. pelo conector da Prefeitura ou por um novo layout de importação com as colunas do sistema da Emlurb
   ([ADR 0012](https://github.com/Mateus-Ribeir0/RecifeView/blob/main/docs/adr/0012-origens-de-dados-alem-do-arquivo.md));
2. com o código de serviço e o nome do bairro **iguais aos do sistema da Emlurb**. **Conferido em 04/12: a partir de
   2024 a base aberta usa outros códigos.** O sistema da Emlurb (LAI) manteve o 25 para "manutenção em lâmpada apagada"
   de 2021 a 2025; a base aberta passou a usar 55 em 2024. Para ligar as duas, use o **nome** do serviço ou uma tabela
   de-para. Categoria nova ou escrita diferente não quebra o modelo (o encoding usa a média do histórico), mas perde
   informação.

## Como Poderia Encaixar nas Camadas

Seguindo o desenho atual (`domain`, `application`, `infrastructure`, `api`):

| Camada | O que entra | Observação |
|---|---|---|
| `domain/desfecho.py` | as três classes, `faixa_de_risco()` e a regra "o modelo aponta, a gestão decide" | sem scikit-learn: é a cópia das constantes e da função pura de `src/classificador.py` |
| `application/portas/` | `ClassificadorDeDesfecho(Protocol)` com `prever(pedidos)` e `auditar(pedido)` | o caso de uso não sabe que é uma random forest |
| `infrastructure/modelos/` | a implementação que abre os `.joblib` uma vez e guarda a versão do modelo | `scikit-learn==1.9.1` fixo no `pyproject.toml`, senão o arquivo não abre |
| `application/casos_de_uso/modelos/` | `classificar_pedidos_novos` (em lote, depois de cada importação) e `explicar_previsao` | grava probabilidade, faixa e versão numa tabela própria; nada na requisição |
| `api/routers/modelos.py` | o router **Modelos** que a arquitetura já reserva para o bônus: previsão e auditoria de uma ocorrência, métricas do modelo | só leitura |
| `cli.py` | `recifeview classificar-desfecho`, no mesmo molde de `encaminhar-prioritarias` | para o agendador |

Na tela, um selo na fila da Prioridade e no detalhe do encaminhamento ("risco de cancelamento: alto; em 2025, 55% dos
pedidos nessa faixa foram cancelados") e um bloco recolhido com a auditoria da árvore. Como na
[ADR 0011](https://github.com/Mateus-Ribeir0/RecifeView/blob/main/docs/adr/0011-encaminhamento-ao-orgao-e-retorno.md),
nada é enviado nem mudado só por causa do modelo.

## Relação com o AHP e com o Encaminhamento

O AHP diz **onde** agir (bairro e categoria); o classificador diz **quais pedidos** tendem a travar ou a ser cancelados.
Lado a lado, sem misturar as duas notas:

| | Risco baixo | Risco alto |
|---|---|---|
| **Nota AHP alta** | fluxo normal | agir primeiro e acompanhar de perto |
| **Nota AHP baixa** | fila comum | revisar o cadastro antes de despachar (provável erro de serviço ou duplicidade) |

A ADR 0011 diz que "o classificador, quando existir, entra atrás da mesma regra". O de desfecho **não escolhe órgão**:
ele ajuda a decidir a ordem e o cuidado antes de encaminhar. Cerca de 1 em cada 4 cancelamentos no sistema da Emlurb foi
porque "a demanda não confere com o tipo de serviço"; é aí que o risco alto de cancelamento serve.

## Reencaminhamento Automático: o Rótulo Que Falta

Os dados da LAI não trazem órgão de origem nem de destino nas movimentações (só 62 movimentações de
"ENCAMINHAMENTOS"), então **nenhuma base tem hoje o rótulo "destino correto"**. A aplicação é o lugar que pode criá-lo:

- cada encaminhamento já grava o **órgão sugerido** e o **órgão escolhido** pela gestão;
- o retorno do órgão diz se ele **resolveu** (destino certo) ou **devolveu** (não era com ele).

Com alguns meses de uso, esse histórico vira o rótulo de um classificador de destino (tema, serviço, bairro e fonte →
órgão), medido contra a regra atual. Até lá, a regra explicável continua; cada confirmação ou troca da gestão é um
exemplo a mais (aprendizagem ativa).

## Previsão de Reincidência na Aplicação

- **Página:** Previsão de Reincidência. **Passo a passo:** `notebooks/classificador_reincidencia.ipynb`. **Código:**
  `pipeline/reincidencia.py` e `src/reincidencia.py`.
- **O que prevê:** se aparece outro pedido do mesmo serviço no mesmo endereço entre 30 e 365 dias depois. Só para
  pedidos com número no endereço.
- **Modelos:** `data/clean/reincidencia/arvore.joblib` (130 KB) e `floresta.joblib` (15 MB), scikit-learn **1.9.1**.
  Entra um `DataFrame` com 9 colunas: `categoria`, `rpa`, `mes`, `dia_semana`, `servico` (o **nome**), `bairro` (o
  `bairro_oficial`) e três números de histórico:

| Coluna | Como calcular na aplicação (SQL) |
|---|---|
| `pedidos_antes_servico` | `rank() OVER (PARTITION BY id_local, servico ORDER BY data_abertura::date) - 1` |
| `pedidos_antes_endereco` | o mesmo, com `PARTITION BY id_local` |
| `dias_desde_anterior` | dias até o dia distinto anterior da mesma chave; vazio (NULL) se não houver |

- **Resultado no teste (2024):** AUC 0,80; faixa alta com 69% de reincidência real (12% na baixa), metade das
  reincidências em 19% dos pedidos. Cortes em `resumo.json` → `limites_faixas`.
- **Por que é a mais fácil:** a aplicação já tem `id_local`, serviço, bairro e data. Um caso de uso em lote depois de
  cada importação grava probabilidade, faixa e versão do modelo numa tabela própria; a fila de Prioridade mostra o selo
  "risco de voltar: alto".
- **Atenção à chave:** a `mv_reincidencia_156` da aplicação (migração 0003) particiona por `id_local, servico_codigo`,
  como o painel fazia. Como os códigos mudaram em 2024, a chave pelo código parte o histórico na virada de 2023 para
  2024; pelo nome, a reincidência de 2015–2025 sobe de 53,3% para 56,0%. Decisão do grupo, porque o número aparece nas
  entregas.

## Triagem pelo Texto (Protótipo)

- **O que é:** `pipeline/triagem_texto.py` prevê o tipo de ocorrência da SEDEC (imóvel com dano, deslizamento, árvore,
  muro, desabamento, alagamento) a partir do texto do chamado. TF-IDF + regressão logística: 81% de acerto em
  2022–2024 (F1 macro 0,72), contra 67% da regra de palavras-chave.
- **Do tipo ao órgão:** uma tabela tipo → órgão que a Prefeitura define. É o mesmo desenho da
  [ADR 0011](https://github.com/Mateus-Ribeir0/RecifeView/blob/main/docs/adr/0011-encaminhamento-ao-orgao-e-retorno.md):
  o modelo sugere, a gestão confirma, e cada confirmação ou troca vira exemplo.
- **Não usar a Câmara para isso:** lá o órgão foi inferido por palavra-chave na ementa; o modelo só reaprenderia as
  palavras-chave do grupo.
- **Privacidade:** o modelo e o vocabulário saem do texto dos cidadãos. **Não podem ir para um repositório público**:
  na aplicação, o treino rodaria no ambiente da Prefeitura, com o texto que ela já guarda.

## Cuidados

- **Retreinar a cada ano.** As faixas de atraso, calibradas para pegar 80% dos atrasados de 2021 a 2024, pegam 51% dos
  de 2025. As de cancelamento se mantêm.
- **Probabilidade não é chance:** o modelo dá peso igual aos três desfechos. Mostrar a faixa e a taxa real da faixa.
- **Privacidade:** os modelos guardam só estatísticas agregadas (folhas com 50 pedidos ou mais); nenhuma saída leva
  pedido individual, número da solicitação, endereço ou texto.
- **Teste de contrato:** os três perfis de exemplo do notebook devem dar as mesmas probabilidades no painel e na
  aplicação.

## Ordem Sugerida

1. Porta, implementação, caso de uso em lote e tabela de previsões (com migração), começando pela **reincidência**,
   que já tem todos os dados.
2. Router Modelos e o selo na fila.
3. Fonte com tipo de entrada e quem pediu, para o desfecho.
4. Triagem pelo texto com a tabela tipo → órgão, treinada fora do repositório público.
5. Classificador de destino, quando houver encaminhamentos resolvidos e devolvidos suficientes por órgão.
