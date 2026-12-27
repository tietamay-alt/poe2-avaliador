"""Filtro do Shadow (adaga, evasão + escudo) para subir nos mapas: sai do 'Duelista mapas (limpo)', que o jogo já aceita.
Troca as duas regras de equipamento e mostra as gemas brutas, que o do Duelista esconde.  python filtro_shadow.py"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import filtro_simulador as s
D = s.D; BASE = D / "Tieta - Duelista mapas (limpo).filter"; NOVO = D / "Tieta - Shadow mapas.filter"
COR = "\tSetTextColor 255 255 255 255\n\tSetBorderColor 28 200 180 255\n\tSetBackgroundColor 10 60 55 240\n"
NOVAS = '''# ADAGA rara: a arma dele. Com atributo bom, som e estrela verde; as outras, sem som
Show
	Class == "Daggers"
	Rarity Rare
	UnidentifiedItemTier >= 3
	SetTextColor 255 255 255 255
	SetBorderColor 120 255 120 255
	SetBackgroundColor 20 90 30 250
	SetFontSize 45
	PlayAlertSound 4 250
	PlayEffect Green
	MinimapIcon 0 Green Diamond

Show
	Class == "Daggers"
	Rarity Rare
''' + COR + '''	SetFontSize 38

# Armadura rara de EVASÃO + ESCUDO com atributo bom
Show
	Class == "Body Armours" "Helmets" "Gloves" "Boots"
	Rarity Rare
	BaseEvasion > 0
	BaseEnergyShield > 0
	BaseArmour == 0
	UnidentifiedItemTier >= 3
''' + COR + '''	SetFontSize 41
	MinimapIcon 2 Cyan Square

'''
GEMAS = '''# WAYSTONE de qualquer tier: o personagem ainda está nos mapas baixos (o do Duelista só mostra 14+)
Show
	WaystoneTier >= 1
	Class == "Waystones"
''' + COR + '''	SetFontSize 43
	PlayAlertSound 2 200
	MinimapIcon 1 Cyan Square

# GEMAS brutas que servem para ele: habilidade 16+ e suporte 3+. As mais fracas somem
Show
	GemLevel >= 16
	BaseType "Uncut Skill Gem"
''' + COR + '''	SetFontSize 43
	PlayAlertSound 2 200
	MinimapIcon 1 Cyan Triangle

Show
	GemLevel >= 3
	BaseType "Uncut Support Gem"
''' + COR + '''	SetFontSize 41
	MinimapIcon 1 Cyan Triangle

Hide
	BaseType "Uncut Skill Gem" "Uncut Support Gem"
	SetFontSize 18
	SetBackgroundColor 20 20 0 0

'''
t = BASE.read_text(encoding="utf-8")
def troca(t, ini, fim, novo):
    assert t.count(ini) == 1 and t.index(fim) > t.index(ini), ini
    return t[:t.index(ini)] + novo + t[t.index(fim):]
t = troca(t, "# Espada rara de DUAS", "# Única barata", NOVAS)
i = t.index("# Gema bruta que ele"); j = i
for _ in range(2): j = t.index("\n\n", j) + 2          # os dois blocos Hide de gema
t = t[:i] + GEMAS + t[j:]
t = t.replace("# Tieta - Duelista, mapas altos, LIMPO.", "# Tieta - Shadow, mapas. Feito por filtro_shadow.py a partir do Duelista.", 1)
NOVO.write_text(t, encoding="utf-8")
R = s.regras(NOVO)
def ver(rot, it):
    r = s.acha(R, it); print(f"{rot:38}", r and r["k"], r and r["n"])
for g, l in (("Uncut Skill Gem", 14), ("Uncut Skill Gem", 16), ("Uncut Skill Gem", 19), ("Uncut Support Gem", 2), ("Uncut Support Gem", 5), ("Uncut Spirit Gem", 17)):
    ver(f"{g} {l}", s.item(g, "Uncut Gems", "Normal", GemLevel=l))
for q in (0, 3): 
    ver(f"adaga rara tier {q}", s.item("Hexed Blade", "Daggers", "Rare", UnidentifiedItemTier=q))
    ver(f"bota eva/es tier {q}", s.item("Bladed Shoes", "Boots", "Rare", ev=100, es=30, UnidentifiedItemTier=q))
for w in (1, 5, 13, 15): ver(f"Waystone {w}", s.item(f"Waystone (Tier {w})", "Waystones", WaystoneTier=w))
ver("espada 2 maos rara tier 3", s.item("Ultra Greatsword", "Two Hand Swords", "Rare", UnidentifiedItemTier=3))
for o in ("Divine Orb", "Exalted Orb", "Chaos Orb", "Vaal Orb"): ver(o, s.item(o, "Stackable Currency", "Currency"))
print("condicoes que o simulador nao conhece:", s.DES)
