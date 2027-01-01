"""Preço pedido no trade pelas bases sem atributo que o NeverSink destaca, e pelas tablets (30/12: "a regra é o valor do item").
Vai devagar (uma busca a cada 20 s) e guarda em dados/bases_preco.json; continua de onde parou. Vale o 5º mais barato.
  python preco_bases.py <NeverSink .filter>"""
import json
import re
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avaliador as a

SAIDA = Path(a.DADOS) / "bases_preco.json"


def regra(txt, tier):
    m = re.search(r"\$tier->" + tier + r"\b.*?\n\tBaseType == ([^\n]*)", txt, re.S)
    return re.findall(r'"([^"]+)"', m[1]) if m else []


def main():
    txt = Path(sys.argv[1]).read_text(encoding="utf-8")
    fila = [(t + " Tablet", "normal", 0) for t in ("Abyss", "Delirium", "Breach", "Ritual", "Expedition", "Overseer", "Irradiated", "Temple", "Precursor")]
    for tier in ("jt1ideallevel", "jt2ideallevel", "t1ideallevel"):
        fila += [(t, "normal", 82) for t in regra(txt, tier)]
    fila += [(t, "normal", 0) for tier in ("superexoticbases", "pseudocrafts1", "pseudocrafts2", "kalandrabases") for t in regra(txt, tier)]
    fila += [("Inscribed Ultimatum", "", 80), ("Djinn Barya", "", 80), ("Ultimate Mana Flask", "normal", 83), ("Ultimate Life Flask", "normal", 83), ("Golden Charm", "normal", 83)]
    # peça com encaixe a mais ou qualidade alta, de QUALQUER base: o mais barato do tipo diz se vale mostrar todas
    UMA = ("armour.boots", "armour.gloves", "armour.helmet", "armour.shield", "armour.focus", "armour.buckler", "weapon.onesword", "weapon.onemace", "weapon.spear", "weapon.wand",
           "weapon.sceptre", "weapon.dagger")
    DUAS = ("armour.chest", "weapon.bow", "weapon.crossbow", "weapon.warstaff", "weapon.staff", "weapon.twosword", "weapon.twomace", "weapon.talisman")
    fila = [("cat:" + c, "normal", (2, 0)) for c in UMA] + [("cat:" + c, "normal", (3, 0)) for c in DUAS] + fila[:9] + [("cat:" + c, "normal", (0, 21)) for c in UMA[:4] + DUAS[:1]] + \
        [("cat:" + c, "rare", (0, 0, n)) for n in (5, 4, 3, 2) for c in ("accessory.ring", "accessory.amulet", "accessory.belt")] + \
        [("cat:" + c, "rare", (0, 0, n)) for n in (5, 4, 3) for c in ("armour.boots", "armour.gloves", "armour.helmet", "armour.chest", "weapon.staff", "weapon.twosword", "weapon.wand", "weapon.bow", "weapon.warstaff")] + fila[9:]
    a.carregar_stats()
    a.MERCADO.atualizar()
    ex = {"exalted": 1, "divine": a.MERCADO.precos["divine orb"]["ex"], "chaos": a.MERCADO.precos["chaos orb"]["ex"]}
    feito = json.loads(SAIDA.read_text(encoding="utf-8")) if SAIDA.exists() else {}
    for t, raro, nivel in fila:
        ch = f"{t}|{nivel}"
        if ch in feito and time.time() - feito[ch]["hora"] < 3 * 86400:
            continue
        cat = t[4:] if t.startswith("cat:") else ""
        enc, qual, tier = (*nivel, 0)[:3] if cat else (0, 0, 0)
        tf = {"category": {"option": cat}} if cat else {"ilvl": {"min": nivel}} if nivel else {}
        if qual:
            tf["quality"] = {"min": qual}
        if raro:
            tf["rarity"] = {"option": raro}
        q = {"filters": {"type_filters": {"filters": tf}, "misc_filters": {"filters": {"corrupted": {"option": "false"}}}}, "stats": [{"type": "and", "filters": []}]}
        if enc:
            q["filters"]["equipment_filters"] = {"filters": {"rune_sockets": {"min": enc}}}
        if tier:       # quanto pedem pela peça rara ainda sem identificar, só daquele Tier
            q["filters"]["misc_filters"]["filters"].update({"identified": {"option": "false"}, "unidentified_tier": {"min": tier, "max": tier}})
        if not cat:
            q["type"] = t
        r = a.buscar_trade({"query": q, "sort": {"price": "asc"}}, [("securable", "x")])
        if r is None:
            print("sem resposta", t, flush=True)
        else:
            # a lista vem do mais barato; moeda miúda (aug, transmute, alch) conta como menos de 1 ex
            v = [x["listing"]["price"]["amount"] * ex.get(x["listing"]["price"]["currency"], 0) for x in r["lista"]]
            feito[ch] = {"ex": round(v[min(4, len(v) - 1)], 1) if v else None, "total": r["total"], "nomes": [x["item"].get("baseType") for x in r["lista"]], "lista": [round(z, 1) for z in v], "hora": time.time()}
            SAIDA.write_text(json.dumps(feito, ensure_ascii=False, indent=1), encoding="utf-8")
            print(t, nivel, feito[ch]["ex"], r["total"], [round(z) for z in v][:8], feito[ch]["nomes"][:3] if cat else "", flush=True)
        time.sleep(25)
    print("FIM", len(feito), "de", len(fila))


if __name__ == "__main__":
    main()
