"""Filtro de mapas do Tieta (29/12): NeverSink 4 (1.0.3a) + preço do dia. 30/12, ele: "só preciso saber qual item tem valor e qual não tem";
nada aqui é escolhido pela build dele.

Ele reclamava de pegar única de 1 ex e pular coisa boa. A causa: o 'Duelista mapas (limpo)' era de 26/12 e usava a lista de
únicas de 11/12 (faltavam 103), então mostrava única de 0,3 ex com som e escondia base de The Wanderer (2.222 ex).
Cor por VALOR, a mesma para moeda, runa, gema e única (ele pediu em 29/12: "algo bom por valores"). Faixas em FAIXAS.
Moeda: vale a pilha inteira. Única: o filtro só vê a BASE, então conta o valor médio do que cai nela, pelo tanto à venda.
Única comum fica no banco a 1 chaos (~22 ex) por ser o mínimo que pedem: por isso o som começa em 40 ex.
  python filtro_mapas.py <pasta do NeverSink> <outro filtro atual, para conferir os nomes>
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filtro_endgame as fe
import filtro_simulador as s
from filtro_neversink import CLASSE, FORTE, QUIETO, SOME, bloco, limpa, nomes
a = fe.a
NOME = "Tieta Mega Brain - Farm do Mirror.filter"      # nome que ele escolheu (29/12); o jogo aberto não lista nome novo, por isso vai também no antigo
# ele tem as abas Currency, Augment e Expedition (24/12): o que vai nelas não ocupa espaço, então vale pegar a partir de 1 ex
CARO, ORBE_MIN, PILHAS = 10, 3, (1, 2, 3, 5, 10, 20)      # 01/01: "três exalta cada, é lixo". Era 5 e 1
PILHA_MIN = 40      # coisa barata só aparece se a PILHA inteira pagar isto (5 essências de 3,7 = 18 ex ele chamou de lixo)
COM_ABA = {"Currency"}      # só orbe segue no piso baixo: ele reclamou em 26/12 quando a Vaal sumiu
MINI = QUIETO.replace("FontSize 34", "FontSize 32") + "\tDisableDropSound True\n"



def estilo(letra, borda, fundo, tam, resto):
    return f"\tSetTextColor {letra} 255\n\tSetBorderColor {borda} 255\n\tSetBackgroundColor {fundo} 250\n\tSetFontSize {tam}\n" + resto


MUDO = "\tDisableDropSound True\n"
VARIAVEL_MIN, VARIAVEL_CHANCE, UNICA_MOSTRA = 40, 0.01, 20       # base com uma cara escondida no meio nunca some
UNICA_SOM = 60      # 31/12: Greentusk "vale" 54 ex no poe.ninja e saía por 19 no trade, com 10 mil à venda. 2 chaos (45 a 55 ex) é preço de prateleira
GEMA_MIN = 20      # 30/12: ele riu da Support 5 de 6 ex e reclamou da Skill 19 de 15 ex; gema não empilha
CHANCE_SOM, PREMIO = 0.25, 10      # 30/12: apita se 1 em 4 daquela base vale 40 ex, ou se uma delas passa de 10 divines (Gnashing Sash na Wide Belt)
TIRADOS = ["Perfect Essence of Insulation", "Greater Essence of Sorcery"]      # 01/01: ele mandou tirar; quase não vende, o preço do site engana (1 ex no jogo)
SEM_PRECO = ["Linen Wraps", "Raider Plate", "Effigial Tower Shield", "Smithing Hammer"]      # têm única sem preço conhecido: mostra


def faixas(div):
    return [("1 divine ou mais", div, estilo("220 0 0", "220 0 0", "255 255 255", 45, "\tPlayAlertSound 6 300\n\tPlayEffect Red\n\tMinimapIcon 0 Red Star\n")),
            ("100 ex ou mais", 100, estilo("255 255 255", "220 150 255", "120 20 170", 45, "\tPlayAlertSound 1 300\n\tPlayEffect Purple\n\tMinimapIcon 0 Purple Diamond\n")),
            ("40 ex ou mais", 40, estilo("0 0 0", "255 255 255", "28 200 180", 42, "\tPlayAlertSound 2 200\n\tPlayEffect Cyan\n\tMinimapIcon 1 Cyan Square\n")),
            ("10 ex ou mais, sem som", CARO, estilo("28 200 180", "28 200 180", "10 30 30", 36, MUDO)),
            ("menos de 10 ex, sem som", 0, estilo("150 160 160", "70 80 80", "15 15 15", 30, MUDO))]


def cala_encaixe(ns):
    """Encaixe a mais ou qualidade alta em QUALQUER base: perde o alarme, porque o preço entra em regras_branca (31/12). Só em branca e azul:
    o raro Tier 5 com encaixe a mais caía aqui e ficava mudo. Qualidade 21+ em base qualquer pede 3 ex: a regra sai."""
    novo = ns
    for tier in ("oversockt2s2", "oversockt2s3", "overqual1q1", "chancingoverqual"):
        novo, n = re.subn(r"(\$tier->" + tier + r" [^\n]*\n)(.*?)\tSetFontSize.*?(?=\n\s*\n|\n#)", lambda m: m[1] + m[2].replace("Rarity Normal Magic Rare", "Rarity Normal Magic") + MINI.rstrip("\n"),
                          novo, count=1, flags=re.S)
        if n != 1:
            sys.exit("não achei no NeverSink: " + tier)
    novo, n = re.subn(r"(?m)^Show # [^\n]*\$tier->overqual1q2 [^\n]*\n(?:\t[^\n]*\n)+", "", novo)
    if n != 1:
        sys.exit("não achei no NeverSink: overqual1q2")
    # equipamento Tier 3 sem identificar também perde o alarme (era o caso da Molten Shortsword do print)
    partes = re.split(r"(?m)^(?=(?:Show|Hide)\b)", novo)
    for i, b in enumerate(partes):
        if re.search(r"(?m)^\tUnidentifiedItemTier >= 3\s*$", b) and b.startswith("Show"):
            b = re.sub(r"(?m)^\t(?:Set\w+|PlayAlertSound|PlayEffect|MinimapIcon) .*\n", "", b)
            linhas = b.split("\n")
            k = max(x for x, l in enumerate(linhas) if l.startswith("\t"))
            partes[i] = "\n".join(linhas[:k + 1] + MINI.rstrip("\n").split("\n") + linhas[k + 1:])
    return "".join(partes)


def citados(txt):
    return set(re.findall(r'"([^"]+)"', "\n".join(l for l in txt.splitlines() if l.strip().startswith("BaseType"))))


EQUIPO = ('Class == "Amulets" "Belts" "Body Armours" "Boots" "Bows" "Bucklers" "Crest Shields" "Crossbows" "Daggers" "Foci" "Gloves" "Helmets" '
          '"One Hand Maces" "One Hand Swords" "Quarterstaves" "Quivers" "Rings" "Sceptres" "Spears" "Staves" "Talismans" "Targes" "Tower Shields" '
          '"Traps" "Two Hand Maces" "Two Hand Swords" "Wands"')


# Medido em 30/12 nas peças que ele copiou (quantas valiam 40 ex ou mais): bota 10 de 33, armadura 7 de 36, luva 4 de 21, anel 9 de 54,
# amuleto 4 de 27, cajado 3 de 15, espada de duas mãos 4 de 20. Cinto 2 de 40, elmo 1 de 29, as outras armas perto de zero.
# 01/01, com 900 peças copiadas: escudo grande 2 de 6 e maça de duas mãos 2 de 9 entram; elmo (2 de 59) perde o som do Tier 4.
PAGA = 'Class == "Amulets" "Belts" "Body Armours" "Boots" "Gloves" "Rings" "Staves" "Tower Shields" "Two Hand Maces" "Two Hand Swords"'
# nenhuma de 161 raras destas classes chegou a 40 ex: Tier 5 aparece sem som, Tier 3 e 4 somem
NUNCA = ('Class == "Bows" "Bucklers" "Crossbows" "Daggers" "One Hand Maces" "One Hand Swords" "Quarterstaves" "Quivers" "Sceptres" "Spears" '
         '"Talismans" "Traps" "Wands"')
# azuis: nenhuma de 102 destas chegou a 40 ex. Joalheria, lança, espada de uma mão, varinha e escudo ficam com o som do NeverSink.
AZUL_NUNCA = ('Class == "Body Armours" "Boots" "Bows" "Bucklers" "Crossbows" "Daggers" "Gloves" "Helmets" "One Hand Maces" "Sceptres" "Traps" '
              '"Two Hand Swords"')
JOIA = 'Class == "Amulets" "Rings"'      # 31/12: cinto Tier 3 sem identificar pede menos de 1 ex (só 2 de 40 dele valiam 40), saiu do som. 30/12: o nosso calava o Tier 3 e ele perdia; o NeverSink 4 apita


def marca_tier(ns):
    """Raro sem identificar em AZUL: Tier 5 com som; Tier 4 com som só no que costuma pagar; Tier 3 do que paga, pequeno e sem som."""
    def azul(titulo, tier, classe, tam, resto):
        return bloco(titulo, "Show", [f"UnidentifiedItemTier >= {tier}", "Rarity Rare", classe],
                     estilo("255 255 255", "150 200 255", "25 75 200", tam, resto))
    m = re.search(r"(?m)^Show # [^\n]*\$type->ut->rare ", ns)
    if not m:
        sys.exit("não achei as regras de Tier no NeverSink")
    som = "\tPlayAlertSound 3 300\n\tPlayEffect Blue\n\tMinimapIcon 0 Blue Diamond\n"
    # 30/12: Adherent Cuffs branca e Skullcrusher Quarterstaff azul no chão. Vem depois do Exceptional (encaixe/qualidade), que vende.
    comum = (bloco("Base branca comum", "Hide", ["Rarity Normal", "Corrupted False", EQUIPO], SOME + MUDO)
             + bloco("Azul até Tier 2", "Hide", ["Rarity Magic", "TwiceCorrupted False", "UnidentifiedItemTier <= 2", EQUIPO], SOME + MUDO)
             + bloco("Azul Tier 3 que não é joalheria", "Hide", ["Rarity Magic", "TwiceCorrupted False", "UnidentifiedItemTier <= 3", EQUIPO.replace('"Amulets" "Belts" ', "").replace('"Rings" ', "")], SOME + MUDO)
             + bloco("Raro até Tier 2 que não é joalheria (30/12: 'monte de item tosco na tela')", "Hide", ["Rarity Rare", "Identified False", "TwiceCorrupted False", "UnidentifiedItemTier <= 2",
                     EQUIPO.replace('"Amulets" "Belts" ', "").replace('"Rings" ', "")], SOME + MUDO))
    # 31/12, sem identificar no trade: Tier 2 de anel, amuleto e cinto pede menos de 1 ex, e o NeverSink apitava
    comum += (bloco("Cinto raro Tier 2", "Hide", ["Rarity Rare", "Identified False", "TwiceCorrupted False", "UnidentifiedItemTier <= 2", 'Class == "Belts"'], SOME + MUDO)
              + bloco("Anel e amuleto raro Tier 2, sem som", "Show", ["Rarity Rare", "Identified False", "TwiceCorrupted False", "UnidentifiedItemTier <= 2", JOIA], MINI))
    comum += (bloco("Azul Tier 4 do que nunca pagou", "Hide", ["Rarity Magic", "TwiceCorrupted False", "UnidentifiedItemTier <= 4", AZUL_NUNCA], SOME + MUDO)
              + bloco("Azul Tier 5 do que nunca pagou, sem som", "Show", ["Rarity Magic", "Identified False", "TwiceCorrupted False", "UnidentifiedItemTier >= 5", AZUL_NUNCA], MINI)
              + bloco("Raro Tier 3 e 4 do que nunca pagou", "Hide", ["Rarity Rare", "Identified False", "TwiceCorrupted False", "UnidentifiedItemTier <= 4", NUNCA], SOME + MUDO)
              + azul("Raro Tier 5 do que nunca pagou, sem som", 5, NUNCA, 36, "\tMinimapIcon 2 Blue Diamond\n" + MUDO))
    return (ns[:m.start()] + comum + azul("Raro Tier 5: identificar e copiar no avaliador", 5, EQUIPO, 45, som)
            + azul("Raro Tier 4 do que costuma pagar", 4, PAGA, 45, som)
            + azul("Raro Tier 4 do resto", 4, EQUIPO, 38, "\tMinimapIcon 1 Blue Diamond\n" + MUDO)
            + azul("Raro Tier 3: anel e amuleto", 3, JOIA, 42, "\tPlayAlertSound 3 200\n\tMinimapIcon 1 Blue Diamond\n")
            + azul("Raro Tier 3 do que costuma pagar", 3, PAGA, 36, "\tMinimapIcon 2 Blue Diamond\n" + MUDO) + ns[m.start():])


def regras_gema(fx):
    """Gema bruta pelo preço do nível dela (30/12: a de nível 19, 15 ex, gritava; Spirit 18, 17 ex, e Support 5, 6 ex, sumiam)."""
    txt = ""
    for tipo in ("Skill", "Spirit", "Support"):
        for n in range(20, 0, -1):
            p = a.MERCADO.precos.get(f"uncut {tipo} gem (level {n})".lower())
            if p and vendas(p) >= 50 and (p := firme(p))["ex"] >= GEMA_MIN:      # 01/01: a Spirit 9 (103 ex) sumia com 44 à venda
                nome, _, est = next(x for x in fx if p["ex"] >= x[1])
                txt += bloco(f"Gema {tipo} {n}: {nome}", "Show", [f"GemLevel {n}", f'BaseType "Uncut {tipo} Gem"'], est)
    return txt + bloco("Gema bruta que não paga o clique", "Hide", ["GemLevel <= 19", 'BaseType "Uncut Skill Gem" "Uncut Spirit Gem" "Uncut Support Gem"'], SOME)


def ninja(tipo):
    u = "https://poe.ninja/poe2/api/economy/stash/current/item/overview?" + urllib.parse.urlencode({"league": a.LIGA, "type": tipo})
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (poe2-avaliador)"}), timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))["lines"]


def regras_tablet(fx, aceitos):
    """Tablet pelo preço do dia no poe.ninja, por tipo e raridade (30/12: Abyss branca 102 ex, Expedition amarela 1 ex, e as duas apitavam)."""
    linhas = ninja("PrecursorTablets")
    if len(linhas) < 15:
        sys.exit("tablets: o poe.ninja não respondeu direito")
    txt = ""
    for raro in ("Normal", "Magic", "Rare"):
        teto = float("inf")
        for nome, minimo, est in fx[:-1] + [("não paga o clique", 0, SOME + MUDO)]:
            g = {l["baseType"] for l in linhas if l["variant"] == raro and l["baseType"] in aceitos and minimo <= (l["primaryValue"] * fx[0][1] if l["listingCount"] >= 20 else 99) < teto}      # poucas à venda: preço não é confiável
            teto = minimo
            if g:
                txt += bloco(f"Tablet {raro}: {nome}", "Show" if minimo else "Hide", [f"Rarity {raro}", nomes(g)], est)
    return txt


def valor_unicas(aceitos):
    itens = {i["nome"]: i for i in a.ler_json(str(Path(a.DADOS) / "unicos.json"), {})["itens"]}
    div = a.MERCADO.precos["divine orb"]["ex"]
    for tipo in ("UniqueTablets", "UniqueSanctumRelics"):       # o avaliador não carrega estas duas
        itens.update({l["name"]: {"ex": l["primaryValue"] * div, "qtd": l["listingCount"]} for l in ninja(tipo)})
    # o preço que o avaliador já viu no trade (4 dias, 1.000+ à venda) corrige para BAIXO o do poe.ninja
    for i in a.ITENS:
        p, n = i.get("preco") or {}, i["lido"]["nome"]
        if (i["lido"]["raridade"] == "Unique" and n in itens and p.get("ex") and not p.get("estimado") and (p.get("n") or 0) >= 1000
                and a.time.time() - i["hora"] < 4 * 86400 and p["ex"] < (itens[n]["ex"] or 0)):
            print("trade corrige", n, itens[n]["ex"], "->", p["ex"])
            itens[n] = {**itens[n], "ex": p["ex"]}
    bases = {}
    for g in a.ler_json(str(Path(a.DADOS) / "items_trade.json"), {})["result"]:
        for e in g["entries"]:
            if e.get("name") and e["name"] != "INCOMPLETE" and (e.get("flags") or {}).get("unique", True):
                bases.setdefault(e["type"], set()).add(e["name"])
    saida = {}
    for t, ns in bases.items():
        if t not in aceitos or any(n not in itens for n in ns):     # sem preço de alguma: decide o NeverSink
            continue
        l = [(itens[n]["ex"], itens[n]["qtd"] or 1) for n in ns]
        tot = sum(q for _, q in l)
        medio = sum(x * q for x, q in l if q / tot >= VARIAVEL_CHANCE) / tot      # a raríssima não puxa a média
        saida[t] = (medio, max(l)[0], max(sum(q for x, q in l if x >= UNICA_SOM), 2.5 * sum(q for x, q in l if x >= 100)) / tot)      # 1 em 10 de valer 100 ex também apita (Astramentis)
    return saida


# 31/12, preço pedido por vendedores diferentes no nível 82, em QUALQUER base: bota 147 ex, varinha 105, adaga ~105, maça 84, luva 63, foco e cetro 42.
# Elmo, escudo, broquel, lança e espada de uma mão: 1 a 4. Com 3 encaixes: besta, cajado e espada grande ~20; peito, arco, bastão, talismã e maça grande 1 a 10.
ENCAIXE = {100: '"Boots" "Daggers" "Wands"', 40: '"Foci" "Gloves" "One Hand Maces" "Sceptres"'}
BRANCA_MIN = 30      # 1 chaos (~22 ex) é o mínimo que pedem por qualquer coisa, então não conta como valor


def regras_branca(fx, aceitos):
    """Peça branca de nível 82 pelo preço pedido no trade (preco_bases.py e confere_bases.py; o segundo é mais novo e vale mais)."""
    preco = {k[:-3]: v["ex"] for k, v in (a.ler_json(str(Path(a.DADOS) / "bases_preco.json"), {}) or {}).items() if k.endswith("|82") and v["ex"] and v["total"] >= 20}
    segunda = a.ler_json(str(Path(a.DADOS) / "bases_confere.json"), {}) or {}
    preco.update({k.split("|")[0]: v["ex"][min(4, len(v["ex"]) - 1)] for k, v in segunda.items() if k.endswith("|82|0|0") and v["ex"]})
    if len(preco) < 50:
        sys.exit("bases brancas: faltam os preços, rode preco_bases.py e confere_bases.py")
    branca, est = ["ItemLevel >= 82", "Rarity Normal", "Corrupted False"], {m: e for _, m, e in fx}
    barata = sorted({b for k, v in segunda.items() if k.endswith(("|2|0", "|3|0")) and v["ex"][4] < 15 for b in v["bases"]} & aceitos)
    txt = "".join(bloco(f"Encaixe a mais, nível 82, qualquer base: {m} ex ou mais", "Show", branca + ["Sockets >= 2", "Class == " + c], est[m]) for m, c in ENCAIXE.items())
    txt += bloco("Encaixe a mais em base barata", "Hide", ["Rarity Normal", "Corrupted False", "Sockets >= 2", nomes(barata)], SOME + MUDO)
    txt += bloco("Golden Charm de nível 83: 420 ex", "Show", ["ItemLevel >= 83", "Rarity Normal", 'BaseType == "Golden Charm"'], est[100])
    teto = float("inf")
    for nome, minimo, e in fx[:-1]:
        g = [t for t, x in preco.items() if max(minimo, BRANCA_MIN) <= x < teto and t in aceitos]
        teto = minimo
        if g:
            print("branca 82", nome, sorted(g))
            txt += bloco("Base branca de nível 82: " + nome, "Show", branca + [nomes(g)], e)
    return txt + bloco("Amuleto branco com 80 mil à venda", "Hide", ["Rarity Normal", 'BaseType == "Distorted Amulet" "Twisted Amulet" "Pearlescent Amulet"'], SOME + MUDO)


def vendas(p):
    """O maior movimento da semana: o de agora pode ser 12 num item que gira 1.600 por dia (31/12, Vaal Siphoner de 1 ex ficava na tela)."""
    return max([p["qtd"] or 0] + [l.get("Quantity") or 0 for l in p.get("logs") or [] if l])


def firme(p):
    """Com poucas à venda agora, um anúncio solto manda no preço (01/01: Lesser Essence of Ice "valia" 19 ex e gira a 2; a Charging
    Rune de 99 ex tinha 1 à venda e caía no Hide do NeverSink). Nesses casos vale o preço do meio da semana."""
    l = sorted(x["Price"] for x in p.get("logs") or [] if x and x.get("Price"))
    return {**p, "ex": l[len(l) // 2]} if p["qtd"] < 20 and len(l) >= 3 else p


def regras_moeda(itens, fx):
    """Do valor maior para o menor; cada item entra com o tamanho de pilha que alcança a faixa."""
    txt = ""
    for nome, minimo, est in fx[:-1]:
        grupos = {}
        for t, p in itens:
            n = next((n for n in PILHAS if n * p["ex"] >= minimo), None)
            if n and (n == 1 or p["cat"] in COM_ABA or n * p["ex"] >= PILHA_MIN):
                grupos.setdefault(n, []).append(t)
        for n in sorted(grupos):
            txt += bloco(f"Moeda: {nome}" + (f" (pilha de {n}+)" if n > 1 else ""), "Show",
                         ([f"StackSize >= {n}"] if n > 1 else []) + [nomes(grupos[n])], est)
    some = [t for t, p in itens if p["ex"] < (ORBE_MIN if p["cat"] in COM_ABA else CARO) and vendas(p) >= 10 and "Expedition" not in p["cat"]]
    resto = [t for t, p in itens if p["ex"] < CARO and t not in some]
    return txt + bloco("Moeda: não paga o clique", "Hide", [nomes(some)], SOME) + bloco("Moeda: " + fx[-1][0], "Show", [nomes(resto)], fx[-1][2])


def main():
    ns = (Path(sys.argv[1]) / "4-VERY-STRICT.filter").read_text(encoding="utf-8")
    outro = citados(Path(sys.argv[2]).read_text(encoding="utf-8"))
    velho = fe.ACEITO.read_text(encoding="utf-8")
    aceitos = citados(velho) | (citados(ns) & outro)     # nome que o jogo não conhece derruba o filtro inteiro
    aspas = " ".join(f'"{x}"' for x in aceitos)
    ns = marca_tier(cala_encaixe(limpa(ns, aspas)))
    a.MERCADO.atualizar()
    unicas, fx = valor_unicas(aceitos), faixas(a.MERCADO.precos["divine orb"]["ex"])
    itens = [(t, firme(p)) for t, _ in a.nomes_da_troca().values()
             if (p := a.MERCADO.precos.get(t.lower())) and p["cat"] != "Uncut Gems" and t in aceitos and (vendas(p) >= 5 or p["ex"] < 40)      # preço alto sem venda é falso
             and t not in ("Verisium", "Exalted Orb", "Scroll of Wisdom")]
    if len(unicas) < 200 or len(itens) < 300:
        sys.exit(f"poucos preços ({len(unicas)}, {len(itens)}): não gravei")
    txt = (f"# Tieta Mega Brain - Farm do Mirror. Gerado por filtro_mapas.py em {a.time.strftime('%d/%m/%Y')}, sobre o NeverSink 4 1.0.3a\n"
           "# Vale a PRIMEIRA regra que casa.\n\n")
    txt += bloco("Joia rara de atributo baixo: das que ele copiou, quase nenhuma valia 5 ex", "Hide",
                 ['Class == "Rings" "Amulets" "Belts"', "Rarity Rare", "Identified False", "TwiceCorrupted False",
                  "UnidentifiedItemTier >= 1", "UnidentifiedItemTier <= 1"], SOME)
    txt += bloco("Tirado a pedido dele", "Hide", [nomes(TIRADOS)], SOME + MUDO)
    # 30/12: a corrompida barata escapava daqui e apitava (única de 1 ex). Só a corrompida duas vezes fica com o NeverSink.
    livre, div = ["Rarity Unique", "TwiceCorrupted False"], fx[0][1]
    resto = dict(unicas)
    for nome, minimo, est in fx[:4]:
        barata = minimo == CARO
        g = [t for t, (m, mx, ch) in resto.items() if m >= (UNICA_MOSTRA if barata else max(minimo, UNICA_SOM)) or (barata and mx >= VARIAVEL_MIN)
             or (minimo == VARIAVEL_MIN and (ch >= CHANCE_SOM or mx >= PREMIO * div))]
        # a que apita vale também corrompida: o NeverSink escondia algumas
        txt += bloco("Única: " + ("barata, ou com uma cara no meio, sem som" if barata else nome), "Show",
                     (livre if barata else livre[:1]) + [nomes(g + [t for t in SEM_PRECO if barata and t in aceitos])], est)
        print("única", nome, len(g), sorted(g) if minimo in (CARO, 40) else "")
        for t in g:
            del resto[t]
    txt += bloco(f"Única: média abaixo de {UNICA_MOSTRA} ex e nenhuma de {VARIAVEL_MIN}", "Hide", livre + [nomes(resto)], SOME + MUDO)
    ex = [("Exalted Orb", {"ex": 1, "cat": "Currency", "qtd": 0})]
    txt += bloco("Montinho de Verisium", "Hide", ["StackSize < 150", 'BaseType == "Verisium"'], SOME)
    txt += bloco("Regal Orb: para as waystones (pedido dele, 01/01)", "Show", ['BaseType == "Regal Orb"'], fx[3][2])      # vale menos que o piso, mas ele usa
    txt += bloco("Vaal Orb: para corromper as pedras", "Show", ['BaseType == "Vaal Orb"'], next(e for _, m, e in fx if m <= max(CARO, a.MERCADO.precos["vaal orb"]["ex"])))
    txt += regras_moeda(itens + ex, fx)
    # 30/12: o NeverSink grita com gema de linhagem de 9 ex; aqui entra no preço do dia
    linhagem = {t.lower(): t for l in re.findall(r"\$type->gems->lineage.*?\n\tBaseType == ([^\n]*)", ns, re.S) for t in re.findall(r'"([^"]+)"', l)}
    lin = [(t, a.MERCADO.precos[k]["ex"]) for k, t in linhagem.items() if k in a.MERCADO.precos]
    teto = float("inf")
    for nome, minimo, est in fx[:-1]:
        g = [t for t, x in lin if minimo <= x < teto]
        teto = minimo
        if g:
            txt += bloco("Gema de linhagem: " + nome, "Show", ['Class == "Skill Gems" "Support Gems"', nomes(g)], est)
    txt += bloco("Gema de linhagem que não paga o clique", "Hide", ['Class == "Skill Gems" "Support Gems"', nomes([t for t, x in lin if x < CARO])], SOME + MUDO)
    print("linhagem:", len(lin), "com preço, de", len(linhagem))
    txt += regras_gema(fx)
    txt += regras_tablet(fx, aceitos)
    # 30/12 à noite: ele voltou a juntar a 15 para usar Vaal Orb e tentar a 16. A 14 para baixo some, também a corrompida que ele joga fora.
    pedra = ["Rarity Normal Magic Rare", 'Class == "Waystones"']
    txt += regras_branca(fx, aceitos)
    # 30/12: em área 82 o NeverSink enche a tela de frasco e amuleto de cinto (nível 83+) e das chaves de Trial; ele morreu com isso na tela
    txt += bloco("Frasco e charm", "Hide", ["Rarity Normal Magic", 'Class == "Life Flasks" "Mana Flasks" "Charms"'], SOME + MUDO)
    txt += bloco("Chave de Trial", "Hide", ['BaseType == "Inscribed Ultimatum" "Djinn Barya"'], SOME + MUDO)
    txt += bloco("Waystone 16", "Show", ["WaystoneTier >= 16"] + pedra, fx[2][2])
    txt += bloco("Waystone 15: para o Vaal Orb", "Show", ["WaystoneTier >= 15", "Corrupted False"] + pedra, estilo("255 255 255", "28 200 180", "10 30 30", 40, "\tMinimapIcon 2 Cyan Square\n" + MUDO))
    txt += bloco("Waystone até 14", "Hide", ["WaystoneTier <= 14", "AnyEnchantment False"] + pedra, SOME + MUDO)
    txt += bloco("Joia mágica: 2 de 40 valiam 40 ex, então aparece sem som", "Show", ["Rarity Magic", "Corrupted False", 'BaseType == "Ruby" "Emerald" "Sapphire"'], fx[3][2])
    destino = fe.DESTINO / NOME
    destino.write_text(txt + ns, encoding="utf-8")
    if (fe.DESTINO / fe.NOME).exists():
        (fe.DESTINO / fe.NOME).write_text(txt + ns, encoding="utf-8")
    print(destino.name, "| única some:", len(resto), "| moedas:", len(itens))
    R = s.regras(destino)
    for t, p in itens:
        r = s.acha(R, s.item(t, CLASSE.get(p["cat"], "Stackable Currency"), "Currency"))
        if p["ex"] >= CARO and (r is None or r["k"] == "Hide"):
            print("CARO ESCONDIDO", t, p["ex"])
    fora = citados(destino.read_text(encoding="utf-8")) - aceitos
    print("nomes fora do aceito:", sorted(fora))


if __name__ == "__main__":
    main()
