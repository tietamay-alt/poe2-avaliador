"""Filtro LIMPO do Duelista para mapas altos (24/12: 'está uma bagunça'): NeverSink UBER-STRICT com regras por cima.

- arma e armadura rara só com atributo de tier alto (o jogo mostra 'Tier 3', 'Tier 4'... no nome)
- única cuja base só tem única barata (poe2scout) some; as caras ficam com o destaque do NeverSink
- orbe some abaixo de 1 ex; runa, essência, líquido... abaixo de 5 ex

  python filtro_endgame.py <pasta do NeverSink>
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avaliador as a
import filtro_simulador

DESTINO = Path.home() / "OneDrive/Documentos/My Games/Path of Exile 2"
NOME = "Tieta - Duelista mapas (limpo).filter"
UNICA_BARATA, MOEDA_LIXO = 10, 5       # 24/12: 'tô farmando divine, não vou pegar coisa de 1 exalted'
ORBE_MIN = 1       # 26/12: 'mostra Exalted e não mostra Vaal': orbe empilha e junta aos poucos; o resto segue em MOEDA_LIXO
BARATAS_NA_MAO = ["Galvanic Wand"]      # Grasp of Undeath: 0,3 a 1 ex no trade, o poe2scout não lista
NUNCA_ESCONDER = {"Verisium", "Exalted Orb"}
POB_BASES = Path("E:/Clipador/ferramentas/pob-poe2/src/Data/Bases")
ACEITO = DESTINO / "filtros guardados" / "Tieta - Duelista 60+ (semi-strict).filter"      # este o jogo carrega: só uso nomes que estão nele

REGRAS = '''# ================================================================================================
# Tieta - Duelista, mapas altos, LIMPO. Gerado por poe2-avaliador/ferramentas/filtro_endgame.py em %DATA%
# Vale a PRIMEIRA regra que casa: as dele primeiro, depois o NeverSink UBER-STRICT.
# ================================================================================================

# Espada rara de DUAS MÃOS com atributo bom: a arma dele (som + estrela verde)
Show
	Class == "Two Hand Swords"
	Rarity Rare
	UnidentifiedItemTier >= 3
	SetTextColor 255 255 255 255
	SetBorderColor 120 255 120 255
	SetBackgroundColor 20 90 30 250
	SetFontSize 45
	PlayAlertSound 4 250
	PlayEffect Green
	MinimapIcon 0 Green Diamond

# Peça rara de ARMADURA (sem escudo de energia) com atributo bom
Show
	Class == "Body Armours" "Helmets" "Gloves" "Boots"
	Rarity Rare
	BaseArmour > 0
	BaseEnergyShield == 0
	UnidentifiedItemTier >= 3
	SetTextColor 255 255 255 255
	SetBorderColor 28 200 180 255
	SetBackgroundColor 10 60 55 240
	SetFontSize 41
	MinimapIcon 2 Cyan Square

# Única barata: nessa base nenhuma passa de %UB% ex (poe2scout). Some
Hide
	Rarity Unique
	Corrupted False
	BaseType == %UNICAS%
	SetFontSize 18
	SetBackgroundColor 20 20 0 0
	DisableDropSound True

# Montinho de Verisium (0,03 ex cada)
Hide
	StackSize < 150
	BaseType == "Verisium"
	SetFontSize 18
	SetBackgroundColor 20 20 0 0

# Moeda que não chega a %ML% ex, em pilha pequena
Hide
	StackSize <= 3
	BaseType == %MOEDAS%
	SetFontSize 18
	SetBackgroundColor 20 20 0 0

# Vale %ML% ex ou mais e o NeverSink deste nível esconderia (ex.: Inspiration Rune a 63 ex)
Show
	BaseType == %SALVAS%
	SetTextColor 255 255 255 255
	SetBorderColor 28 200 180 255
	SetBackgroundColor 10 60 55 240
	SetFontSize 41
	MinimapIcon 2 Cyan Square

# Orbe de %OM% a %ML% ex (Vaal, Alchemy, Regal...): discreto, sem som e sem ícone, para ir juntando
Show
	BaseType == %ORBES%
	SetTextColor 28 200 180 255
	SetBorderColor 28 200 180 160
	SetBackgroundColor 10 30 30 220
	SetFontSize 36

# Gema bruta que ele não quer ver (24/12): suporte (~5 ex) e habilidade até o nível 18 (~1 ex). Espírito continua
Hide
	BaseType "Uncut Support Gem"
	SetFontSize 18
	SetBackgroundColor 20 20 0 0

Hide
	GemLevel <= 18
	BaseType "Uncut Skill Gem"
	SetFontSize 18
	SetBackgroundColor 20 20 0 0

'''


def minimo(p):
    return ORBE_MIN if p["cat"] == "Currency" else MOEDA_LIXO


def unicas_baratas():
    """Bases em que TODAS as únicas conhecidas têm preço e a mais cara é barata."""
    b = "https://api.poe2scout.com/poe2/Leagues/" + a.slug_scout()
    preco = {}
    for c in (a.http(b + "/Items/Categories") or {}).get("UniqueCategories", []):
        pag = 1
        while True:
            d = a.http(f"{b}/Uniques/ByCategory?Category={c['ApiId']}&Page={pag}&PerPage=250") or {}
            for i in d.get("Items", []):
                if i.get("CurrentPrice") is not None:
                    preco[i["Name"]] = max(preco.get(i["Name"], 0), float(i["CurrentPrice"]))
            if pag >= d.get("Pages", 1):
                break
            pag += 1
    itens = a.ler_json(str(Path(a.DADOS) / "items_trade.json"), {})
    bases = {}
    for g in itens["result"]:
        for e in g["entries"]:
            if e.get("name") and (e.get("flags") or {}).get("unique", True):
                bases.setdefault(e["type"], set()).add(e["name"])
    # as 'Runeforged/Runemastered' são feitas na forja, não caem; e nome que o jogo não conhece derruba o filtro todo
    aceito = ACEITO.read_text(encoding="utf-8")
    pob = "".join(f.read_text(encoding="utf-8") for f in POB_BASES.glob("*.lua"))
    bases = {t: n for t, n in bases.items() if not t.startswith(("Runeforged ", "Runemastered "))
             and f'name = "{t}"' in pob and f'"{t}"' in aceito}
    baratas = sorted(t for t, ns in bases.items() if all(n in preco and preco[n] < UNICA_BARATA for n in ns))
    return baratas, bases, preco


def main():
    ns = (Path(sys.argv[1]) / "NeverSink's filter 2 - 5-UBER-STRICT.filter").read_text(encoding="utf-8")
    # 24/12: o jogo recusou o filtro inteiro; nome fora do filtro que ele já aceita sai da lista
    aceito = ACEITO.read_text(encoding="utf-8")
    ns = "\n".join(l if l.lstrip().startswith("#") or "BaseType ==" not in l else
                   re.sub(r' ?"([^"]+)"', lambda m: m.group(0) if m.group(0).strip() in aceito else "", l) for l in ns.split("\n"))
    if re.search(r"BaseType ==\s*$", ns, re.M):
        sys.exit("uma regra ficou sem nome: não gravei")
    a.MERCADO.atualizar()
    baratas, bases, preco = unicas_baratas()
    lixo = sorted(t for t, _ in a.nomes_da_troca().values()
                  if (p := a.MERCADO.precos.get(t.lower())) and p["cat"] != "Uncut Gems" and p["ex"] < minimo(p)
                  and p["qtd"] >= 10 and f'"{t}"' in ns and t not in NUNCA_ESCONDER)
    baratas = sorted(set(baratas) | set(BARATAS_NA_MAO))
    if len(baratas) < 50 or not lixo:
        sys.exit(f"poucos preços ({len(baratas)} únicas, {len(lixo)} moedas): não gravei")
    # só o que o NeverSink deste nível esconderia mesmo (o simulador passa item por item); o resto mantém o destaque dele
    tmp = Path(a.DADOS) / "_neversink.tmp"
    tmp.write_text(ns, encoding="utf-8")
    regras = filtro_simulador.regras(tmp)
    tmp.unlink()
    classe = {"Runes": "Augment", "Soul Cores": "Augment", "Idols": "Augment", "Ritual Omens": "Omen"}
    salvas, orbes = [], []
    for t, _ in a.nomes_da_troca().values():
        p = a.MERCADO.precos.get(t.lower())
        if p and p["cat"] != "Uncut Gems" and p["ex"] >= minimo(p) and f'"{t}"' in aceito:
            r = filtro_simulador.acha(regras, filtro_simulador.item(t, classe.get(p["cat"], "Stackable Currency"), "Currency"))
            if r is None or r["k"] == "Hide":
                (salvas if p["ex"] >= MOEDA_LIXO else orbes).append(t)
    aspas = lambda l: " ".join(f'"{x}"' for x in l)
    txt = REGRAS
    for marca, lista in (("%SALVAS%", salvas), ("%ORBES%", orbes)):
        if not lista:       # BaseType sem nome derruba o filtro inteiro no jogo: sai o bloco todo
            txt = "\n\n".join(b for b in txt.split("\n\n") if marca not in b)
    for k, v in (("%DATA%", a.time.strftime("%d/%m/%Y")), ("%UB%", str(UNICA_BARATA)), ("%ML%", str(MOEDA_LIXO)),
                 ("%UNICAS%", aspas(baratas)), ("%MOEDAS%", aspas(lixo)), ("%SALVAS%", aspas(salvas)), ("%ORBES%", aspas(orbes)), ("%OM%", str(ORBE_MIN))):
        txt = txt.replace(k, v)
    (DESTINO / NOME).write_text(txt + ns, encoding="utf-8")
    print("gravado:", DESTINO / NOME)
    print(len(baratas), "bases de única barata de", len(bases), "| únicas com preço:", len(preco))
    print("moedas escondidas:", len(lixo), "| salvas:", salvas, "| orbes:", orbes)
    for t in ("Frayed Shoes", "Revered Vestments", "Fire Quiver", "Galvanic Wand", "Gold Amulet", "Sapphire Ring", "Utility Belt"):
        print(t, t in baratas, {n: preco.get(n) for n in bases.get(t, ())})


if __name__ == "__main__":
    main()
