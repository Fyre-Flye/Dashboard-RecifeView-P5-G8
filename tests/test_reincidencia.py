"""Classificador de reincidência: rótulo, histórico do endereço e as perguntas da auditoria."""

import math

import numpy as np
import pandas as pd
import pytest

from pipeline.reincidencia import montar_base, regra_simples
from src.reincidencia import NAO_VOLTA, VOLTA, faixa_de_historico, pergunta

INICIO = pd.Timestamp("2020-01-01")


def _pedidos(linhas: list[tuple[str, str, int]]) -> pd.DataFrame:
    """(endereço, serviço, dias depois de INICIO) -> o formato que o pipeline lê do dataset."""
    return pd.DataFrame([{"id_local": local, "servico": servico, "data_abertura": INICIO + pd.Timedelta(days=d),
                          "categoria": "ILUMINACAO PUBLICA", "rpa": "6", "bairro_oficial": "BOA VIAGEM",
                          "situacao": "ATENDIDA", "arquivo_origem": "156_2020", "ano": "2020"}
                         for local, servico, d in linhas])


@pytest.fixture
def base():
    linhas = [("A", "LAMPADA", 0), ("A", "LAMPADA", 10), ("A", "LAMPADA", 10), ("A", "LAMPADA", 100),
              ("A", "LAMPADA", 500), ("A", "PODA", 50), ("B", "LAMPADA", 20), ("C", "PODA", 1200)]
    return montar_base(_pedidos(linhas)).sort_values(["id_local", "servico", "data_abertura"]).reset_index(drop=True)


def test_historico_conta_so_dias_anteriores(base):
    a = base[(base.id_local == "A") & (base.servico == "LAMPADA")]
    # os dois pedidos do dia 10 são o mesmo dia: os dois têm 1 pedido antes (o do dia 0), não 1 e 2
    assert a["pedidos_antes_servico"].tolist() == [0, 1, 1, 3, 4]
    assert math.isnan(a["dias_desde_anterior"].iat[0])
    assert a["dias_desde_anterior"].tolist()[1:] == [10, 10, 90, 400]
    # o histórico do endereço conta qualquer serviço (a poda do dia 50 entra antes do pedido do dia 100)
    assert a["pedidos_antes_endereco"].tolist() == [0, 1, 1, 4, 5]


def test_rotulo_janela_de_30_a_365_dias(base):
    a = base[(base.id_local == "A") & (base.servico == "LAMPADA")]["reincidencia"].tolist()
    # dia 0: o pedido do dia 10 é duplicidade (antes de 30 dias), mas o do dia 100 conta -> volta
    # dia 10: o do dia 100 está a 90 dias -> volta; dia 100: o próximo está a 400 dias -> não volta
    assert a[:4] == [VOLTA, VOLTA, VOLTA, NAO_VOLTA]
    # dia 500: a base termina no dia 1200, há um ano de acompanhamento e ninguém voltou
    assert a[4] == NAO_VOLTA
    b = base[base.id_local == "B"]["reincidencia"].iat[0]
    assert b == NAO_VOLTA                     # outro endereço com o mesmo serviço não conta


def test_sem_um_ano_de_acompanhamento_fica_sem_rotulo(base):
    c = base[base.id_local == "C"]
    assert c["reincidencia"].isna().all()     # é o último dia da base


def test_chave_usa_o_nome_do_servico_nao_o_codigo():
    # a base aberta trocou os códigos em 2024; o pipeline nem lê o código, só o nome
    pedidos = _pedidos([("A", "MANUTENCAO EM LAMPADA APAGADA", 0), ("A", "MANUTENCAO EM LAMPADA APAGADA", 60),
                        ("Z", "PODA", 900)])
    pedidos["servico_codigo"] = ["25", "55", "20"]
    b = montar_base(pedidos)
    assert b.loc[b.id_local == "A", "reincidencia"].iat[0] == VOLTA


def test_regra_simples_marca_quem_ja_teve_pedido():
    x = pd.DataFrame({"pedidos_antes_servico": [0, 0, 2, 5]})
    y = pd.Series([NAO_VOLTA, VOLTA, VOLTA, NAO_VOLTA])
    r = regra_simples("teste", x, y).set_index("classe")
    assert r.loc[VOLTA, "recall"] == 0.5 and r.loc[VOLTA, "precisao"] == 0.5
    assert r["acuracia_teste"].iat[0] == 0.5


def test_perguntas_da_auditoria_em_portugues():
    assert pergunta("num__pedidos_antes_servico", 0, 0.5).pergunta == (
        "Já houve algum pedido deste serviço no endereço antes deste?")
    p = pergunta("num__pedidos_antes_endereco", 3, 2.5)
    assert p.pergunta == "Já houve mais de 2 pedidos no endereço (qualquer serviço) antes deste?" and p.resposta == "sim (3)"
    assert pergunta("num__dias_desde_anterior", 1, 1.5).pergunta.endswith("há mais de 1 dia?")
    assert pergunta("num__dias_desde_anterior", np.nan, 200.5).resposta == "não houve pedido anterior"
    alta = pergunta("alta__bairro", 0.343, 0.30)
    assert alta.pergunta == "No histórico, mais de 30% dos pedidos deste bairro voltaram ao mesmo endereço?"
    assert alta.resposta == "sim (34%)"
    assert pergunta("baixa__categoria_DRENAGEM", 0, 0.5, formatar=str.title).pergunta == "Categoria é Drenagem?"


def test_faixa_de_historico():
    assert [faixa_de_historico(n) for n in (0, 1, 2, 4, 9, 30)] == ["nenhum", "1", "2", "3 a 4", "5 a 9", "10 ou mais"]


def test_perfis_publicados_juntam_pedidos_de_varios_enderecos():
    # o arquivo publicado não pode ter pedido individual nem endereço: só perfis com 10 pedidos ou mais
    from pathlib import Path
    perfis = pd.read_parquet(Path(__file__).resolve().parents[1] / "data" / "clean" / "reincidencia" / "perfis_teste.parquet")
    assert (perfis["n"] >= 10).all()
    assert not {"id_local", "enderecos", "chave", "data_abertura"} & set(perfis.columns)
    assert set(perfis["mais_comum"]) == {VOLTA, NAO_VOLTA}
