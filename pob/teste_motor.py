from pathlib import Path
import json, sys
sys.path.insert(0, '.')
import motor
from luapob import Lua
m = motor.Motor.__new__(motor.Motor)
m.lua = Lua(motor.POB)
m.lua.run('dofile("HeadlessWrapper.lua")')
m.lua.run(motor.LUA % ("{" + ",".join(f'"{s}"' for s in motor.STATS) + "}"))
d = json.load(open(str(Path(__file__).resolve().parent.parent / 'dados' / 'equipado.json'), encoding='utf-8'))
# build nova: Duelista nível 60 com os itens dele
m.lua.run('newBuild(); build.characterLevelAutoMode = false; build.characterLevel = 60; build.configTab.input.characterLevel=60')
for k, v in d.items():
    for x in (v if isinstance(v, list) else [v]):
        print(k, m.lua.run('local it = new("Item"):Item(%s); if not it.base then return "NAO RECONHECIDO" end; it:NormaliseQuality(); build.itemsTab:AddItem(it, false); return it.name' % m._str(x['texto'])))
m.lua.run('build.itemsTab:PopulateSlots(); build.buildFlag = true; runCallback("OnFrame"); build.calcsTab:BuildOutput()')
print(m.base())
anel = """Item Class: Rings
Rarity: Rare
Teste Anel
Sapphire Ring
--------
Requires: Level 40
--------
+20% to Cold Resistance (implicit)
--------
+99 to maximum Life
+27% to Fire Resistance
+28% to Cold Resistance
"""
print(json.dumps(m.comparar(anel, "Ring 1"), ensure_ascii=False))
