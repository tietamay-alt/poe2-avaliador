"""Segunda conferência dos preços pedidos (31/12): quantos vendedores diferentes e há quanto tempo o anúncio está de pé.
Um vendedor só com 10 anúncios iguais não é preço. Também mede encaixe a mais e qualidade alta só em peça de nível 82.
  python confere_bases.py   (retoma de onde parou; salva em dados/bases_confere.json)"""
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avaliador as a
SAIDA = Path(a.DADOS) / "bases_confere.json"
UMA = ["armour." + x for x in "gloves boots helmet focus shield buckler".split()] + ["weapon." + x for x in "wand dagger spear onesword onemace sceptre".split()]
DUAS = ["armour.chest"] + ["weapon." + x for x in "bow crossbow warstaff staff twosword twomace talisman".split()]


def main():
    fila = [(t, 82, 0, 0) for t in ("Gold Ring", "Greatsword", "Gold Amulet", "Vile Robe", "Sekhema Sandals", "Utility Belt", "Warmonger Bow", "Amber Amulet", "Heavy Belt", "Sandsworn Sandals")]
    fila += [(t, 83, 0, 0) for t in ("Ultimate Life Flask", "Ultimate Mana Flask", "Golden Charm")]
    fila += [(c, 82, 2, 0) for c in UMA] + [(c, 82, 3, 0) for c in DUAS]
    fila += [(c, 82, 0, 26) for c in ("armour.gloves", "armour.boots", "armour.helmet", "armour.chest")]
    a.carregar_stats()
    a.MERCADO.atualizar()
    p = a.MERCADO.precos
    ex = {"exalted": 1, "divine": p["divine orb"]["ex"], "chaos": p["chaos orb"]["ex"]}
    feito = a.ler_json(str(SAIDA), {}) or {}
    for t, nivel, enc, qual in fila:
        ch = f"{t}|{nivel}|{enc}|{qual}"
        if ch in feito:
            continue
        tf = {"ilvl": {"min": nivel}, "rarity": {"option": "normal"}}
        if "." in t:
            tf["category"] = {"option": t}
        if qual:
            tf["quality"] = {"min": qual}
        f = {"type_filters": {"filters": tf}, "misc_filters": {"filters": {"corrupted": {"option": "false"}}}}
        if enc:
            f["equipment_filters"] = {"filters": {"rune_sockets": {"min": enc}}}
        q = {"filters": f, "stats": [{"type": "and", "filters": []}]}
        if "." not in t:
            q["type"] = t
        r = a.buscar_trade({"query": q, "sort": {"price": "asc"}}, [("securable", "x")])
        if r is None:
            print("sem resposta", ch, flush=True)
        else:
            l = [(x["listing"]["price"]["amount"] * ex.get(x["listing"]["price"]["currency"], 0), x["listing"]["account"]["name"],
                  (datetime.now(timezone.utc) - datetime.fromisoformat(x["listing"]["indexed"].replace("Z", "+00:00"))).total_seconds() / 3600, x["item"].get("baseType")) for x in r["lista"]]
            feito[ch] = {"total": r["total"], "vendedores": len({x[1] for x in l}), "horas": round(statistics.median([x[2] for x in l]), 1) if l else None,
                         "ex": [round(x[0]) for x in l], "bases": sorted({x[3] for x in l}), "link": r["link"]}
            SAIDA.write_text(json.dumps(feito, ensure_ascii=False, indent=1), encoding="utf-8")
            d = feito[ch]
            print(ch, "| à venda", d["total"], "| vendedores", d["vendedores"], "| horas", d["horas"], "|", d["ex"], "|", d["bases"][:4] if "." in t else "", flush=True)
        time.sleep(25)
    print("FIM", len(feito), "de", len(fila))


if __name__ == "__main__":
    main()
