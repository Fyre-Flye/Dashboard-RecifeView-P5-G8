"""Protótipo: o texto do chamado da Defesa Civil (SEDEC) diz o tipo de ocorrência? Primeiro passo do reencaminhamento.

Uso, na raiz do repositório (menos de 1 minuto):

    python -m pipeline.triagem_texto

Entrada (NÃO versionada): o dataset do grupo, data/raw/recifeview_demandas_recife_2012_2026.csv.xz. O texto da SEDEC
foi mascarado por heurística no dataset, mas a máscara não é garantida: ele é de uso interno do grupo.

Saídas (versionadas, em data/clean/triagem_texto/): SÓ métricas e matrizes de confusão (contagens por par de classes).
O modelo treinado e o vocabulário NÃO são salvos: o vocabulário sai do texto dos cidadãos, que nunca é publicado.

Por que a SEDEC e não a Câmara: na Câmara, o órgão e a categoria foram inferidos POR PALAVRA-CHAVE na própria ementa
(rótulo fraco). Treinar um modelo para prever, a partir da ementa, um rótulo que saiu da ementa seria circular: ele só
reaprenderia as palavras-chave do grupo. Na SEDEC, o rótulo (tipo de ocorrência) vem da Defesa Civil, depois do
atendimento, e o texto é o que se escreveu na abertura do chamado.

Desenho:
- Rótulo: o primeiro tipo de ocorrência registrado, agrupado em 6 classes. "Não há ocorrência para essa solicitação"
  fica de fora: a fração cresce de 27% (2014) para 81% (2023), o que parece mudança de registro, não do problema.
- Divisão temporal: treino com os chamados abertos até 2021, teste de 2022 a 2024.
- Modelos: TF-IDF (palavras e pares de palavras) + regressão logística, e TF-IDF + random forest (Aula 25).
- Referências: a classe mais comum e uma regra de palavras-chave escrita à mão (o método usado na Câmara).
"""

import json
import re
import time
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import Pipeline

RAIZ = Path(__file__).resolve().parents[1]
DATASET = RAIZ / "data" / "raw" / "recifeview_demandas_recife_2012_2026.csv.xz"
SAIDA = RAIZ / "data" / "clean" / "triagem_texto"
ULTIMO_ANO_TREINO = 2021
SEMENTE = 42

GRUPOS = {
    "IMOVEIS COM DANOS/RISCO": "imóvel com dano ou risco",
    "DESABAMENTO PARCIAL IMOVEIS": "desabamento de imóvel",
    "DESABAMENTO TOTAL IMOVEIS": "desabamento de imóvel",
    "DESLIZAMENTOS DE BARREIRAS": "deslizamento de barreira",
    "ARVORES EM RISCO": "árvore em risco ou tombada",
    "TOMBAMENTO DE ARVORES": "árvore em risco ou tombada",
    "MURO COM DANOS": "muro com dano",
    "ALAGAMENTOS": "alagamento",
    "IMOVEIS ALAGADOS": "alagamento",
}
CLASSES = tuple(sorted(set(GRUPOS.values())))
SEM_OCORRENCIA = "NAO HA OCORRENCIA PARA ESSA SOLICITACAO"

# Regra de referência: palavras escolhidas à mão (é o que se faria sem modelo). Vale a primeira que aparecer no texto;
# a ordem foi a de maior F1 entre as 720 possíveis, medida SÓ no treino, para a regra não ser um espantalho.
PALAVRAS_CHAVE = [
    ("alagamento", r"alag|inund"),
    ("árvore em risco ou tombada", r"arvore|galho"),
    ("deslizamento de barreira", r"barreira|desliz|encosta"),
    ("muro com dano", r"muro"),
    ("desabamento de imóvel", r"desab"),
    ("imóvel com dano ou risco", r"rachadura|fissura|imovel|casa|parede|laje|teto"),
]


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto).lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def ler_chamados(caminho: Path = DATASET) -> pd.DataFrame:
    df = pd.read_csv(caminho, usecols=["fonte", "ano", "texto", "rotulos_ocorrencia"], dtype=str, low_memory=False)
    s = df[(df["fonte"] == "SEDEC_CHAMADOS") & df["texto"].notna() & df["rotulos_ocorrencia"].notna()].copy()
    s["ano"] = pd.to_numeric(s["ano"], errors="coerce")
    s["primeiro_rotulo"] = s["rotulos_ocorrencia"].str.split(" | ", regex=False).str[0]
    return s.drop(columns=["fonte", "rotulos_ocorrencia"])


def regra_palavras_chave(textos: pd.Series, padrao: str) -> np.ndarray:
    normal = textos.map(normalizar)
    previsto = np.full(len(normal), padrao, dtype=object)
    decidido = np.zeros(len(normal), dtype=bool)
    for classe, regex in PALAVRAS_CHAVE:
        bate = normal.str.contains(regex, regex=True).to_numpy() & ~decidido
        previsto[bate], decidido = classe, decidido | bate
    return previsto


def criar_modelo(nome: str) -> Pipeline:
    tfidf = TfidfVectorizer(preprocessor=normalizar, ngram_range=(1, 2), min_df=5, max_features=40_000,
                            sublinear_tf=True)
    modelo = (LogisticRegression(max_iter=2000, C=4, class_weight="balanced") if nome == "Regressão logística" else
              RandomForestClassifier(n_estimators=200, min_samples_leaf=2, class_weight="balanced_subsample",
                                     n_jobs=-1, random_state=SEMENTE))
    return Pipeline([("tfidf", tfidf), ("modelo", modelo)])


def metricas(nome: str, real: pd.Series, previsto) -> tuple[pd.DataFrame, pd.DataFrame]:
    prec, rec, f1, sup = precision_recall_fscore_support(real, previsto, labels=list(CLASSES), zero_division=0)
    linhas = [{"modelo": nome, "classe": c, "precisao": prec[i], "recall": rec[i], "f1": f1[i], "suporte": int(sup[i])}
              for i, c in enumerate(CLASSES)]
    linhas.append({"modelo": nome, "classe": "média macro", "precisao": prec.mean(), "recall": rec.mean(),
                   "f1": f1.mean(), "suporte": int(sup.sum())})
    m = confusion_matrix(real, previsto, labels=list(CLASSES))
    matriz = pd.DataFrame([{"modelo": nome, "real": r, "previsto": p, "n": int(m[i, j])}
                           for i, r in enumerate(CLASSES) for j, p in enumerate(CLASSES)])
    return pd.DataFrame(linhas).assign(acuracia=accuracy_score(real, previsto)), matriz


def main() -> None:
    inicio = time.time()
    SAIDA.mkdir(parents=True, exist_ok=True)
    chamados = ler_chamados()
    sem_ocorrencia = chamados.groupby("ano")["primeiro_rotulo"].apply(lambda r: float((r == SEM_OCORRENCIA).mean()))
    base = chamados[chamados["primeiro_rotulo"].isin(GRUPOS)].assign(classe=lambda d: d["primeiro_rotulo"].map(GRUPOS))
    treino, teste = base[base["ano"] <= ULTIMO_ANO_TREINO], base[base["ano"] > ULTIMO_ANO_TREINO]
    print(f"treino {len(treino):,} (até {ULTIMO_ANO_TREINO}), teste {len(teste):,}")

    mais_comum = treino["classe"].value_counts().idxmax()
    resultados = [metricas(f"Sempre '{mais_comum}'", teste["classe"], np.full(len(teste), mais_comum)),
                  metricas("Palavras-chave", teste["classe"], regra_palavras_chave(teste["texto"], mais_comum))]
    for nome in ["Regressão logística", "Random forest"]:
        modelo = criar_modelo(nome).fit(treino["texto"], treino["classe"])
        resultados.append(metricas(nome, teste["classe"], modelo.predict(teste["texto"])))
        del modelo     # nem o modelo nem o vocabulário saem daqui

    pd.concat([m for m, _ in resultados]).to_csv(SAIDA / "metricas.csv", index=False)
    pd.concat([m for _, m in resultados]).to_csv(SAIDA / "matriz_confusao.csv", index=False)
    distribuicao = (base.assign(conjunto=np.where(base["ano"] <= ULTIMO_ANO_TREINO, "treino", "teste"))
                    .groupby(["conjunto", "classe"]).size().rename("n").reset_index())
    resumo = {
        "fonte": "Dataset do grupo: chamados da SEDEC (cópia de 09/03/2024), texto mascarado, uso interno",
        "chamados_com_texto_e_rotulo": len(chamados), "chamados_nas_6_classes": len(base),
        "treino": len(treino), "teste": len(teste),
        "anos_treino": [int(base["ano"].min()), ULTIMO_ANO_TREINO], "anos_teste": [ULTIMO_ANO_TREINO + 1,
                                                                                 int(base["ano"].max())],
        "fracao_sem_ocorrencia_por_ano": {int(k): v for k, v in sem_ocorrencia.items()},
        "distribuicao": distribuicao.to_dict("records"),
        "minutos": round((time.time() - inicio) / 60, 1),
    }
    (SAIDA / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    print(pd.concat([m for m, _ in resultados]).query("classe == 'média macro'")[["modelo", "f1", "acuracia"]])
    print(f"pronto em {resumo['minutos']} min")


if __name__ == "__main__":
    main()
