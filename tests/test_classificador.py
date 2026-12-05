import numpy as np
import pandas as pd
import pytest

from pipeline import classificador as pc
from src import classificador as sc


def _demandas(linhas):
    cols = ["Solic", "Data Cadastro", "Codigo Serviço", "Serviço", "Grupo Servico", "Empresas", "Bairro", "RPA", "Tipo",
            "Demandante", "Situação"]
    return pd.DataFrame(linhas, columns=cols)


def _movs(linhas):
    return pd.DataFrame(linhas, columns=["Solic", "Serviço", "Situação", "Data Mov"])


def _base_simples():
    demandas = _demandas([
        ("1", "01/03/2022", "10", "LUMINARIAS", "ILUMINACAO", "EIP", "Varzea", "4", "APP", "", "ATENDIDA"),
        ("2", "01/03/2022", "10", "LUMINARIAS", "ILUMINACAO", "", "Varzea", "4", "EXTERNA", "CAMARA DE VEREADORES",
         "CADASTRADA"),
        ("3", "01/03/2022", "10", "LUMINARIAS", "ILUMINACAO", "", "Varzea", "4", "APP", "", "CANCELADA"),
        ("4", "20/12/2025", "10", "LUMINARIAS", "ILUMINACAO", "", "Varzea", "4", "APP", "", "CADASTRADA"),
        ("5", "01/03/2019", "10", "LUMINARIAS", "ILUMINACAO", "", "Varzea", "4", "APP", "", "ATENDIDA"),
    ])
    movs = _movs([("1.0", "LUMINARIAS", "CADASTRADA", "01/03/2022"), ("1.0", "LUMINARIAS", "ATENDIDA", "05/03/2022"),
                  ("1.0", "LUMINARIAS", "ATENDIDA", "09/03/2022")])
    return pc.montar_base(demandas, movs)


def test_base_usa_o_primeiro_atendimento_e_fica_so_com_2021_a_2025():
    b = _base_simples().set_index("solic")
    assert "5" not in b.index                        # 2019 fica fora da janela
    assert b.loc["1", "dias_ate_atender"] == 4       # primeira vez que ficou ATENDIDA, não a última
    assert b.loc["2", "demandante"] == "CAMARA DE VEREADORES" and b.loc["1", "demandante"] == "NAO INFORMADO"
    assert b.loc["4", "idade_na_referencia"] == 11   # 20/12 a 31/12/2025


def test_empresa_executora_nao_entra_como_variavel():
    # É atribuída depois do cadastro e entrega o resultado: seria vazamento.
    assert not {"empresa", "Empresas", "situacao", "dias_ate_atender"} & set(sc.VARIAVEIS)


def test_rotulo_no_prazo_atrasado_cancelado_e_aberto_dentro_do_prazo_sem_rotulo():
    b = _base_simples()
    prazos = pd.DataFrame({"servico": ["10"], "p90": [10.0]})
    r = pc.rotular(b, prazos).set_axis(b["solic"])
    assert r["1"] == sc.NO_PRAZO          # atendido em 4 dias, p90 de 10
    assert r["2"] == sc.ATRASADO          # aberto há mais de 3 anos
    assert r["3"] == sc.CANCELADO
    assert r["4"] == sc.ATRASADO          # aberto há 11 dias com p90 de 10: já passou do prazo
    prazos_longos = pd.DataFrame({"servico": ["10"], "p90": [30.0]})
    assert pd.isna(pc.rotular(b, prazos_longos).set_axis(b["solic"])["4"])  # dentro do prazo: não se sabe ainda


def test_atendido_depois_do_p90_e_atrasado():
    b = _base_simples()
    r = pc.rotular(b, pd.DataFrame({"servico": ["10"], "p90": [3.0]})).set_axis(b["solic"])
    assert r["1"] == sc.ATRASADO


def test_prazo_tipico_de_servico_pequeno_herda_o_do_grupo():
    linhas = [{"servico": "A", "servico_nome": "a", "grupo": "G", "situacao": "ATENDIDA", "dias_ate_atender": d}
              for d in range(1, 41)]                                         # 40 atendidos: usa o próprio p90
    linhas += [{"servico": "B", "servico_nome": "b", "grupo": "G", "situacao": "ATENDIDA", "dias_ate_atender": 100}]
    t = pc.prazos_tipicos(pd.DataFrame(linhas)).set_index("servico")
    assert t.loc["A", "origem_p90"] == "serviço" and t.loc["A", "p90"] == pytest.approx(36.1)
    assert t.loc["B", "origem_p90"] == "grupo"


@pytest.mark.parametrize("p, faixa", [(0.05, "baixo"), (0.30, "médio"), (0.60, "alto"), (0.40, "alto")])
def test_faixa_de_risco(p, faixa):
    assert sc.faixa_de_risco(p, limite_medio=0.2, limite_alto=0.4) == faixa


def _dados_sinteticos(n=600, semente=0):
    rng = np.random.default_rng(semente)
    df = pd.DataFrame({
        "tipo": rng.choice(["APP", "EXTERNA", "INTERNA"], n),
        "demandante": rng.choice(["NAO INFORMADO", "CAMARA DE VEREADORES"], n),
        "rpa": rng.choice(list("123456"), n), "grupo": rng.choice(["DRENAGEM", "ILUMINACAO"], n),
        "mes": rng.choice([str(m) for m in range(1, 13)], n), "dia_semana": rng.choice(list("0123456"), n),
        "servico": rng.choice([str(s) for s in range(20)], n), "bairro": rng.choice([f"B{b}" for b in range(15)], n),
    })
    y = np.where(df["demandante"] == "CAMARA DE VEREADORES", sc.ATRASADO,
                 np.where(df["tipo"] == "APP", sc.CANCELADO, sc.NO_PRAZO))
    return df, pd.Series(y)


def test_auditoria_da_arvore_traduz_as_perguntas_e_a_importancia_soma_100():
    x, y = _dados_sinteticos()
    arvore = pc.criar_arvore()
    arvore.named_steps["modelo"].set_params(min_samples_leaf=5)
    arvore.fit(x, y)
    passos = sc.caminho_na_arvore(arvore, x.iloc[[0]])
    assert passos and all(p.resposta.split()[0] in {"sim", "não"} for p in passos)
    assert any(p.pergunta.startswith(("Quem pediu é", "Tipo de entrada é")) for p in passos)
    imp = sc.importancia_por_variavel(arvore)
    assert imp.sum() == pytest.approx(100) and set(imp.index) <= set(sc.VARIAVEIS)
    assert imp.index[0] in {"demandante", "tipo"}


def test_floresta_preve_as_tres_classes_com_probabilidades():
    x, y = _dados_sinteticos()
    floresta = pc.criar_floresta()
    floresta.named_steps["modelo"].set_params(n_estimators=10, min_samples_leaf=5)
    floresta.fit(x, y)
    proba = floresta.predict_proba(x.iloc[:5])
    assert set(floresta.classes_) == set(sc.CLASSES) and np.allclose(proba.sum(axis=1), 1)


def test_perguntas_da_auditoria_em_portugues_claro():
    assert sc._pergunta("baixa__mes_5", 1.0, 0.5) == sc.PassoDaArvore("Mês do cadastro é maio?", "sim")
    assert sc._pergunta("baixa__dia_semana_0", 0.0, 0.5) == sc.PassoDaArvore("Dia da semana do cadastro é segunda?", "não")
    assert sc._pergunta("baixa__demandante_infrequent_sklearn", 1.0, 0.5).pergunta == "Quem pediu é uma categoria rara no treino?"
    te = sc._pergunta("alta__servico_cancelado", 0.31, 0.2)
    assert te.pergunta == "No histórico, os pedidos deste serviço terminam 'cancelado' em mais de 20% dos casos?"
    assert te.resposta == "sim (31%)"
    perto = sc._pergunta("alta__servico_cancelado", 0.043, 0.041)
    assert perto.pergunta.endswith("em mais de 4,1% dos casos?") and perto.resposta == "sim (4,3%)"


def test_vinculo_com_a_lai_so_publica_totais():
    # o vínculo pedido a pedido é privado (data/raw, fora do Git); publicado, só células com 10 pedidos ou mais
    import json
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    pasta = raiz / "data" / "clean" / "vinculo_lai"
    assert {p.name for p in pasta.iterdir()} == {"resumo.json", "desfecho_na_fila.csv", "situacao_congelada.csv"}
    for nome in ["desfecho_na_fila.csv", "situacao_congelada.csv"]:
        t = pd.read_csv(pasta / nome)
        assert (t["pedidos"] >= 10).all()
        assert not {"id", "solic", "id_local"} & set(t.columns)
    assert "data/raw/*" in (raiz / ".gitignore").read_text()
    resumo = json.loads((pasta / "resumo.json").read_text(encoding="utf-8"))
    validacao = {v["etapa"]: v["data_bate"] for v in resumo["validacao"]}
    assert validacao["célula única"] > 0.95 and validacao["acaso (pares embaralhados)"] < 0.05
