"""Chance de o craft dar certo e a receita mais barata, para itens do PoE2.

Entra: a base, o item level, o que já está no item e quais atributos são bons. Sai: cada receita com custo e chance.
Regras usadas (patch 1.0): raro tem até 3 prefixos e 3 sufixos (joia 2 e 2); não repete atributo do mesmo grupo; a moeda Greater não
deixa vir tier de nível abaixo de 35 e a Perfect abaixo de 50 (se o atributo não tem tier tão alto, vem o melhor dele).
"""
import random

PISO = {"": 0, "Greater ": 35, "Perfect ": 50}


def sorteaveis(pool, ilvl, piso, alvos):
    """Cada atributo possível: (peso, (chance de sair BOM, chance de sair FORTE), lado, grupos).
    alvos = ({nomes: mínimo para BOM}, {nomes: mínimo para FORTE}); forte é sempre bom também."""
    r = []
    for m in pool:
        ts = [t for t in m["t"] if t[0] <= ilvl and t[1]]
        altos = [t for t in ts if t[0] >= piso]
        ts = altos or ts[-1:]
        if not ts:
            continue
        w = sum(t[1] for t in ts)
        ch = tuple(sum(t[1] * passa(t[2], a[tuple(m["n"])]) for t in ts) / w if tuple(m["n"]) in a else 0 for a in alvos)
        r.append((w, ch, m["l"], frozenset(m["g"]) or frozenset(m["n"])))
    return r


def minimo_forte(m, ilvl):
    """O menor valor do 3º melhor tier que esse item level alcança."""
    ts = [t for t in m["t"] if t[0] <= ilvl and t[1]][-3:]
    f = [(v if isinstance(v, list) else [v, v]) for v in ts[0][2]] if ts else []
    return sum(x[0] for x in f) / len(f) if f else 0


def passa(valores, mn):
    """Parte da faixa do tier que chega no mínimo. 'Adiciona X a Y' compara pela média."""
    f = [(v if isinstance(v, list) else [v, v]) for v in valores]
    if not f:
        return 1.0
    lo, hi = sum(x[0] for x in f) / len(f), sum(x[-1] for x in f) / len(f)
    if lo >= mn:
        return 1.0
    return 0.0 if hi < mn else (hi - mn) / (hi - lo)


def encher(passos, livre, usados, n=12000, semente=1):
    """passos = [(sorteáveis, lado obrigatório ou None)]. Devolve {(prefixos bons, sufixos bons, prefixos fortes, sufixos fortes): chance}."""
    rnd, c = random.Random(semente), {}
    for _ in range(n):
        liv, us, k = dict(livre), set(usados), {"P": 0, "S": 0, "fP": 0, "fS": 0}
        for lista, lado in passos:
            op = [x for x in lista if liv[x[2]] > 0 and (not lado or x[2] == lado) and not (x[3] & us)]
            if not op:
                continue
            x = rnd.choices(op, [o[0] for o in op])[0]
            liv[x[2]] -= 1
            us |= x[3]
            d = rnd.random()
            k[x[2]] += d < x[1][0]
            k["f" + x[2]] += d < x[1][1]
        ch = (k["P"], k["S"], k["fP"], k["fS"])
        c[ch] = c.get(ch, 0) + 1
    return {k: v / n for k, v in c.items()}


def grupos_do_item(pool, nomes):
    """Os grupos ocupados pelos atributos que o item já tem. nomes = [(linha, linha), ...], uma tupla por atributo."""
    us = set()
    for n in nomes:
        for m in pool:
            if set(m["n"]) == set(n):
                us |= frozenset(m["g"]) or frozenset(m["n"])
                break
    return us


def receitas_raro(pool, ilvl, livre, usados, alvos, px):
    """Encher os espaços de um RARO. px(nome) -> preço em exalted ou None."""
    n, saida = livre["P"] + livre["S"], []
    for q, piso in PISO.items():
        orbe = q + "Exalted Orb"
        if px(orbe) is None:
            continue
        lista = sorteaveis(pool, ilvl, piso, alvos)
        for lado, omen in ((None, None), ("P", "Omen of Sinistral Exaltation"), ("S", "Omen of Dextral Exaltation")):
            if lado and (not livre["P"] or not livre["S"] or px(omen) is None
                         or not any(b[0] and l == lado for _, b, l, _ in lista)):
                continue        # com um lado só livre o Exalted já cai nele: o Omen seria dinheiro fora
            k, passos, custo = livre[lado] if lado else n, [], 0
            resta = k
            while resta:
                dois = resta >= 2 and px("Omen of Greater Exaltation") is not None \
                    and px("Omen of Greater Exaltation") < px(orbe) + (px(omen) if lado else 0)
                itens = ([omen] if lado else []) + (["Omen of Greater Exaltation"] if dois else []) + [orbe]
                if passos and passos[-1]["itens"] == itens:
                    passos[-1]["vezes"] += 1
                else:
                    passos.append({"itens": itens, "vezes": 1, "poe": 2 if dois else 1, "lado": lado})
                custo += sum(px(i) for i in itens)
                resta -= 2 if dois else 1
            saida.append({"custo": custo, "dist": encher([(lista, lado)] * k, livre, usados), "passos": passos})
    return saida


def receitas_magico(pool, base, ilvl, livre, usados, alvos, px, essencias, branco=False):
    """De branco ou mágico até raro cheio. livre já conta os 3 e 3 do raro; num mágico com 1 atributo, a Augmentation põe o outro."""
    tem, saida = 6 - livre["P"] - livre["S"], []
    for q, piso in PISO.items():
        nomes = {k: q + k for k in ("Orb of Transmutation", "Orb of Augmentation", "Regal Orb", "Exalted Orb")}
        if any(px(x) is None for x in nomes.values()):
            continue
        lista = sorteaveis(pool, ilvl, piso, alvos)
        inicio, sorteios = [], []
        if branco:
            inicio.append({"itens": [nomes["Orb of Transmutation"]], "vezes": 1, "poe": 1, "lado": None})
            sorteios.append((lista, None))
        if tem < 2:
            inicio.append({"itens": [nomes["Orb of Augmentation"]], "vezes": 1, "poe": 1, "lado": None})
            # a mágica tem 1 prefixo e 1 sufixo: o que falta é o do lado vazio
            lado = None if branco else ("P" if livre["P"] == 3 else "S")
            sorteios.append((lista, lado))
        caminhos = [([nomes["Regal Orb"]], [(lista, None)], 0)]
        for e in essencias:
            alvo = e["b"].get(base)
            m = next((m for m in pool if alvo and m["id"] == alvo[0]), None)
            if not m or px(e["n"]) is None or (frozenset(m["g"]) & usados) or not livre[m["l"]] or tuple(m["n"]) not in alvos[0]:
                continue
            vale = [t for t in m["t"] if t[0] == alvo[1]]
            ch = [passa(vale[0][2], a[tuple(m["n"])]) for a in alvos] if vale else [0]
            if ch[0] >= 0.5:
                certo = (1.0, tuple(ch), m["l"], frozenset(m["g"]))
                caminhos.append(([e["n"]], [([certo], None)], 1))
        for itens, meio, eh_ess in caminhos:
            antes = [] if eh_ess and branco else sorteios       # com essência o branco só precisa da Transmutation
            ini = inicio[:1] if eh_ess and branco else ([] if eh_ess else inicio)
            if eh_ess:
                antes = sorteios[:1] if branco else []
            feitos = tem + len(antes) + 1
            resta = 6 - feitos
            dois = resta // 2 if px("Omen of Greater Exaltation") is not None and px("Omen of Greater Exaltation") < px(nomes["Exalted Orb"]) else 0
            passos = ini + [{"itens": itens, "vezes": 1, "poe": 1, "lado": None}]
            if dois:
                passos = passos + [{"itens": ["Omen of Greater Exaltation", nomes["Exalted Orb"]], "vezes": dois, "poe": 2, "lado": None}]
            if resta - 2 * dois:
                passos = passos + [{"itens": [nomes["Exalted Orb"]], "vezes": resta - 2 * dois, "poe": 1, "lado": None}]
            custo = sum(px(i) * p["vezes"] for p in passos for i in p["itens"])
            # a essência entra primeiro no sorteio só para garantir o lugar dela
            ordem = (meio + antes if eh_ess else antes + meio) + [(lista, None)] * resta
            saida.append({"custo": custo, "dist": encher(ordem, livre, usados, 6000), "passos": passos})
    return saida
