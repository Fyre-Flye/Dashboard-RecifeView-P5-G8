"""Protótipo de triagem pelo texto da SEDEC: a regra de referência e o que pode ser publicado."""

from pathlib import Path

import pandas as pd

from pipeline.triagem_texto import CLASSES, GRUPOS, normalizar, regra_palavras_chave

SAIDA = Path(__file__).resolve().parents[1] / "data" / "clean" / "triagem_texto"


def test_normalizar_tira_acento_e_caixa():
    assert normalizar("Árvore CAÍDA na Encosta") == "arvore caida na encosta"


def test_regra_vale_a_primeira_palavra_da_lista():
    textos = pd.Series(["Árvore caiu na barreira", "casa com rachadura", "muro da casa caindo", "sem pista"])
    previsto = regra_palavras_chave(textos, "deslizamento de barreira").tolist()
    assert previsto == ["árvore em risco ou tombada", "imóvel com dano ou risco", "muro com dano",
                        "deslizamento de barreira"]


def test_grupos_cobrem_as_seis_classes():
    assert set(GRUPOS.values()) == set(CLASSES) and len(CLASSES) == 6


def test_so_metricas_saem_do_pipeline():
    # nem modelo nem vocabulário: o vocabulário sai do texto dos cidadãos, que nunca é publicado
    assert {p.suffix for p in SAIDA.iterdir()} <= {".csv", ".json"}
    for arquivo in SAIDA.glob("*.csv"):
        assert not {"texto", "termo", "palavra", "vocabulario"} & set(pd.read_csv(arquivo).columns)
