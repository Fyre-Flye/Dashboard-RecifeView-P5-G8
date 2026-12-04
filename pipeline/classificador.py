"""Treina e avalia o classificador de desfecho dos pedidos do 156 (bônus de modelagem preditiva).

Uso, na raiz do repositório (cerca de 2 minutos):

    python -m pipeline.classificador

Entrada (NÃO versionada): as planilhas da resposta da LAI da Emprel (13/11/2026), com os pedidos do sistema da
Emlurb de 2021 a 2025, copiadas para data/raw/lai/:
- PlanilhaDemandas2021-2025.xlsx
- PlanilhaMovimentacoes2021-2025Parte1.xlsx, Parte2 e Parte3

Saídas (versionadas, em data/clean/classificador/): métricas, matrizes de confusão, curvas ROC e PR, importância
das variáveis, faixas de risco, prazos típicos, opções e perfis para o simulador e os dois modelos treinados.
Só agregados: nenhuma saída tem um pedido individual (os perfis juntam pelo menos 10 pedidos iguais nas 8 variáveis)
nem o número da solicitação.

Desenho (Aulas 25 e 26):
- Alvo: desfecho em 3 classes (no prazo / atrasado ou parado / cancelado), tirado do próprio sistema.
  "Atrasado" = passou do p90 da categoria (prazo típico, calculado só no treino).
- Variáveis: só o que se sabe no cadastro. A empresa executora fica de fora: é atribuída depois e entrega o
  resultado (vazamento).
- Divisão temporal: treino 2021–2024, teste 2025 (treino no passado, teste no futuro).
- Encoding: one-hot nas variáveis de baixa cardinalidade, target encoding em serviço e bairro, dentro do Pipeline.
- Árvore de decisão (referência, auditável) e random forest (principal).
- Análise secundária: "vai atrasar?" (binário, sem os cancelados).
"""

import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (accuracy_score, average_precision_score, confusion_matrix, precision_recall_curve,
                             precision_recall_fscore_support, roc_auc_score, roc_curve)
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, TargetEncoder
from sklearn.tree import DecisionTreeClassifier

from src.classificador import (ATRASADO, CANCELADO, CLASSES, CLASSES_DE_RISCO, NO_PRAZO,
                               VARIAVEIS, VARIAVEIS_ALTA_CARDINALIDADE, VARIAVEIS_BAIXA_CARDINALIDADE,
                               importancia_por_variavel)

RAIZ = Path(__file__).resolve().parents[1]
PASTA_LAI = RAIZ / "data" / "raw" / "lai"
SAIDA = RAIZ / "data" / "clean" / "classificador"

DATA_REFERENCIA = pd.Timestamp("2025-12-31")   # última movimentação registrada nas planilhas
ANOS = (2021, 2025)
ANO_TESTE = 2025
SEMENTE = 42
MIN_ATENDIDOS_PARA_P90 = 30      # serviço com menos atendidos usa o p90 do grupo
RECALL_DA_FAIXA_MEDIA = 0.80     # médio + alto juntos devem pegar 80% dos casos reais (no treino)
MIN_PEDIDOS_POR_PERFIL = 10      # perfil da demonstração: só combinações que se repetem em 10 pedidos ou mais
SITUACOES_ABERTAS = ["CADASTRADA", "PREPARACAO", "EXECUCAO", "PENDENCIA", "FISCALIZACAO", "MONITORAMENTO",
                     "ANDAMENTO"]
RENOMEAR = {"Solic": "solic", "Data Cadastro": "data_cadastro", "Codigo Serviço": "servico",
            "Serviço": "servico_nome", "Grupo Servico": "grupo", "Bairro": "bairro", "RPA": "rpa", "Tipo": "tipo",
            "Demandante": "demandante", "Situação": "situacao"}


# --- Leitura e base ---------------------------------------------------------------------------------------------

def ler_planilhas(pasta: Path = PASTA_LAI) -> tuple[pd.DataFrame, pd.DataFrame]:
    demandas = pd.read_excel(pasta / "PlanilhaDemandas2021-2025.xlsx", dtype=str, engine="calamine")
    movimentacoes = pd.concat([pd.read_excel(p, dtype=str, engine="calamine")
                               for p in sorted(pasta.glob("PlanilhaMovimentacoes2021-2025Parte*.xlsx"))])
    return demandas, movimentacoes


def _primeiro_atendimento(movimentacoes: pd.DataFrame) -> pd.Series:
    m = movimentacoes[movimentacoes["Situação"] == "ATENDIDA"]
    solic = m["Solic"].str.replace(r"\.0$", "", regex=True)
    return pd.to_datetime(m["Data Mov"], format="%d/%m/%Y").groupby(solic).min()


def montar_base(demandas: pd.DataFrame, movimentacoes: pd.DataFrame,
                data_referencia: pd.Timestamp = DATA_REFERENCIA) -> pd.DataFrame:
    """Um pedido por linha, com as variáveis do cadastro, os dias até atender e a idade na data de referência."""
    b = demandas.rename(columns=RENOMEAR)[list(RENOMEAR.values())].copy()
    b["solic"] = b["solic"].str.replace(r"\.0$", "", regex=True)
    b = b.drop_duplicates("solic")
    b["data_cadastro"] = pd.to_datetime(b["data_cadastro"], format="%d/%m/%Y")
    b = b[b["data_cadastro"].dt.year.between(*ANOS)].copy()
    b["ano"] = b["data_cadastro"].dt.year
    b["dias_ate_atender"] = (b["solic"].map(_primeiro_atendimento(movimentacoes)) - b["data_cadastro"]).dt.days
    b["idade_na_referencia"] = (data_referencia - b["data_cadastro"]).dt.days
    b["mes"] = b["data_cadastro"].dt.month.astype(str)
    b["dia_semana"] = b["data_cadastro"].dt.dayofweek.astype(str)
    b["demandante"] = b["demandante"].fillna("").replace("", "NAO INFORMADO")
    for col, vazio in [("tipo", "SEM TIPO"), ("grupo", "SEM GRUPO"), ("bairro", "SEM BAIRRO"), ("rpa", "SEM RPA"),
                       ("servico", "SEM CODIGO"), ("servico_nome", "")]:
        b[col] = b[col].fillna(vazio).astype(str)
    return b.reset_index(drop=True)


# --- Rótulo -----------------------------------------------------------------------------------------------------

def prazos_tipicos(base_treino: pd.DataFrame) -> pd.DataFrame:
    """p90 dos dias até atender por serviço, só com os atendidos do treino (serviço pequeno herda o do grupo)."""
    at = base_treino[base_treino["situacao"] == "ATENDIDA"]
    por_servico = at.groupby("servico").agg(n_atendidos=("dias_ate_atender", "size"),
                                            p90_servico=("dias_ate_atender", lambda s: s.quantile(.9)))
    nomes = base_treino.groupby("servico").agg(servico_nome=("servico_nome", lambda s: s.mode().iat[0]),
                                               grupo=("grupo", lambda s: s.mode().iat[0]))
    t = nomes.join(por_servico)
    p90_grupo = at.groupby("grupo")["dias_ate_atender"].quantile(.9)
    usa_servico = t["n_atendidos"].fillna(0) >= MIN_ATENDIDOS_PARA_P90
    t["p90"] = t["p90_servico"].where(usa_servico, t["grupo"].map(p90_grupo))
    t["p90"] = t["p90"].fillna(at["dias_ate_atender"].quantile(.9))
    t["origem_p90"] = np.where(usa_servico, "serviço", "grupo")
    return t.reset_index()


def rotular(base: pd.DataFrame, prazos: pd.DataFrame) -> pd.Series:
    """Desfecho de cada pedido. Fica sem rótulo o pedido aberto que ainda está dentro do prazo (não se sabe)."""
    p90 = base["servico"].map(prazos.set_index("servico")["p90"])
    p90 = p90.fillna(prazos["p90"].median())
    rotulo = pd.Series(pd.NA, index=base.index, dtype="object")
    atendido = base["situacao"] == "ATENDIDA"
    aberto = base["situacao"].isin(SITUACOES_ABERTAS)
    rotulo[atendido & (base["dias_ate_atender"] <= p90)] = NO_PRAZO
    rotulo[atendido & (base["dias_ate_atender"] > p90)] = ATRASADO
    rotulo[aberto & (base["idade_na_referencia"] > p90)] = ATRASADO
    rotulo[base["situacao"] == "CANCELADA"] = CANCELADO
    return rotulo


# --- Modelos ----------------------------------------------------------------------------------------------------

def criar_preparo(baixa: list[str] = VARIAVEIS_BAIXA_CARDINALIDADE, alta: list[str] = VARIAVEIS_ALTA_CARDINALIDADE,
                  numericas: list[str] = ()) -> ColumnTransformer:
    """One-hot nas de baixa cardinalidade (rara vira 'outra') e target encoding nas de alta (Aula 26, pág. 15).

    `numericas` passam como estão (o modelo de reincidência usa contagens e dias; árvore não precisa de escala).
    """
    partes = [
        ("baixa", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=50, sparse_output=False), baixa),
        ("alta", TargetEncoder(cv=StratifiedKFold(5, shuffle=True, random_state=SEMENTE)), alta),
    ]
    if numericas:
        partes.append(("num", "passthrough", list(numericas)))
    return ColumnTransformer(partes)


def criar_arvore(baixa: list[str] = VARIAVEIS_BAIXA_CARDINALIDADE, alta: list[str] = VARIAVEIS_ALTA_CARDINALIDADE,
                 numericas: list[str] = ()) -> Pipeline:
    return Pipeline([("preparo", criar_preparo(baixa, alta, numericas)),
                     ("modelo", DecisionTreeClassifier(max_depth=12, min_samples_leaf=50, class_weight="balanced",
                                                       random_state=SEMENTE))])


def criar_floresta(com_oob: bool = False, baixa: list[str] = VARIAVEIS_BAIXA_CARDINALIDADE,
                   alta: list[str] = VARIAVEIS_ALTA_CARDINALIDADE, numericas: list[str] = ()) -> Pipeline:
    return Pipeline([("preparo", criar_preparo(baixa, alta, numericas)),
                     ("modelo", RandomForestClassifier(n_estimators=100, max_depth=18, min_samples_leaf=50,
                                                       max_features="sqrt", class_weight="balanced_subsample",
                                                       oob_score=com_oob, n_jobs=-1, random_state=SEMENTE))])


# --- Avaliação --------------------------------------------------------------------------------------------------

def _amostrar_curva(x: np.ndarray, y: np.ndarray, pontos: int = 200) -> tuple[np.ndarray, np.ndarray]:
    idx = np.unique(np.linspace(0, len(x) - 1, min(pontos, len(x))).astype(int))
    return x[idx], y[idx]


def avaliar(analise: str, nome_modelo: str, modelo: Pipeline, x_treino, y_treino, x_teste, y_teste,
            classes: tuple[str, ...]) -> dict[str, pd.DataFrame]:
    """Métricas da Aula 26 no teste: matriz de confusão, acurácia, precisão, recall, F1, ROC e PR por classe."""
    previsto = modelo.predict(x_teste)
    proba = pd.DataFrame(modelo.predict_proba(x_teste), columns=modelo.classes_)
    prec, rec, f1, sup = precision_recall_fscore_support(y_teste, previsto, labels=list(classes), zero_division=0)
    acuracia_teste = accuracy_score(y_teste, previsto)
    acuracia_treino = accuracy_score(y_treino, modelo.predict(x_treino))
    linhas, curvas = [], []
    for i, c in enumerate(classes):
        alvo = (y_teste == c).to_numpy()
        auc, ap = roc_auc_score(alvo, proba[c]), average_precision_score(alvo, proba[c])
        linhas.append({"analise": analise, "modelo": nome_modelo, "classe": c, "precisao": prec[i], "recall": rec[i],
                       "f1": f1[i], "suporte": int(sup[i]), "auc_roc": auc, "area_pr": ap, "prevalencia": alvo.mean()})
        fpr, tpr, _ = roc_curve(alvo, proba[c])
        p, r, _ = precision_recall_curve(alvo, proba[c])
        for tipo, (x, y) in [("roc", _amostrar_curva(fpr, tpr)), ("pr", _amostrar_curva(r[::-1], p[::-1]))]:
            curvas.append(pd.DataFrame({"analise": analise, "modelo": nome_modelo, "classe": c, "curva": tipo,
                                        "x": x, "y": y}))
    linhas.append({"analise": analise, "modelo": nome_modelo, "classe": "média macro", "precisao": prec.mean(),
                   "recall": rec.mean(), "f1": f1.mean(), "suporte": int(sup.sum()),
                   "auc_roc": np.mean([r["auc_roc"] for r in linhas]), "area_pr": np.nan, "prevalencia": np.nan})
    metricas = pd.DataFrame(linhas).assign(acuracia_teste=acuracia_teste, acuracia_treino=acuracia_treino)
    matriz = confusion_matrix(y_teste, previsto, labels=list(classes))
    matriz = pd.DataFrame([{"analise": analise, "modelo": nome_modelo, "real": r, "previsto": p, "n": int(matriz[i, j])}
                           for i, r in enumerate(classes) for j, p in enumerate(classes)])
    return {"metricas": metricas, "matriz": matriz, "curvas": pd.concat(curvas, ignore_index=True)}


def linha_de_referencia(analise: str, y_treino: pd.Series, y_teste: pd.Series,
                        classes: tuple[str, ...]) -> pd.DataFrame:
    """'Chutar sempre a classe mais comum do treino': o piso que os modelos precisam superar."""
    chute = y_treino.value_counts().idxmax()
    previsto = pd.Series(chute, index=y_teste.index)
    prec, rec, f1, sup = precision_recall_fscore_support(y_teste, previsto, labels=list(classes), zero_division=0)
    return pd.DataFrame([{"analise": analise, "modelo": f"Sempre '{chute}'", "classe": "média macro",
                          "precisao": prec.mean(), "recall": rec.mean(), "f1": f1.mean(), "suporte": int(sup.sum()),
                          "auc_roc": 0.5, "area_pr": np.nan, "prevalencia": np.nan,
                          "acuracia_teste": accuracy_score(y_teste, previsto), "acuracia_treino": np.nan}])


def faixas_de_risco(floresta: Pipeline, y_treino: pd.Series, proba_teste: pd.DataFrame,
                    y_teste: pd.Series, classes: tuple[str, ...] = CLASSES_DE_RISCO) -> tuple[pd.DataFrame, dict]:
    """Cortes baixo / médio / alto escolhidos nas previsões fora da amostra (OOB) do treino, conferidos no teste.

    Alto: o corte que equilibra precisão e recall (maior F1). Médio: o corte em que médio + alto pegam 80% dos casos.
    """
    oob = pd.DataFrame(floresta.named_steps["modelo"].oob_decision_function_, columns=floresta.classes_,
                       index=y_treino.index).dropna()
    linhas, limites = [], {}
    for c in classes:
        alvo = (y_treino.loc[oob.index] == c).to_numpy()
        p, r, cortes = precision_recall_curve(alvo, oob[c])
        f1 = 2 * p[:-1] * r[:-1] / np.clip(p[:-1] + r[:-1], 1e-12, None)
        alto = float(cortes[np.argmax(f1)])
        medio = float(cortes[np.where(r[:-1] >= RECALL_DA_FAIXA_MEDIA)[0].max()])
        limites[c] = {"medio": min(medio, np.nextafter(alto, -np.inf)), "alto": alto}
        faixa = pd.cut(proba_teste[c], [-np.inf, limites[c]["medio"], alto, np.inf], right=False,
                       labels=["baixo", "médio", "alto"])
        real = (y_teste == c)
        for nome in ["baixo", "médio", "alto"]:
            na_faixa = faixa == nome
            linhas.append({"classe": c, "faixa": nome, "pedidos_teste": int(na_faixa.sum()),
                           "pct_dos_pedidos": float(na_faixa.mean()),
                           "taxa_real": float(real[na_faixa].mean()) if na_faixa.any() else np.nan,
                           "pct_dos_casos_reais": float((real & na_faixa).sum() / real.sum())})
    return pd.DataFrame(linhas), limites


# --- Execução ---------------------------------------------------------------------------------------------------

def _opcoes_do_simulador(treino: pd.DataFrame, prazos: pd.DataFrame) -> dict:
    servicos = (treino.groupby("servico").size().rename("n").reset_index()
                .merge(prazos[["servico", "servico_nome", "grupo", "p90"]], on="servico")
                .sort_values("n", ascending=False))
    bairros = treino.groupby("bairro")["rpa"].agg(lambda s: s.mode().iat[0]).reset_index()
    return {"servicos": servicos.to_dict("records"),
            "bairros": bairros.sort_values("bairro").to_dict("records"),
            "tipos": treino["tipo"].value_counts().index.tolist(),
            "demandantes": treino["demandante"].value_counts().index.tolist()}


def perfis_de_teste(teste: pd.DataFrame, por_classe: int = 30) -> pd.DataFrame:
    """Perfis reais de 2025 para a demonstração e a auditoria, sem nenhum pedido individual.

    Um perfil é uma combinação das 8 variáveis do modelo que se repete em pelo menos MIN_PEDIDOS_POR_PERFIL pedidos
    de 2025. Todos os pedidos de um perfil recebem a mesma previsão e a mesma trilha da árvore; o perfil leva só a
    contagem de cada desfecho real. `desfecho` é o mais comum no perfil.
    """
    contagem = (teste.groupby(VARIAVEIS)["desfecho"].value_counts().unstack(fill_value=0)
                .reindex(columns=list(CLASSES), fill_value=0))
    contagem["n"] = contagem.sum(axis=1)
    perfis = contagem[contagem["n"] >= MIN_PEDIDOS_POR_PERFIL].reset_index()
    perfis["desfecho"] = perfis[list(CLASSES)].idxmax(axis=1)
    nomes = teste.groupby("servico")["servico_nome"].agg(lambda s: s.mode().iat[0])
    perfis["servico_nome"] = perfis["servico"].map(nomes)
    amostras = [g.sample(min(por_classe, len(g)), random_state=SEMENTE) for _, g in perfis.groupby("desfecho")]
    return pd.concat(amostras).reset_index(drop=True)


def main() -> None:
    inicio = time.time()
    SAIDA.mkdir(parents=True, exist_ok=True)
    print("lendo as planilhas da LAI...")
    base = montar_base(*ler_planilhas())
    treino_bruto = base[base["ano"] < ANO_TESTE]
    prazos = prazos_tipicos(treino_bruto)
    base["desfecho"] = rotular(base, prazos)
    rotulada = base[base["desfecho"].notna()]
    treino, teste = rotulada[rotulada["ano"] < ANO_TESTE], rotulada[rotulada["ano"] == ANO_TESTE]
    x_tr, y_tr, x_te, y_te = treino[VARIAVEIS], treino["desfecho"], teste[VARIAVEIS], teste["desfecho"]
    print(f"{len(rotulada):,} pedidos com desfecho: treino {len(treino):,} (2021–2024), teste {len(teste):,} (2025)")

    resultados, importancias = [], []
    referencias = [linha_de_referencia("desfecho", y_tr, y_te, CLASSES)]
    arvore = criar_arvore().fit(x_tr, y_tr)
    resultados.append(avaliar("desfecho", "Árvore de decisão", arvore, x_tr, y_tr, x_te, y_te, CLASSES))
    print("árvore pronta; treinando a floresta (desfecho)...")
    floresta = criar_floresta(com_oob=True).fit(x_tr, y_tr)
    resultados.append(avaliar("desfecho", "Random forest", floresta, x_tr, y_tr, x_te, y_te, CLASSES))
    for nome, m in [("Árvore de decisão", arvore), ("Random forest", floresta)]:
        importancias.append(importancia_por_variavel(m).rename("importancia").reset_index()
                            .rename(columns={"index": "variavel"}).assign(analise="desfecho", modelo=nome))
    proba_teste = pd.DataFrame(floresta.predict_proba(x_te), columns=floresta.classes_, index=y_te.index)
    faixas, limites = faixas_de_risco(floresta, y_tr, proba_teste, y_te)

    print("análise secundária: vai atrasar? (sem os cancelados)...")
    binario = (NO_PRAZO, ATRASADO)
    sem_cancelados_tr, sem_cancelados_te = y_tr != CANCELADO, y_te != CANCELADO
    xb_tr, yb_tr, xb_te, yb_te = (x_tr[sem_cancelados_tr], y_tr[sem_cancelados_tr],
                                  x_te[sem_cancelados_te], y_te[sem_cancelados_te])
    referencias.append(linha_de_referencia("vai atrasar", yb_tr, yb_te, binario))
    for nome, m in [("Árvore de decisão", criar_arvore()), ("Random forest", criar_floresta())]:
        m.fit(xb_tr, yb_tr)
        resultados.append(avaliar("vai atrasar", nome, m, xb_tr, yb_tr, xb_te, yb_te, binario))
        importancias.append(importancia_por_variavel(m).rename("importancia").reset_index()
                            .rename(columns={"index": "variavel"}).assign(analise="vai atrasar", modelo=nome))

    # Sem as duas variáveis que só o sistema da Emlurb tem: quanto o modelo perderia só com a base aberta do 156.
    so_base_aberta = [v for v in VARIAVEIS_BAIXA_CARDINALIDADE if v not in ("tipo", "demandante")]
    reduzida = criar_floresta(baixa=so_base_aberta).fit(xb_tr, yb_tr)
    auc_reduzida = roc_auc_score(yb_te == ATRASADO, reduzida.predict_proba(xb_te)[:, list(reduzida.classes_).index(ATRASADO)])

    pd.concat([r["metricas"] for r in resultados] + referencias).to_csv(SAIDA / "metricas.csv", index=False)
    pd.concat([r["matriz"] for r in resultados]).to_csv(SAIDA / "matriz_confusao.csv", index=False)
    pd.concat([r["curvas"] for r in resultados]).to_csv(SAIDA / "curvas.csv", index=False)
    pd.concat(importancias).to_csv(SAIDA / "importancia.csv", index=False)
    faixas.to_csv(SAIDA / "faixas_de_risco.csv", index=False)
    # p90 próprio só onde ele é usado (30 atendidos ou mais): com poucos pedidos, seria quase um pedido individual.
    prazos.assign(p90_servico=prazos["p90_servico"].where(prazos["origem_p90"] == "serviço")).to_csv(
        SAIDA / "prazos_tipicos.csv", index=False)
    perfis_de_teste(teste).to_parquet(SAIDA / "perfis_teste.parquet", index=False)
    joblib.dump(arvore, SAIDA / "arvore.joblib", compress=3)
    oob_acuracia = float(floresta.named_steps["modelo"].oob_score_)
    del floresta.named_steps["modelo"].oob_decision_function_   # 400 mil linhas de probabilidade: não vão para o painel
    joblib.dump(floresta, SAIDA / "floresta.joblib", compress=3)
    distribuicao = (rotulada.assign(conjunto=np.where(rotulada["ano"] < ANO_TESTE, "treino", "teste"))
                    .groupby(["conjunto", "desfecho"]).size().rename("n").reset_index())
    resumo = {
        "fonte": "Resposta da LAI da Emprel (13/11/2026): pedidos do sistema da Emlurb cadastrados de 2021 a 2025",
        "data_referencia": str(DATA_REFERENCIA.date()), "pedidos_na_base": len(base),
        "pedidos_com_desfecho": len(rotulada), "treino": len(treino), "teste": len(teste),
        "distribuicao": distribuicao.to_dict("records"), "limites_faixas": limites,
        "oob_acuracia_floresta": oob_acuracia, "auc_vai_atrasar_so_base_aberta": auc_reduzida,
        "opcoes_simulador": _opcoes_do_simulador(treino, prazos), "minutos": round((time.time() - inicio) / 60, 1),
    }
    (SAIDA / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"pronto em {resumo['minutos']} min")


if __name__ == "__main__":
    main()
