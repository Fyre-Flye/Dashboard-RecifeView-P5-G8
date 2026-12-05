import json
from datetime import date
from functools import partial
from pathlib import Path

import altair as alt
import joblib
import numpy as np
import pandas as pd
import streamlit as st

from src import metricas
from src.classificador import faixa_de_risco, caminho_na_arvore
from src.componentes import kpi, leitura, regua
from src.config import AZUL, AZUL25, AZUL70, CINZA, CLARO, DESTAQUE, TEXTO, TEXTO_TEMA, eixo_numero, nome_categoria
from src.dados import tabela
from src.reincidencia import (CLASSES, FAIXAS_DE_HISTORICO, NAO_VOLTA, NOMES_CURTOS, VARIAVEIS, VOLTA, pergunta)

PASTA = Path(__file__).resolve().parents[1] / "data" / "clean" / "reincidencia"
COR_MODELO = {"Random forest": AZUL, "Árvore de decisão": CINZA}
COR_FAIXA = {"baixo": AZUL25, "médio": AZUL70, "alto": AZUL}
REGRA = "Regra: já teve pedido"


# Nomes e argumentos próprios: as páginas rodam todas como __main__, e uma função com o mesmo nome e o mesmo código
# na página do desfecho dividiria o cache com esta (a reincidência leria os arquivos do outro modelo).
@st.cache_data
def _csv_reincidencia(pasta: str, nome: str) -> pd.DataFrame:
    return pd.read_csv(Path(pasta) / f"{nome}.csv", dtype={"rpa": str})


@st.cache_data
def _resumo_reincidencia(pasta: str) -> dict:
    return json.loads((Path(pasta) / "resumo.json").read_text(encoding="utf-8"))


@st.cache_data
def _perfis_reincidencia(pasta: str) -> pd.DataFrame:
    return pd.read_parquet(Path(pasta) / "perfis_teste.parquet")


@st.cache_resource
def _modelos_reincidencia(pasta: str):
    return joblib.load(Path(pasta) / "arvore.joblib"), joblib.load(Path(pasta) / "floresta.joblib")


def _csv(nome: str) -> pd.DataFrame:
    return _csv_reincidencia(str(PASTA), nome)


def pct(x: float, casas: int = 0) -> str:
    return metricas.porcentagem(x * 100, casas)


def num2(x: float) -> str:
    return metricas.numero(x, 2)


resumo, metr, matriz, curvas, imp, faixas, historico, fila = (
    _resumo_reincidencia(str(PASTA)), _csv("metricas"), _csv("matriz_confusao"), _csv("curvas"), _csv("importancia"),
    _csv("faixas_de_risco"), _csv("taxa_por_historico"), _csv("fila_aberta_por_faixa"))
arvore, floresta = _modelos_reincidencia(str(PASTA))
nome_bairro = dict(zip(tabela("bairros")["bairro_oficial"], tabela("bairros")["nome"]))

por_modelo = metr.set_index(["modelo", "classe"])
rf, dt, regra = (por_modelo.loc["Random forest"], por_modelo.loc["Árvore de decisão"], por_modelo.loc[REGRA])
sempre = metr[metr.modelo.str.startswith("Sempre")].iloc[0]
fa = faixas.set_index("faixa")
prev = rf.loc[VOLTA, "prevalencia"]
sem_hist = resumo["sem_historico"]
vizinhos = pd.DataFrame(resumo["enderecos_no_ano_anterior"]).set_index("ano")["fracao"]
fila_faixa = fila.groupby("faixa")["abertos"].sum().reindex(["baixo", "médio", "alto"], fill_value=0)
ano_teste = resumo["ano_teste"]
treino_txt = f"{resumo['anos_treino'][0]}–{resumo['anos_treino'][1]}"

st.title("Previsão de Reincidência")
with st.container(border=True):
    st.markdown(f"**Dos pedidos de {ano_teste} que a random forest pôs na faixa alta, {pct(fa.loc['alto', 'taxa_real'])} "
                f"voltaram ao mesmo endereço em até um ano, contra {pct(fa.loc['baixo', 'taxa_real'])} na faixa "
                f"baixa.** A faixa alta junta {pct(fa.loc['alto', 'pct_dos_pedidos'])} dos pedidos e "
                f"{pct(fa.loc['alto', 'pct_dos_casos_reais'])} das reincidências. Roda só com a base aberta do 156, "
                f"então classifica a fila aberta de hoje: {metricas.numero(fila_faixa['alto'])} pedidos estão na faixa "
                "alta.")
st.markdown(
    "A pergunta do desafio da Prefeitura é se **o problema vai voltar ao mesmo lugar**. Aqui ela vira um rótulo que "
    "a própria base aberta do 156 fornece: depois deste pedido, aparece **outro pedido do mesmo serviço, no mesmo "
    "endereço, entre 30 dias e um ano depois?** Antes de 30 dias é duplicidade ou o mesmo problema ainda aberto (a "
    "página de Reincidência usa o mesmo corte). O modelo usa só o que se sabe no cadastro: serviço, bairro, data e o "
    "**histórico do endereço até o dia anterior**. Complementa o **Classificador de Desfecho**, que depende dos dados "
    "da LAI e por isso não chega à fila aberta.")

c1, c2, c3, c4 = st.columns(4)
kpi(c1, "Voltaram, na faixa alta", pct(fa.loc["alto", "taxa_real"]),
    f"média de {ano_teste}: {pct(prev)} · faixa baixa: {pct(fa.loc['baixo', 'taxa_real'])}",
    f"Dos pedidos de {ano_teste} na faixa alta de reincidência, quantos tiveram outro pedido do mesmo serviço no "
    "mesmo endereço entre 30 e 365 dias depois.")
kpi(c2, "AUC da random forest", num2(rf.loc[VOLTA, "auc_roc"]),
    f"árvore {num2(dt.loc[VOLTA, 'auc_roc'])} · só contar pedidos anteriores {num2(regra.loc[VOLTA, 'auc_roc'])}",
    "Chance de o modelo dar nota maior a um pedido que voltou do que a um que não voltou (0,5 = sorteio).")
kpi(c3, "Fila aberta na faixa alta", metricas.numero(fila_faixa["alto"]),
    f"de {metricas.numero(fila_faixa.sum())} pedidos abertos com número no endereço",
    "Pedidos ainda abertos nos arquivos de 2025 e 2026 do 156, classificados pelo modelo final.")
kpi(c4, "Teste", metricas.numero(resumo["teste"]), f"pedidos de {ano_teste} · treino: {metricas.numero(resumo['treino'])} "
    f"({treino_txt})", "Treino no passado, teste no futuro, com 2023 de intervalo (ver Como Foi Feito).")

aba_res, aba_fila, aba_curvas, aba_sim, aba_metodo = st.tabs(
    ["Resultado", "Faixas e Fila Aberta", "Curvas e Variáveis", "Simulador e Auditoria", "Como Foi Feito"])

# --- Resultado ----------------------------------------------------------------------------------------------
with aba_res:
    st.subheader(f"Quanto o Modelo Acerta em {ano_teste}",
                 help="Matriz de confusão no teste: cada linha é o que aconteceu, cada coluna o que o modelo previu.")
    m = matriz.copy()
    m["pct_linha"] = m["n"] / m.groupby(["modelo", "real"])["n"].transform("sum")
    m["rotulo"] = m.apply(lambda r: f"{pct(r.pct_linha)} ({metricas.numero(r.n)})", axis=1)
    ordem = list(CLASSES)
    for coluna, nome in zip(st.columns(2), ["Árvore de decisão", "Random forest"]):
        coluna.markdown(f"**{nome}**")
        base = alt.Chart(m[m.modelo == nome]).encode(
            x=alt.X("previsto:N", sort=ordem, title="previsto", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("real:N", sort=ordem, title="o que aconteceu", axis=alt.Axis(labelLimit=160)))
        celulas = base.mark_rect().encode(
            color=alt.Color("pct_linha:Q", scale=alt.Scale(domain=[0, 1], range=[CLARO, AZUL]), legend=None),
            tooltip=[alt.Tooltip("real:N", title="Real"), alt.Tooltip("previsto:N", title="Previsto"),
                     alt.Tooltip("rotulo:N", title="% da linha (pedidos)")])
        texto = base.mark_text(fontSize=13).encode(
            text="rotulo:N", color=alt.condition("datum.pct_linha > 0.5", alt.value("white"), alt.value(TEXTO)))
        coluna.altair_chart((celulas + texto).properties(height=220), width="stretch")
    leitura(f"Leia por linha: dos pedidos de {ano_teste} que voltaram (linha de baixo), que fração cada modelo previu "
            "como 'volta' (a diagonal, os acertos).")

    st.subheader("Contra o Que Dá para Fazer sem Modelo",
                 help="Duas referências: chutar sempre 'não volta' e a regra 'volta se o endereço já teve pedido "
                      "do mesmo serviço'.")
    ordem_modelos = ["Random forest", "Árvore de decisão", REGRA, sempre.modelo]
    linhas = []
    for nome in ordem_modelos:
        g = metr[metr.modelo == nome].set_index("classe")
        v = g.loc[VOLTA] if VOLTA in g.index else None
        linhas.append({"Modelo": nome, "Acurácia": pct(g.loc["média macro", "acuracia_teste"]),
                       "Precisão em 'volta'": pct(v.precisao) if v is not None else "—",
                       "Recall em 'volta'": pct(v.recall) if v is not None else "0%",
                       "F1 em 'volta'": num2(v.f1) if v is not None else "0,00",
                       "AUC": num2(g.loc["média macro", "auc_roc"])})
    st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch", column_config={
        "Precisão em 'volta'": st.column_config.Column(help="Dos pedidos marcados como 'volta', quantos voltaram."),
        "Recall em 'volta'": st.column_config.Column(help="Dos pedidos que voltaram, quantos foram marcados."),
        "AUC": st.column_config.Column(help="Na regra, a nota é o número de pedidos anteriores do mesmo serviço.")})
    leitura(f"Chutar sempre 'não volta' acerta {pct(sempre.acuracia_teste)} e não encontra nenhuma reincidência. A "
            f"regra simples encontra {pct(regra.loc[VOLTA, 'recall'])} delas, mas erra mais da metade das vezes em "
            f"que aponta (precisão {pct(regra.loc[VOLTA, 'precisao'])}). A random forest aponta com precisão de "
            f"{pct(rf.loc[VOLTA, 'precisao'])} e encontra {pct(rf.loc[VOLTA, 'recall'])}. O ganho sobre a regra é "
            f"real, mas modesto (AUC {num2(rf.loc[VOLTA, 'auc_roc'])} contra {num2(regra.loc[VOLTA, 'auc_roc'])}): o "
            "que o modelo acrescenta é ordenar a fila em faixas com taxa conhecida, e não uma descoberta escondida.")

# --- Faixas e fila aberta -------------------------------------------------------------------------------------
with aba_fila:
    st.subheader("Baixo, Médio e Alto Risco de Voltar",
                 help="Cortes na probabilidade da random forest, escolhidos só no treino (out-of-bag).")
    st.markdown(f"**Alto** é o corte que equilibra precisão e recall (maior F1) nas previsões fora da amostra do "
                f"treino; **médio** começa onde médio + alto juntos pegam 80% das reincidências. O gráfico confere "
                f"em {ano_teste}.")
    f = faixas.copy()
    f["txt"] = f["taxa_real"].map(pct)
    f["detalhe"] = f.apply(lambda r: f"{metricas.numero(r.pedidos_teste)} pedidos ({pct(r.pct_dos_pedidos)}); "
                                     f"{pct(r.pct_dos_casos_reais)} de todas as reincidências", axis=1)
    base = alt.Chart(f).encode(
        y=alt.Y("faixa:N", sort=["alto", "médio", "baixo"], title=None),
        x=alt.X("taxa_real:Q", title=f"voltaram ao mesmo endereço em até um ano ({ano_teste})",
                axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, max(0.8, f["taxa_real"].max() + 0.1)])),
        tooltip=[alt.Tooltip("faixa:N", title="Faixa"), alt.Tooltip("txt:N", title="Voltaram"),
                 alt.Tooltip("detalhe:N", title="Na faixa")])
    barras = base.mark_bar().encode(color=alt.Color("faixa:N", legend=None, scale=alt.Scale(
        domain=list(COR_FAIXA), range=list(COR_FAIXA.values()))))
    media = alt.Chart(pd.DataFrame({"x": [prev]})).mark_rule(strokeDash=[4, 4], color=CINZA).encode(x="x:Q")
    st.altair_chart((barras + base.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N") + media)
                    .properties(height=alt.Step(42)), width="stretch")
    st.caption(f"Tracejado: média de {ano_teste} ({pct(prev)}). " + " · ".join(
        f"{r.faixa}: {pct(r.pct_dos_pedidos)} dos pedidos, {pct(r.pct_dos_casos_reais)} das reincidências"
        for r in f.itertuples()))

    st.subheader("A Fila Aberta de Hoje",
                 help="Pedidos ainda abertos nos arquivos de 2025 e 2026 do 156 (a mesma fila do Painel Geral), "
                      "só os que têm número no endereço.")
    st.markdown(f"Dos **{metricas.numero(fila_faixa.sum())}** pedidos abertos com número no endereço, "
                f"**{metricas.numero(fila_faixa['alto'])}** estão na faixa alta e "
                f"**{metricas.numero(fila_faixa['médio'])}** na média. Para a gestão, são os candidatos a uma visita "
                "que trate a causa, e não só o sintoma: em geral, são endereços onde o mesmo serviço já foi "
                "pedido antes.")
    alto = fila[fila.faixa == "alto"]
    g1, g2 = st.columns(2)
    with g1:
        st.markdown("**Bairros com mais pedidos na faixa alta**")
        b = (alto.groupby("bairro_oficial")["abertos"].sum().sort_values(ascending=False).head(12)
             .rename("n").reset_index())
        b["nome"] = b["bairro_oficial"].map(nome_bairro).fillna(b["bairro_oficial"].map(nome_categoria))
        b["txt"] = b["n"].map(metricas.numero)
        g = alt.Chart(b).mark_bar(color=AZUL).encode(
            x=alt.X("n:Q", axis=eixo_numero("pedidos abertos na faixa alta")),
            y=alt.Y("nome:N", sort=b["nome"].tolist(), title=None, axis=alt.Axis(labelLimit=200)),
            tooltip=[alt.Tooltip("nome:N", title="Bairro"), alt.Tooltip("txt:N", title="Pedidos")])
        st.altair_chart((g + g.mark_text(align="left", dx=3, color=TEXTO_TEMA).encode(text="txt:N") + regua(g, "y"))
                        .properties(height=alt.Step(24)), width="stretch")
    with g2:
        st.markdown("**Serviços com mais pedidos na faixa alta**")
        s = (alto.groupby("servico")["abertos"].sum().sort_values(ascending=False).head(12)
             .rename("n").reset_index())
        s["nome"] = s["servico"].map(nome_categoria)
        s["txt"] = s["n"].map(metricas.numero)
        g = alt.Chart(s).mark_bar(color=AZUL).encode(
            x=alt.X("n:Q", axis=eixo_numero("pedidos abertos na faixa alta")),
            y=alt.Y("nome:N", sort=s["nome"].tolist(), title=None, axis=alt.Axis(labelLimit=260)),
            tooltip=[alt.Tooltip("nome:N", title="Serviço"), alt.Tooltip("txt:N", title="Pedidos")])
        st.altair_chart((g + g.mark_text(align="left", dx=3, color=TEXTO_TEMA).encode(text="txt:N") + regua(g, "y"))
                        .properties(height=alt.Step(24)), width="stretch")
    with st.expander("Ver a fila por RPA e faixa"):
        r = fila.pivot_table(index="rpa", columns="faixa", values="abertos", aggfunc="sum", fill_value=0)
        r = r.reindex(columns=["alto", "médio", "baixo"], fill_value=0)
        r["total"] = r.sum(axis=1)
        r["% na faixa alta"] = (r["alto"] / r["total"]).map(pct)
        st.dataframe(r.rename_axis("RPA").reset_index(), hide_index=True, width="stretch")
    leitura("A fila é classificada pelo modelo final, retreinado com todos os pedidos que já têm um ano de "
            "acompanhamento. As taxas das faixas vêm do teste: a taxa real da fila só se saberá daqui a um ano. "
            "A tabela leva só contagens por bairro, categoria e serviço; nenhum endereço sai do pipeline.")

# --- Curvas e variáveis ---------------------------------------------------------------------------------------
with aba_curvas:
    cr, cp = st.columns(2)
    c = curvas[curvas.classe == VOLTA]
    ponto = pd.DataFrame({"x_roc": [1 - regra.loc[NAO_VOLTA, "recall"]], "y_roc": [regra.loc[VOLTA, "recall"]],
                          "x_pr": [regra.loc[VOLTA, "recall"]], "y_pr": [regra.loc[VOLTA, "precisao"]],
                          "nome": ["regra: já teve pedido"]})
    escala_modelo = alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values()))
    with cr:
        st.subheader("Curva ROC", help="Reincidências encontradas × alarmes falsos, para cada corte.")
        roc = alt.Chart(c[c.curva == "roc"]).mark_line(strokeWidth=2.5).encode(
            x=alt.X("x:Q", title="alarmes falsos (FPR)", scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("y:Q", title="encontradas (recall)", scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("modelo:N", scale=escala_modelo, legend=alt.Legend(orient="bottom", title=None)))
        diag = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(strokeDash=[4, 4], color=CINZA).encode(
            x="x", y="y")
        pr_regra = alt.Chart(ponto).mark_point(shape="diamond", size=120, filled=True, color=DESTAQUE).encode(
            x="x_roc:Q", y="y_roc:Q", tooltip=[alt.Tooltip("nome:N", title="Referência")])
        st.altair_chart((roc + diag + pr_regra).properties(height=320), width="stretch")
    with cp:
        st.subheader("Curva Precisão × Recall", help="Acerto ao marcar (precisão) para cada fração encontrada.")
        pr = alt.Chart(c[c.curva == "pr"]).mark_line(strokeWidth=2.5).encode(
            x=alt.X("x:Q", title="reincidências encontradas (recall)", scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("y:Q", title="acerto ao marcar (precisão)", scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("modelo:N", scale=escala_modelo, legend=alt.Legend(orient="bottom", title=None)))
        sorteio = alt.Chart(pd.DataFrame({"y": [prev]})).mark_rule(strokeDash=[4, 4], color=CINZA).encode(y="y:Q")
        pp_regra = alt.Chart(ponto).mark_point(shape="diamond", size=120, filled=True, color=DESTAQUE).encode(
            x="x_pr:Q", y="y_pr:Q", tooltip=[alt.Tooltip("nome:N", title="Referência")])
        st.altair_chart((pr + sorteio + pp_regra).properties(height=320), width="stretch")
    leitura(f"O losango laranja é a regra 'já teve pedido'. Ele fica perto das curvas: a regra já é uma boa "
            f"triagem, e o modelo a supera ao permitir escolher o corte. Na curva PR, o tracejado é o sorteio "
            f"({pct(prev)}, a fração que voltou em {ano_teste}).")

    st.subheader("O Histórico do Endereço Pesa Mais",
                 help=f"Taxa real em {ano_teste}, pelo número de pedidos anteriores do mesmo serviço no endereço.")
    h = historico.set_index("pedidos_antes").reindex(list(FAIXAS_DE_HISTORICO)).reset_index()
    h["txt"] = h["taxa"].map(pct)
    h["detalhe"] = h.apply(lambda r: f"{metricas.numero(r.pedidos)} pedidos, {metricas.numero(r.voltaram)} voltaram",
                           axis=1)
    g = alt.Chart(h).mark_bar(color=AZUL).encode(
        x=alt.X("pedidos_antes:N", sort=list(FAIXAS_DE_HISTORICO), title="pedidos anteriores do mesmo serviço no endereço",
                axis=alt.Axis(labelAngle=0)),
        y=alt.Y("taxa:Q", title="voltaram", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
        tooltip=[alt.Tooltip("pedidos_antes:N", title="Pedidos anteriores"), alt.Tooltip("txt:N", title="Voltaram"),
                 alt.Tooltip("detalhe:N", title="No teste")])
    st.altair_chart((g + g.mark_text(dy=-8, color=TEXTO_TEMA).encode(text="txt:N")).properties(height=260),
                    width="stretch")
    i = imp[imp.modelo == "Random forest"].sort_values("importancia", ascending=False).copy()
    i["nome"] = i["variavel"].map(NOMES_CURTOS)
    i["txt"] = i["importancia"].map(lambda v: metricas.porcentagem(v, 1))
    barras = alt.Chart(i).mark_bar(color=AZUL).encode(
        x=alt.X("importancia:Q", title="importância na random forest (%)",
                scale=alt.Scale(domain=[0, i["importancia"].max() + 8])),
        y=alt.Y("nome:N", sort=i["nome"].tolist(), title=None, axis=alt.Axis(labelLimit=240)),
        tooltip=[alt.Tooltip("nome:N", title="Variável"), alt.Tooltip("txt:N", title="Importância")])
    st.altair_chart((barras + barras.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N")
                     + regua(barras, "y")).properties(height=alt.Step(28)), width="stretch")
    peso = i.set_index("variavel")["importancia"]
    hist = peso[["pedidos_antes_servico", "dias_desde_anterior", "pedidos_antes_endereco"]].sum()
    leitura(f"Um endereço sem pedido anterior do mesmo serviço volta {pct(h.loc[0, 'taxa'])} das vezes; com 10 ou "
            f"mais, {pct(h.loc[5, 'taxa'])}. As três variáveis de histórico somam {metricas.porcentagem(hist, 0)} do "
            f"peso da floresta. O limite está nos endereços sem histórico: eles respondem por "
            f"{pct(sem_hist['pct_das_reincidencias'])} das reincidências de {ano_teste}, e ali o modelo só tem serviço, "
            f"bairro e data (AUC {num2(sem_hist['auc'])}). Os poucos que ele marca voltam {pct(sem_hist['taxa_real_nos_marcados'])} "
            f"das vezes, contra {pct(sem_hist['taxa_real_nos_nao_marcados'])} dos demais.")

# --- Simulador e auditoria ------------------------------------------------------------------------------------
opcoes = resumo["opcoes_simulador"]
servicos = pd.DataFrame(opcoes["servicos"]).set_index("servico")
bairros = pd.DataFrame(opcoes["bairros"]).set_index("bairro")
limites = resumo["limites_faixas"][VOLTA]


def _linha(servico: str, bairro: str, dia: date, antes_servico: int, dias_desde: int | None,
           antes_endereco: int) -> pd.DataFrame:
    return pd.DataFrame([{
        "categoria": servicos.loc[servico, "categoria"], "rpa": str(bairros.loc[bairro, "rpa"]),
        "mes": str(dia.month), "dia_semana": str(dia.weekday()), "servico": servico, "bairro": bairro,
        "pedidos_antes_servico": antes_servico,
        "dias_desde_anterior": float(dias_desde) if antes_servico > 0 and dias_desde is not None else np.nan,
        "pedidos_antes_endereco": max(antes_endereco, antes_servico)}])[VARIAVEIS]


def _texto_do_historico(r: pd.Series) -> str:
    if r.historico == "nenhum":
        return "nenhum pedido anterior do mesmo serviço no endereço"
    vezes = "1 pedido anterior" if r.historico == "1" else f"{r.historico} pedidos anteriores"
    dias = "" if pd.isna(r.dias_desde_anterior) else f"; o último, em geral, {metricas.dias(r.dias_desde_anterior)} antes"
    return f"{vezes} do mesmo serviço no endereço{dias}"


def _cartao_do_perfil(i: int, r: pd.Series) -> None:
    """Um perfil real do teste: ficha, quantos voltaram, previsão dos dois modelos com selo e a trilha da árvore."""
    mais_comum = "voltou" if r.mais_comum == VOLTA else "não voltou"
    st.markdown(f"**Perfil {i}** · a maioria **{mais_comum}**")
    st.markdown(f"**{nome_categoria(r.servico)}**  \n{nome_bairro.get(r.bairro, nome_categoria(r.bairro))} · RPA {r.rpa}  \n"
                f"Histórico: {_texto_do_historico(r)}")
    st.caption(f"Em {ano_teste}, {metricas.numero(r.n)} pedidos com este perfil: {pct(r.voltaram / r.n)} voltaram ao "
               "mesmo endereço em até um ano.")
    d = pd.DataFrame({"modelo": list(COR_MODELO), "p": [r.p_floresta, r.p_arvore]})
    d["txt"] = d["p"].map(pct)
    base = alt.Chart(d).encode(
        x=alt.X("p:Q", title=None, scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%", tickCount=3)),
        y=alt.Y("modelo:N", sort=list(COR_MODELO), title=None, axis=None))
    barras = base.mark_bar(size=13).encode(color=alt.Color(
        "modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())), legend=None),
        tooltip=[alt.Tooltip("modelo:N", title="Modelo"), alt.Tooltip("txt:N", title="Probabilidade de voltar")])
    st.altair_chart((barras + base.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N"))
                    .properties(height=alt.Step(24)), width="stretch")
    for nome, previsto in [("Random forest", r.previsto_floresta), ("Árvore de decisão", r.previsto_arvore)]:
        selo = (":green-badge[:material/check: acertou]" if previsto == r.mais_comum
                else ":red-badge[:material/close: errou]")
        st.markdown(f"{nome}: **{previsto}** {selo}")
    st.caption(f"Risco de voltar do pedido típico: {r.faixa}")
    with st.expander("Perguntas da árvore"):
        nos = json.loads(r.trilha)
        passos = [pergunta(c, np.nan if v is None else v, corte, formatar=nome_categoria) for c, v, corte in nos]
        st.markdown("\n".join(f"{j}. {p.pergunta} → **{p.resposta}**" for j, p in enumerate(passos, 1))
                    + f"\n\n**Folha:** {r.previsto_arvore}.")


with aba_sim:
    st.subheader("Simule um Pedido", help="O que se sabe no cadastro, incluindo o histórico do endereço.")
    with st.form("reinc_simulador"):
        f1, f2, f3 = st.columns([3, 2, 2])
        servico = f1.selectbox("Serviço", servicos.index, key="reinc_servico", format_func=nome_categoria)
        bairro = f2.selectbox("Bairro", bairros.index, key="reinc_bairro",
                              index=list(bairros.index).index("BOA VIAGEM") if "BOA VIAGEM" in bairros.index else 0,
                              format_func=lambda b: nome_bairro.get(b, nome_categoria(b)))
        dia = f3.date_input("Data do cadastro", value=date(2025, 6, 2), format="DD/MM/YYYY", key="reinc_data")
        f4, f5, f6 = st.columns(3)
        antes_servico = f4.number_input("Pedidos anteriores deste serviço no endereço", 0, 200, 1, key="reinc_antes")
        dias_desde = f5.number_input("Dias desde o pedido anterior deste serviço", 1, 4000, 120, key="reinc_dias",
                                     help="Ignorado quando não há pedido anterior.")
        antes_endereco = f6.number_input("Pedidos anteriores no endereço (qualquer serviço)", 0, 500, 2,
                                         key="reinc_endereco", help="Inclui os do mesmo serviço.")
        st.form_submit_button("Classificar", type="primary")
    linha = _linha(servico, bairro, dia, int(antes_servico), int(dias_desde), int(antes_endereco))
    p_rf = float(floresta.predict_proba(linha)[0][list(floresta.classes_).index(VOLTA)])
    p_dt = float(arvore.predict_proba(linha)[0][list(arvore.classes_).index(VOLTA)])
    faixa = faixa_de_risco(p_rf, limites["medio"], limites["alto"])
    ca, cb = st.columns([3, 2])
    with ca:
        d = pd.DataFrame({"modelo": list(COR_MODELO), "p": [p_rf, p_dt]})
        d["txt"] = d["p"].map(pct)
        base = alt.Chart(d).encode(
            x=alt.X("p:Q", title="probabilidade de voltar", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
            y=alt.Y("modelo:N", sort=list(COR_MODELO), title=None, axis=alt.Axis(labelLimit=200)))
        barras = base.mark_bar(size=22).encode(color=alt.Color(
            "modelo:N", scale=alt.Scale(domain=list(COR_MODELO), range=list(COR_MODELO.values())), legend=None))
        st.altair_chart((barras + base.mark_text(align="left", dx=4, color=TEXTO_TEMA).encode(text="txt:N"))
                        .properties(height=alt.Step(34)), width="stretch")
    with cb:
        st.markdown(f"Risco de voltar: **{faixa}**  \n<span style='opacity:.8;font-size:.85rem'>em {ano_teste}, "
                    f"{pct(fa.loc[faixa, 'taxa_real'])} dos pedidos nessa faixa voltaram ao mesmo endereço em até um "
                    f"ano</span>", unsafe_allow_html=True)
        st.caption(f"No histórico, {pct(servicos.loc[servico, 'taxa'])} dos pedidos de "
                   f"{nome_categoria(servico).lower()} voltaram.")
    with st.expander("Auditoria: as perguntas que a árvore de decisão fez para este pedido", expanded=True):
        passos = caminho_na_arvore(arvore, linha, VARIAVEIS, partial(pergunta, formatar=nome_categoria))
        st.markdown("\n".join(f"{i}. {p.pergunta} → **{p.resposta}**" for i, p in enumerate(passos, 1))
                    + f"\n\n**Folha:** a árvore prevê **{arvore.predict(linha)[0]}** "
                      f"(probabilidade de {pct(p_dt)}).")
    leitura("Mude só o histórico (por exemplo, de 0 para 3 pedidos anteriores) e veja a faixa mudar: é o que mais "
            "pesa. O mesmo serviço no mesmo bairro, num endereço sem histórico, quase sempre fica na faixa baixa.")

    st.subheader(f"Quatro Perfis Reais de {ano_teste}",
                 help="Para não mostrar pedidos nem endereços, cada exemplo é um perfil: serviço + bairro + faixa de "
                      f"histórico do endereço, com pelo menos 10 pedidos em {ano_teste}. Os modelos classificam o "
                      "pedido típico do perfil (moda das categorias, mediana dos números). São os modelos da avaliação, "
                      f"treinados com 2016 a 2022: {ano_teste} é futuro para eles.")
    if st.button("Sortear outros quatro", key="reinc_sortear"):
        st.session_state["reinc_semente"] = st.session_state.get("reinc_semente", 0) + 1
    st.caption(f"Nas barras: <span style='color:{AZUL}'>■</span> random forest · "
               f"<span style='color:{CINZA}'>■</span> árvore de decisão.", unsafe_allow_html=True)
    perfis = _perfis_reincidencia(str(PASTA))
    semente = st.session_state.get("reinc_semente", 0)
    escolhidos = [r for classe in (VOLTA, NAO_VOLTA)
                  for _, r in perfis[perfis.mais_comum == classe].sample(2, random_state=semente).iterrows()]
    escolhidos = [escolhidos[0], escolhidos[2], escolhidos[1], escolhidos[3]]   # um de cada lado em cada linha
    for inicio in (0, 2):
        for j, coluna in enumerate(st.columns(2)):
            with coluna, st.container(border=True, height="stretch"):
                _cartao_do_perfil(inicio + j + 1, escolhidos[inicio + j])
    leitura("O selo compara a previsão com o que aconteceu com a maioria dos pedidos do perfil. Um perfil junta "
            "pedidos parecidos, não iguais: a taxa real mostra quanto o perfil se divide entre os dois desfechos.")

# --- Como foi feito -------------------------------------------------------------------------------------------
with aba_metodo:
    st.subheader("Dados, Rótulo e Divisão")
    st.markdown(f"""
- **Dados:** a base aberta do 156 no dataset do grupo, só pedidos **com número no endereço** (sem ele, o `id_local` é a
  rua inteira), de 2015 em diante: {metricas.numero(resumo['pedidos_com_numero'])} pedidos. A base vai até
  {pd.Timestamp(resumo['ultimo_dia_na_base']):%d/%m/%Y}.
- **Rótulo:** *volta* = outro pedido do mesmo serviço no mesmo endereço entre 30 e 365 dias depois. Pedido sem um ano
  inteiro de acompanhamento na base fica sem rótulo ({metricas.numero(resumo['pedidos_com_rotulo'])} têm rótulo).
- **Chave pelo nome do serviço, não pelo código:** os códigos da base aberta mudaram em 2024 (lâmpada apagada era 25 e
  virou 55). Pelo código, o histórico de um endereço "recomeçava" em 2024.
- **Variáveis (só o que se sabe no cadastro):** serviço, categoria, bairro, RPA, mês, dia da semana e o histórico do
  endereço até o dia anterior: pedidos anteriores do mesmo serviço, dias desde o último e pedidos anteriores de qualquer
  serviço. Pedidos do mesmo dia não contam, porque costumam ser o mesmo pedido em dobro.
- **Divisão temporal com intervalo:** treino com os pedidos de {treino_txt}, teste com os de {ano_teste}. **2023 fica de
  fora:** o rótulo de um pedido de dezembro de 2023 só se conhece em dezembro de 2024, então quem usasse o modelo no
  começo de 2024 não teria esses rótulos. 2015 serve só de histórico.
- **Encoding e modelos (Aulas 25 e 26):** one-hot em categoria, RPA, mês e dia; target encoding em serviço e bairro;
  contagens e dias entram como estão (árvore não precisa de escala; "sem pedido anterior" fica vazio e a árvore aprende
  para que lado mandar). Árvore de decisão (profundidade até 12, folhas com 50 pedidos ou mais) e random forest com 100
  árvores, as duas com peso igual para as duas classes.
- **Modelo final:** depois da avaliação, os dois modelos foram retreinados com todos os pedidos rotulados, de
  {resumo['anos_treino'][0]} até {pd.Timestamp(resumo['modelo_final_ate']):%d/%m/%Y}
  ({metricas.numero(resumo['modelo_final_pedidos'])} pedidos), e os cortes das faixas foram refeitos no out-of-bag
  dele. É esse modelo que classifica a fila aberta e responde no simulador.
""")
    t = pd.DataFrame(resumo["taxa_por_ano"])
    t["uso"] = np.select([t.ano < resumo["anos_treino"][0], t.ano.between(*resumo["anos_treino"]), t.ano == ano_teste],
                         ["só histórico", "treino e modelo final", "teste e modelo final"],
                         "fora da avaliação; só no modelo final")
    st.dataframe(pd.DataFrame({"Ano do cadastro": t["ano"].astype(str), "Pedidos com rótulo": t["pedidos"].map(metricas.numero),
                               "Voltaram": t["taxa"].map(pct), "Uso": t["uso"]}), hide_index=True, width="stretch",
                 height=36 * (len(t) + 1) + 3)
    st.subheader("Limites")
    st.markdown(f"""
- **"Voltou" quer dizer "alguém pediu de novo".** Pode ser o problema que voltou depois de resolvido, o mesmo problema
  que nunca foi resolvido ou só um morador mais ativo. Para a gestão, os três pedem a mesma coisa: olhar a causa.
- **A virada de 2023 para 2024 da base aberta** mudou os códigos (corrigido pelo nome) e, ao que tudo indica, a grafia de
  parte dos endereços: só {pct(vizinhos.get(2024, np.nan))} dos endereços de 2024 aparecem em 2023, contra
  {pct(vizinhos.drop(2024, errors="ignore").loc[2017:].median())} na mediana dos outros pares de anos vizinhos. Por
  isso 2023 tem a taxa mais baixa da série, e o histórico dos pedidos de 2024 está subestimado. 2023 fica fora da
  avaliação.
- **Endereço sem histórico é o ponto fraco:** {pct(sem_hist['pct_das_reincidencias'])} das reincidências de
  {ano_teste} vieram de endereços sem pedido anterior, e ali a AUC é {num2(sem_hist['auc'])}.
- **As probabilidades não são calibradas** (peso igual entre as classes): a página mostra a faixa e a taxa real dela.
- **Triagem, não decisão.** O modelo aponta onde vale tratar a causa; quem decide é a gestão, ao lado do AHP.
""")
    st.caption("Código: `pipeline/reincidencia.py` (rótulo, treino e avaliação) e `src/reincidencia.py` (variáveis e "
               "auditoria). Saem do pipeline só agregados e os dois modelos; nenhum endereço ou `id_local`.")
