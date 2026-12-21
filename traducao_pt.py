"""Jogo em português: converte o texto do Ctrl+C (pt-BR) no texto em inglês que o avaliador entende.

O dicionário sai de ferramentas/gerar_traducao_pt.py (dados/traducao_pt.json). O que não tiver tradução fica como
veio (a linha some da busca, mas o resto do item é lido).
"""
import json
import os
import re

_DADOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dados", "traducao_pt.json")
_D = None
_NUM = re.compile(r"[+-]?\d+(?:[.,]\d+)?(?:\(\d+(?:[.,]\d+)?-\d+(?:[.,]\d+)?\))?")
NAO_TRADUZIDO = []        # linhas de atributo sem tradução (para eu ir completando)

RARIDADE = {"Normal": "Normal", "Mágico": "Magic", "Raro": "Rare", "Único": "Unique", "Gema": "Gem",
            "Moeda": "Currency", "Carta de Adivinhação": "Divination Card", "Missão": "Quest"}

# 'Classe do Item' quando a base não diz (moedas, gemas...)
CLASSE = {"Moeda Empilhável": "Stackable Currency", "Moedas Empilháveis": "Stackable Currency",
          "Presságio": "Omen", "Presságios": "Omen", "Essência": "Stackable Currency",
          "Essências": "Stackable Currency", "Gemas de Habilidade": "Skill Gems", "Gemas de Suporte": "Support Gems",
          "Gemas de Habilidade Brutas": "Uncut Skill Gems", "Gemas de Suporte Brutas": "Uncut Support Gems",
          "Gemas de Espírito Brutas": "Uncut Spirit Gems", "Aprimoramento": "Augment", "Aprimoramentos": "Augment",
          "Pedras-guia": "Waystones", "Pedra-guia": "Waystones", "Joias": "Jewels", "Joia": "Jewels",
          "Amuletos": "Amulets", "Anéis": "Rings", "Cintos": "Belts", "Botas": "Boots", "Luvas": "Gloves",
          "Elmos": "Helmets", "Armaduras de Corpo": "Body Armours", "Aljavas": "Quivers", "Arcos": "Bows",
          "Bestas": "Crossbows", "Patuás": "Charms", "Ídolos": "Stackable Currency"}

# rótulos 'X: valor' (do client_strings do jogo em pt)
ROTULOS = [("Nível do Item: ", "Item Level: "), ("Tamanho da Pilha: ", "Stack Size: "), ("Qualidade: ", "Quality: "),
           ("Encaixes: ", "Sockets: "), ("Dano Físico: ", "Physical Damage: "), ("Dano Elemental: ", "Elemental Damage: "),
           ("Dano Elétrico: ", "Lightning Damage: "), ("Dano de Frio: ", "Cold Damage: "), ("Dano de Fogo: ", "Fire Damage: "),
           ("Dano de Caos: ", "Chaos Damage: "), ("Chance de Golpe Crítico: ", "Critical Hit Chance: "),
           ("Ataques por Segundo: ", "Attacks per Second: "), ("Armadura: ", "Armour: "), ("Evasão: ", "Evasion Rating: "),
           ("Escudo de Energia: ", "Energy Shield: "), ("Chance de Bloqueio: ", "Block chance: "),
           ("Espírito: ", "Spirit: "), ("Tempo de Recarga: ", "Reload Time: "), ("Nível da Área: ", "Area Level: "),
           ("Nível da Pedra-guia: ", "Waystone Tier: "), ("Espaços de Patuás: ", "Charm Slots: "), ("Raio: ", "Radius: "),
           ("Concede Habilidade: ", "Grants Skill: "), ("Número de Provações: ", "Number of Trials: "),
           ("Nível: ", "Level: ")]
SOZINHOS = {"Corrompido": "Corrupted", "Corrompido Duas Vezes": "Twice Corrupted", "Sem Identificação": "Unidentified",
            "Espelhado": "Mirrored", "Santificado": "Sanctified", "Não Modificável": "Unmodifiable"}
MARCAS = {"(implícito)": "(implicit)", "(runa)": "(rune)", "(melhoria)": "(enchant)", "(encantamento)": "(enchant)",
          "(rompido)": "(fractured)", "(profanado)": "(desecrated)", "(criado)": "(crafted)"}


def _dic():
    global _D
    if _D is None:
        try:
            with open(_DADOS, encoding="utf-8") as f:
                _D = json.load(f)
        except Exception:
            _D = {"nomes": {}, "classe_base": {}, "mods": {}}
    return _D


def eh_pt(texto):
    return bool(texto) and texto.lstrip().startswith("Classe do Item:")


def _nome(pt):
    return _dic()["nomes"].get(pt.strip(), pt.strip())


def _base_magica(nome):
    """'Amuleto Estelar Azul-piscina da Ameaça' -> a base mais longa que aparece dentro do nome."""
    nomes = _dic()["nomes"]
    palavras = nome.split()
    melhor = None
    for i in range(len(palavras)):
        for j in range(len(palavras), i, -1):
            pedaco = " ".join(palavras[i:j])
            if pedaco in nomes and (melhor is None or len(pedaco) > len(melhor)):
                melhor = pedaco
    return nomes[melhor] if melhor else nome


def _mod(s):
    marca = ""
    for pt, en in MARCAS.items():
        if s.endswith(pt):
            s, marca = s[: -len(pt)].strip(), " " + en
            break
    toks = _NUM.findall(s)
    chave = re.sub(r"\s+", " ", _NUM.sub("#", s)).strip()
    en = _dic()["mods"].get(chave)
    if en is None:   # o trade guarda sem o sinal: '+21% à resistência' -> '#% à resistência'
        en = _dic()["mods"].get(chave.replace("+#", "#").replace("-#", "#"))
        if en is not None and en.count("#") == len(toks):
            toks_saida = toks
        elif en is not None:
            en = None
    if en is None or en.count("#") != len(toks):
        if toks and len(NAO_TRADUZIDO) < 300:
            NAO_TRADUZIDO.append(s)
        return s + marca
    for t in toks:
        en = en.replace("#", t, 1)
    return en + marca


def _requer(s):
    s = s.replace("Requer:", "Requires:").replace("Nível", "Level")
    s = re.sub(r"\bFor(?:ça)?\b", "Str", s)
    s = re.sub(r"\bDes(?:treza)?\b", "Dex", s)
    s = re.sub(r"\bInt(?:eligência)?\b", "Int", s)
    return s


def _cabecalho(s):
    s = (s.replace("Modificador de Prefixo", "Prefix Modifier").replace("Modificador de Sufixo", "Suffix Modifier")
         .replace("Modificador Implícito", "Implicit Modifier").replace("Modificador Único", "Unique Modifier"))
    return re.sub(r"\((?:Nível|Grau): (\d+)\)", r"(Tier: \1)", s)


def traduzir(texto):
    """Texto do Ctrl+C em pt -> o mesmo item em inglês (só o que o avaliador usa)."""
    blocos = re.split(r"(\r?\n-{6,}\r?\n)", texto.replace("\r", ""))
    cab = blocos[0].split("\n")
    classe_pt, rar, nomes = "", "", []
    for l in cab:
        if l.startswith("Classe do Item:"):
            classe_pt = l.split(":", 1)[1].strip()
        elif l.startswith("Raridade:"):
            rar = RARIDADE.get(l.split(":", 1)[1].strip(), l.split(":", 1)[1].strip())
        elif l.strip():
            nomes.append(l.strip())
    if rar in ("Rare", "Unique") and len(nomes) >= 2:
        nome_en, base_en = (_nome(nomes[0]) if rar == "Unique" else nomes[0]), _nome(nomes[1])
        linhas_nome = [nome_en, base_en]
    elif rar == "Magic" and nomes:
        base_en = _base_magica(nomes[0])
        linhas_nome = [base_en]
    else:
        base_en = _nome(nomes[0]) if nomes else ""
        linhas_nome = [base_en] if nomes else []
    classe = _dic()["classe_base"].get(base_en) or CLASSE.get(classe_pt, classe_pt)
    saida = [f"Item Class: {classe}", f"Rarity: {rar}"] + linhas_nome
    partes = ["\n".join(saida)]
    for b in blocos[1:]:
        if re.fullmatch(r"\n-{6,}\n", b):
            partes.append(b)
            continue
        novas = []
        for l in b.split("\n"):
            s = l.strip()
            if not s:
                novas.append(l)
            elif s.startswith("Requer"):
                novas.append(_requer(s))
            elif s in SOZINHOS:
                novas.append(SOZINHOS[s])
            elif s.startswith("{") and s.endswith("}"):
                novas.append(_cabecalho(s))
            else:
                for pt, en in ROTULOS:
                    if s.startswith(pt):
                        novas.append(en + s[len(pt):])
                        break
                else:
                    novas.append(_mod(s) if re.search(r"\d", s) else s)
        partes.append("\n".join(novas))
    return "".join(partes)


def nome_da_tela(lido, corte=0.85):
    """Nome em português lido da tela (o OCR erra uma letra ou outra) -> o nome em inglês; None se não conhecer."""
    import difflib
    global _MINUSC
    if _MINUSC is None:
        _MINUSC = {k.lower(): v for k, v in _dic()["nomes"].items()}
    alvo = re.sub(r"\s+", " ", lido).strip().lower()
    if alvo in _MINUSC:
        return _MINUSC[alvo]
    nums = re.findall(r"\d+", alvo)              # 'Nível 17' não pode virar 'Nível 16'
    for k in difflib.get_close_matches(alvo, list(_MINUSC), n=5, cutoff=corte):
        if re.findall(r"\d+", k) == nums:
            return _MINUSC[k]
    return None


_MINUSC = None


def nome_ingles(lido):
    """Jogo em inglês: devolve o próprio nome quando ele existe de verdade (para não trocar por um parecido)."""
    global _INGLES
    if _INGLES is None:
        _INGLES = {v.lower(): v for v in _dic()["nomes"].values()}
    return _INGLES.get(re.sub(r"\s+", " ", lido).strip().lower())


_INGLES = None
