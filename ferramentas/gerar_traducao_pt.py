"""Monta dados/traducao_pt.json: o dicionário português -> inglês que o avaliador usa quando o jogo está em pt-BR.

Fontes:
  - nomes de itens (bases, únicos, moedas, gemas): items.ndjson do Exiled Exchange 2 (pasta pt; cada linha tem o
    nome em pt e o 'refName' em inglês). Baixar de
    https://raw.githubusercontent.com/Kvan7/Exiled-Exchange-2/master/renderer/public/data/pt/items.ndjson
  - atributos: a lista do trade oficial em português (br.pathofexile.com/api/trade2/data/stats) casada pelo id com a
    lista em inglês que o avaliador já guarda (dados/stats.json).

  python gerar_traducao_pt.py <items.ndjson do EE2> <stats em pt (json do trade br)>
"""
import json
import re
import sys
from pathlib import Path

DADOS = Path(__file__).resolve().parent.parent / "dados"

# categoria do EE2 (inglês, singular) -> 'Item Class' do jogo em inglês
CLASSE_DA_CATEGORIA = {
    "Body Armour": "Body Armours", "Helmet": "Helmets", "Gloves": "Gloves", "Boots": "Boots", "Ring": "Rings",
    "Amulet": "Amulets", "Belt": "Belts", "Jewel": "Jewels", "Two Hand Sword": "Two Hand Swords",
    "One Hand Sword": "One Hand Swords", "Dagger": "Daggers", "Bow": "Bows", "Quiver": "Quivers",
    "Crossbow": "Crossbows", "Spear": "Spears", "Wand": "Wands", "Staff": "Staves", "Warstaff": "Quarterstaves",
    "Sceptre": "Sceptres", "Focus": "Foci", "Shield": "Shields", "Buckler": "Bucklers", "Targe": "Targes",
    "CrestShield": "Crest Shields", "One Hand Mace": "One Hand Maces", "Two Hand Mace": "Two Hand Maces",
    "One Hand Axe": "One Hand Axes", "Two Hand Axe": "Two Hand Axes", "Flail": "Flails", "Talisman": "Talismans",
    "Charm": "Charms", "Omen": "Omen", "SoulCore": "Augment", "UncutSkillGem": "Uncut Skill Gems",
    "Support Skill Gem": "Support Gems", "Active Skill Gem": "Skill Gems", "MetaSkillGem": "Skill Gems",
    "Map": "Waystones", "TrapTool": "Traps", "Relic": "Relics", "Currency": "Stackable Currency",
}


def norm(t):
    t = re.sub(r"\s*\(Local\)\s*$", "", t.strip())
    return re.sub(r"\s+", " ", t)


def main():
    itens_arq, stats_pt_arq = sys.argv[1], sys.argv[2]
    nomes, classe_base = {}, {}
    for linha in open(itens_arq, encoding="utf-8"):
        d = json.loads(linha)
        pt, en = d.get("name"), d.get("refName")
        if not pt or not en:
            continue
        nomes.setdefault(pt, en)
        cat = (d.get("craftable") or {}).get("category")
        if cat in CLASSE_DA_CATEGORIA:
            classe_base[en] = CLASSE_DA_CATEGORIA[cat]
    pt = json.load(open(stats_pt_arq, encoding="utf-8"))
    en = json.load(open(DADOS / "stats.json", encoding="utf-8"))
    texto_en = {e["id"]: e["text"] for g in en["result"] for e in g["entries"]}
    mods = {}
    ordem = {"explicit": 0, "implicit": 1, "rune": 2, "enchant": 3, "desecrated": 4, "fractured": 5, "crafted": 6}
    entradas = [(ordem.get(g["id"], 9), e) for g in pt["result"] for e in g["entries"]]
    for _, e in sorted(entradas, key=lambda x: x[0]):
        if e["id"] in texto_en:
            for p, i in zip(norm(e["text"]).split("\n"), norm(texto_en[e["id"]]).split("\n")):
                mods.setdefault(p, i)
    saida = {"nomes": nomes, "classe_base": classe_base, "mods": mods}
    (DADOS / "traducao_pt.json").write_text(json.dumps(saida, ensure_ascii=False), encoding="utf-8")
    print(f"nomes {len(nomes)}, classes {len(classe_base)}, mods {len(mods)}")


if __name__ == "__main__":
    main()
