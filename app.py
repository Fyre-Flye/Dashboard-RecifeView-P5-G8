import streamlit as st

from src.componentes import CSS_PLACAS
from src.config import AVISO_IA
from src.filtros import desenhar_barra_lateral

st.set_page_config(page_title="RecifeView · Demandas do Recife", page_icon="assets/recifeview_icone.png",
                   layout="wide")
st.logo("assets/recifeview_wordmark.png", icon_image="assets/recifeview_icone.png", size="large")
st.html(CSS_PLACAS)   # placas e blocos iguais em todas as páginas
# Mais conteúdo por tela: o Streamlit reserva muito espaço no topo e entre blocos. Ajuste só de espaçamento.
st.html("""<style>
.stMainBlockContainer {padding-top: 3.6rem; padding-bottom: 2rem;}
.stMainBlockContainer h1 {padding-top: .25rem; padding-bottom: .5rem;}
.stMainBlockContainer h2, .stMainBlockContainer h3 {padding-top: .6rem; padding-bottom: .3rem;}
@media (max-width: 640px) {.stMainBlockContainer {padding-left: 1rem; padding-right: 1rem; padding-top: 3.6rem;}}
</style>""")

pagina = st.navigation({
    "Visão Geral": [
        st.Page("views/war_room.py", title="Painel Geral", icon=":material/dashboard:", default=True),
        st.Page("views/inicio.py", title="Achados", icon=":material/lightbulb:", url_path="achados"),
    ],
    "Onde o Pedido se Perde": [
        st.Page("views/retorno.py", title="Retorno e Fragmentação", icon=":material/call_split:"),
        st.Page("views/reincidencia.py", title="Reincidência", icon=":material/repeat:"),
        st.Page("views/prazos.py", title="Prazos", icon=":material/schedule:"),
    ],
    "Onde Agir Primeiro": [
        st.Page("views/territorio.py", title="Território", icon=":material/map:"),
        st.Page("views/prioridade.py", title="Prioridade (AHP)", icon=":material/low_priority:"),
        st.Page("views/chuva.py", title="Chuva e Carga (estudo)", icon=":material/rainy:"),
        st.Page("views/classificador.py", title="Classificador de Desfecho", icon=":material/model_training:"),
        st.Page("views/reincidencia_classificador.py", title="Previsão de Reincidência", icon=":material/autorenew:"),
    ],
    "Referência": [
        st.Page("views/sobre.py", title="Sobre os Dados", icon=":material/info:"),
        st.Page("views/validacao.py", title="Testes e Validação", icon=":material/fact_check:"),
    ],
})

SEM_FILTROS = {"Painel Geral": "O Painel Geral mostra a cidade inteira num dia, com os pesos padrão do AHP: os "
                               "filtros não se aplicam aqui e voltam a valer nas outras páginas.",
               "Sobre os Dados": "Esta página descreve o dataset inteiro: os filtros não se aplicam aqui.",
               "Chuva e Carga (estudo)": "Estudo da cidade inteira, por semana: os filtros não se aplicam aqui.",
               "Testes e Validação": "Esta página registra testes e feedback da cidade inteira: os filtros não se aplicam aqui.",
               "Classificador de Desfecho": "O classificador usa os pedidos do sistema da Emlurb (LAI), da cidade "
                                            "inteira, de 2021 a 2025: os filtros não se aplicam aqui.",
               "Previsão de Reincidência": "O modelo usa o 156 da cidade inteira, de 2015 a 2026: os filtros não se "
                                           "aplicam aqui."}
desenhar_barra_lateral(SEM_FILTROS.get(pagina.title))
pagina.run()

st.divider()
st.caption(AVISO_IA + " Projetos 5 · CESAR School · 2026.2 · Grupo 08 · trilha AVD.")
