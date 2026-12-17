"""Filtro do Duelista nível 60+: NeverSink 1.0 (REGULAR) com as regras do Duelista por cima.

16/12: o 'Tieta - leveling Duelista' era feito à mão para o começo e o NeverSink da pasta era o 0.10 (de antes da
1.0: a classe 'Shields' nem existe mais). Agora: as regras do Duelista vêm PRIMEIRO (o filtro usa a primeira regra que
casa) e o resto é o NeverSink 1.0, que sabe o valor de moeda, única, runa, waystone etc.

  python filtro_duelista.py <pasta do NeverSink 1.0> [REGULAR|SEMI-STRICT|STRICT]
"""
import sys
from pathlib import Path

DESTINO = Path.home() / "OneDrive/Documentos/My Games/Path of Exile 2"

DUELISTA = r'''# ================================================================================================
# Tieta - Duelista (Mestre das Armas, Cyclone) - nível 60+ - liga Conquerors of Wraeclast
# Regras do Duelista primeiro; o resto é o NeverSink 1.0 (%NIVEL%). Gerado por poe2-avaliador/ferramentas/filtro_duelista.py
# ================================================================================================

# ESPADA rara de DUAS MÃOS: a arma do Cyclone (som + estrela verde)
Show
	Class == "Two Hand Swords"
	Rarity Rare
	ItemLevel >= 45
	SetTextColor 255 255 120 255
	SetBorderColor 120 255 120 255
	SetBackgroundColor 20 60 20 240
	SetFontSize 45
	PlayAlertSound 4 250
	PlayEffect Green
	MinimapIcon 0 Green Diamond

# Espada rara de UMA mão (para o set 3, com a Greentusk)
Show
	Class == "One Hand Swords"
	Rarity Rare
	ItemLevel >= 45
	SetTextColor 255 255 120 255
	SetBorderColor 120 255 120 255
	SetBackgroundColor 20 45 20 230
	SetFontSize 41
	MinimapIcon 2 Green Diamond

# Peça rara de ARMADURA ou ARMADURA/EVASÃO (a do Duelista): destaque médio, para conferir vida e resistência
Show
	Class == "Body Armours" "Helmets" "Gloves" "Boots"
	Rarity Rare
	BaseArmour > 0
	BaseEnergyShield == 0
	ItemLevel >= 45
	SetTextColor 255 255 120 255
	SetBorderColor 220 150 80 255
	SetBackgroundColor 40 25 10 220
	SetFontSize 40
	MinimapIcon 2 Yellow Square

# Anel, amuleto e cinto raros: é deles que sai a resistência que falta
Show
	Class == "Rings" "Amulets" "Belts"
	Rarity Rare
	SetTextColor 255 255 120 255
	SetBorderColor 255 255 120 255
	SetBackgroundColor 40 40 0 230
	SetFontSize 42
	PlayAlertSound 5 200
	MinimapIcon 1 Yellow Circle

'''


def main():
    pasta = Path(sys.argv[1])
    nivel = (sys.argv[2] if len(sys.argv) > 2 else "REGULAR").upper()
    num = {"REGULAR": "1", "SEMI-STRICT": "2", "STRICT": "3"}[nivel]
    ns = (pasta / f"NeverSink's filter 2 - {num}-{nivel}.filter").read_text(encoding="utf-8")
    nome = f"Tieta - Duelista 60+ ({nivel.lower()}).filter"
    (DESTINO / nome).write_text(DUELISTA.replace("%NIVEL%", nivel) + ns, encoding="utf-8")
    print("gravado:", DESTINO / nome)


if __name__ == "__main__":
    main()
