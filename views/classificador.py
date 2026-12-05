import json
from datetime import date
from pathlib import Path

import altair as alt
import joblib
import pandas as pd
import streamlit as st

from src import metricas
from src.classificador import (ATRASADO, CANCELADO, CLASSES, DIAS_DA_SEMANA, MESES, NO_PRAZO, NOMES_VARIAVEIS,
                               VARIAVEIS, caminho_na_arvore, faixa_de_risco)
from src.componentes import kpi, leitura, regua
from src.config import AZUL, AZUL25, AZUL70, CINZA, CLARO, DESTAQUE, NAVY, TEXTO, TEXTO_TEMA, eixo_numero

PASTA = Path(__file__).resolve().parents[1] / "data" / "clean" / "classificador"
COR_MODELO = {"Random forest": AZUL, "Árvore de decisão": CINZA}
COR_CLASSE = {NO_PRAZO: AZUL, ATRASADO: DESTAQUE, CANCELADO: NAVY}
PLURAL = {NO_PRAZO: "no prazo", ATRASADO: "atrasados ou parados", CANCELADO: "cancelados"}
DESCRICAO_CLASSE = {NO_PRAZO: "atendido dentro do prazo típico do serviço",
                    ATRASADO: "atendido depois do prazo típico, ou ainda aberto depois dele",
                    CANCELADO: "cancelado pela Emlurb"}


@st.cache_data
def _csv(nome: str) -> pd.DataFrame:
    return pd.read_csv(PASTA / f"{nome}.csv", dtype={"servico": str})


@st.cache_data
def _resumo() -> dict:
    return json.loads((PASTA / "resumo.json").read_text(encoding="utf-8"))


@st.cache_data
def _perfis() -> pd.DataFrame:
    return pd.read_parquet(PASTA / "perfis_teste.parquet")


@st.cache_resource
def _modelos():
    return joblib.load(PASTA / "arvore.joblib"), joblib.load(PASTA / "floresta.joblib")


def pct(x: float, casas: int = 0) -> str:
    return metricas.porcentagem(x * 100, casas)


resumo, metr, matriz, curvas, imp, faixas = (_resumo(), _csv("metricas"), _csv("matriz_confusao"), _csv("curvas"),
                                             _csv("importancia"), _csv("faixas_de_risco"))
arvore, floresta = _modelos()
dist = pd.DataFrame(resumo["distribuicao"])

tab_desfecho = metr[metr.analise == "desfecho"]
rf_cl = tab_desfecho[tab_desfecho.modelo == "Random forest"].set_index("classe")
dt_cl = tab_desfecho[tab_desfecho.modelo == "Árvore de decisão"].set_index("classe")
ref = tab_desfecho[tab_desfecho.modelo.str.startswith("Sempre")].iloc[0]
rf = rf_cl.loc["média macro"]
fa = faixas.set_index(["classe", "faixa"])

st.title("Classificador de Desfecho")
with st.container(border=True):
    st.markdown(f"**Só com o que se sabe no cadastro, a random forest encontra {pct(rf_cl.loc[CANCELADO, 'recall'])} "
                f"dos pedidos que vão ser cancelados.** Dos pedidos de 2025 que ela pôs na faixa alta de cancelamento, "
                f"{pct(fa.loc[(CANCELADO, 'alto'), 'taxa_real'])} foram cancelados de fato, contra "
                f"{pct(fa.loc[(CANCELADO, 'baixo'), 'taxa_real'])} na faixa baixa. Serve para a triagem saber onde "
                "olhar primeiro, não para decidir sozinha.")
st.markdown(
    "Com o que se sabe **no momento do cadastro** de um pedido do 156, dá para prever como ele vai terminar? "
    "O modelo responde com três desfechos: **no prazo**, **atrasado ou parado** e **cancelado**. Os rótulos vêm do "
    "próprio sistema da Emlurb, nos dados que o grupo obteve pela **Lei de Acesso à Informação** (resposta da Emprel "
    "em 13/11/2026), e não da nota do AHP: usar a nota como rótulo seria circular, porque o modelo só reaprenderia a "
    "fórmula do grupo. É o bônus de modelagem preditiva do projeto (caminho de classificação).")

c1, c2, c3, c4 = st.columns(4)
kpi(c1, "Cancelados encontrados", pct(rf_cl.loc[CANCELADO, "recall"]),
    f"árvore de decisão: {pct(dt_cl.loc[CANCELADO, 'recall'])}",
    "Recall em 2025: dos pedidos que terminaram cancelados, quantos a random forest marcou como cancelado.")
kpi(c2, "Atrasados encontrados", pct(rf_cl.loc[ATRASADO, "recall"]),
    f"árvore de decisão: {pct(dt_cl.loc[ATRASADO, 'recall'])}",
    "Recall em 2025: dos pedidos que terminaram atrasados ou parados, quantos a random forest encontrou.")
kpi(c3, "F1 médio dos desfechos", metricas.numero(rf.f1, 2),
    f"árvore {metricas.numero(dt_cl.loc['média macro', 'f1'], 2)} · sempre 'no prazo' {metricas.numero(ref.f1, 2)}",
    "Equilíbrio entre precisão e recall, na média dos três desfechos. Não se deixa enganar pela classe comum.")
kpi(c4, "Teste", metricas.numero(resumo["teste"]), f"pedidos de 2025 · treino: {metricas.numero(resumo['treino'])} (2021–2024)",
    "Treino no passado, teste no futuro (Aula 26): é assim que o modelo seria usado.")

aba_res, aba_curvas, aba_faixas, aba_sim, aba_bin, aba_vinculo, aba_metodo = st.tabs(
    ["Resultado", "Curvas e Variáveis", "Faixas de Risco", "Simulador e Auditoria", "Vai Atrasar?", "Na Base Aberta",
     "Como Foi Feito"])

# --- Resultado ----------------------------------------------------------------------------------------------
with aba_res:
    st.subheader("Quanto o Modelo Acerta em 2025",
                 help="Matriz de confusão no teste: cada linha é o desfecho real, cada coluna o previsto.")
    m = matriz[matriz.analise == "desfecho"].copy()
    m["pct_linha"] = m["n"] / m.groupby(["modelo", "real"])["n"].transform("sum")
    m["rotulo"] = m.apply(lambda r: f"{pct(r.pct_linha)} ({metricas.numero(r.n)})", axis=1)
    ordem = list(CLASSES)
    for coluna, nome in zip(st.columns(2), ["Árvore de decisão", "Random forest"]):
        d = m[m.modelo == nome]
        base = alt.Chart(d, title=nome).encode(
            x=alt.X("previsto:N", sort=ordem, title="desfecho previsto",
                    axis=alt.Axis(labelAngle=0, labelExpr="datum.label == 'atrasado ou parado' ? ['atrasado', 'ou parado'] : datum.label", labelOverlap=False)),
            y=alt.Y("real:N", sort=ordem, title="desfecho real", axis=alt.Axis(labelLimit=160)))
        celulas = base.mark_rect().encode(
            color=alt.Color("pct_linha:Q", scale=alt.Scale(domain=[0, 1], range=[CLARO, AZUL]), legend=None),
            tooltip=[alt.Tooltip("real:N", title="Real"), alt.Tooltip("previsto:N", title="Previsto"),
                     alt.Tooltip("rotulo:N", title="% da linha (pedidos)")])
        texto = base.mark_text(fontSize=13).encode(
            text="rotulo:N", color=alt.condition("datum.pct_linha > 0.5", alt.value("white"), alt.value(TEXTO)))
        coluna.altair_chart((celulas + texto).properties(height=280), width="stretch")
    leitura("Leia por linha: dos pedidos que de fato terminaram cancelados em 2025 (última linha), que fração cada "
            "modelo previu como cancelado (a diagonal, os acertos). A cor mostra a fração dentro da linha.")

    tab = tab_desfecho
    g1, g2 = st.container(), st.container()
    with g1:
        st.subheader("Por Modelo", help="Aula 26: acurácia, F1 e AUC na média dos três desfechos.")
        geral = tab[tab.classe == "média macro"]
        st.dataframe(pd.DataFrame({
            "Modelo": geral["modelo"], "Acurácia (teste)": geral["acuracia_teste"].map(pct),
            "F1 médio": geral["f1"].map(lambda v: metricas.numero(v, 2)),
            "AUC média": geral["auc_roc"].map(lambda v: metricas.numero(v, 2)),
            "Acurácia (treino)": geral["acuracia_treino"].map(pct)}), hide_index=True, width="stretch",
            column_config={"Acurácia (treino)": st.column_config.Column(
                help="Treino muito acima do teste seria sobreajuste (overfitting).")})
    with g2:
        st.subheader("Por Desfecho", help="Aula 26: precisão, recall, F1 e área sob a curva precisão × recall.")
        por = tab[tab.classe != "média macro"]
        st.dataframe(pd.DataFrame({
            "Modelo": por["modelo"], "Desfecho": por["classe"], "Precisão": por["precisao"].map(pct),
            "Recall": por["recall"].map(pct), "F1": por["f1"].map(lambda v: metricas.numero(v, 2)),
            "Área PR": por["area_pr"].map(lambda v: metricas.numero(v, 2)),
            "Frequência real": por["prevalencia"].map(pct)}), hide_index=True, width="stretch", column_config={
            "Precisão": st.column_config.Column(help="Dos pedidos que o modelo marcou com este desfecho, quantos de fato terminaram assim."),
            "Recall": st.column_config.Column(help="Dos pedidos que de fato terminaram assim, quantos o modelo encontrou."),
            "Área PR": st.column_config.Column(help="Área sob a curva precisão × recall. Compare com a frequência real: é o que um sorteio teria."),
        })
    leitura(f"Chutar sempre 'no prazo' acerta {pct(ref.acuracia_teste)} dos pedidos de 2025, mas nunca encontra um "
            f"atrasado ou um cancelado (F1 macro {metricas.numero(ref.f1, 2)}). A random forest acerta menos no total "
            f"({pct(rf.acuracia_teste)}) porque foi treinada para dar peso igual aos três desfechos: ela encontra "
            f"{pct(rf_cl.loc[CANCELADO, 'recall'])} dos cancelados e {pct(rf_cl.loc[ATRASADO, 'recall'])} dos "
            f"atrasados. Para triagem, é isso que importa: a área PR dos cancelados "
            f"({metricas.numero(rf_cl.loc[CANCELADO, 'area_pr'], 2)}) é "
            f"{metricas.numero(rf_cl.loc[CANCELADO, 'area_pr'] / rf_cl.loc[CANCELADO, 'prevalencia'], 1)} vezes a de um "
            "sorteio. O modelo serve para apontar onde olhar, não para decidir sozinho.")

# --- Curvas e variáveis ---------------------------------------------------------------------------------------
with aba_curvas:
    classe = st.segmented_control("Desfecho", list(CLASSES), default=CANCELADO, key="clf_classe_curva") or CANCELADO
    c = curvas[(curvas.analise == "desfecho") & (curvas.classe == classe)]
    cr, cp = st.columns(2)
    with cr:
        st.subheader("Curva ROC", help="Taxa de acerto nos casos reais × taxa de alarme falso, para cada corte.")
        roc = alt.Chart(c[c.curva == "roc"]).mark_line(strokeWidth=2.5).encode(
            x=alt.X("x:Q", title="alarmes falsos (FPR)", scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("y:Q", title="casos encontrados (recall)", scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())),
                            legend=alt.Legend(orient="bottom", title=None)))
        diag = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 4], color=CINZA).encode(x="x", y="y")
        st.altair_chart((roc + diag).properties(height=320), width="stretch")
    with cp:
        st.subheader("Curva Precisão × Recall", help="Quanto se acerta ao marcar (precisão) para cada fração encontrada (recall).")
        prev = metr[(metr.analise == "desfecho") & (metr.classe == classe)]["prevalencia"].dropna().iloc[0]
        pr = alt.Chart(c[c.curva == "pr"]).mark_line(strokeWidth=2.5).encode(
            x=alt.X("x:Q", title="casos encontrados (recall)", scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("y:Q", title="acerto ao marcar (precisão)", scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())),
                            legend=alt.Legend(orient="bottom", title=None)))
        sorteio = alt.Chart(pd.DataFrame({"y": [prev]})).mark_rule(strokeDash=[4, 4], color=CINZA).encode(y="y:Q")
        st.altair_chart((pr + sorteio).properties(height=320), width="stretch")
    leitura(f"A linha tracejada é o sorteio. Na curva PR, o sorteio acerta {pct(prev)} (a frequência real de "
            f"'{classe}' em 2025); quanto mais a curva fica acima dela, mais o modelo ajuda.")

    st.subheader("O Que Mais Pesa na Decisão",
                 help="Importância na random forest, somada por variável original (as colunas do encoding voltam para a variável).")
    i = imp[(imp.analise == "desfecho") & (imp.modelo == "Random forest")].sort_values("importancia", ascending=False)
    i["nome"] = i["variavel"].map(NOMES_VARIAVEIS).map(lambda n: n[0].upper() + n[1:])
    i["txt"] = i["importancia"].map(lambda v: metricas.porcentagem(v, 1))
    # Ordem em lista (e não sort="-x"): a régua não tem eixo x e o Vega-Lite quebra ao ordenar por ele.
    barras = alt.Chart(i).mark_bar(color=AZUL).encode(
        x=alt.X("importancia:Q", title="importância (%)", scale=alt.Scale(domain=[0, i["importancia"].max() + 8])),
        y=alt.Y("nome:N", sort=i["nome"].tolist(), title=None, axis=alt.Axis(labelLimit=220)),
        tooltip=[alt.Tooltip("nome:N", title="Variável"), alt.Tooltip("txt:N", title="Importância")])
    st.altair_chart((barras + barras.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N")
                     + regua(barras, "y")).properties(height=alt.Step(30)), width="stretch")
    peso = i.set_index("variavel")["importancia"]
    leitura(f"O serviço pedido e o grupo dele somam {metricas.porcentagem(peso['servico'] + peso['grupo'], 0)} do peso: "
            "cada serviço tem o seu histórico de atraso e de cancelamento. Quem pediu (Câmara, cidadão, gerência "
            f"interna) e o tipo de entrada vêm em seguida, com {metricas.porcentagem(peso['demandante'] + peso['tipo'], 0)}, "
            "e essas duas variáveis só existem no sistema da Emlurb, não na base aberta do 156.")

# --- Faixas de risco ------------------------------------------------------------------------------------------
with aba_faixas:
    st.subheader("Baixo, Médio e Alto Risco",
                 help="As faixas não são rótulos de treino: são cortes na probabilidade da random forest.")
    st.markdown("Os cortes foram escolhidos **só com o treino**, nas previsões que cada árvore fez para os pedidos que "
                "ela não viu (out-of-bag): **alto** é o corte que equilibra precisão e recall (maior F1); **médio** "
                "começa no corte em que médio + alto juntos pegam 80% dos casos. Os gráficos conferem em 2025.")
    cor_faixa = {"baixo": AZUL25, "médio": AZUL70, "alto": AZUL}
    for coluna, c in zip(st.columns(2), [CANCELADO, ATRASADO]):
        f = faixas[faixas.classe == c].copy()
        f["txt"] = f["taxa_real"].map(pct)
        f["detalhe"] = f.apply(lambda r: f"{metricas.numero(r.pedidos_teste)} pedidos ({pct(r.pct_dos_pedidos)} de "
                                         f"2025); {pct(r.pct_dos_casos_reais)} de todos os {PLURAL[c]}", axis=1)
        prev = rf_cl.loc[c, "prevalencia"]
        with coluna:
            st.markdown(f"**Risco de {'cancelamento' if c == CANCELADO else 'atraso'}:** quantos terminaram {c}")
            base = alt.Chart(f).encode(
                y=alt.Y("faixa:N", sort=["alto", "médio", "baixo"], title=None),
                x=alt.X("taxa_real:Q", title=f"terminaram {c} em 2025", axis=alt.Axis(format="%"),
                        scale=alt.Scale(domain=[0, max(0.7, f["taxa_real"].max() + 0.12)])),
                tooltip=[alt.Tooltip("faixa:N", title="Faixa"), alt.Tooltip("txt:N", title=f"Terminaram {c}"),
                         alt.Tooltip("detalhe:N", title="Na faixa")])
            barras = base.mark_bar().encode(color=alt.Color("faixa:N", legend=None, scale=alt.Scale(
                domain=list(cor_faixa), range=list(cor_faixa.values()))))
            media = alt.Chart(pd.DataFrame({"x": [prev]})).mark_rule(strokeDash=[4, 4], color=CINZA).encode(x="x:Q")
            st.altair_chart((barras + base.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N")
                             + media).properties(height=alt.Step(42)), width="stretch")
            st.caption(f"Tracejado: média de 2025 ({pct(prev)}). " + " · ".join(
                f"{r.faixa}: {pct(r.pct_dos_pedidos)} dos pedidos, {pct(r.pct_dos_casos_reais)} dos {PLURAL[c]}"
                for r in f.itertuples()))
    with st.expander("Ver as faixas em tabela"):
        st.dataframe(pd.DataFrame({
            "Risco de": faixas["classe"], "Faixa": faixas["faixa"],
            "Pedidos de 2025 na faixa": faixas["pedidos_teste"].map(metricas.numero),
            "% dos pedidos": faixas["pct_dos_pedidos"].map(pct), "Terminaram assim": faixas["taxa_real"].map(pct),
            "% de todos os casos": faixas["pct_dos_casos_reais"].map(pct)}), hide_index=True, width="stretch")
    leitura(f"Exemplo: entre os pedidos de 2025 que caíram na faixa alta de cancelamento, "
            f"{pct(fa.loc[(CANCELADO, 'alto'), 'taxa_real'])} terminaram de fato cancelados, contra "
            f"{pct(fa.loc[(CANCELADO, 'baixo'), 'taxa_real'])} na faixa baixa. É essa diferença que permite à triagem "
            "olhar primeiro para os pedidos com cara de classificação errada ou de duplicidade.")
    pega = 1 - fa.loc[(ATRASADO, "baixo"), "pct_dos_casos_reais"]
    leitura(f"O corte do atraso envelheceu: no treino, médio + alto pegavam 80% dos atrasados; em 2025, pegam "
            f"{pct(pega)}. Boa parte dos atrasados de 2021 a 2024 é a fila que nunca saiu do cadastro, e os atrasos de "
            "2025 se parecem menos com ela. Na prática, os cortes têm de ser refeitos a cada ano, com os dados novos.")

# --- Simulador e auditoria ------------------------------------------------------------------------------------
opcoes = resumo["opcoes_simulador"]
servicos = pd.DataFrame(opcoes["servicos"])
bairros = pd.DataFrame(opcoes["bairros"])
limites = resumo["limites_faixas"]


def _linha(servico: str, bairro: str, tipo: str, demandante: str, dia: date) -> pd.DataFrame:
    s = servicos.set_index("servico").loc[servico]
    return pd.DataFrame([{"tipo": tipo, "demandante": demandante,
                          "rpa": bairros.set_index("bairro").loc[bairro, "rpa"], "grupo": s["grupo"],
                          "mes": str(dia.month), "dia_semana": str(dia.weekday()), "servico": servico,
                          "bairro": bairro}])[VARIAVEIS]


def _num_dia(dia: str) -> str:
    return f"num {dia}" if dia in ("sábado", "domingo") else f"numa {dia}"


def _mostrar_previsao(linha: pd.DataFrame, real: str | None = None) -> None:
    probs = pd.DataFrame({"Random forest": floresta.predict_proba(linha)[0],
                          "Árvore de decisão": arvore.predict_proba(linha)[0]}, index=floresta.classes_)
    ca, cb = st.columns([3, 2])
    with ca:
        d = probs.reset_index(names="desfecho").melt("desfecho", var_name="modelo", value_name="p")
        d["txt"] = d["p"].map(pct)
        g = alt.Chart(d).mark_bar().encode(
            x=alt.X("p:Q", title="probabilidade", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
            y=alt.Y("desfecho:N", sort=list(CLASSES), title=None, axis=alt.Axis(labelLimit=200)),
            yOffset=alt.YOffset("modelo:N", sort=list(COR_MODELO)),
            color=alt.Color("modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())),
                            legend=alt.Legend(orient="bottom", title=None)),
            tooltip=["modelo:N", "desfecho:N", alt.Tooltip("txt:N", title="Probabilidade")])
        st.altair_chart(g.properties(height=210), width="stretch")
    with cb:
        for c in [ATRASADO, CANCELADO]:
            p = probs.loc[c, "Random forest"]
            faixa = faixa_de_risco(p, limites[c]["medio"], limites[c]["alto"])
            taxa = faixas.set_index(["classe", "faixa"]).loc[(c, faixa), "taxa_real"]
            st.markdown(f"Risco de **{c}**: **{faixa}**  \n"
                        f"<span style='opacity:.8;font-size:.85rem'>em 2025, {pct(taxa)} dos pedidos nessa faixa "
                        f"terminaram {c}</span>", unsafe_allow_html=True)
        if real:
            st.markdown(real)
    alvo = "este pedido" if real is None else "os pedidos deste perfil"
    with st.expander(f"Auditoria: as perguntas que a árvore de decisão fez para {alvo}", expanded=real is None):
        passos = caminho_na_arvore(arvore, linha)
        st.markdown("\n".join(f"{i}. {p.pergunta} → **{p.resposta}**" for i, p in enumerate(passos, 1))
                    + f"\n\n**Folha:** a árvore prevê **{arvore.predict(linha)[0]}**.")


CURTO = {NO_PRAZO: "no prazo", ATRASADO: "atrasado", CANCELADO: "cancelado"}


def _cartao_do_perfil(i: int, r: pd.Series) -> None:
    """Um perfil real de 2025 num cartão: ficha, como terminou, previsão dos dois modelos com selo e a auditoria."""
    linha = r[VARIAVEIS].to_frame().T
    st.markdown(f"**Perfil {i}** · mais comum: **{r.desfecho}**")
    st.markdown(f"**{r.servico_nome.title()}**  \n{r.bairro} · RPA {r.rpa}  \nEntrada {r.tipo} · "
                f"{r.demandante.title()}  \nCadastro em {MESES[int(r.mes) - 1]}, "
                f"{_num_dia(DIAS_DA_SEMANA[int(r.dia_semana)])}")
    st.caption(f"Em 2025, {metricas.numero(r.n)} pedidos com este perfil: "
               + ", ".join(f"{pct(r[k] / r.n)} {PLURAL[k]}" for k in CLASSES) + ".")
    probs = pd.DataFrame({"Random forest": floresta.predict_proba(linha)[0],
                          "Árvore de decisão": arvore.predict_proba(linha)[0]}, index=floresta.classes_)
    d = probs.reset_index(names="desfecho").melt("desfecho", var_name="modelo", value_name="p")
    d["curto"], d["txt"] = d["desfecho"].map(CURTO), d["p"].map(pct)
    st.altair_chart(alt.Chart(d).mark_bar().encode(
        x=alt.X("p:Q", title=None, scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%", tickCount=3)),
        y=alt.Y("curto:N", sort=[CURTO[k] for k in CLASSES], title=None, axis=alt.Axis(labelOverlap=False)),
        yOffset=alt.YOffset("modelo:N", sort=list(COR_MODELO)),
        color=alt.Color("modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())),
                        legend=None),
        tooltip=[alt.Tooltip("modelo:N", title="Modelo"), alt.Tooltip("desfecho:N", title="Desfecho"),
                 alt.Tooltip("txt:N", title="Probabilidade")]).properties(height=170), width="stretch")
    for nome, modelo in [("Random forest", floresta), ("Árvore de decisão", arvore)]:
        previsto = modelo.predict(linha)[0]
        selo = (":green-badge[:material/check: acertou]" if previsto == r.desfecho
                else ":red-badge[:material/close: errou]")
        st.markdown(f"{nome}: **{previsto}** {selo}")
    p_rf = probs["Random forest"]
    st.caption(" · ".join(f"risco de {'cancelamento' if k == CANCELADO else 'atraso'}: "
                          f"{faixa_de_risco(p_rf[k], limites[k]['medio'], limites[k]['alto'])}"
                          for k in (CANCELADO, ATRASADO)))
    with st.expander("Perguntas da árvore"):
        passos = caminho_na_arvore(arvore, linha)
        st.markdown("\n".join(f"{j}. {p.pergunta} → **{p.resposta}**" for j, p in enumerate(passos, 1))
                    + f"\n\n**Folha:** {arvore.predict(linha)[0]}.")


with aba_sim:
    st.subheader("Simule um Pedido", help="Escolha o que se sabe no cadastro e veja o que os dois modelos preveem.")
    with st.form("clf_simulador"):
        f1, f2 = st.columns(2)
        servico = f1.selectbox("Serviço", servicos["servico"], index=0, key="clf_servico",
                               format_func=lambda s: f"{servicos.set_index('servico').loc[s, 'servico_nome']} "
                                                     f"({servicos.set_index('servico').loc[s, 'grupo']})")
        bairro = f2.selectbox("Bairro", bairros["bairro"], key="clf_bairro")
        f3, f4, f5 = st.columns(3)
        tipo = f3.selectbox("Tipo de entrada", opcoes["tipos"], key="clf_tipo")
        demandante = f4.selectbox("Quem pediu", opcoes["demandantes"], key="clf_demandante")
        dia = f5.date_input("Data do cadastro", value=date(2025, 6, 2), format="DD/MM/YYYY", key="clf_data")
        st.form_submit_button("Classificar", type="primary")
    linha = _linha(servico, bairro, tipo, demandante, dia)
    p90 = servicos.set_index("servico").loc[servico, "p90"]
    st.caption(f"Prazo típico deste serviço (p90 dos atendidos de 2021 a 2024): {metricas.dias(p90)}. Passou disso, "
               "o pedido conta como atrasado.")
    _mostrar_previsao(linha)

    st.subheader("Três Perfis Reais de 2025",
                 help="Para não mostrar pedidos individuais, cada exemplo é um perfil: uma combinação das 8 variáveis "
                      "que se repete em pelo menos 10 pedidos de 2025. Todos recebem a mesma previsão e a mesma "
                      "trilha da árvore.")
    if st.button("Sortear outros três", key="clf_sortear"):
        st.session_state["clf_semente"] = st.session_state.get("clf_semente", 0) + 1
    perfis = _perfis()
    semente = st.session_state.get("clf_semente", 0)
    st.caption(f"Nas barras de probabilidade: <span style='color:{AZUL}'>■</span> random forest · "
               f"<span style='color:{CINZA}'>■</span> árvore de decisão.", unsafe_allow_html=True)
    for i, (coluna, c) in enumerate(zip(st.columns(3), CLASSES), 1):
        r = perfis[perfis.desfecho == c].sample(1, random_state=semente).iloc[0]
        with coluna, st.container(border=True, height="stretch"):
            _cartao_do_perfil(i, r)
    leitura("O selo compara a previsão com o desfecho mais comum do perfil em 2025. Um perfil reúne pedidos iguais nas "
            "8 variáveis, por isso todos recebem a mesma previsão, mesmo quando terminaram de formas diferentes.")

# --- Vai atrasar? ---------------------------------------------------------------------------------------------
with aba_bin:
    st.subheader("Análise Secundária: Este Pedido Vai Atrasar?",
                 help="Binário, sem os cancelados: no prazo × atrasado ou parado.")
    b = metr[metr.analise == "vai atrasar"].copy()
    st.dataframe(pd.DataFrame({
        "Modelo": b["modelo"], "Desfecho": b["classe"], "Precisão": b["precisao"].map(pct),
        "Recall": b["recall"].map(pct), "F1": b["f1"].map(lambda v: metricas.numero(v, 2)),
        "AUC ROC": b["auc_roc"].map(lambda v: metricas.numero(v, 2)),
        "Área PR": b["area_pr"].map(lambda v: metricas.numero(v, 2)),
        "Acurácia (teste)": b["acuracia_teste"].map(pct)}), hide_index=True, width="stretch")
    cb = curvas[(curvas.analise == "vai atrasar") & (curvas.classe == ATRASADO)]
    rb = b[(b.modelo == "Random forest") & (b.classe == ATRASADO)].iloc[0]
    g1, g2 = st.columns(2)
    for col, tipo, titulo, tx, ty in [
            (g1, "roc", "Curva ROC", "alarmes falsos (FPR)", "atrasos encontrados (recall)"),
            (g2, "pr", "Curva Precisão × Recall", "atrasos encontrados (recall)", "acerto ao marcar (precisão)")]:
        with col:
            st.markdown(f"**{titulo}**")
            linhas = alt.Chart(cb[cb.curva == tipo]).mark_line(strokeWidth=2.5).encode(
                x=alt.X("x:Q", title=tx, scale=alt.Scale(domain=[0, 1])),
                y=alt.Y("y:Q", title=ty, scale=alt.Scale(domain=[0, 1])),
                color=alt.Color("modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())),
                                legend=alt.Legend(orient="bottom", title=None)))
            ref = (alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 4], color=CINZA)
                   .encode(x="x", y="y") if tipo == "roc" else
                   alt.Chart(pd.DataFrame({"y": [rb.prevalencia]})).mark_rule(strokeDash=[4, 4], color=CINZA)
                   .encode(y="y:Q"))
            st.altair_chart((linhas + ref).properties(height=300), width="stretch")
    leitura(f"Só com o que se sabe no cadastro, a random forest separa os pedidos que vão atrasar com AUC de "
            f"{metricas.numero(rb.auc_roc, 2)}. Quando marca um pedido como atrasado, acerta {pct(rb.precisao)} das "
            f"vezes, contra {pct(rb.prevalencia)} de um sorteio.")

# --- Na base aberta (vínculo com a LAI) --------------------------------------------------------------------------
PASTA_VINCULO = PASTA.parent / "vinculo_lai"


@st.cache_data
def _vinculo(pasta: str) -> tuple[dict, pd.DataFrame]:
    return (json.loads((Path(pasta) / "resumo.json").read_text(encoding="utf-8")),
            pd.read_csv(Path(pasta) / "desfecho_na_fila.csv", dtype={"rpa": str}))


with aba_vinculo:
    vin, fila_vin = _vinculo(str(PASTA_VINCULO))
    cob = vin["cobertura"]
    val = pd.DataFrame(vin["validacao"]).set_index("etapa")
    st.subheader("O Mesmo Pedido nas Duas Bases",
                 help="A base aberta não tem o número da solicitação, e a LAI não tem endereço. As duas têm o dia, o "
                      "serviço e o bairro.")
    st.markdown("O vínculo é feito sem número de solicitação: **dia do cadastro + nome do serviço + bairro**. Onde há um "
                "só pedido nas duas bases, o par é direto; onde há vários, a **data da última movimentação** da base "
                "aberta escolhe o pedido da LAI que se movimentou naquele dia. Onde continua ambíguo, mas todos os "
                "candidatos têm o mesmo tipo de entrada e quem pediu, esses dois atributos são herdados. O vínculo "
                "pedido a pedido fica fora do repositório; aqui só há totais.")
    k1, k2, k3, k4 = st.columns(4)
    kpi(k1, "Vinculados 1 para 1", pct(cob["um_para_um"]), f"de {metricas.numero(cob['pedidos_aberto'])} pedidos "
        "abertos de 2021 a 2025", "Pedidos da base aberta com um par único na LAI.")
    kpi(k2, "Com tipo e quem pediu", pct(cob["com_tipo_e_quem_pediu"]), "somando os atributos herdados",
        "Os 1 para 1 e os ambíguos em que todos os candidatos concordam no tipo de entrada e em quem pediu.")
    kpi(k3, "Data confere", pct(val.loc["célula única", "data_bate"], 1),
        f"nos pares de célula única · ao acaso: {pct(val.loc['acaso (pares embaralhados)', 'data_bate'], 1)}",
        "A data da última movimentação da base aberta aparece nas movimentações do pedido vinculado na LAI. Na etapa "
        "que usa a data para desempatar, isso vale por construção; a prova está nos pares de célula única.")
    kpi(k4, "Situação confere", pct(val.loc["célula única", "situacao_bate"], 1), "nos pares de célula única",
        "A situação daquela movimentação na LAI é a mesma da base aberta.")
    por_ano = pd.DataFrame(cob["por_ano"])
    st.caption("Cobertura por ano (1 para 1 · com tipo e quem pediu): " + " · ".join(
        f"{r.ano}: {pct(r.um_para_um)} · {pct(r.atributos)}" for r in por_ano.itertuples())
        + ". O subconjunto vinculado não é sorteado: dias com muitos pedidos iguais vinculam menos.")

    st.subheader("O Classificador de Desfecho na Fila Aberta",
                 help="Pedidos abertos da base aberta (arquivo de 2025) vinculados 1 para 1 e ainda abertos na LAI em "
                      "31/12/2025. As variáveis do modelo vêm da LAI. Células com menos de 10 pedidos ficam de fora.")
    tot = fila_vin.groupby(["risco_de", "faixa"])["pedidos"].sum()
    cor_faixa = {"baixo": AZUL25, "médio": AZUL70, "alto": AZUL}
    for coluna, c in zip(st.columns(2), [CANCELADO, ATRASADO]):
        f = tot.loc[c].reindex(["alto", "médio", "baixo"]).fillna(0).rename("pedidos").reset_index()
        f["txt"] = f["pedidos"].map(metricas.numero)
        with coluna:
            st.markdown(f"**Risco de {'cancelamento' if c == CANCELADO else 'atraso'}**")
            base = alt.Chart(f).encode(y=alt.Y("faixa:N", sort=["alto", "médio", "baixo"], title=None),
                                       x=alt.X("pedidos:Q", axis=eixo_numero("pedidos abertos")))
            st.altair_chart((base.mark_bar().encode(color=alt.Color("faixa:N", legend=None, scale=alt.Scale(
                domain=list(cor_faixa), range=list(cor_faixa.values()))))
                + base.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N"))
                .properties(height=alt.Step(36)), width="stretch")
    leitura(f"Dos pedidos abertos de 2025 que a base aberta e o sistema da Emlurb mostram abertos em 31/12/2025, "
            f"{metricas.numero(tot.loc[(CANCELADO, 'alto')])} estão na faixa alta de cancelamento: candidatos a revisar o "
            "cadastro (serviço errado ou duplicidade) antes de despachar. A faixa alta de atraso é a maioria porque "
            "quase todos esses pedidos já passaram do prazo típico. Os pedidos de 2026 ficam de fora: a LAI vai até 2025.")

    st.subheader("Juntar as Duas Bases Melhora os Modelos?",
                 help="No subconjunto vinculado, cada modelo treinado com e sem as variáveis que só a outra base tem.")
    ex = pd.DataFrame(vin["experimento"])
    st.dataframe(pd.DataFrame({
        "Modelo": ex["modelo"], "Alvo": ex["alvo"], "O que entra": ex["o_que_entra"],
        "Treino": ex["treino"].map(metricas.numero), "Teste": ex["teste"].map(metricas.numero),
        "AUC sem": ex["auc_sem"].map(lambda v: metricas.numero(v, 3)),
        "AUC com": ex["auc_com"].map(lambda v: metricas.numero(v, 3))}), hide_index=True, width="stretch")
    leitura("Quase nada muda. A reincidência já tem o seu sinal no histórico do endereço, e quem pediu não acrescenta; o "
            "atraso já tem o seu no serviço e em quem pediu, e o histórico do endereço não acrescenta. O cancelamento "
            "não dá para testar: os cancelados não aparecem na base aberta, então quase não entram no vínculo. Cada "
            "base carrega o sinal do seu modelo, e o vínculo serve mais para levar o desfecho à fila aberta do que "
            "para melhorar os modelos.")

# --- Como foi feito -------------------------------------------------------------------------------------------
with aba_metodo:
    st.subheader("Dados, Rótulo e Divisão")
    st.markdown(f"""
- **Dados:** {resumo['fonte']}. Uma linha por pedido; as movimentações vão até {pd.Timestamp(resumo['data_referencia']):%d/%m/%Y}, a data de referência.
- **Rótulo (desfecho):** *no prazo* = atendido até o prazo típico do serviço; *atrasado ou parado* = atendido depois dele
  ou ainda aberto depois dele; *cancelado* = cancelado pela Emlurb. O prazo típico é o p90 dos dias até atender de cada
  serviço, calculado **só com os atendidos do treino** (serviço com menos de 30 atendidos usa o do grupo). Pedido aberto
  e ainda dentro do prazo fica sem rótulo, porque não se sabe como vai terminar.
- **Variáveis (só o que se sabe no cadastro):** serviço, grupo, bairro, RPA, tipo de entrada, quem pediu, mês e dia da
  semana. A **empresa executora ficou de fora**: ela é atribuída depois e entrega o resultado (com empresa, 92% são
  atendidos; sem, 46% continuam só cadastrados). Seria vazamento.
- **Divisão temporal:** treino com os pedidos de 2021 a 2024, teste com os de 2025 (Aula 26: treino no passado, teste no
  futuro). Em 2025 os cancelamentos dobraram, então o teste mede o modelo diante de uma mudança real.
- **Encoding (Aula 26):** one-hot em tipo, quem pediu, RPA, grupo, mês e dia (categoria com menos de 50 pedidos vira
  "rara"); target encoding em serviço e bairro, com validação cruzada interna. Tudo dentro do Pipeline, ajustado só no treino.
- **Modelos (Aula 25):** árvore de decisão (profundidade até 12, folhas com 50 pedidos ou mais), que serve de referência e
  permite auditar cada decisão; random forest com 100 árvores (profundidade até 18, folhas com 50 ou mais). As duas dão
  peso igual aos três desfechos (`class_weight`), porque os raros são os que interessam.
""")
    tab_dist = dist.pivot(index="desfecho", columns="conjunto", values="n").reindex(list(CLASSES))
    st.dataframe(pd.DataFrame({
        "Desfecho": tab_dist.index, "O que é": [DESCRICAO_CLASSE[c] for c in tab_dist.index],
        "Treino (2021–2024)": [f"{metricas.numero(v)} ({pct(v / tab_dist['treino'].sum())})" for v in tab_dist["treino"]],
        "Teste (2025)": [f"{metricas.numero(v)} ({pct(v / tab_dist['teste'].sum())})" for v in tab_dist["teste"]]}),
        hide_index=True, width="stretch")
    st.subheader("Limites")
    st.markdown(f"""
- **Tipo de entrada e quem pediu só existem no sistema da Emlurb.** Sem essas duas variáveis, a AUC do "vai atrasar?"
  cai de {metricas.numero(rb.auc_roc, 2)} para {metricas.numero(resumo['auc_vai_atrasar_so_base_aberta'], 2)}. Por isso o
  modelo só classifica a parte da fila aberta que se vincula à LAI (pedidos de 2025, aba Na Base Aberta); ele serve
  inteiro onde o sistema da Emlurb chega com esses campos, como na aplicação do RecifeView.
- **As probabilidades não são calibradas:** o peso igual entre os desfechos infla as classes raras. Por isso a página
  mostra as faixas de risco com a taxa real de cada uma em 2025.
- **Triagem, não decisão:** quando a random forest marca um pedido como cancelado, acerta
  {pct(rf_cl.loc[CANCELADO, 'precisao'])} das vezes (contra {pct(rf_cl.loc[CANCELADO, 'prevalencia'])} de um sorteio).
  Serve para apontar onde olhar primeiro, ao lado do AHP (que diz o que importa para a gestão).
- **Sem o texto do pedido:** o motivo do cancelamento "demanda não confere com o tipo de serviço" pede o texto que o
  cidadão escreveu, que não veio na LAI.
""")
    st.caption("Código: `pipeline/classificador.py` (treino e avaliação) e `src/classificador.py` (auditoria e faixas). "
               "Os dados da LAI não ficam no repositório; ficam só os resultados e os dois modelos treinados.")
