"""Treina a estimativa de item raro: a chance de valer 10 ex ou mais, só pelos atributos, sem gastar busca no trade.

Aprende com os itens que o avaliador já pesquisou (dados/itens.json) e grava os pesos em dados/estimativa.json.
O corte sai de itens que o modelo NÃO viu (validação cruzada): o maior que não descarta nenhum de 1/10 de divine ou mais,
e nunca descarta mais da metade. Uso: python ferramentas/treinar_estimativa.py
"""
import json
import os
import sys
import time

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import avaliador as a

VALE, CARO, MAX_PULA = 10, 37, 0.5


def treinar(Z, Y, l=3.0, peso=4.0):
    b, R = np.zeros(Z.shape[1]), np.eye(Z.shape[1]) * l
    R[0, 0] = 0
    w = np.where(Y > 0, peso, 1.0)
    for _ in range(30):
        q = 1 / (1 + np.exp(-Z @ b))
        b -= np.linalg.solve((Z * (w * q * (1 - q))[:, None]).T @ Z + R, Z.T @ (w * (q - Y)) + R @ b)
    return b


def chance(Z, b):
    return 1 / (1 + np.exp(-Z @ b))


def main():
    X, y, h = [], [], []
    for x in a.ler_json(a.ARQ_ITENS, []):
        p, l = x.get("preco") or {}, x["lido"]
        if not a.da_para_estimar(l) or p.get("estado") != "ok":
            continue
        X.append(a.tracos(a.ler_item(x["texto"]) or l))
        y.append(p.get("ex") or 0)
        h.append(x["hora"])
    if len(X) < 200:
        print("poucos itens para aprender:", len(X))
        return
    nomes = list(X[0])
    A, y, h = np.array([[f[k] for k in nomes] for f in X]), np.array(y), np.array(h)
    Y = (y >= VALE).astype(float)
    mu, sd = A.mean(0), A.std(0) + 1e-9
    Z = np.c_[np.ones(len(A)), (A - mu) / sd]
    regra = np.array([a.sempre_busca(f) for f in X])        # estes vão ao trade de qualquer jeito
    rodadas = []
    for semente in range(5):
        o, s = np.random.default_rng(semente).permutation(len(Y)), np.zeros(len(Y))
        for k in range(10):
            te = o[k::10]
            s[te] = chance(Z[te], treinar(Z[np.setdiff1d(o, te)], Y[np.setdiff1d(o, te)]))
        rodadas.append(np.where(regra, 1.0, s))
    s = np.median(rodadas, 0)
    corte = float(min(np.quantile(s, MAX_PULA), s[y >= CARO].min() * 0.98))
    fora = s < corte
    # a prova mais dura: treina só com os antigos e testa nos 25% mais novos
    o = np.argsort(h)
    n = int(len(o) * 0.75)
    sn = np.where(regra[o[n:]], 1.0, chance(Z[o[n:]], treinar(Z[o[:n]], Y[o[:n]])))
    yn = y[o[n:]]
    med = {"itens": len(y), "valem": int(Y.sum()), "pula": round(float(fora.mean()), 3),
           "perde": int((fora & (y >= VALE)).sum()), "perde_caro": int((fora & (y >= CARO)).sum()),
           "maior_perdido": round(float(y[fora].max()), 1) if fora.any() else 0,
           "novos": {"itens": len(yn), "valem": int((yn >= VALE).sum()), "pula": round(float((sn < corte).mean()), 3),
                     "perde": int(((sn < corte) & (yn >= VALE)).sum()),
                     "maior_perdido": round(float(yn[sn < corte].max()), 1) if (sn < corte).any() else 0}}
    b = treinar(Z, Y)
    # o preço na hora (faixa), enquanto o trade não responde
    L, liga = np.log(np.maximum(y, 1)), lambda i: np.linalg.solve(Z[i].T @ Z[i] + np.eye(Z.shape[1]) * 8, Z[i].T @ L[i])
    diz = np.exp(Z[o[n:]] @ liga(o[:n])) >= VALE
    med["na_hora"] = {"diz_bom": int(diz.sum()), "era_bom": int((diz & (yn >= VALE)).sum()),
                      "diz_barato": int((~diz).sum()), "era_barato": int((~diz & (yn < VALE)).sum())}
    a.gravar_json(a.ARQ_ESTIMATIVA, {"hora": time.time(), "nomes": nomes, "media": mu.tolist(), "desvio": sd.tolist(),
                                     "pesos": b.tolist(), "pesos_preco": liga(np.arange(len(y))).tolist(), "corte": corte, "medido": med})
    print("corte", round(corte, 3), json.dumps(med))


if __name__ == "__main__":
    main()
