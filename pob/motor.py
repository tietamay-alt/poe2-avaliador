"""Motor de comparação pelo Path of Building (PoE2), sem janela.

Carrega a build (XML salvo pelo PoB) e, para um item copiado no jogo (Ctrl+C), calcula o que muda no personagem:
DPS de verdade (habilidade principal, árvore, suportes), vida, escudo, resistências, armadura, evasão, velocidade.
É o mesmo cálculo da dica de item do PoB (calcsTab:GetMiscCalculator, repSlotName/repItem).

  python motor.py <build.xml> <item.txt> [encaixe]
"""
import json, os, sys
from pathlib import Path
from luapob import Lua

POB = Path(os.environ.get("POB_DIR", str(Path(__file__).resolve().parent / "pob-poe2")))
STATS = ["CombinedDPS", "TotalDPS", "FullDPS", "Life", "EnergyShield", "Mana", "Armour", "Evasion",
         "FireResist", "ColdResist", "LightningResist", "ChaosResist", "EffectiveMovementSpeedMod", "TotalEHP",
         "Str", "Dex", "Int"]

LUA = r'''
local dkjson = require "dkjson"
local STATS = %s
function __pegar(out)
  local r = {}
  for _, k in ipairs(STATS) do r[k] = out[k] end
  return r
end
function __base()
  return dkjson.encode(__pegar(build.calcsTab.mainOutput))
end
function __comparar(texto, encaixe)
  local item = new("Item"):Item(texto)
  if not item.base then return dkjson.encode({erro = "PoB não reconheceu o item"}) end
  item:NormaliseQuality()
  local slot = encaixe ~= "" and encaixe or build.itemsTab:GetComparisonSlotNameForItem(item)
  local calc = build.calcsTab:GetMiscCalculator()
  local antes = calc({})
  local depois = calc({ repSlotName = slot, repItem = item }, true)
  local atual = build.itemsTab.items[build.itemsTab.activeItemSet[slot] and build.itemsTab.activeItemSet[slot].selItemId or 0]
  return dkjson.encode({ encaixe = slot, item = item.name, atual = atual and atual.name or nil,
                         antes = __pegar(antes), depois = __pegar(depois) })
end
'''


class Motor:
    def __init__(self, build_xml):
        self.lua = Lua(POB)
        self.lua.run('dofile("HeadlessWrapper.lua")')
        self.lua.run(LUA % ("{" + ",".join(f'"{s}"' for s in STATS) + "}"))
        self.carregar(build_xml)

    def carregar(self, build_xml):
        xml = Path(build_xml).read_text(encoding="utf-8")
        self.lua.run("loadBuildFromXML(%s); build.calcsTab:BuildOutput()" % self._str(xml))

    @staticmethod
    def _str(s):
        return "[==[" + s.replace("]==]", "]= =]") + "]==]"

    def base(self):
        return json.loads(self.lua.run("return __base()"))

    def comparar(self, texto, encaixe=""):
        r = json.loads(self.lua.run("return __comparar(%s, %s)" % (self._str(texto), self._str(encaixe))))
        if "antes" in r:
            r["muda"] = {k: round((r["depois"].get(k) or 0) - (r["antes"].get(k) or 0), 1)
                         for k in STATS if (r["depois"].get(k) or 0) != (r["antes"].get(k) or 0)}
        return r


if __name__ == "__main__":
    m = Motor(sys.argv[1])
    print(json.dumps(m.base(), ensure_ascii=False))
    if len(sys.argv) > 2:
        print(json.dumps(m.comparar(Path(sys.argv[2]).read_text(encoding="utf-8"),
                                    sys.argv[3] if len(sys.argv) > 3 else ""), ensure_ascii=False, indent=1))
