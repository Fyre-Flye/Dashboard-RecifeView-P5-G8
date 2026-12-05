"""Vínculo entre a base aberta do 156 e os pedidos do sistema da Emlurb (LAI), sem número de solicitação.

Uso, na raiz do repositório (alguns minutos):

    python -m pipeline.vinculo_lai

Entradas (NÃO versionadas): o dataset do grupo e as planilhas da LAI em data/raw/lai/ (ver pipeline/classificador.py).

O dataset do grupo não tem o número da solicitação do 156, e a LAI não tem endereço. As duas têm o dia do cadastro, o
nome do serviço e o bairro. O vínculo é feito em etapas:
1. Célula única: no mesmo dia, serviço e bairro há exatamente 1 pedido em cada base.
2. Data da movimentação: onde há vários, a data da última movimentação da base aberta escolhe o pedido da LAI que se
   movimentou naquele dia, quando a escolha é única dos dois lados (em rodadas, tirando os já vinculados).
3. Atributos herdados: onde continua ambíguo, mas todos os candidatos têm o mesmo tipo de entrada e quem pediu, esses
   dois atributos são herdados (sem dizer qual é o pedido).
Validação: a data da última movimentação da base aberta tem de aparecer nas movimentações do pedido vinculado, e a
situação daquela movimentação tem de ser a da base aberta.

Saídas:
- PRIVADA (data/raw/lai/, fora do Git): o vínculo pedido a pedido.
- Versionadas (data/clean/vinculo_lai/): só agregados. Cobertura e validação; o que a LAI diz dos pedidos que a base
  aberta mostra como abertos; o classificador de desfecho na fila aberta, por RPA, categoria e faixa (células com menos
  de MIN_CELULA pedidos ficam de fora); e o experimento que junta as variáveis das duas bases.
"""

import json
import re
import time
import unicodedata
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from pipeline import classificador as pc
from pipeline import reincidencia as pr
from src.classificador import ATRASADO, CANCELADO, CLASSES_DE_RISCO, VARIAVEIS, faixa_de_risco
from src.reincidencia import VARIAVEIS as VARIAVEIS_REINCIDENCIA
from src.reincidencia import VARIAVEIS_ALTA, VARIAVEIS_BAIXA, VARIAVEIS_NUMERICAS, VOLTA

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = RAIZ / "data" / "clean" / "vinculo_lai"
PRIVADO = RAIZ / "data" / "raw" / "lai" / "vinculo_aberto_lai.parquet"
MIN_CELULA = 10
RODADAS = 4
ANOS_LAI = (2021, 2025)
COLUNAS_ABERTO = ["id", "fonte", "ano", "data_abertura", "data_ult_movimento", "categoria", "servico", "bairro_oficial",
                  "rpa", "situacao", "arquivo_origem"]
CHAVE = ["dia", "s", "b"]


def normalizar(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto).upper())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", texto)).strip()


def ler_aberto(caminho: Path = pr.DATASET) -> pd.DataFrame:
    a = pd.read_csv(caminho, usecols=COLUNAS_ABERTO, dtype=str, low_memory=False)
    a = a[a["fonte"] == "156_EMLURB"].drop(columns="fonte").copy()
    a["dia"] = pd.to_datetime(a["data_abertura"], errors="coerce").dt.normalize()
    a["ult"] = pd.to_datetime(a["data_ult_movimento"], errors="coerce").dt.normalize()
    a = a[a["dia"].dt.year.between(ANOS_LAI[0] - 1, ANOS_LAI[1] + 1)]
    a["s"], a["b"] = a["servico"].map(normalizar), a["bairro_oficial"].map(normalizar)
    return a.reset_index(drop=True)


def preparar_lai(demandas: pd.DataFrame, movimentacoes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    lai = pc.montar_base(demandas, movimentacoes)
    lai["dia"] = lai["data_cadastro"].dt.normalize()
    lai["s"], lai["b"] = lai["servico_nome"].map(normalizar), lai["bairro"].map(normalizar)
    mov = movimentacoes.rename(columns={"Solic": "solic", "Situação": "sit_mov"})
    mov["solic"] = mov["solic"].str.replace(r"\.0$", "", regex=True)
    mov["dm"] = pd.to_datetime(mov["Data Mov"], format="%d/%m/%Y")
    mov = mov[["solic", "dm", "sit_mov"]].drop_duplicates(["solic", "dm"], keep="last")
    return lai, mov


def vincular(aberto: pd.DataFrame, lai: pd.DataFrame, mov: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pares 1 para 1 (id da base aberta, solic da LAI, etapa) e os atributos herdados dos casos ambíguos."""
    a = aberto[["id", *CHAVE, "ult", "situacao"]].copy()
    l = lai[["solic", *CHAVE, "tipo", "demandante"]].copy()
    a["na"] = a.groupby(CHAVE)["id"].transform("size")
    l["nl"] = l.groupby(CHAVE)["solic"].transform("size")
    pares = [a[a["na"] == 1].merge(l[l["nl"] == 1], on=CHAVE)[["id", "solic"]].assign(etapa="célula única")]
    for rodada in range(1, RODADAS + 1):
        feitos = pd.concat(pares)
        ra = a[~a["id"].isin(feitos["id"]) & a["ult"].notna()]
        rl = l[~l["solic"].isin(feitos["solic"])]
        c = (ra[["id", *CHAVE, "ult"]].merge(rl[["solic", *CHAVE]], on=CHAVE)
             .merge(mov[["solic", "dm"]], left_on=["solic", "ult"], right_on=["solic", "dm"]))
        c = c[c.groupby("id")["solic"].transform("size") == 1]
        c = c[c.groupby("solic")["id"].transform("size") == 1]
        if c.empty:
            break
        pares.append(c[["id", "solic"]].assign(etapa="data da movimentação"))
    vinculo = pd.concat(pares, ignore_index=True)

    resto = a[~a["id"].isin(vinculo["id"]) & a["ult"].notna()]
    livres = l[~l["solic"].isin(vinculo["solic"])]
    c = (resto[["id", *CHAVE, "ult"]].merge(livres[["solic", *CHAVE, "tipo", "demandante"]], on=CHAVE)
         .merge(mov[["solic", "dm"]], left_on=["solic", "ult"], right_on=["solic", "dm"]))
    c["td"] = c["tipo"] + "|" + c["demandante"]
    unanime = c[c.groupby("id")["td"].transform("nunique") == 1]
    herdados = unanime.groupby("id")[["tipo", "demandante"]].first().reset_index()
    return vinculo, herdados


def validar(vinculo: pd.DataFrame, aberto: pd.DataFrame, mov: pd.DataFrame) -> list[dict]:
    x = (vinculo.merge(aberto[["id", "ult", "situacao"]], on="id")
         .merge(mov, left_on=["solic", "ult"], right_on=["solic", "dm"], how="left"))
    x["data_bate"], x["situacao_bate"] = x["dm"].notna(), x["sit_mov"] == x["situacao"]
    t = x.groupby("etapa").agg(pares=("id", "size"), data_bate=("data_bate", "mean"),
                               situacao_bate=("situacao_bate", "mean")).reset_index()
    # referência: os mesmos pares embaralhados (o que o acaso daria)
    rng = np.random.default_rng(pc.SEMENTE)
    emb = x[["ult"]].assign(solic=rng.permutation(x["solic"].to_numpy()))
    acaso = emb.merge(mov[["solic", "dm"]], left_on=["solic", "ult"], right_on=["solic", "dm"], how="left")["dm"].notna()
    return t.to_dict("records") + [{"etapa": "acaso (pares embaralhados)", "pares": len(x),
                                    "data_bate": float(acaso.mean()), "situacao_bate": np.nan}]


def cobertura(aberto: pd.DataFrame, vinculo: pd.DataFrame, herdados: pd.DataFrame, lai: pd.DataFrame) -> dict:
    base = aberto[aberto["dia"].dt.year.between(*ANOS_LAI)]
    um_para_um = base["id"].isin(vinculo["id"])
    atributos = um_para_um | base["id"].isin(herdados["id"])
    por_ano = (pd.DataFrame({"ano": base["dia"].dt.year, "um_para_um": um_para_um, "atributos": atributos})
               .groupby("ano").mean().reset_index())
    return {"pedidos_aberto": len(base), "um_para_um": float(um_para_um.mean()), "com_tipo_e_quem_pediu": float(atributos.mean()),
            "lai_vinculada": float(lai["solic"].isin(vinculo["solic"]).mean()), "por_ano": por_ano.to_dict("records")}


def situacao_congelada(aberto: pd.DataFrame, vinculo: pd.DataFrame, lai: pd.DataFrame) -> pd.DataFrame:
    """Pedidos que o arquivo de 2025 da base aberta mostra como não atendidos: como estavam na LAI em 31/12/2025."""
    ab = aberto[(aberto["arquivo_origem"] == "156_2025") & (aberto["situacao"] != "ATENDIDA")]
    x = ab.merge(vinculo, on="id").merge(lai[["solic", "situacao"]].rename(columns={"situacao": "situacao_lai"}), on="solic")
    x["situacao_lai"] = np.where(x["situacao_lai"].isin(pc.SITUACOES_ABERTAS), "ainda aberto", x["situacao_lai"].str.lower())
    t = x.groupby(["categoria", "situacao_lai"]).size().rename("pedidos").reset_index()
    return t[t["pedidos"] >= MIN_CELULA]


def desfecho_na_fila(aberto: pd.DataFrame, vinculo: pd.DataFrame, lai: pd.DataFrame) -> pd.DataFrame:
    """O classificador de desfecho nos pedidos abertos da base aberta que a LAI também mostra abertos em 31/12/2025."""
    pasta = RAIZ / "data" / "clean" / "classificador"
    floresta = joblib.load(pasta / "floresta.joblib")
    limites = json.loads((pasta / "resumo.json").read_text(encoding="utf-8"))["limites_faixas"]
    ab = aberto[aberto["arquivo_origem"].isin(pr.ARQUIVOS_DA_FILA) & (aberto["situacao"] != "ATENDIDA")]
    x = (ab[["id", "categoria"]].assign(rpa_aberto=ab["rpa"]).merge(vinculo, on="id")
         .merge(lai, on="solic"))                                 # as variáveis do modelo vêm da LAI
    x = x[x["situacao"].isin(pc.SITUACOES_ABERTAS)]
    proba = pd.DataFrame(floresta.predict_proba(x[VARIAVEIS]), columns=floresta.classes_, index=x.index)
    linhas = []
    for c in CLASSES_DE_RISCO:
        faixa = [faixa_de_risco(p, limites[c]["medio"], limites[c]["alto"]) for p in proba[c]]
        t = pd.DataFrame({"risco_de": c, "rpa": x["rpa_aberto"].to_numpy(), "categoria": x["categoria"].to_numpy(),
                          "faixa": faixa, "pedidos": 1})
        linhas.append(t.groupby(["risco_de", "rpa", "categoria", "faixa"]).sum().reset_index())
    t = pd.concat(linhas)
    return t[t["pedidos"] >= MIN_CELULA]


def _auc_floresta(treino, teste, alvo_treino, alvo_teste, classe, **espec) -> float:
    m = pc.criar_floresta(**espec).fit(treino, alvo_treino)
    return float(roc_auc_score(alvo_teste == classe, m.predict_proba(teste)[:, list(m.classes_).index(classe)]))


def experimento(vinculo: pd.DataFrame, herdados: pd.DataFrame, lai: pd.DataFrame) -> list[dict]:
    """No subconjunto vinculado: quanto cada modelo ganha com as variáveis que só a outra base tem."""
    linhas = []
    # (1) reincidência + tipo de entrada e quem pediu
    rb = pr.montar_base(pr.ler_156())
    attrs = pd.concat([vinculo.merge(lai[["solic", "tipo", "demandante"]], on="solic")[["id", "tipo", "demandante"]],
                       herdados])
    r = rb.merge(attrs, on="id")
    r = r[r["reincidencia"].notna()]
    tr, te = r[r["ano"].between(2021, 2022)], r[r["ano"] == pr.ANO_TESTE]
    sem = dict(baixa=VARIAVEIS_BAIXA, alta=VARIAVEIS_ALTA, numericas=VARIAVEIS_NUMERICAS)
    com = dict(baixa=VARIAVEIS_BAIXA + ["tipo", "demandante"], alta=VARIAVEIS_ALTA, numericas=VARIAVEIS_NUMERICAS)
    xs = VARIAVEIS_REINCIDENCIA + ["tipo", "demandante"]
    linhas.append({"modelo": "Reincidência", "alvo": "volta", "treino": len(tr), "teste": len(te),
                   "auc_sem": _auc_floresta(tr[xs], te[xs], tr["reincidencia"], te["reincidencia"], VOLTA, **sem),
                   "auc_com": _auc_floresta(tr[xs], te[xs], tr["reincidencia"], te["reincidencia"], VOLTA, **com),
                   "o_que_entra": "tipo de entrada e quem pediu (LAI)"})
    # (2) desfecho + histórico do endereço
    prazos = pc.prazos_tipicos(lai[lai["ano"] < pc.ANO_TESTE])
    d = lai.assign(desfecho=pc.rotular(lai, prazos)).merge(vinculo, on="solic")
    d = d.merge(rb[["id", *VARIAVEIS_NUMERICAS]], on="id")      # só pedidos com número no endereço
    d = d[d["desfecho"].notna()]
    tr, te = d[d["ano"] < pc.ANO_TESTE], d[d["ano"] == pc.ANO_TESTE]
    xs = VARIAVEIS + VARIAVEIS_NUMERICAS
    for classe in (ATRASADO, CANCELADO):
        if (te["desfecho"] == classe).sum() < 50:
            continue
        linhas.append({"modelo": "Desfecho", "alvo": classe, "treino": len(tr), "teste": len(te),
                       "auc_sem": _auc_floresta(tr[xs], te[xs], tr["desfecho"], te["desfecho"], classe),
                       "auc_com": _auc_floresta(tr[xs], te[xs], tr["desfecho"], te["desfecho"], classe,
                                                numericas=VARIAVEIS_NUMERICAS),
                       "o_que_entra": "histórico do endereço (base aberta)"})
    return linhas


def main() -> None:
    inicio = time.time()
    SAIDA.mkdir(parents=True, exist_ok=True)
    print("lendo a base aberta e a LAI...")
    aberto = ler_aberto()
    lai, mov = preparar_lai(*pc.ler_planilhas())
    vinculo, herdados = vincular(aberto, lai, mov)
    vinculo.merge(lai[["solic", "tipo", "demandante"]], on="solic").to_parquet(PRIVADO, index=False)   # privado
    cob = cobertura(aberto, vinculo, herdados, lai)
    print(f"vínculo 1 para 1: {cob['um_para_um']:.1%} da base aberta 2021–2025; com tipo e quem pediu: "
          f"{cob['com_tipo_e_quem_pediu']:.1%}")
    situacao_congelada(aberto, vinculo, lai).to_csv(SAIDA / "situacao_congelada.csv", index=False)
    desfecho_na_fila(aberto, vinculo, lai).to_csv(SAIDA / "desfecho_na_fila.csv", index=False)
    print("experimento: cada modelo com as variáveis da outra base...")
    resumo = {"cobertura": cob, "validacao": validar(vinculo, aberto, mov),
              "experimento": experimento(vinculo, herdados, lai), "min_celula": MIN_CELULA,
              "minutos": round((time.time() - inicio) / 60, 1)}
    (SAIDA / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(resumo["experimento"], ensure_ascii=False, indent=1))
    print(f"pronto em {resumo['minutos']} min")


if __name__ == "__main__":
    main()
