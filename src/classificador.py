"""Partes do classificador de desfecho usadas tanto pelo pipeline quanto pela página do painel.

O classificador prevê, com o que se sabe no cadastro de um pedido do 156, como ele vai terminar:
no prazo, atrasado ou parado, ou cancelado. Os rótulos vêm do sistema da Emlurb (dados da LAI de 13/11/2026),
não do AHP: o AHP como rótulo seria circular (o modelo só reaprenderia a fórmula do grupo).

Este módulo não importa o Streamlit, para o pipeline poder usá-lo.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

NO_PRAZO = "no prazo"
ATRASADO = "atrasado ou parado"
CANCELADO = "cancelado"
CLASSES = (NO_PRAZO, ATRASADO, CANCELADO)
CLASSES_DE_RISCO = (ATRASADO, CANCELADO)

# Variáveis conhecidas no momento do cadastro (nada que dependa do que aconteceu depois).
VARIAVEIS_BAIXA_CARDINALIDADE = ["tipo", "demandante", "rpa", "grupo", "mes", "dia_semana"]
VARIAVEIS_ALTA_CARDINALIDADE = ["servico", "bairro"]
VARIAVEIS = VARIAVEIS_BAIXA_CARDINALIDADE + VARIAVEIS_ALTA_CARDINALIDADE

NOMES_VARIAVEIS = {
    "tipo": "tipo de entrada",
    "demandante": "quem pediu",
    "rpa": "RPA",
    "grupo": "grupo de serviço",
    "mes": "mês do cadastro",
    "dia_semana": "dia da semana do cadastro",
    "servico": "serviço",
    "bairro": "bairro",
}
DIAS_DA_SEMANA = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
FAIXAS = ("baixo", "médio", "alto")


@dataclass(frozen=True)
class PassoDaArvore:
    pergunta: str
    resposta: str


def faixa_de_risco(probabilidade: float, limite_medio: float, limite_alto: float) -> str:
    """Faixa de risco a partir da probabilidade do modelo e dos dois cortes escolhidos no treino."""
    if probabilidade >= limite_alto:
        return "alto"
    if probabilidade >= limite_medio:
        return "médio"
    return "baixo"


def _variavel_e_categoria(nome_coluna: str, variaveis: list[str] = VARIAVEIS) -> tuple[str, str]:
    """'baixa__tipo_APP' -> ('tipo', 'APP'); 'alta__servico_cancelado' -> ('servico', 'cancelado').

    Coluna numérica ('num__dias') ou target encoding binário ('alta__servico') volta com a categoria vazia.
    """
    sem_prefixo = nome_coluna.split("__", 1)[1]
    variavel = max((v for v in variaveis if sem_prefixo == v or sem_prefixo.startswith(v + "_")), key=len)
    return variavel, sem_prefixo[len(variavel) + 1:]


def _rotulo_categoria(variavel: str, categoria: str) -> str:
    if categoria == "infrequent_sklearn":
        return "uma categoria rara no treino"
    if variavel == "dia_semana":
        return DIAS_DA_SEMANA[int(categoria)]
    if variavel == "mes":
        return MESES[int(categoria) - 1]
    return categoria


def _pergunta(nome_coluna: str, valor: float, limiar: float) -> PassoDaArvore:
    variavel, categoria = _variavel_e_categoria(nome_coluna)
    nome = NOMES_VARIAVEIS[variavel]
    if nome_coluna.startswith("baixa__"):
        return PassoDaArvore(f"{nome[0].upper() + nome[1:]} é {_rotulo_categoria(variavel, categoria)}?",
                             "sim" if valor > limiar else "não")
    # Target encoding: a coluna guarda a fração do histórico (treino) que terminou naquela classe.
    acima = valor > limiar
    casas = 0 if round(valor * 100) != round(limiar * 100) else 1   # 4,3% contra 4,1% não pode virar "4% > 4%"
    return PassoDaArvore(
        f"No histórico, os pedidos deste {nome} terminam '{categoria}' em mais de {_pct(limiar, casas)} dos casos?",
        f"{'sim' if acima else 'não'} ({_pct(valor, casas)})")


def _pct(fracao: float, casas: int) -> str:
    return f"{fracao * 100:.{casas}f}%".replace(".", ",")


def nos_na_arvore(modelo_arvore, linha: pd.DataFrame, variaveis: list[str] = VARIAVEIS) -> list[tuple[str, float, float]]:
    """Os nós que a árvore percorreu para esta linha, da raiz até antes da folha: (coluna, valor da linha, corte)."""
    preparo = modelo_arvore.named_steps["preparo"]
    arvore = modelo_arvore.named_steps["modelo"]
    x = np.asarray(preparo.transform(linha[variaveis]), dtype=float)
    nomes = preparo.get_feature_names_out()
    estrutura = arvore.tree_
    return [(str(nomes[estrutura.feature[no]]), float(x[0, estrutura.feature[no]]), float(estrutura.threshold[no]))
            for no in arvore.decision_path(x).indices[:-1]]   # o último nó é a folha, onde a decisão já foi tomada


def caminho_na_arvore(modelo_arvore, linha: pd.DataFrame, variaveis: list[str] = VARIAVEIS,
                      pergunta=None) -> list[PassoDaArvore]:
    """Perguntas que a árvore de decisão fez para esta linha, da raiz até a folha (auditoria da decisão).

    `variaveis` e `pergunta` trocam as do desfecho pelas de outro modelo (o de reincidência usa as suas).
    """
    pergunta = pergunta or _pergunta
    return [pergunta(coluna, valor, corte) for coluna, valor, corte in nos_na_arvore(modelo_arvore, linha, variaveis)]


def importancia_por_variavel(modelo, variaveis: list[str] = VARIAVEIS) -> pd.Series:
    """Soma a importância das colunas geradas pelo encoding de volta na variável original, em %."""
    nomes = modelo.named_steps["preparo"].get_feature_names_out()
    importancias = modelo.named_steps["modelo"].feature_importances_
    origem = [_variavel_e_categoria(n, variaveis)[0] for n in nomes]
    return (pd.Series(importancias, index=origem).groupby(level=0).sum() * 100).sort_values(ascending=False)
