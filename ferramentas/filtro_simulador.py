import re,sys
from pathlib import Path
D=Path.home()/"OneDrive/Documentos/My Games/Path of Exile 2"
def regras(p):
    R=[];c=None
    for n,l in enumerate(Path(p).read_text(encoding='utf-8-sig').splitlines(),1):
        s=l.split('#')[0].strip() if not l.startswith(('Show','Hide')) else l.strip()
        if re.match(r'(Show|Hide)\b',l): c={'k':l[:4],'n':n,'h':l,'c':[],'a':{}}; R.append(c); continue
        if not s or c is None: continue
        w=s.split(None,1); k=w[0]; v=w[1] if len(w)>1 else ''
        if k.startswith('Set') or k in('PlayAlertSound','PlayEffect','MinimapIcon','DisableDropSound','CustomAlertSound','Continue','EnableDropSound'): c['a'][k]=v
        else: c['c'].append((k,v))
    return R
RA=['Normal','Magic','Rare','Unique']; DES=set()
def casa(it,k,v):
    m=re.match(r'(==|>=|<=|<|>|=|!)?\s*(.*)$',v); op=m.group(1) or ''; vals=re.findall(r'"([^"]*)"|(\S+)',m.group(2)); vals=[a or b for a,b in vals]
    if k not in it: 
        DES.add(k); return False
    x=it[k]
    if k=='Rarity':
        if op in('','==','='): return x in vals
        i,j=RA.index(x) if x in RA else -1,RA.index(vals[0]); return i>=0 and eval(f'{i}{op}{j}')
    if isinstance(x,bool): return str(x)==vals[0]
    if isinstance(x,(int,float)):
        return eval(f'{x}{"==" if op in("","=") else op}{float(vals[0])}')
    if op=='==': return x in vals
    return any(q.lower() in x.lower() for q in vals)
def acha(R,it):
    for r in R:
        if all(casa(it,k,v) for k,v in r['c']):
            if 'Continue' in r['a']: continue
            return r
def item(n,cl,ra='Normal',t=0,q=0,st=1,lv=80,ar=0,ev=0,es=0,**k):
    d=dict(BaseType=n,Class=cl,Rarity=ra,UnidentifiedItemTier=t,Quality=q,StackSize=st,ItemLevel=lv,AreaLevel=80,DropLevel=65,Identified=False,Corrupted=False,Mirrored=False,TwiceCorrupted=False,Sockets=0,BaseArmour=ar,BaseEvasion=ev,BaseEnergyShield=es,GemLevel=0,WaystoneTier=0,HasImplicitMod=False,Width=1,Height=1,AnyEnchantment=False)
    d.update(k); return d
C='Stackable Currency'
ITENS=[item('Tawhoan Tower Shield','Shields','Magic'),item('Volatile Wand','Wands','Rare',1),item('Lithe Blade','Two Hand Swords','Rare',1),item('Galvanic Wand','Wands','Rare',1),item('Galvanic Wand','Wands','Unique'),
item('Revered Vestments','Body Armours','Unique'),item('Sacramental Robe','Body Armours','Rare',5,es=100),item('Ashen Staff','Staves','Rare',1),item('Azure Amulet','Amulets','Magic',1),item('Jade Amulet','Amulets','Magic',1),item('Utility Belt','Belts','Magic',1),item('Plate Belt','Belts','Magic',1),
item('Aegis Quarterstaff','Quarterstaves','Rare',1),item('Cavalry Boots','Boots','Magic',2,ar=50,ev=50),item('Vile Robe','Body Armours','Magic',2,es=50),item('Falconer\'s Jacket','Body Armours','Magic',2,ev=50),item('Flying Spear','Spears','Magic'),item('Balanced Longsword','One Hand Swords','Rare',2),item('Ancestral Sword','Two Hand Swords','Rare',2),
item('Molten Shortsword','One Hand Swords','Rare',2),item('Mechanised Trap','Traps','Rare',2),item('Mechanised Trap','Traps','Rare',3),item('Soaring Mask','Helmets','Rare',2,ev=50),item('Burnished Gauntlets','Gloves','Rare',2,ar=50),item('Woven Cap','Helmets','Rare',4,es=30,ev=20),item('Corsair Coat','Body Armours','Rare',3,ev=90),item('Grinning Mask','Helmets','Rare',1,ev=50),item('Cryptic Crown','Helmets','Rare',1,ar=30,es=20),item('Conjurer Mantle','Body Armours','Rare',1,es=90),item('Desert Cap','Helmets','Magic'),item('Soldier Cuirass','Body Armours','Normal',ar=100),
item('Waystone (Tier 15)','Waystones','Normal',WaystoneTier=15),item('Djinn Barya','Trial Coins'),
item('Perfect Orb of Augmentation',C,'Currency',st=3),item('Greater Orb of Augmentation',C,'Currency'),item("Gemcutter's Prism",C,'Currency'),item('Exceptional Verisium',C,'Currency',st=2),item('Verisium',C,'Currency',st=401),item('Verisium',C,'Currency',st=54),item('Vaal Orb',C,'Currency',st=2),item('Exalted Orb',C,'Currency'),item('Greater Robust Rune','Augment','Currency'),item("Armourer's Scrap",C,'Currency'),item('Orb of Alchemy',C,'Currency'),item("Lesser Jeweller's Orb",C,'Currency'),item('Uncut Support Gem (Level 5)','Uncut Gems','Currency',ItemLevel=5),item('Gold','Gold',st=518),item('Gold','Gold',st=772),item('Fire Quiver','Quivers','Unique'),item('Frayed Shoes','Boots','Unique'),item('Divine Orb',C,'Currency'),item('Rakiata Greatsword','Two Hand Swords','Rare',4),item('Sapphire Ring','Rings','Rare',1)]
if __name__=='__main__':
    R=regras(D/sys.argv[1])
    for i in ITENS:
        r=acha(R,i); print(f"{i['BaseType'][:28]:28} {i['Rarity'][:4]} T{i['UnidentifiedItemTier']} x{i['StackSize']:<4}",(r['k'],r['n'],r['a'].get('SetFontSize'),r['h'][4:90]) if r else None)
    print('condicoes que nao simulei',DES)
