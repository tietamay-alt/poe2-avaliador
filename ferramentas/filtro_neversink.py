"""NeverSink atual (3, 4 e 5) com a mesma camada do Tieta por cima (27/12: ele tem abas de Currency, Augment e Expedition).

O equipamento segue o NeverSink. Do que vai para as abas:
  3 = mostra tudo   4 = some abaixo de 1 ex   5 = some abaixo de 5 ex (orbe: 1 ex)
Barato aparece pequeno e sem som; o que vale 5 ex ou mais fica com o destaque do NeverSink.
  python filtro_neversink.py <pasta com 3-STRICT.filter, 4-VERY-STRICT.filter e 5-UBER-STRICT.filter>
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filtro_endgame as fe
import filtro_simulador as s
a = fe.a

CARO = 5
NIVEIS = {"3-STRICT": (0, 0), "4-VERY-STRICT": (1, 1), "5-UBER-STRICT": (5, 1)}      # corte geral, corte de orbe
CLASSE = {"Runes": "Augment", "Soul Cores": "Augment", "Idols": "Augment", "Ritual Omens": "Omen"}
SOME = "\tSetFontSize 18\n\tSetBackgroundColor 20 20 0 0\n"
QUIETO = "\tSetTextColor 28 200 180 255\n\tSetBorderColor 28 200 180 160\n\tSetBackgroundColor 10 30 30 220\n\tSetFontSize 34\n"
FORTE = "\tSetTextColor 255 255 255 255\n\tSetBorderColor 28 200 180 255\n\tSetBackgroundColor 10 60 55 240\n\tSetFontSize 42\n\tPlayAlertSound 2 200\n\tMinimapIcon 1 Cyan Square\n"


def bloco(titulo, acao, conds, estilo):
    return f"# {titulo}\n{acao}\n" + "".join(f"\t{c}\n" for c in conds) + estilo + "\n"


def nomes(l):
    return "BaseType == " + " ".join(f'"{x}"' for x in sorted(l))


def limpa(txt, aceito):
    """Nome que o jogo não conhece derruba o filtro inteiro: fica só o que está no filtro que ele já carrega."""
    saida = "\n".join(l if l.lstrip().startswith("#") or "BaseType ==" not in l else
                      re.sub(r' ?"([^"]+)"', lambda m: m.group(0) if m.group(0).strip() in aceito else "", l)
                      for l in txt.split("\n"))
    if re.search(r"BaseType ==\s*$", saida, re.M):
        sys.exit("uma regra ficou sem nome: não gravei")
    return saida


def main():
    pasta = Path(sys.argv[1])
    aceito = fe.ACEITO.read_text(encoding="utf-8")
    a.MERCADO.atualizar()
    unicas = sorted(set(fe.unicas_baratas()[0]) | set(fe.BARATAS_NA_MAO))
    itens = [(t, p) for t, _ in a.nomes_da_troca().values()
             if (p := a.MERCADO.precos.get(t.lower())) and p["cat"] != "Uncut Gems" and f'"{t}"' in aceito
             and t not in ("Verisium", "Exalted Orb", "Scroll of Wisdom")]
    if len(unicas) < 50 or len(itens) < 300:
        sys.exit(f"poucos preços ({len(unicas)}, {len(itens)}): não gravei")
    for nivel, (corte, corte_orbe) in NIVEIS.items():
        ns = limpa((pasta / f"{nivel}.filter").read_text(encoding="utf-8"), aceito)
        tmp = Path(a.DADOS) / "_neversink.tmp"
        tmp.write_text(ns, encoding="utf-8")
        R = s.regras(tmp)
        tmp.unlink()
        some, quieto, forte = [], [], []
        for t, p in itens:
            lim = corte_orbe if p["cat"] == "Currency" else corte
            if p["ex"] < lim and p["qtd"] >= 10 and "Expedition" not in p["cat"]:
                some.append(t)
            elif p["ex"] < CARO:
                quieto.append(t)
            else:
                r = s.acha(R, s.item(t, CLASSE.get(p["cat"], "Stackable Currency"), "Currency"))
                if r is None or r["k"] == "Hide":
                    forte.append(t)
        n = nivel[0]
        txt = (f"# Tieta - NeverSink {nivel} 1.0.3a + abas. Gerado por filtro_neversink.py em {a.time.strftime('%d/%m/%Y')}\n"
               "# Vale a PRIMEIRA regra que casa.\n\n")
        txt += bloco("Espada rara de DUAS MÃOS com atributo bom", "Show",
                     ['Class == "Two Hand Swords"', "Rarity Rare", "UnidentifiedItemTier >= 3"],
                     "\tSetTextColor 255 255 255 255\n\tSetBorderColor 120 255 120 255\n\tSetBackgroundColor 20 90 30 250\n"
                     "\tSetFontSize 45\n\tPlayAlertSound 4 250\n\tPlayEffect Green\n\tMinimapIcon 0 Green Diamond\n")
        txt += bloco(f"Única de base que não passa de {fe.UNICA_BARATA} ex", "Hide",
                     ["Rarity Unique", "Corrupted False", nomes(unicas)], SOME + "\tDisableDropSound True\n")
        txt += bloco("Montinho de Verisium", "Show" if n == "3" else "Hide", ["StackSize < 150", 'BaseType == "Verisium"'],
                     QUIETO if n == "3" else SOME)
        if some:
            txt += bloco("Não paga o clique", "Hide", ["StackSize <= 3", nomes(some)], SOME)
        if quieto:
            txt += bloco(f"Abaixo de {CARO} ex: pequeno e sem som, para juntar na aba", "Show", ["StackSize <= 3", nomes(quieto)], QUIETO)
        if forte:
            txt += bloco(f"{CARO} ex ou mais que o NeverSink esconderia", "Show", [nomes(forte)], FORTE)
        txt += bloco("Gema de suporte", "Hide", ['BaseType "Uncut Support Gem"'], SOME)
        txt += bloco("Gema de habilidade até 18", "Hide", ["GemLevel <= 18", 'BaseType "Uncut Skill Gem"'], SOME)
        destino = fe.DESTINO / f"Tieta - NeverSink {n} + abas.filter"
        destino.write_text(txt + ns, encoding="utf-8")
        # conferência: nada de 5 ex ou mais pode ficar escondido
        R = s.regras(destino)
        esconde = lambda t, p, st=1: (r := s.acha(R, s.item(t, CLASSE.get(p["cat"], "Stackable Currency"), "Currency", st=st))) is None or r["k"] == "Hide"
        caros = [t for t, p in itens if p["ex"] >= CARO and esconde(t, p)]
        print(f"{destino.name}: some {len(some)}, quieto {len(quieto)}, resgatado {len(forte)} {forte[:6]} | caro escondido: {caros}")
        print("   expedição escondida:", [t for t, p in itens if "Expedition" in p["cat"] and esconde(t, p)],
              "| nomes fora do aceito:", {x for l in destino.read_text(encoding="utf-8").splitlines() if l.strip().startswith("BaseType ==") for x in re.findall(r'"([^"]+)"', l) if f'"{x}"' not in aceito})


if __name__ == "__main__":
    main()
