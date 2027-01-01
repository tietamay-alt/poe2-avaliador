"""Resume os pesos do Craft of Exile (PoE2, patch 1.0) em dados/craft_pesos.json, para o craft.py calcular a chance.

Os pesos NÃO vêm do jogo: a comunidade (Prohibited Library, com recombinadores) estimou. Por isso a janelinha mostra "~".
Os dados são deles: ficam só em dados/ (fora do git). Para o programa público, pedir permissão ou baixar na hora, com crédito.
Uso: python ferramentas/pesos_craft.py <poec_data.json baixado de craftofexile.com>
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import avaliador as a


def main():
    s = open(sys.argv[1], encoding="utf-8").read()
    d = json.loads(s[s.index("{"):].rstrip().rstrip(";"))
    M = {m["id_modifier"]: m for m in d["modifiers"]["seq"]}
    bases = {b["name_bitem"]: b["id_base"] for b in d["bitems"]["seq"]}
    usados, pools = set(bases.values()), {}
    for b in usados:
        pool = []
        for i in d["basemods"].get(b, []):
            m = M[i]
            tiers = [(int(t["ilvl"]), float(t["weighting"] or 0), json.loads(t["nvalues"] or "[]")) for t in d["tiers"].get(i, {}).get(b, [])]
            if m["affix"] in ("prefix", "suffix") and m["id_mgroup"] == "1" and any(t[1] for t in tiers):
                pool.append({"n": [a.norm_mod(x) for x in m["name_modifier"].split(", ")], "l": m["affix"][0].upper(),
                             "g": json.loads(m["modgroups"] or "[]"), "t": sorted(tiers), "id": i})
        if pool:
            pools[b] = pool
    ess = []
    for e in d["essences"]["seq"]:
        if not e["name_essence"].startswith("Greater Essence"):      # a Greater: mágica -> rara com 1 atributo garantido
            continue
        alvo = {b: (x[0][0]["mod"], int(x[0][0]["ilvl"])) for b, x in json.loads(e["tiers"] or "{}").items() if x and x[0] and b in pools}
        if alvo:
            ess.append({"n": e["name_essence"], "b": alvo})
    trocas = []           # Perfect Essence e Alloy: TIRAM um atributo do raro e põem este
    for e in d["essences"]["seq"]:
        if not (e["name_essence"].startswith("Perfect Essence") or "Alloy" in e["name_essence"]):
            continue
        alvo = {}
        for b, x in json.loads(e["tiers"] or "{}").items():
            if b not in pools or not x or not x[0]:
                continue
            m = M[x[0][0]["mod"]]
            t = (d["tiers"].get(m["id_modifier"], {}).get(b) or [{}])[0]
            if m["affix"] in ("prefix", "suffix") and ", " not in m["name_modifier"]:
                alvo[b] = {"n": [a.norm_mod(m["name_modifier"])], "l": m["affix"][0].upper(), "g": json.loads(m["modgroups"] or "[]"),
                           "ilvl": int(x[0][0]["ilvl"]), "v": json.loads(t.get("nvalues") or "[]")}
        if alvo:
            trocas.append({"n": e["name_essence"], "b": alvo})
    a.gravar_json(os.path.join(a.DADOS, "craft_pesos.json"), {"trocas": trocas,
                                                              "fonte": "craftofexile.com (PoE2 1.0)", "bases": {n: b for n, b in bases.items() if b in pools},
                                                              "pools": pools, "essencias": ess})
    print(len(pools), "tipos,", sum(map(len, pools.values())), "atributos,", len(ess), "essências")


if __name__ == "__main__":
    main()
