"""Teste de fumaça: todas as páginas abrem sem erro com combinações de filtro, inclusive as de borda."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PAGINAS = ["views/inicio.py", "views/war_room.py", "views/retorno.py", "views/reincidencia.py", "views/prazos.py",
           "views/territorio.py", "views/prioridade.py", "views/sobre.py", "views/validacao.py"]
FILTROS = [
    {},                                                        # padrão: 2021–2025, cidade inteira
    {"f_bairros": ["GUABIRABA"]},                              # um bairro só
    {"f_bairros": ["RECIFE"]},                                 # bairro com menos de 1.000 moradores (fora do AHP)
    {"f_rpas": ["1"], "f_categorias": ["PAVIMENTACAO"]},       # RPA + categoria
    {"f_categorias": ["COLETA SELETIVA"]},                     # categoria sem indicações da Câmara
    {"f_anos": (2012, 2012)},                                  # ano em que metade das fontes não existe
    {"f_anos": (2026, 2026)},                                  # ano parcial, sem Defesa Civil
]


@pytest.mark.parametrize("pagina", PAGINAS)
@pytest.mark.parametrize("filtros", FILTROS, ids=lambda f: ",".join(f) or "padrao")
def test_pagina_abre_sem_erro(pagina, filtros):
    at = AppTest.from_file(APP, default_timeout=120)
    for chave, valor in filtros.items():
        at.session_state[chave] = valor
    at.switch_page(pagina).run()
    assert not at.exception, [e.value for e in at.exception]


def test_painel_geral_simula_sorteia_e_volta_para_hoje_sem_erro():
    at = AppTest.from_file(APP, default_timeout=120)
    at.switch_page("views/war_room.py").run()
    assert at.session_state["wr_modo"] == "hoje"
    for rotulo, modo in [("Simular um mês", "simulacao"), ("Parar e voltar para hoje", "hoje"),
                         ("Dia aleatório", "dia"), ("Voltar para hoje", "hoje")]:
        next(b for b in at.button if b.label.startswith(rotulo) or b.label.endswith(rotulo)).click().run()
        assert not at.exception, [e.value for e in at.exception]
        assert at.session_state["wr_modo"] == modo


def test_classificador_simula_sorteia_e_audita_sem_erro():
    # Os filtros não se aplicam a esta página (base da LAI, cidade inteira): basta abrir uma vez e usar.
    at = AppTest.from_file(APP, default_timeout=180)
    at.switch_page("views/classificador.py").run()
    assert not at.exception, [e.value for e in at.exception]
    at.selectbox(key="clf_demandante").set_value("CAMARA DE VEREADORES")
    at.selectbox(key="clf_tipo").set_value("EXTERNA")
    next(b for b in at.button if b.label == "Classificar").click().run()
    assert not at.exception, [e.value for e in at.exception]
    textos = " ".join(m.value for m in at.markdown)
    assert "Folha:" in textos and "→" in textos            # a auditoria da árvore aparece
    at.button(key="clf_sortear").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["clf_semente"] == 1


def test_reincidencia_simula_e_audita_sem_erro():
    # Base aberta do 156, cidade inteira: os filtros também não se aplicam aqui.
    at = AppTest.from_file(APP, default_timeout=180)
    at.switch_page("views/reincidencia_classificador.py").run()
    assert not at.exception, [e.value for e in at.exception]
    for antes, esperado in [(0, "não houve pedido anterior"), (6, "Já houve mais de")]:
        at.number_input(key="reinc_antes").set_value(antes)
        next(b for b in at.button if b.label == "Classificar").click().run()
        assert not at.exception, [e.value for e in at.exception]
        textos = " ".join(m.value for m in at.markdown)
        assert "Folha:" in textos and "Risco de voltar" in textos
    assert "Risco de voltar: **alto**" in textos            # com 6 pedidos anteriores, o risco é alto
    at.button(key="reinc_sortear").click().run()            # sorteia outros quatro perfis reais
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["reinc_semente"] == 1
    assert sum("**Perfil " in m.value for m in at.markdown) == 4


def test_paginas_nao_usam_correlacao_que_depende_do_scipy():
    # O Streamlit Cloud instala só o requirements.txt, sem scipy; corr(method="spearman") quebrava a página online.
    from pathlib import Path
    for arquivo in list(Path("views").glob("*.py")) + list(Path("src").glob("*.py")):
        assert 'method="spearman"' not in arquivo.read_text(encoding="utf-8"), arquivo
