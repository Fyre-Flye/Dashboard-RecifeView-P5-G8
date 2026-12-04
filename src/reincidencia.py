"""Partes do classificador de reincidência usadas tanto pelo pipeline quanto pela página do painel.

O classificador responde à pergunta do desafio da Prefeitura: **este problema vai voltar ao mesmo lugar?** Com o que
se sabe no cadastro de um pedido do 156 (serviço, bairro, data e o histórico do endereço), ele estima a chance de
aparecer outro pedido do mesmo serviço no mesmo endereço entre 30 dias e um ano depois.

Roda só com a base aberta do 156 (o dataset do grupo); não depende dos dados da LAI.
Este módulo não importa o Streamlit, para o pipeline poder usá-lo.
"""

import math

from src.classificador import PassoDaArvore, _pct, _rotulo_categoria, _variavel_e_categoria

VOLTA = "volta"
NAO_VOLTA = "não volta"
CLASSES = (NAO_VOLTA, VOLTA)

# Janela do rótulo: antes de 30 dias é duplicidade ou o mesmo problema ainda aberto (N3); depois de um ano, já é
# outra história. Os mesmos 30 dias que a página de Reincidência usa para separar reincidência de duplicidade.
JANELA_DIAS = (30, 365)

VARIAVEIS_BAIXA = ["categoria", "rpa", "mes", "dia_semana"]
VARIAVEIS_ALTA = ["servico", "bairro"]
VARIAVEIS_NUMERICAS = ["pedidos_antes_servico", "dias_desde_anterior", "pedidos_antes_endereco"]
VARIAVEIS = VARIAVEIS_BAIXA + VARIAVEIS_ALTA + VARIAVEIS_NUMERICAS

NOMES_VARIAVEIS = {
    "categoria": "categoria",
    "rpa": "RPA",
    "mes": "mês do cadastro",
    "dia_semana": "dia da semana do cadastro",
    "servico": "serviço",
    "bairro": "bairro",
    "pedidos_antes_servico": "pedidos anteriores do mesmo serviço no endereço",
    "dias_desde_anterior": "dias desde o pedido anterior do mesmo serviço no endereço",
    "pedidos_antes_endereco": "pedidos anteriores no endereço (qualquer serviço)",
}

# Rótulos curtos para gráficos e tabelas.
NOMES_CURTOS = {
    "categoria": "Categoria",
    "rpa": "RPA",
    "mes": "Mês",
    "dia_semana": "Dia da semana",
    "servico": "Serviço",
    "bairro": "Bairro",
    "pedidos_antes_servico": "Pedidos anteriores (mesmo serviço)",
    "dias_desde_anterior": "Dias desde o pedido anterior",
    "pedidos_antes_endereco": "Pedidos anteriores (endereço)",
}


def _vezes(n: int) -> str:
    return "1 pedido" if n == 1 else f"{n} pedidos"


def pergunta(nome_coluna: str, valor: float, limiar: float, formatar=None) -> PassoDaArvore:
    """A pergunta que um nó da árvore de reincidência fez, em português, com a resposta para este pedido.

    `formatar` embeleza o nome de uma categoria (a página passa o mesmo formatador dos outros gráficos).
    """
    variavel, categoria = _variavel_e_categoria(nome_coluna, VARIAVEIS)
    acima = valor > limiar
    if nome_coluna.startswith("baixa__"):
        nome = NOMES_VARIAVEIS[variavel]
        rotulo = _rotulo_categoria(variavel, categoria)
        if formatar and variavel == "categoria" and categoria != "infrequent_sklearn":
            rotulo = formatar(rotulo)
        return PassoDaArvore(f"{nome[0].upper() + nome[1:]} é {rotulo}?", "sim" if acima else "não")
    if nome_coluna.startswith("alta__"):
        # Target encoding binário: a coluna guarda a fração do histórico (treino) que voltou.
        casas = 0 if round(valor * 100) != round(limiar * 100) else 1
        return PassoDaArvore(
            f"No histórico, mais de {_pct(limiar, casas)} dos pedidos deste {NOMES_VARIAVEIS[variavel]} voltaram "
            "ao mesmo endereço?", f"{'sim' if acima else 'não'} ({_pct(valor, casas)})")
    corte = math.floor(limiar)   # o corte da árvore cai entre dois inteiros (1,5 = "mais de 1")
    if variavel == "dias_desde_anterior":
        texto = (f"O pedido anterior deste serviço no endereço foi há mais de {corte} "
                 f"{'dia' if corte == 1 else 'dias'}?")
        if math.isnan(valor):
            return PassoDaArvore(texto, "não houve pedido anterior")
        return PassoDaArvore(texto, f"{'sim' if acima else 'não'} ({int(valor)} {'dia' if int(valor) == 1 else 'dias'})")
    onde = "deste serviço no endereço" if variavel == "pedidos_antes_servico" else "no endereço (qualquer serviço)"
    texto = (f"Já houve algum pedido {onde} antes deste?" if corte == 0
             else f"Já houve mais de {_vezes(corte)} {onde} antes deste?")
    return PassoDaArvore(texto, f"{'sim' if acima else 'não'} ({int(valor)})")


def faixa_de_historico(pedidos_antes: int) -> str:
    """Agrupa o número de pedidos anteriores (mesmo serviço, mesmo endereço) para a tabela da regra simples."""
    if pedidos_antes <= 0:
        return "nenhum"
    if pedidos_antes == 1:
        return "1"
    if pedidos_antes == 2:
        return "2"
    if pedidos_antes <= 4:
        return "3 a 4"
    if pedidos_antes <= 9:
        return "5 a 9"
    return "10 ou mais"


FAIXAS_DE_HISTORICO = ("nenhum", "1", "2", "3 a 4", "5 a 9", "10 ou mais")
