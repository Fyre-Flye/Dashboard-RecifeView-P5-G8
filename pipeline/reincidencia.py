"""Treina e avalia o classificador de reincidência do 156: este problema vai voltar ao mesmo lugar?

Uso, na raiz do repositório (alguns minutos):

    python -m pipeline.reincidencia

Entrada (NÃO versionada): o dataset do grupo, a mesma da preparação do painel:
- data/raw/recifeview_demandas_recife_2012_2026.csv.xz

Saídas (versionadas, em data/clean/reincidencia/): métricas, matrizes de confusão, curvas ROC e PR, importância das
variáveis, faixas de risco, a taxa real por histórico do endereço, a fila aberta por faixa (contagens por bairro,
categoria e serviço), as opções do simulador e os dois modelos treinados. Só agregados: nenhuma saída leva endereço,
`id_local`, protocolo ou um pedido individual.

Desenho (Aulas 25 e 26, com o que o desafio da Prefeitura pede):
- Alvo: outro pedido do MESMO serviço no MESMO endereço entre 30 e 365 dias depois do cadastro ("volta").
  Antes de 30 dias é duplicidade ou o mesmo problema ainda aberto (N3). Só pedidos com número no endereço: sem ele,
  o `id_local` é a rua inteira.
- Chave: endereço + NOME do serviço. Os códigos de serviço da base aberta mudaram em 2024 (lâmpada apagada era 25
  e virou 55), e a chave pelo código partia o histórico ao meio na virada de 2023 para 2024.
- Variáveis: só o que se sabe no cadastro, incluindo o histórico do endereço ATÉ o dia anterior (pedidos do mesmo
  dia não contam: costumam ser o mesmo pedido em dobro).
- Divisão temporal com intervalo: treino 2016–2022, teste 2024. 2023 fica de fora porque o rótulo de um pedido de
  dezembro de 2023 só se conhece em dezembro de 2024: quem usasse o modelo no começo de 2024 não o teria.
  2015 serve só de histórico. Pedido sem um ano inteiro de acompanhamento na base fica sem rótulo.
- Referências: "sempre não volta" e a regra simples "volta se o endereço já teve pedido do mesmo serviço".
- Árvore de decisão (auditável) e random forest (principal). Faixas de risco nas previsões fora da amostra (OOB).
- Modelo final: depois da avaliação, os dois modelos são retreinados com todos os pedidos que já têm rótulo
  (2016 até um ano antes do fim da base) e classificam a fila aberta do 156.
"""

import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_fscore_support, roc_auc_score

from pipeline import classificador as pc
from src.classificador import faixa_de_risco, importancia_por_variavel, nos_na_arvore
from src.reincidencia import (CLASSES, JANELA_DIAS, NAO_VOLTA, VARIAVEIS, VARIAVEIS_ALTA, VARIAVEIS_BAIXA,
                              VARIAVEIS_NUMERICAS, VOLTA, faixa_de_historico)

RAIZ = Path(__file__).resolve().parents[1]
DATASET = RAIZ / "data" / "raw" / "recifeview_demandas_recife_2012_2026.csv.xz"
SAIDA = RAIZ / "data" / "clean" / "reincidencia"

ANO_INICIO_HISTORICO = 2015     # mesma janela da reincidência do painel; 2012–2014 usam outra tabela de serviços
ANOS_TREINO = (2016, 2022)
ANO_TESTE = 2024
MIN_PEDIDOS_POR_PERFIL = 10     # perfil da demonstração: só combinações com 10 pedidos ou mais no teste...
MIN_ENDERECOS_POR_PERFIL = 5     # ...vindos de 5 endereços ou mais (um endereço crônico sozinho não vira perfil)
ARQUIVOS_DA_FILA = ["156_2025", "156_2026"]     # a mesma fila aberta do Painel Geral
COLUNAS = ["id", "fonte", "ano", "data_abertura", "categoria", "servico_codigo", "servico", "bairro_oficial", "rpa",
           "situacao", "id_local", "numero_informado", "arquivo_origem"]


def ler_156(caminho: Path = DATASET) -> pd.DataFrame:
    """Pedidos do 156 com número no endereço, a partir de 2015, com a RPA completada pelo bairro."""
    df = pd.read_csv(caminho, usecols=COLUNAS, dtype=str, low_memory=False)
    df = df[(df["fonte"] == "156_EMLURB") & (df["numero_informado"] == "True") & df["id_local"].notna()
            & df["servico"].notna()].drop(columns=["fonte", "numero_informado"])
    df["data_abertura"] = pd.to_datetime(df["data_abertura"], errors="coerce")
    df = df[df["data_abertura"].dt.year >= ANO_INICIO_HISTORICO].copy()
    df["categoria"] = df["categoria"].replace({"TERRAPLANAGEN": "TERRAPLENAGEM", "TERRAPLANAGEM": "TERRAPLENAGEM"})
    df["rpa"] = df["rpa"].where(df["rpa"] != "Não informada")
    rpa_do_bairro = df.dropna(subset=["rpa", "bairro_oficial"]).groupby("bairro_oficial")["rpa"].agg(
        lambda s: s.mode().iat[0])
    df["rpa"] = df["rpa"].fillna(df["bairro_oficial"].map(rpa_do_bairro))
    return df.reset_index(drop=True)


def montar_base(df: pd.DataFrame) -> pd.DataFrame:
    """Variáveis do cadastro, histórico do endereço até o dia anterior e o rótulo (volta / não volta / sem rótulo)."""
    d = df.copy()
    d["dia"] = d["data_abertura"].dt.normalize()
    d["chave"] = d["id_local"] + "|" + d["servico"]
    # Histórico: pedidos em dias ANTERIORES (rank "min" dá o mesmo número a todos os pedidos do mesmo dia).
    d["pedidos_antes_servico"] = d.groupby("chave")["dia"].rank(method="min").astype(int) - 1
    d["pedidos_antes_endereco"] = d.groupby("id_local")["dia"].rank(method="min").astype(int) - 1
    dias = d[["chave", "dia"]].drop_duplicates().sort_values(["chave", "dia"])
    dias["dias_desde_anterior"] = dias.groupby("chave")["dia"].diff().dt.days
    d = d.merge(dias, on=["chave", "dia"], how="left")

    # Rótulo: existe pedido da mesma chave entre dia + 30 e dia + 365? Busca binária numa linha do tempo única,
    # com cada chave deslocada para o seu próprio trecho (as chaves não se misturam).
    codigo = pd.factorize(d["chave"])[0].astype(np.int64)
    t = (d["dia"] - pd.Timestamp("2000-01-01")).dt.days.to_numpy(np.int64) + codigo * 100_000
    ordenado = np.sort(t)
    inicio = np.searchsorted(ordenado, t + JANELA_DIAS[0], side="left")
    fim = np.searchsorted(ordenado, t + JANELA_DIAS[1], side="right")
    ultimo_dia = d["dia"].max()
    acompanhado = d["dia"] + pd.Timedelta(days=JANELA_DIAS[1]) <= ultimo_dia
    d["reincidencia"] = np.where(fim > inicio, VOLTA, NAO_VOLTA)
    d["reincidencia"] = d["reincidencia"].where(acompanhado)

    d["ano"] = d["dia"].dt.year
    d["mes"] = d["dia"].dt.month.astype(str)
    d["dia_semana"] = d["dia"].dt.dayofweek.astype(str)
    d["bairro"] = d["bairro_oficial"]
    for c in VARIAVEIS_BAIXA + VARIAVEIS_ALTA:
        d[c] = d[c].fillna("NAO INFORMADO").astype(str)
    return d


def regra_simples(analise: str, x_teste: pd.DataFrame, y_teste: pd.Series) -> pd.DataFrame:
    """'Volta se o endereço já teve pedido do mesmo serviço': o que dá para fazer sem modelo."""
    previsto = np.where(x_teste["pedidos_antes_servico"] > 0, VOLTA, NAO_VOLTA)
    prec, rec, f1, sup = precision_recall_fscore_support(y_teste, previsto, labels=list(CLASSES), zero_division=0)
    linhas = [{"analise": analise, "modelo": "Regra: já teve pedido", "classe": c, "precisao": prec[i],
               "recall": rec[i], "f1": f1[i], "suporte": int(sup[i]),
               "auc_roc": roc_auc_score(y_teste == VOLTA, x_teste["pedidos_antes_servico"]) if c == VOLTA else np.nan,
               "area_pr": np.nan, "prevalencia": float((y_teste == c).mean())} for i, c in enumerate(CLASSES)]
    linhas.append({"analise": analise, "modelo": "Regra: já teve pedido", "classe": "média macro",
                   "precisao": prec.mean(), "recall": rec.mean(), "f1": f1.mean(), "suporte": int(sup.sum()),
                   "auc_roc": linhas[1]["auc_roc"], "area_pr": np.nan, "prevalencia": np.nan})
    return pd.DataFrame(linhas).assign(acuracia_teste=float((previsto == y_teste).mean()), acuracia_treino=np.nan)


def taxa_por_historico(teste: pd.DataFrame) -> pd.DataFrame:
    """No teste: quantos voltaram, por número de pedidos anteriores do mesmo serviço no endereço."""
    grupo = teste["pedidos_antes_servico"].map(faixa_de_historico)
    t = teste.groupby(grupo)["reincidencia"].agg(pedidos="size", voltaram=lambda s: int((s == VOLTA).sum()))
    t["taxa"] = t["voltaram"] / t["pedidos"]
    return t.rename_axis("pedidos_antes").reset_index()


def sem_historico_no_teste(x_teste: pd.DataFrame, y_teste: pd.Series, p_volta: pd.Series, limites: dict) -> dict:
    """O que o modelo acrescenta à regra: entre os pedidos sem nenhum pedido anterior (a regra diz sempre
    'não volta'), quantos voltam e quantos deles o modelo põe nas faixas média ou alta."""
    sem = (x_teste["pedidos_antes_servico"] == 0).to_numpy()
    real = (y_teste == VOLTA).to_numpy()
    p = p_volta.to_numpy()
    marcado = p >= limites["medio"]
    return {"pedidos": int(sem.sum()), "voltaram": int(real[sem].sum()),
            "pct_das_reincidencias": float(real[sem].sum() / real.sum()),
            "auc": float(roc_auc_score(real[sem], p[sem])),
            "marcados_medio_ou_alto": int(marcado[sem].sum()),
            "reincidencias_marcadas": int((marcado & real)[sem].sum()),
            "taxa_real_nos_marcados": float(real[sem & marcado].mean()),
            "taxa_real_nos_nao_marcados": float(real[sem & ~marcado].mean())}


def perfis_de_teste(teste: pd.DataFrame, arvore, floresta, limites: dict, por_classe: int = 30) -> pd.DataFrame:
    """Perfis reais do teste para o sorteio da página, sem nenhum pedido individual nem endereço.

    Um perfil é serviço + bairro + faixa de histórico (nenhum, 1, 2, 3 a 4, 5 a 9, 10 ou mais pedidos anteriores do
    mesmo serviço no endereço) com pelo menos MIN_PEDIDOS_POR_PERFIL pedidos de MIN_ENDERECOS_POR_PERFIL endereços
    diferentes (a contagem de endereços não sai do pipeline). Ele leva só contagens e um "pedido típico"
    (moda das categorias, mediana dos números), que é o que os modelos de AVALIAÇÃO (treino 2016–2022) classificam.
    A trilha da árvore vai como (coluna, valor, corte) para a página escrever as perguntas.
    """
    t = teste.assign(historico=teste["pedidos_antes_servico"].map(faixa_de_historico))
    moda = lambda s: s.mode().iat[0]
    chave = ["servico", "bairro", "historico"]
    perfis = t.groupby(chave).agg(
        n=("reincidencia", "size"), voltaram=("reincidencia", lambda s: int((s == VOLTA).sum())),
        enderecos=("id_local", "nunique"),
        categoria=("categoria", moda), rpa=("rpa", moda), mes=("mes", moda), dia_semana=("dia_semana", moda),
    )
    # Números do pedido típico: mediana entre ENDEREÇOS (um endereço crônico com centenas de pedidos não domina).
    numeros = ["pedidos_antes_servico", "dias_desde_anterior", "pedidos_antes_endereco"]
    tipico = t.groupby(chave + ["id_local"])[numeros].median().groupby(level=chave).median()
    perfis = perfis.join(tipico).reset_index()
    for c in ["pedidos_antes_servico", "pedidos_antes_endereco"]:
        perfis[c] = perfis[c].round().astype(int)
    perfis = perfis[(perfis["n"] >= MIN_PEDIDOS_POR_PERFIL) & (perfis["enderecos"] >= MIN_ENDERECOS_POR_PERFIL)]
    perfis = perfis.drop(columns="enderecos")
    perfis["pedidos_antes_endereco"] = perfis[["pedidos_antes_endereco", "pedidos_antes_servico"]].max(axis=1)
    perfis["mais_comum"] = np.where(perfis["voltaram"] * 2 > perfis["n"], VOLTA, NAO_VOLTA)
    amostra = pd.concat([g.sample(min(por_classe, len(g)), random_state=pc.SEMENTE)
                         for _, g in perfis.groupby("mais_comum")]).reset_index(drop=True)
    x = amostra[VARIAVEIS]
    amostra["p_floresta"] = floresta.predict_proba(x)[:, list(floresta.classes_).index(VOLTA)]
    amostra["p_arvore"] = arvore.predict_proba(x)[:, list(arvore.classes_).index(VOLTA)]
    amostra["previsto_floresta"] = floresta.predict(x)
    amostra["previsto_arvore"] = arvore.predict(x)
    amostra["faixa"] = [faixa_de_risco(p, limites[VOLTA]["medio"], limites[VOLTA]["alto"]) for p in amostra["p_floresta"]]
    amostra["trilha"] = [json.dumps([[c, None if np.isnan(v) else v, corte] for c, v, corte in
                                     nos_na_arvore(arvore, x.iloc[[i]], VARIAVEIS)]) for i in range(len(x))]
    return amostra


def fila_aberta(base: pd.DataFrame, floresta, limites: dict) -> pd.DataFrame:
    """Pedidos abertos dos arquivos de 2025 e 2026, com número no endereço, contados por faixa de risco."""
    abertos = base[base["arquivo_origem"].isin(ARQUIVOS_DA_FILA) & (base["situacao"] != "ATENDIDA")]
    p = floresta.predict_proba(abertos[VARIAVEIS])[:, list(floresta.classes_).index(VOLTA)]
    faixa = [faixa_de_risco(v, limites[VOLTA]["medio"], limites[VOLTA]["alto"]) for v in p]
    t = pd.DataFrame({"rpa": abertos["rpa"].to_numpy(), "bairro_oficial": abertos["bairro"].to_numpy(),
                      "categoria": abertos["categoria"].to_numpy(), "servico": abertos["servico"].to_numpy(),
                      "faixa": faixa, "abertos": 1})
    return t.groupby(["rpa", "bairro_oficial", "categoria", "servico", "faixa"]).sum().reset_index()


def enderecos_repetidos_por_ano(base: pd.DataFrame) -> list[dict]:
    """Que fração dos endereços de cada ano já aparecia no ano anterior. Uma queda brusca denuncia mudança na
    grafia dos endereços da base aberta (o `id_local` é calculado sobre o endereço escrito)."""
    locais = base.groupby("ano")["id_local"].agg(set)
    return [{"ano": int(a), "fracao": len(locais[a] & locais[a - 1]) / len(locais[a])}
            for a in locais.index if a - 1 in locais.index]


def _opcoes_do_simulador(treino: pd.DataFrame) -> dict:
    servicos = (treino.groupby("servico").agg(n=("servico", "size"),
                                              categoria=("categoria", lambda s: s.mode().iat[0]),
                                              taxa=("reincidencia", lambda s: float((s == VOLTA).mean())))
                .query("n >= 200").sort_values("n", ascending=False).reset_index())
    bairros = treino.groupby("bairro")["rpa"].agg(lambda s: s.mode().iat[0]).reset_index()
    return {"servicos": servicos.to_dict("records"),
            "bairros": bairros[bairros["bairro"] != "NAO INFORMADO"].sort_values("bairro").to_dict("records")}


def main() -> None:
    inicio = time.time()
    SAIDA.mkdir(parents=True, exist_ok=True)
    print("lendo o dataset (156 com número no endereço)...")
    base = montar_base(ler_156())
    rotulada = base[base["reincidencia"].notna()]
    treino = rotulada[rotulada["ano"].between(*ANOS_TREINO)]
    teste = rotulada[rotulada["ano"] == ANO_TESTE]
    x_tr, y_tr, x_te, y_te = treino[VARIAVEIS], treino["reincidencia"], teste[VARIAVEIS], teste["reincidencia"]
    print(f"treino {len(treino):,} ({ANOS_TREINO[0]}–{ANOS_TREINO[1]}), teste {len(teste):,} ({ANO_TESTE}); "
          f"voltam: {(y_tr == VOLTA).mean():.1%} no treino, {(y_te == VOLTA).mean():.1%} no teste")

    a = "reincidencia"
    espec = dict(baixa=VARIAVEIS_BAIXA, alta=VARIAVEIS_ALTA, numericas=VARIAVEIS_NUMERICAS)
    referencias = [pc.linha_de_referencia(a, y_tr, y_te, CLASSES), regra_simples(a, x_te, y_te)]
    arvore = pc.criar_arvore(**espec).fit(x_tr, y_tr)
    resultados = [pc.avaliar(a, "Árvore de decisão", arvore, x_tr, y_tr, x_te, y_te, CLASSES)]
    print("árvore pronta; treinando a floresta...")
    floresta = pc.criar_floresta(com_oob=True, **espec).fit(x_tr, y_tr)
    resultados.append(pc.avaliar(a, "Random forest", floresta, x_tr, y_tr, x_te, y_te, CLASSES))
    importancias = [importancia_por_variavel(m, VARIAVEIS).rename("importancia").reset_index()
                    .rename(columns={"index": "variavel"}).assign(analise=a, modelo=nome)
                    for nome, m in [("Árvore de decisão", arvore), ("Random forest", floresta)]]
    proba_teste = pd.DataFrame(floresta.predict_proba(x_te), columns=floresta.classes_, index=y_te.index)
    faixas, limites = pc.faixas_de_risco(floresta, y_tr, proba_teste, y_te, classes=(VOLTA,))
    oob_avaliacao = float(floresta.named_steps["modelo"].oob_score_)
    sem_historico = sem_historico_no_teste(x_te, y_te, proba_teste[VOLTA], limites[VOLTA])

    # Modelo final: tudo o que já tem rótulo. Os cortes das faixas são refeitos no OOB do modelo final.
    print("retreinando com todos os pedidos rotulados (modelo final)...")
    final = rotulada[rotulada["ano"] >= ANOS_TREINO[0]]
    arvore_final = pc.criar_arvore(**espec).fit(final[VARIAVEIS], final["reincidencia"])
    floresta_final = pc.criar_floresta(com_oob=True, **espec).fit(final[VARIAVEIS], final["reincidencia"])
    oob_final = pd.DataFrame(floresta_final.named_steps["modelo"].oob_decision_function_,
                             columns=floresta_final.classes_, index=final.index).dropna()
    _, limites_finais = pc.faixas_de_risco(floresta_final, final["reincidencia"], oob_final,
                                           final["reincidencia"].loc[oob_final.index], classes=(VOLTA,))
    fila = fila_aberta(base, floresta_final, limites_finais)

    pd.concat([r["metricas"] for r in resultados] + referencias).to_csv(SAIDA / "metricas.csv", index=False)
    pd.concat([r["matriz"] for r in resultados]).to_csv(SAIDA / "matriz_confusao.csv", index=False)
    pd.concat([r["curvas"] for r in resultados]).to_csv(SAIDA / "curvas.csv", index=False)
    pd.concat(importancias).to_csv(SAIDA / "importancia.csv", index=False)
    faixas.to_csv(SAIDA / "faixas_de_risco.csv", index=False)
    taxa_por_historico(teste).to_csv(SAIDA / "taxa_por_historico.csv", index=False)
    perfis_de_teste(teste, arvore, floresta, limites).to_parquet(SAIDA / "perfis_teste.parquet", index=False)
    fila.to_csv(SAIDA / "fila_aberta_por_faixa.csv", index=False)
    joblib.dump(arvore_final, SAIDA / "arvore.joblib", compress=3)
    oob_final_score = float(floresta_final.named_steps["modelo"].oob_score_)
    del floresta_final.named_steps["modelo"].oob_decision_function_   # uma linha por pedido: não vai para o painel
    joblib.dump(floresta_final, SAIDA / "floresta.joblib", compress=3)

    por_ano = (rotulada.groupby("ano")["reincidencia"].agg(pedidos="size", taxa=lambda s: float((s == VOLTA).mean()))
               .reset_index())
    resumo = {
        "fonte": "Dataset do grupo (dados abertos do 156/Emlurb), pedidos com número no endereço",
        "ultimo_dia_na_base": str(base["dia"].max().date()),
        "janela_dias": list(JANELA_DIAS),
        "pedidos_com_numero": len(base), "pedidos_com_rotulo": len(rotulada),
        "treino": len(treino), "teste": len(teste), "anos_treino": list(ANOS_TREINO), "ano_teste": ANO_TESTE,
        "modelo_final_pedidos": len(final),
        "modelo_final_ate": str(final["dia"].max().date()),
        "taxa_por_ano": por_ano.to_dict("records"),
        "limites_faixas_avaliacao": limites, "limites_faixas": limites_finais,
        "sem_historico": sem_historico,
        "enderecos_no_ano_anterior": enderecos_repetidos_por_ano(base),
        "oob_acuracia_avaliacao": oob_avaliacao, "oob_acuracia_final": oob_final_score,
        "fila_aberta_total": int(fila["abertos"].sum()),
        "opcoes_simulador": _opcoes_do_simulador(final),
        "minutos": round((time.time() - inicio) / 60, 1),
    }
    (SAIDA / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"pronto em {resumo['minutos']} min")


if __name__ == "__main__":
    main()
