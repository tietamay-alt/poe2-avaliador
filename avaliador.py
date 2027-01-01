# -*- coding: utf-8 -*-
"""
Avaliador do baú - Path of Exile 2 (a liga vem do perfil: "liga" em dados/perfil.json).

Como funciona:
  - Fica olhando a área de transferência. No jogo, passe o mouse num item e
    aperte Ctrl+C (ou Ctrl+Alt+C, que traz os tiers). O Ctrl+D do Exiled
    Exchange também conta.
  - Cada item copiado entra na lista, é separado em LUXO PRA TI / LUXO PRA
    VENDER / LIXO / MOEDA, e ganha preço:
      * moedas, runas, essências, gemas brutas: poe2scout (média do mercado);
      * únicas e raras: anúncios do trade oficial, com busca pelos mods.
  - A página http://127.0.0.1:8770 mostra tudo e se atualiza sozinha.

Só usa a biblioteca padrão do Python 3.10+. Não pede login de nada.
"""
import zlib
import base64
import traducao_pt
import ctypes
import datetime
import contextlib
import hashlib
import msvcrt
import json
import math
import random
import os
import re
import statistics
import struct
import sys
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
import webbrowser
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PASTA = os.path.dirname(os.path.abspath(__file__))
DADOS = os.path.join(PASTA, "dados")
os.makedirs(DADOS, exist_ok=True)
ARQ_ITENS = os.path.join(DADOS, "itens.json")
ARQ_PERFIL = os.path.join(DADOS, "perfil.json")
ARQ_LOG = os.path.join(DADOS, "avaliador.log")
PORTA = 8770
UA = "poe2-avaliador/0.2 (+https://github.com/tietamay-alt/poe2-avaliador) - not affiliated with or endorsed by Grinding Gear Games"

PERFIL_PADRAO = {
    "liga": "Standard",
    "nivel": 58,
    "build": "veneno com arco (Pathfinder)",
    "atributos": {"str": 60, "dex": 160, "int": 40},
    "limite_venda_ex": 5,
    "classes_usaveis": ["Bows", "Quivers", "Rings", "Amulets", "Belts", "Body Armours",
                         "Helmets", "Gloves", "Boots", "Charms", "Life Flasks", "Mana Flasks",
                         "Jewels"],
    "palavras_boas": ["poison", "chaos", "projectile", "arrow", "bow", "ailment",
                      "dexterity", "resistance", "maximum life", "spirit",
                      "movement speed", "evasion", "attack speed", "critical"],
    "moedas_de_craft": ["Divine Orb", "Exalted Orb", "Regal Orb", "Chaos Orb", "Orb of Alchemy",
                         "Orb of Augmentation", "Orb of Transmutation", "Orb of Chance",
                         "Artificer's Orb", "Vaal Orb", "Orb of Annulment"]
}


def log(*a):
    linha = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    try:
        print(linha)
    except Exception:
        pass
    with open(ARQ_LOG, "a", encoding="utf-8") as f:
        f.write(linha + "\n")


def ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao


def gravar_json(caminho, dados):
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


PERFIL = ler_json(ARQ_PERFIL, None)
if not PERFIL:
    PERFIL = PERFIL_PADRAO
    gravar_json(ARQ_PERFIL, PERFIL)
LIGA = PERFIL.get("liga", "Standard")

# ---------------------------------------------------------------- rede ---

ARQ_LIMITE = os.path.join(DADOS, "limite_trade.json")


class Limitador:
    """Respeita as regras X-Rate-Limit do site oficial (por política)."""

    def __init__(self):
        self.regras = {}      # politica -> [(max, periodo)]
        self.hist = {}        # politica -> deque de horários
        self.trava = threading.Lock()
        self.bloqueio = 0     # até quando o trade mandou esperar (hora do relógio)
        self.antirobo = 0     # quando o site mostrou a proteção anti-robô

    # 31/12: o avaliador e um script meu buscaram no mesmo segundo e os dois tomaram 10 min de pausa, porque cada processo
    # só contava as próprias buscas. A conta agora fica num arquivo só, que também sobrevive a fechar e abrir o programa.
    @contextlib.contextmanager
    def junto(self):
        """Trava entre processos: lê a conta do arquivo, deixa mexer e grava de volta."""
        with self.trava, open(ARQ_LIMITE + ".trava", "a+b") as f:
            preso = False
            for _ in range(100):
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    preso = True
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                d = ler_json(ARQ_LIMITE, {})
                self.bloqueio = max(self.bloqueio, d.get("bloqueio", 0))
                self.antirobo = max(self.antirobo, d.get("antirobo", 0))
                for k, v in (d.get("regras") or {}).items():
                    self.regras.setdefault(k, [tuple(x) for x in v])
                for k, v in (d.get("hist") or {}).items():
                    self.hist[k] = deque(sorted(set(v) | set(self.hist.get(k, ()))))
                yield
                gravar_json(ARQ_LIMITE, {"bloqueio": self.bloqueio, "antirobo": self.antirobo, "regras": self.regras,
                                         "hist": {k: list(v) for k, v in self.hist.items()}})
            finally:
                if preso:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def pausar(self, ate, antirobo=False):
        with self.junto():
            self.bloqueio = max(self.bloqueio, ate)
            if antirobo:
                self.antirobo = time.time()

    def esperar(self, politica):
        while True:
            with self.junto():
                agora = time.time()
                if agora < self.bloqueio:
                    falta = self.bloqueio - agora
                else:
                    falta = 0
            if falta:
                time.sleep(min(falta + 0.5, 30))
                continue
            with self.junto():
                agora = time.time()
                if agora < self.bloqueio:
                    continue
                h = self.hist.setdefault(politica, deque())
                regras = self.regras.get(politica, [(4, 10), (12, 60)])
                espera = 0
                for mx, per in regras:
                    dentro = [t for t in h if agora - t < per]
                    if len(dentro) >= max(1, mx - 1):
                        espera = max(espera, per - (agora - dentro[0]) + 0.5)
                if politica == "search":
                    for mx, per in ESCONDIDO:
                        dentro = [t for t in h if agora - t < per]
                        if len(dentro) >= mx:
                            espera = max(espera, per - (agora - dentro[-mx]) + 0.5)
                if espera <= 0:
                    h.append(agora)
                    while h and agora - h[0] > 3600:
                        h.popleft()
                    return
            time.sleep(min(espera, 30))

    def aprender(self, politica, cabecalhos):
        r = cabecalhos.get("X-Rate-Limit-Ip")
        if not r:
            return
        regras = []
        for parte in r.split(","):
            try:
                mx, per, _ = parte.split(":")
                regras.append((int(mx), int(per)))
            except ValueError:
                pass
        if regras:
            self.regras[politica] = regras
        # o estado diz quantas buscas o IP já gastou (contando outros programas); perto do teto, espera
        est = cabecalhos.get("X-Rate-Limit-Ip-State") or ""
        for (mx, per), parte in zip(regras, est.split(",")):
            try:
                gastos, _, pena = (int(x) for x in parte.split(":"))
            except ValueError:
                continue
            if pena > 0:
                self.pausar(time.time() + pena)
            elif gastos >= mx - 1:
                self.pausar(time.time() + per / 2)


    def sobra(self):
        """Quantas buscas ainda cabem agora sem passar do limite escondido, e em quantos segundos abre a próxima vaga."""
        with self.junto():
            agora, h = time.time(), self.hist.get("search", ())
            n, falta = 99, 0
            for mx, per in ESCONDIDO:
                dentro = [t for t in h if agora - t < per]
                n = min(n, max(0, mx - len(dentro)))
                if len(dentro) >= mx:
                    falta = max(falta, per - (agora - dentro[-mx]))
            return n, max(falta, self.bloqueio - agora, 0)

    def gasto(self):
        agora, h = time.time(), list(self.hist.get("search", ()))
        return " ".join(f"{sum(agora - t < s for t in h)}/{s}s" for s in (60, 300, 600, 1800))


# 01/01: o site dava 10 min de castigo sem avisar a regra (sem cabeçalho nenhum) bem antes do limite que ele informa (30 em
# 5 min). Nos registros, o castigo veio com 12 a 16 buscas em 5 a 10 min; sem castigo, o máximo foi 13 em 5 min e 15 em 10.
# Ficar abaixo custa 1 ou 2 minutos de espera; passar custa 10.
ESCONDIDO = [(12, 300), (15, 600)]

LIM = Limitador()
ERRO_TRADE = {"complexa": False}


def http(url, dados=None, politica=None, tentativas=3):
    for n in range(tentativas):
        if politica:
            LIM.esperar(politica)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        corpo = None
        if dados is not None:
            corpo = json.dumps(dados).encode()
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, corpo, timeout=25) as r:
                if politica:
                    LIM.aprender(politica, r.headers)
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                espera = int(e.headers.get("Retry-After", "60"))
                log("site pediu calma, esperando", espera, "s |", politica, "| regra", e.headers.get("X-Rate-Limit-Ip"),
                    "| gasto", e.headers.get("X-Rate-Limit-Ip-State"), "| minhas buscas", LIM.gasto())
                LIM.pausar(time.time() + espera + 1)
                avisar_pausa()
                if politica:
                    LIM.esperar(politica)
                continue
            if e.code in (403, 405) and dados is not None:
                # página anti-robô do site: não insiste nem tenta driblar; para todas as buscas por 30 min
                LIM.pausar(time.time() + 1800, antirobo=True)
                log("trade: proteção anti-robô do site nas buscas; parando 30 min")
                return None
            try:
                det = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                det = ""
            log("erro HTTP", e.code, url[:90], det)
            ERRO_TRADE["complexa"] = "too complex" in det
            return None
        except Exception as e:
            log("erro de rede", e, url[:90])
            time.sleep(3)
    return None

# ------------------------------------------------------- poe2scout ---

ICONES_URL = {}   # api id -> endereço da imagem oficial (web.poecdn.com)
PASTA_ICONES = os.path.join(DADOS, "icones")


def icone(apiid):
    """Caminho do PNG da moeda (baixa uma vez e guarda). None se não der."""
    if not apiid:
        return None
    arq = os.path.join(PASTA_ICONES, re.sub(r"[^a-z0-9_-]", "", apiid.lower()) + ".png")
    if os.path.exists(arq):
        return arq
    url = ICONES_URL.get(apiid)
    if not url or urllib.parse.urlparse(url).hostname != "web.poecdn.com":
        return None
    try:
        os.makedirs(PASTA_ICONES, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            dados = r.read()
        if dados[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        with open(arq + ".tmp", "wb") as f:
            f.write(dados)
        os.replace(arq + ".tmp", arq)
        return arq
    except Exception as e:
        log("ícone", apiid, e)
        return None


def slug_scout():
    """O nome curto da liga no poe2scout (Standard = standard, Fate of the Vaal = vaal...). None se ele não tem."""
    ligas = http("https://api.poe2scout.com/poe2/Leagues") or []
    for l in ligas:
        if str(l.get("Value", "")).lower() == LIGA.lower():
            return l.get("ShortName")
    return None


def completar_ninja(novos, div_ex):
    """O que o poe2scout não lista e o poe.ninja sim (29/12: 49 itens, os Soul Core do Jiquani entre eles). Antes ia
    para a troca do trade, que passou a exigir login (HTTP 401) e respondia 'não consegui falar com o trade'."""
    antes = len(novos)

    def um(tipo):
        try:
            req = urllib.request.Request("https://poe.ninja/poe2/api/economy/exchange/current/overview?" +
                                         urllib.parse.urlencode({"league": LIGA, "type": tipo}),
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return tipo, json.load(r)
        except Exception as e:
            log("moedas, poe.ninja:", tipo, e)
            return tipo, None

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as ex:
        paginas = list(ex.map(um, ("SoulCores", "Runes", "Idols", "Essences", "Fragments",
                                       "LineageSupportGems", "Forgemarks")))
    for tipo, d in paginas:
        core = (d or {}).get("core") or {}
        if core.get("primary") != "divine":
            continue
        por_div = div_ex or (core.get("rates") or {}).get("exalted") or 0
        nomes = {i["id"]: i["name"] for i in d.get("items") or []}
        for l in d.get("lines") or []:
            nome, v = nomes.get(l.get("id")), l.get("primaryValue")
            if nome and v and por_div and nome.lower() not in novos:
                novos[nome.lower()] = {"ex": round(v * por_div, 2), "qtd": int((l.get("volumePrimaryValue") or 0) / v),
                                       "cat": tipo, "id": "", "logs": [], "fonte": "poe.ninja"}
    if len(novos) > antes:
        log("poe.ninja completou", len(novos) - antes, "preços que o poe2scout não tem")


class Mercado:
    """Preços médios do poe2scout (moedas e afins), em Exalted."""

    def __init__(self):
        self.precos = {}      # nome -> {"ex":, "qtd":}
        self.ids = {}         # api id (ex.: divine) -> ex
        self.quando = 0
        self.trava = threading.Lock()
        self.baixando = threading.Lock()

    def atualizar(self, forcar=False):
        if not forcar and time.time() - self.quando < 3600 and self.precos:
            return
        # sem preço nenhum (programa recém-aberto), ESPERA quem já está baixando: item lido nos primeiros segundos
        # saía como "não consegui falar com o trade" (31/12, Auric Gold). Com preço velho na mão, não espera.
        if not self.baixando.acquire(timeout=0 if self.precos else 40):
            return
        try:
            self._baixar(forcar)
        finally:
            self.baixando.release()

    def _baixar(self, forcar):
        if not forcar and time.time() - self.quando < 3600 and self.precos:
            return
        if not forcar and not self.precos and time.time() - getattr(self, "tentou", 0) < 900:
            return      # liga nova que o poe2scout ainda não tem: tenta de novo a cada 15 min, sem martelar o site
        self.tentou = time.time()
        slug = slug_scout()
        if not slug:
            log(f"poe2scout ainda não tem a liga '{LIGA}': moedas vão pelo trade; tento de novo em 15 min")
            return
        base = "https://api.poe2scout.com/poe2/Leagues/" + slug
        cats = http(base + "/Items/Categories")
        if not cats:
            return
        novos, ids = {}, {}
        for c in cats.get("CurrencyCategories", []):
            pagina = 1
            while True:
                url = (f"{base}/Currencies/ByCategory?Category={c['ApiId']}&Page={pagina}"
                       f"&PerPage=250&DataPoints=7&FrequencyHours=24")
                d = http(url)
                if not d:
                    break
                for it in d.get("Items", []):
                    p = it.get("CurrentPrice")
                    if p is None:
                        continue
                    novos[it["Text"].lower()] = {"ex": float(p), "qtd": it.get("CurrentQuantity") or 0,
                                                 "cat": c["Label"], "id": it.get("ApiId", ""),
                                                 "logs": [x for x in (it.get("PriceLogs") or []) if x]}
                    if it.get("IconUrl"):
                        ICONES_URL[it.get("ApiId", "")] = it["IconUrl"]
                    ids[it.get("ApiId", "")] = float(p)
                if pagina >= d.get("Pages", 1):
                    break
                pagina += 1
        ref = http(base + "/ReferenceCurrencies") or []
        for r in ref:
            ids[r["ApiId"]] = float(r.get("RelativePrice") or 0) or ids.get(r["ApiId"], 0)
        if novos:
            completar_ninja(novos, ids.get("divine") or 0)
        with self.trava:
            if novos:
                self.precos, self.ids, self.quando = novos, ids, time.time()
        log("poe2scout:", len(novos), "preços de moeda; 1 divine =", round(self.ids.get("divine", 0), 1), "ex")
        for a in ("exalted", "divine", "chaos"):
            icone(a)

    def preco(self, nome):
        return self.precos.get(nome.lower())

    def em_ex(self, quantia, moeda):
        v = self.ids.get(moeda)
        if v is None:
            alt = {"exalted": 1}.get(moeda)
            v = alt
        return None if v is None else quantia * v

    def divine(self):
        return self.ids.get("divine") or 0


MERCADO = Mercado()

# ------------------------------------------------- trade oficial ---

TRADE = "https://www.pathofexile.com/api/trade2"
STATS = {}            # texto normalizado -> [stat ids]
STATS_PRONTO = threading.Event()


def carregar_stats():
    # a lista fica guardada no disco: pronta na hora, mesmo com o trade em pausa
    arq = os.path.join(DADOS, "stats.json")
    guardado = ler_json(arq, None)
    if guardado:
        _montar_stats(guardado)
        if time.time() - os.path.getmtime(arq) < 86400:
            return
    d = http(TRADE + "/data/stats", politica="data")
    if not d:
        return
    gravar_json(arq, d)
    _montar_stats(d)


def _montar_stats(d):
    novo = {}
    for grupo in d.get("result", []):
        for e in grupo.get("entries", []):
            chave = (e.get("type", ""), norm_mod(e["text"]))
            novo.setdefault(chave, []).append(e["id"])
    # o trade guarda 'contains an additional Rare Chest' e o jogo mostra '2 additional Rare Chests' (28/12, Tablet)
    for (tipo, txt), ids in list(novo.items()):
        m = re.match(r"^(.*\b(?:contains|has)) an additional ((?:[a-z']+ ){0,3}[a-z']+)$", txt)
        if m and not re.search(r"\b(of|to|with|in|for)\b", m[2]):
            coisa = m[2][:-1] + "ies" if re.search(r"[^aeiou]y$", m[2]) else m[2] + ("es" if re.search(r"(s|x|ch|sh)$", m[2]) else "s")
            novo.setdefault((tipo, f"{m[1]} # additional {coisa}"), ids)
    # 'Charm Slot (Global)' no trade, '+3 Charm Slots' no jogo: sem isto a Pragmatism de 2 div saiu por 200 ex (01/01)
    for (tipo, txt), ids in list(novo.items()):
        if txt.endswith(" (global)"):
            curto = txt[:-len(" (global)")]
            novo.setdefault((tipo, curto), ids)
            if curto.endswith("slot"):
                novo.setdefault((tipo, curto + "s"), ids)
    STATS.clear()
    STATS.update(novo)
    STATS_PRONTO.set()
    log("trade: carregados", len(STATS), "textos de mod")


NUM = re.compile(r"[+-]?\d+(?:\.\d+)?(?:\(\s*[+-]?\d+(?:\.\d+)?\s*-\s*[+-]?\d+(?:\.\d+)?\s*\))?")


def norm_mod(t):
    t = re.sub(r"\[([^\]|]*\|)?([^\]]*)\]", r"\2", t)   # [Tag|Texto] -> Texto
    t = t.replace("+#", "#").replace("-#", "#")
    t = NUM.sub("#", t)
    t = t.replace("+#", "#")
    return re.sub(r"\s+", " ", t).strip().lower()


def valores(t):
    t = re.sub(r"\(\s*[+-]?\d+(?:\.\d+)?\s*-\s*[+-]?\d+(?:\.\d+)?\s*\)", "", t)
    return [float(x) for x in re.findall(r"[+-]?\d+(?:\.\d+)?", t)]


CATEGORIA = {
    "Rings": "accessory.ring", "Amulets": "accessory.amulet", "Belts": "accessory.belt",
    "Body Armours": "armour.chest", "Helmets": "armour.helmet", "Gloves": "armour.gloves",
    "Boots": "armour.boots", "Shields": "armour.shield", "Bucklers": "armour.buckler",
    "Foci": "armour.focus", "Quivers": "armour.quiver", "Bows": "weapon.bow",
    "Crossbows": "weapon.crossbow", "Wands": "weapon.wand", "Staves": "weapon.staff",
    "Quarterstaves": "weapon.warstaff", "Sceptres": "weapon.sceptre", "Spears": "weapon.spear",
    "One Hand Maces": "weapon.onemace", "Two Hand Maces": "weapon.twomace",
    "Jewels": "jewel", "Charms": "flask.charm", "Life Flasks": "flask.life", "Mana Flasks": "flask.mana",
    "Talismans": "weapon.talisman", "Flails": "weapon.flail",
    # 23/12: faltavam estas. Sem a categoria, a arma era buscada pela base com os danos locais como se fossem
    # atributos soltos: dava 0 e aparecia "RARO, ninguém vendendo" em espada que não vale nada.
    "One Hand Swords": "weapon.onesword", "Two Hand Swords": "weapon.twosword",
    "One Hand Axes": "weapon.oneaxe", "Two Hand Axes": "weapon.twoaxe",
    "Daggers": "weapon.dagger", "Claws": "weapon.claw", "Traps": "weapon.trap",
    "Tower Shields": "armour.towershield", "Targes": "armour.targe", "Crest Shields": "armour.crestshield",
}


ARQ_VISTOS = os.path.join(DADOS, "vistos.json")
VISTOS = ler_json(ARQ_VISTOS, {})      # busca -> {"quando", "anuncios": {id: preço em ex}}


def idade_dias(l):
    try:
        s = l["listing"]["indexed"].replace("Z", "+00:00")
        from datetime import datetime, timezone
        return (datetime.now(timezone.utc) - datetime.fromisoformat(s)).total_seconds() / 86400
    except Exception:
        return None


def fmt_idade(d):
    if d < 1 / 24:
        return "menos de 1 h"
    if d < 1:
        return f"{round(d * 24)} h"
    if d < 60:
        return f"{round(d)} dia" + ("s" if round(d) > 1 else "")
    return f"{round(d / 30)} meses"


def liquidez(listagens, chave):
    """Quanto o item gira: idade dos anúncios mais baratos e o que sumiu desde a última busca igual."""
    idades = [d for d in (idade_dias(l) for l in listagens if l) if d is not None]
    partes = []
    if idades:
        novos = sum(1 for d in idades if d <= 2)
        med = statistics.median(idades)
        if novos >= max(3, len(idades) // 2):
            partes.append(f"gira rápido ({novos} de {len(idades)} anunciados nos últimos 2 dias)")
        elif med > 30:
            partes.append(f"parado: os mais baratos estão à venda há {fmt_idade(med)} (o pedido não é o que vende)")
        else:
            partes.append(f"anúncios com idade típica de {fmt_idade(med)}")
    # memória: anúncio que estava na busca igual e sumiu = provavelmente vendido
    agora = {l["id"]: MERCADO.em_ex(float(l["listing"]["price"]["amount"]), l["listing"]["price"]["currency"])
             for l in listagens if l and l.get("listing", {}).get("price")}
    velho = VISTOS.get(chave)
    if velho and agora:
        menor = min(v for v in agora.values() if v) if any(agora.values()) else 0
        sumiram = [p for i, p in velho["anuncios"].items() if i not in agora and p and p <= menor * 1.5]
        horas = (time.time() - velho["quando"]) / 3600
        if sumiram:
            partes.append(f"{len(sumiram)} sumiram em {fmt_idade(horas / 24)} (provável venda, a partir de "
                          f"{fmt_curto(min(sumiram))})")
    VISTOS[chave] = {"quando": time.time(), "anuncios": agora}
    gravar_json(ARQ_VISTOS, VISTOS)
    return " · ".join(partes)


def ordem_preco(listagens, fora=None):
    """Preços em ex. Anúncio em moeda que não sei converter vai para 'fora' (nunca some calado)."""
    if not MERCADO.ids:
        MERCADO.atualizar()   # sem a tabela de moedas, só o exalted convertia e o resto sumia
    vals = []
    for l in listagens:
        p = (l or {}).get("listing", {}).get("price") or {}
        ex = MERCADO.em_ex(float(p.get("amount", 0)), p.get("currency", ""))
        if ex:
            vals.append(ex)
        elif p and fora is not None:
            fora.append(f"{p.get('amount')} {p.get('currency')}")
    return sorted(vals)


# De onde vem o preço, na ordem: compra imediata (dá para comprar agora, preço real), vendedor
# online, e só por último 'qualquer um' (cheio de anúncio velho e preço de isca de quem está offline).
STATUS = [("securable", "compra imediata")]   # ele: "só nos basta busca de compra imediata"


def sem_isca(precos):
    """Tira os preços absurdamente baixos (isca): menos de 1/4 da mediana dos 10 mais baratos."""
    if len(precos) < 3:
        return precos
    med = precos[len(precos) // 2]
    return [p for p in precos if p >= med / 4] or precos


# 01/01: 'Query is too complex' (o craft da calça dele, e raras com muito atributo): o site limita os filtros por busca.
# Com escolha ("1 destes 4") passou com 10 filtros e falhou com 11. Aqui a busca emagrece pelo que menos muda o preço.
TETO_FILTROS = {True: 10, False: 99}        # com escolha / sem escolha; o de baixo se aprende na primeira recusa


def tamanho_busca(q):
    return (sum(len(g["filters"]) for g in q.get("stats") or []) + sum(len(v["filters"]) for v in q.get("filters", {}).values()),
            any(g["type"] == "count" for g in q.get("stats") or []))


def emagrecer(q):
    """Deixa a busca dentro do teto: sai a data do anúncio, a 2ª defesa e, por fim, o atributo mais fraco (o último)."""
    fs = q.get("filters", {})
    n, escolha = tamanho_busca(q)
    while n > TETO_FILTROS[escolha]:
        eq = (fs.get("equipment_filters") or {}).get("filters") or {}
        e = [g for g in q.get("stats") or [] if g["type"] == "and" and len(g["filters"]) > 1]
        if "trade_filters" in fs:
            fs.pop("trade_filters")
        elif len(eq) > 1:
            eq.pop(list(eq)[-1])
        elif e:
            e[0]["filters"].pop()
        else:
            break
        n, escolha = tamanho_busca(q)
    return q


def buscar_trade(consulta, status_lista=None):
    url = f"{TRADE}/search/poe2/{urllib.parse.quote(LIGA)}"
    # a mesma busca feita há menos de 2 h volta da memória: não gasta a cota do trade
    q0 = json.loads(json.dumps(consulta["query"]))
    q0.pop("status", None)
    ck = json.dumps([q0, consulta.get("sort"), status_lista], sort_keys=True)
    arq = os.path.join(PASTA_BUSCAS, hashlib.sha1((LIGA + ck).encode()).hexdigest() + ".json")
    guardada = CACHE_BUSCA.get(ck) or ler_json(arq, None)
    if guardada:
        idade = time.time() - guardada[0]
        if idade < 7200:
            return guardada[1]
        if idade < 172800 and time.time() < LIM.bloqueio:      # trade em pausa: o preço de até 2 dias atrás serve, avisando
            return dict(guardada[1], idade=idade)
    res = None
    for status, rotulo in (status_lista or STATUS):
        consulta["query"]["status"] = {"option": status}
        emagrecer(consulta["query"])
        for _ in range(3):
            ERRO_TRADE["complexa"] = False
            r = http(url, consulta, politica="search")
            if r or not ERRO_TRADE["complexa"]:
                break
            n, escolha = tamanho_busca(consulta["query"])
            TETO_FILTROS[escolha] = n - 1
            emagrecer(consulta["query"])
            log("busca com filtros demais:", n, "->", tamanho_busca(consulta["query"])[0])
            if tamanho_busca(consulta["query"])[0] >= n:
                break
        if not r or "result" not in r:
            continue
        ids, total = r["result"], r.get("total", 0)
        link = f"https://www.pathofexile.com/trade2/search/poe2/{urllib.parse.quote(LIGA)}/{r['id']}"
        precos, liq, fora = [], "", []
        q2 = json.loads(json.dumps(consulta["query"]))
        q2.pop("status", None)
        chave = json.dumps(q2, sort_keys=True)
        if ids:
            lote = ",".join(ids[:10])
            f = http(f"{TRADE}/fetch/{lote}?query={r['id']}&realm=poe2", politica="fetch")
            if f:
                precos = ordem_preco(f.get("result", []), fora)
                if status != "securable":   # na compra imediata o barato é real (pode ser oportunidade)
                    precos = sem_isca(precos)
                try:
                    liq = liquidez(f.get("result", []), chave)
                except Exception as e:
                    log("liquidez", e)
        res = {"total": total, "precos": precos, "link": link, "fonte": status, "rotulo": rotulo, "liq": liq, "fora": fora,
               "lista": (f or {}).get("result", []) if ids else []}
        if len(precos) >= 3:
            break
    if res is not None and not (res.get("fora") and not res.get("precos")):   # não guarda busca que não converti
        CACHE_BUSCA[ck] = (time.time(), res)
        try:
            gravar_json(arq, [time.time(), res])
            guardar_anuncios(res["lista"])
        except OSError as e:
            log("guardar busca:", e)
    return res


CACHE_BUSCA = {}
PASTA_BUSCAS = os.path.join(DADOS, "buscas")
os.makedirs(PASTA_BUSCAS, exist_ok=True)


def guardar_anuncios(lista):
    """Anúncio de verdade, com atributos e preço: vira material para a estimativa aprender."""
    with open(os.path.join(DADOS, "anuncios.jsonl"), "a", encoding="utf-8") as f:
        for l in lista:
            it, pr = (l or {}).get("item") or {}, ((l or {}).get("listing") or {}).get("price") or {}
            ex = MERCADO.em_ex(float(pr.get("amount", 0) or 0), pr.get("currency", "")) if pr else 0
            if ex and it.get("rarity") == "Rare":
                f.write(json.dumps({"id": l.get("id"), "hora": int(time.time()), "ex": round(ex, 2),
                                    "item": {k: v for k, v in it.items() if k in ("baseType", "ilvl", "corrupted", "properties",
                                             "requirements", "extended", "sockets") or k.endswith("Mods")}},
                                   ensure_ascii=False, separators=(",", ":")) + "\n")


def limpar_buscas():
    for n in os.listdir(PASTA_BUSCAS):
        a = os.path.join(PASTA_BUSCAS, n)
        if n.endswith((".json", ".tmp")) and time.time() - os.path.getmtime(a) > 172800:
            os.remove(a)


def consulta_base(extra_filtros=None):
    q = {"query": {"status": {"option": "any"},
                   "filters": {"trade_filters": {"filters": {"indexed": {"option": "1month"}}}}},
         "sort": {"price": "asc"}}
    if extra_filtros:
        q["query"]["filters"].update(extra_filtros)
    return q


def resumo_preco(res, rotulo):
    if not res:
        if time.time() - LIM.antirobo < 1800:
            ate = time.strftime("%H:%M", time.localtime(LIM.bloqueio))
            return {"estado": "fila", "texto": f"o site do trade está barrando buscas automáticas (anti-robô); volto a tentar às {ate}"}
        return {"estado": "erro", "texto": "não consegui falar com o trade"}
    p = res["precos"]
    if not p:
        if res.get("fora"):
            return {"estado": "ok", "ex": 0, "link": res["link"], "n": res["total"],
                    "texto": f"{res['total']} à venda, em moeda que não consegui converter: " + ", ".join(res["fora"][:3])}
        return {"estado": "ok", "ex": 0, "texto": "ninguém vendendo na compra imediata", "link": res["link"],
                "n": res["total"]}
    # compra imediata: o mais barato é preço de verdade. Nos outros, o 3º (o 1º costuma ser isca).
    if res.get("fonte") == "securable" or len(p) < 3:
        est = p[0]
    else:
        est = p[min(2, len(p) - 1)]
    topo = p[min(4, len(p) - 1)]
    faixa = f"de {fmt_curto(p[0])} a {fmt_curto(topo)}" if topo > p[0] * 1.05 else ""
    aviso = " · poucos à venda, preço incerto" if len(p) < 3 else ""
    # OPORTUNIDADE: o mais barato bem abaixo do preço normal (a mediana dos outros mais baratos)
    oport = ""
    if len(p) >= 4:
        resto = p[1:]
        normal = resto[len(resto) // 2]
        if res["total"] <= 20:
            normal = p[2]       # poucos à venda: a mediana pegava quem pede 10x mais; vale o 3º mais barato
        # só vale a corrida quando o normal já é dinheiro (10 ex+): 1 ex contra 5 ex é barulho do mercado
        if p[0] <= normal * 0.6 and normal >= 10 and normal - p[0] >= 5:
            est = normal   # o valor do item é o normal; o barato é a chance de compra
            oport = (f"OPORTUNIDADE: um à venda por {fmt_curto(p[0])}, o normal é {fmt_curto(normal)} "
                     f"({round(100 * (1 - p[0] / normal))}% abaixo)")
    # QUEM VENDE (10/12, ele: 'tem que ter um aviso de liquidez com relação às pessoas que estão vendendo'):
    # o mais barato a 1 ex quase sempre é alguém despejando o que tem (vários anúncios iguais, preço mínimo do trade).
    # Isso não é pechincha para comprar; é CONCORRÊNCIA para quem quer vender: ninguém paga o 'normal' enquanto
    # ele estiver lá.
    vend = []
    for l in res.get("lista") or []:
        li = (l or {}).get("listing") or {}
        pr = li.get("price") or {}
        ex = MERCADO.em_ex(float(pr.get("amount", 0) or 0), pr.get("currency", "")) if pr else 0
        quem = ((li.get("account") or {}).get("name") or "?")
        if ex:
            vend.append((ex, quem))
    vend.sort()
    concorrencia = ""
    if vend:
        barato_ex, barato_quem = vend[0]
        do_mesmo = sum(1 for _, q in vend if q == barato_quem)
        no_piso = sum(1 for e, _ in vend if e <= barato_ex * 1.05)
        despejo = barato_ex <= 1.01 or do_mesmo >= 2
        if oport and despejo:
            normal_txt = oport.split("o normal é ")[-1].split(" (")[0]
            oport = ""
            piso_txt = fmt_curto(barato_ex)
            concorrencia = (f"CONCORRÊNCIA: {barato_quem} anuncia a {piso_txt}"
                            + (f" ({do_mesmo} anúncios dele aqui)" if do_mesmo >= 2 else "")
                            + f". Vende rápido perto de {piso_txt}; por {normal_txt} só esperando ele sair")
        nomes = {q for _, q in vend}
        texto_vend = f"{len(nomes)} vendedores nos {len(vend)} mais baratos"
        if no_piso >= 2:
            texto_vend += f" · {no_piso} no preço mais baixo"
    else:
        texto_vend = ""
    texto = f"{res['total']} à venda" + (f" · os 5 mais baratos {faixa}" if faixa else "") + aviso
    if texto_vend:
        texto += "\n" + texto_vend
    if concorrencia:
        texto = concorrencia + "\n" + texto
    piso = bool(concorrencia)
    if len(p) >= 5 and res["total"] >= 30 and p[4] <= p[0] * 1.02 and not oport:
        # muitos pedindo o MESMO preço redondo (ex.: 1 annul): é o pedido-padrão de quem quer se livrar; não é venda
        piso = True
        texto = (f"ENCALHADO: {res['total']} à venda e os mais baratos todos a {fmt_curto(p[0])} (preço-padrão de quem "
                 "quer se livrar). Pedido não é venda: espera vender por menos, ou nem vale anunciar\n") + \
            f"{res['total']} à venda" + aviso
    if sum(1 for x in p[:5] if x <= 1.01) >= 3 and not oport:
        # ninguém anuncia por menos de 1 ex: muitos a 1 ex = o piso, o item vale isso ou menos
        texto = "PISO DO MERCADO: muitos à venda a 1 ex (o mínimo do trade); vale isso ou menos\n" + texto
    if res.get("liq"):
        texto += "\n" + res["liq"]
    if res.get("idade"):
        texto = f"PREÇO DE {fmt_idade(res['idade'] / 86400)} ATRÁS (o trade está em pausa)\n" + texto
    return {"estado": "ok", "ex": round(est, 2), "n": res["total"], "link": res["link"], "incerto": piso or None,
            "fonte": res.get("rotulo", ""), "faixa": faixa, "oportunidade": oport,
            "texto": (oport + "\n" + texto) if oport else texto}


def preco_base(it):
    """Preço da BASE branca: vale por si (Orb of Chance vira única cara, base boa para craftar)."""
    q = consulta_base({"type_filters": {"filters": {"rarity": {"option": "normal"}}},
                       "misc_filters": {"filters": {"corrupted": {"option": "false"}}}})
    q["query"]["type"] = it["base"]
    if it["ilvl"] >= 75:   # para craftar o item level conta; abaixo disso a base vale pelo chance
        q["query"]["filters"]["misc_filters"]["filters"]["ilvl"] = {"min": min(it["ilvl"], 82)}
    rotulo = "bases iguais"
    if it.get("excepcional"):   # o que vale na excepcional é o encaixe a mais ou a qualidade acima de 20%
        eq = {}
        if it.get("encaixes"):
            eq["rune_sockets"] = {"min": it["encaixes"]}
            rotulo += f" com {it['encaixes']} encaixes"
        if it.get("qualidade", 0) > 20:
            q["query"]["filters"]["type_filters"]["filters"]["quality"] = {"min": it["qualidade"]}
            rotulo += f" e {it['qualidade']}% de qualidade"
        if eq:
            q["query"]["filters"]["equipment_filters"] = {"filters": eq}
    r = resumo_preco(buscar_trade(q), rotulo)
    r["base"] = True
    return r


RAIO = re.compile(r"^Upgrades Radius to (Medium|Large|Very Large)", re.I)


def mod_raio(it):
    """Joia de raio (Time-Lost...): o mod que aumenta o raio, se tiver."""
    return next((m for m in it["mods"] if RAIO.match(m["texto"])), None)


def preco_joia_raio(it):
    """Joia de raio vale pela base + o raio (o resto dos mods quase não muda o preço)."""
    STATS_PRONTO.wait(180)
    m = mod_raio(it)
    ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) or STATS.get(("explicit", norm_mod(m["texto"])))
    if not ids:
        return {"estado": "sem", "texto": "não achei o mod do raio no trade"}
    rar = it["raridade"].lower()
    q = consulta_base({"type_filters": {"filters": {"rarity": {"option": rar}}},
                       "misc_filters": {"filters": {"corrupted": {"option": "false"}}}})
    q["query"]["type"] = it["base"]
    q["query"]["stats"] = [{"type": "and", "filters": [{"id": ids[0]}]}]
    r = resumo_preco(buscar_trade(q), "iguais")
    tam = RAIO.match(m["texto"]).group(1)
    r["busca"] = f"{it['base']} {'mágica' if rar == 'magic' else 'rara'}, raio {tam}"
    r["curva"] = curva({"total": r.get("n", 0)}) if r.get("estado") == "ok" else ""
    return r


def num_afixos(it, filtro=None):
    """Atributos de verdade: o duplo (2 linhas, 1 cabeçalho) conta 1; a skill da base (Grants Skill) não conta."""
    if filtro is None and it.get("com_cab"):
        return it["prefixos"] + it["sufixos"]
    vistos = set()
    for i, m in enumerate(it["mods"]):
        if m["tipo"] in ("implicit", "rune", "enchant") or m["texto"].startswith("Grants Skill"):
            continue
        if filtro is None or filtro(m):
            vistos.add(m["afixo"] if m.get("afixo") else f"linha{i}")
    return len(vistos)


def espacos(it):
    """Prefixos/sufixos livres: dá para pôr atributo com currency (valoriza); cheio = vale o que tem."""
    if it["raridade"] not in ("Magic", "Rare") or it.get("corrompido"):
        return ""
    if not it.get("com_cab"):
        return "(Ctrl+Alt+C mostra os espaços livres)"
    maxi = 1 if it["raridade"] == "Magic" else (2 if "Jewel" in it["classe"] else 3)
    p, s = max(0, maxi - it.get("prefixos", 0)), max(0, maxi - it.get("sufixos", 0))
    if not p and not s:
        return "sem espaço livre (vale pelo que já tem)"
    partes = [f"{p} prefixo" + ("s" if p > 1 else "")] if p else []
    partes += [f"{s} sufixo" + ("s" if s > 1 else "")] if s else []
    return "livre: " + " e ".join(partes) + " (dá para pôr atributo com currency: valoriza)"


def eh_gema(it):
    return it["raridade"] == "Gem" or ("Gem" in it["classe"] and not eh_moeda(it))


def nivel_anuncio(l):
    for p in ((l or {}).get("item", {}).get("properties") or []):
        if p.get("name") == "Level" and p.get("values"):
            m = re.match(r"(\d+)", str(p["values"][0][0]))
            if m:
                return int(m.group(1))
    return None


def preco_gema(it):
    """Gema vale pelo NÍVEL: a 20 pede personagem 90; a de nível baixo serve cedo e pode ser rara."""
    lvl = it.get("nivel_gema")
    if not lvl:
        return preco_pelo_nome(it)
    q = consulta_base({"misc_filters": {"filters": {"gem_level": {"min": lvl, "max": lvl}}}})
    q["query"]["type"] = it["base"]
    exato = buscar_trade(q)
    r = resumo_preco(exato, "iguais")
    r["busca"] = f"{it['base']} nível {lvl}" + (f", {it['qualidade']}% de qualidade" if it.get("qualidade") else "")
    if r.get("estado") != "ok" or (r.get("n") or 0) >= 3:
        if r.get("estado") == "ok":
            r["curva"] = curva({"total": r.get("n", 0)})
        return r
    poucos = r if r.get("n") else None
    # ninguém vende ESSE nível: mostra os vizinhos (o mais barato de cada nível)
    q["query"]["filters"]["misc_filters"]["filters"]["gem_level"] = {"min": max(1, lvl - 4), "max": lvl + 6}
    viz = buscar_trade(q)
    por_nivel = {}
    for l in (viz or {}).get("lista", []):
        n = nivel_anuncio(l)
        pr = (l or {}).get("listing", {}).get("price") or {}
        ex = MERCADO.em_ex(float(pr.get("amount", 0)), pr.get("currency", ""))
        if n and ex and (n not in por_nivel or ex < por_nivel[n]):
            por_nivel[n] = ex
    if poucos:   # 1-2 do nível exato: o preço dele + a régua dos vizinhos
        regua = " · ".join(f"nível {n} a partir de {fmt_curto(v)}" for n, v in sorted(por_nivel.items()) if n != lvl)
        if regua:
            poucos["texto"] += "\nRÉGUA (outros níveis): " + regua
        return poucos
    if not por_nivel:
        r.update(texto=f"ninguém vende nível {lvl} nem os vizinhos ({max(1, lvl - 4)} a {lvl + 6}): raríssima",
                 curva="sem régua: anuncia alto e baixa aos poucos")
        return r
    partes = [f"nível {n} a partir de {fmt_curto(v)}" for n, v in sorted(por_nivel.items())]
    acima = [v for n, v in sorted(por_nivel.items()) if n > lvl]
    abaixo = [v for n, v in sorted(por_nivel.items()) if n < lvl]
    est = acima[0] if acima else (abaixo[-1] if abaixo else 0)
    r.update(ex=round(est, 2), estimado=True, link=viz["link"],
             texto=f"ESTIMADO: nenhuma nível {lvl} à venda (rara nesse nível)\n" + " · ".join(partes),
             curva="a de nível mais baixo serve mais cedo: anuncia perto da do nível acima e ajusta")
    return r


def historico_moeda(p):
    """7 dias de troca oficial (poe2scout): tendência do preço e quanto se negocia por dia."""
    logs = sorted(p.get("logs") or [], key=lambda x: x["Time"])
    if len(logs) < 2:
        return ""
    ini, fim = logs[0]["Price"], logs[-1]["Price"]
    vol = statistics.mean(x.get("Quantity") or 0 for x in logs)
    var = (fim / ini - 1) * 100 if ini else 0
    tend = "estável" if abs(var) < 5 else (f"subiu {var:.0f}%" if var > 0 else f"caiu {-var:.0f}%")
    giro = "gira muito" if vol >= 100 else "gira bem" if vol >= 20 else "gira pouco" if vol >= 3 else "quase não gira"
    return f"7 dias: {tend} · ~{vol:.0f} negociadas por dia ({giro})"


def preco_real(p):
    """O preço de quem VENDE, não o de quem pede alto. O 'CurrentPrice' do poe2scout é o anúncio do momento: com
    pouca gente vendendo ele dispara (Rune of Renown: 266 div pedido, 72 div a média do dia, 0,4-4 div na semana).
    Vale a média negociada de hoje (ou dos últimos dias) quando o anúncio foge dela."""
    atual = p["ex"]
    logs = sorted((x for x in (p.get("logs") or []) if x.get("Price")), key=lambda x: x["Time"], reverse=True)
    r = {"ex": atual, "atual": atual, "pico": "", "sugestao": "", "fonte": p.get("fonte") or "anúncio atual"}
    if not logs:
        return r
    # média PONDERADA pelas vendas de hoje + ontem (dia do site = UTC: às 21h daqui nasce um 'hoje' com 3 vendas,
    # e a média dele sozinha fazia o preço pular: essência a 1 ex num minuto e 332 no outro)
    dois = logs[:2]
    qtd2 = sum((x.get("Quantity") or 0) for x in dois)
    if qtd2 >= 5:
        ref = sum(x["Price"] * (x.get("Quantity") or 0) for x in dois) / qtd2
        fonte = f"média de hoje e ontem ({qtd2} negociadas)"
    else:
        ref = statistics.median(x["Price"] for x in logs[:3])
        fonte = "média dos últimos dias"
    if (p.get("qtd") or 0) >= 10 and ref * 0.5 <= atual <= ref * 2:
        vend = atual
    elif atual < ref * 0.5 and (p.get("qtd") or 0) >= 30:      # com poucos anúncios o 'atual' é ruído (runa a 1 ex)
        # alguém já vende bem abaixo da média do dia: ninguém compra o teu acima disso (o preço está caindo)
        vend, r["fonte"] = atual, "anúncio atual (abaixo da média do dia: o preço está caindo)"
        r["pico"] = f"CAINDO: hoje negociou a ~{fmt_curto(ref)}, mas agora já vendem a {fmt_curto(atual)}"
    else:
        vend, r["fonte"] = ref, fonte
    # PICO recente (08/12: runas subiram 3-20x num dia e a média de hoje ainda carrega isso): vale o normal da semana
    # comparado em DIVINE de cada dia: a exalted perdeu valor rápido (divine 228 -> 816 ex de 07 a 09/12)
    dpd = {x["Time"][:10]: x["Price"] for x in ((MERCADO.precos.get("divine orb") or {}).get("logs") or []) if x.get("Price")}
    em_div = [(x["Price"] / dpd[x["Time"][:10]]) for x in logs if x["Time"][:10] in dpd]
    dv_agora = MERCADO.divine() or 0
    if len(em_div) >= 4 and dv_agora and p.get("id") != "divine":
        antes_div = statistics.median(em_div[2:7])
        antes_pico = antes_div * dv_agora
        if antes_div and max(em_div[0], em_div[1]) > antes_div * 2 and vend > antes_pico * 1.5:
            vend = max(antes_pico * 1.5, min(vend, atual))
            r["fonte"] = "normal da semana (ontem/hoje teve pico)"
            r["pico"] = (f"PICO RECENTE: a semana negociou ~{fmt_curto(antes_pico)}, ontem/hoje subiu; "
                         "quem pede o preço do pico não vende")
    # QUEDA SEGUIDA (10/12, as ordens dele encalharam: runas a 4-6 div com a balança a 1-3): se o preço caiu dois
    # dias seguidos (em divine), vale o de HOJE (é o que a balança do jogo mostra), não a média que carrega ontem
    # (em ex: a exalted perde valor, então a queda em ex é até menor que a real)
    tres = [x["Price"] for x in logs[:3]]
    if len(tres) == 3 and dv_agora and logs[0]["Time"][:10] == datetime.datetime.utcnow().strftime("%Y-%m-%d") \
            and tres[0] < tres[1] * 0.85 and tres[1] < tres[2] * 0.85:
        hoje_ex = tres[0]
        if hoje_ex < vend:
            vend = hoje_ex
            r["fonte"] = "preço de hoje (caiu dois dias seguidos)"
            dd = [round(x / dv_agora, 1) for x in tres]
            r["pico"] = (f"CAINDO: {dd[2]} → {dd[1]} → {dd[0]} div nos últimos dias; "
                         "põe a ordem na balança (⚖) ou vende logo, amanhã deve estar menos")
    r["ex"] = vend
    antes = [x["Price"] for x in logs[1:]]
    if antes and not r["pico"]:
        sem = statistics.median(antes)
        if sem and vend > sem * 5:
            r["pico"] = f"PICO: na semana valia ~{fmt_curto(sem)}; pode cair rápido, vende logo"
        elif sem and vend < sem * 0.2:
            r["pico"] = f"DESPENCOU: na semana valia ~{fmt_curto(sem)}"
    if vend >= 5:
        alto = min(atual, vend * 1.5) if atual > vend else vend * 1.2
        r["sugestao"] = (f"vender: ~{fmt_curto(vend)}. No Currency Exchange o número da BALANÇA (⚖) é o preço de agora: "
                         "põe a ordem nele (ou um pouco abaixo); acima disso fica parado")
        if atual > vend * 2:
            r["sugestao"] += f" (o anúncio de {fmt_curto(atual)} é de quem pede alto)"
    return r


TROCA = {}          # nome em minúsculas -> (nome certo, id): tudo que o Currency Exchange negocia


def nomes_da_troca():
    """A lista oficial do trade (guardada em dados/, renovada 1x por semana)."""
    if TROCA:
        return TROCA
    arq = os.path.join(DADOS, "static_trade.json")
    d = ler_json(arq, None)
    if not d or time.time() - os.path.getmtime(arq) > 7 * 86400:
        novo = http(TRADE + "/data/static", politica="data")
        if novo:
            gravar_json(arq, novo)
        d = novo or d
    for g in (d or {}).get("result", []):
        for x in g.get("entries", []):
            if x.get("text") and x.get("id") not in (None, "sep"):
                TROCA[x["text"].lower()] = (x["text"], x["id"])
    return TROCA


def preco_troca(nome):
    """Item do Currency Exchange que o poe2scout não lista: os anúncios de troca em lote do trade (por exalted/divine)."""
    certo, apiid = nomes_da_troca()[nome.lower()]
    ck = "troca:" + apiid
    guardada = CACHE_BUSCA.get(ck)
    if guardada and time.time() - guardada[0] < 1800:
        return dict(guardada[1])
    r = http(f"{TRADE}/exchange/poe2/{urllib.parse.quote(LIGA)}",
             {"query": {"status": {"option": "online"}, "have": ["exalted", "divine"], "want": [apiid]},
              "sort": {"have": "asc"}, "engine": "new"}, politica="exchange")
    if not r or "result" not in r:
        return resumo_preco(None, "")
    un = []
    for v in (r["result"] or {}).values():
        for o in ((v or {}).get("listing") or {}).get("offers") or []:
            qtd = float(o["item"].get("amount") or 0)
            ex = MERCADO.em_ex(float(o["exchange"].get("amount") or 0), o["exchange"].get("currency", ""))
            if qtd and ex and o["item"].get("stock", 1):
                un.append(ex / qtd)
    un.sort()
    link = f"https://www.pathofexile.com/trade2/exchange/poe2/{urllib.parse.quote(LIGA)}" + (f"/{r['id']}" if r.get("id") else "")
    if not un:
        return {"estado": "sem", "texto": "ninguém anunciando agora", "link": link, "n": 0}
    base = un[:15]
    ex = base[len(base) // 3]           # os primeiros costumam ser isca (1 ex): pega um pouco acima
    texto = (f"{r.get('total', len(un))} anúncios; pedem de {fmt_curto(base[0])} a {fmt_curto(base[-1])} nos mais baratos.\n"
             "É preço PEDIDO, não venda: confere na balança do Currency Exchange")
    incerto = len(un) < 5 or base[-1] > base[0] * 10      # de 1 ex a 1 div: ninguém sabe o preço
    if incerto:
        texto = ("POUCOS ANÚNCIOS" if len(un) < 5 else "CADA UM PEDE UM VALOR") + ", preço incerto\n" + texto
    res = {"estado": "ok", "ex": round(ex, 2), "n": r.get("total", len(un)), "link": link, "texto": texto,
           "incerto": incerto or None, "fonte": "anúncios de troca"}
    CACHE_BUSCA[ck] = (time.time(), res)
    return dict(res)


def preco_pelo_nome(it):
    """Moeda/ídolo/runa que o poe2scout não lista: o trade pelo nome exato (compra imediata)."""
    if it["base"].lower() in nomes_da_troca():
        return preco_troca(it["base"])
    q = consulta_base()
    q["query"]["type"] = it["base"]
    extra_txt = ""
    # Barya/tablete vale pelo NÍVEL DA ÁREA (18/12: todas davam o mesmo preço, a busca era só pelo nome)
    m = re.search(r"Area Level:\s*(\d+)", it.get("texto") or "") if isinstance(it.get("texto"), str) else None
    al = int(m.group(1)) if m else (it.get("ilvl") if "Barya" in it["base"] else 0)
    if al:
        q["query"]["filters"]["misc_filters"] = {"filters": {"area_level": {"min": al, "max": al}}}
        extra_txt = f", área {al}"
    r = resumo_preco(buscar_trade(q), "iguais")
    r["busca"] = f"{it['base']}{extra_txt} (pelo trade: o poe2scout não lista)"
    if r.get("estado") == "ok":
        r["curva"] = curva({"total": r.get("n", 0)})
    if r.get("estado") == "ok" and not r.get("n"):
        return estimar_sem_venda(it, q, r)
    return r


def estimar_sem_venda(it, q, r):
    """Ninguém na compra imediata: (1) os pedidos negociáveis (offline, 3 meses); (2) a família no poe2scout."""
    q["query"]["filters"]["trade_filters"]["filters"]["indexed"] = {"option": "3months"}
    neg = buscar_trade(q, [("any", "negociável")])
    if neg and neg.get("precos"):
        p = neg["precos"]
        r.update(estado="ok", ex=round(p[0], 2), n=0, estimado=True, link=neg["link"],
                 texto=f"ESTIMADO: ninguém na compra imediata; {neg['total']} pedido(s) negociável(is), "
                       f"de {fmt_curto(p[0])}" + (f" a {fmt_curto(p[-1])}" if len(p) > 1 else "")
                       + "\n(pedido não é venda: anuncia nessa faixa e ajusta)")
        return r
    ult = it["base"].split()[-1].lower()            # 'Hawk Idol' -> família dos '... Idol'
    fam = sorted(v["ex"] for k, v in MERCADO.precos.items()
                 if k.split()[-1] == ult and k != it["base"].lower() and v.get("ex"))
    if len(fam) >= 3:
        q1, med, q3 = fam[len(fam) // 4], statistics.median(fam), fam[(3 * len(fam)) // 4]
        r.update(estado="ok", ex=round(med, 2), estimado=True,
                 texto=f"ESTIMADO pela família: ninguém vende esse; {len(fam)} parecidos ('... {it['base'].split()[-1]}') "
                       f"valem de {fmt_curto(q1)} a {fmt_curto(q3)}, o do meio {fmt_curto(med)}"
                       "\n(raro: anuncia no alto da faixa e baixa aos poucos)")
    return r


def tem_faixa(m):
    return bool(re.search(r"\(\s*[+-]?\d+(?:\.\d+)?\s*-\s*[+-]?\d+(?:\.\d+)?\s*\)", m["texto"]))


def minimo_unica(m, alvo):
    """(justo, frouxo) para achar uma única IGUAL. O frouxo é 95% do valor. O justo olha a FAIXA do atributo: num
    '39(30-40)%' os 95% davam 37, e o preço vinha das piores (28/12, Ryslatha's: 18 ex em vez de 4 chaos)."""
    frouxo = round(alvo * 0.95, 2) if abs(alvo) < 10 else math.floor(alvo * 0.95)
    fx = [abs(float(b) - float(a)) for a, b in
          re.findall(r"\(\s*([+-]?\d+(?:\.\d+)?)\s*-\s*([+-]?\d+(?:\.\d+)?)\s*\)", m["texto"])]
    if not fx or alvo <= 0:
        return frouxo, frouxo
    justo = alvo - 0.05 * sum(fx) / len(fx)
    justo = math.ceil(justo - 1e-9) if float(alvo).is_integer() else round(justo, 2)
    return max(frouxo, min(justo, alvo)), frouxo


def unicas_da_base(base):
    d = ler_json(os.path.join(DADOS, "items_trade.json"), None) or {}
    return sorted({e["name"] for g in d.get("result", []) for e in g.get("entries", [])
                   if e.get("type") == base and e.get("name") and (e.get("flags") or {}).get("unique")})


def preco_unica_nao_ident(it):
    """Única ainda não identificada: pode ser qualquer única daquela base. Mostra cada uma com o preço mais barato."""
    nomes = unicas_da_base(it["base"])
    q = consulta_base({"type_filters": {"filters": {"rarity": {"option": "unique"}}}})
    q["query"]["type"] = it["base"]
    res = buscar_trade(q)
    r = resumo_preco(res, "únicas dessa base")
    por_nome = {}
    for l in (res or {}).get("lista") or []:
        nm = ((l or {}).get("item") or {}).get("name") or "?"
        pr = ((l or {}).get("listing") or {}).get("price") or {}
        ex = MERCADO.em_ex(float(pr.get("amount", 0)), pr.get("currency", ""))
        if ex and (nm not in por_nome or ex < por_nome[nm]):
            por_nome[nm] = ex
    if len(nomes) == 1:
        it2 = dict(it, nome=nomes[0])       # só existe uma única nessa base: é ela
        r2 = preco_unica(it2)
        r2["texto"] = f"NÃO IDENTIFICADA, mas só existe uma única nessa base: {nomes[0]}\n" + (r2.get("texto") or "")
        return r2
    if r.get("estado") == "ok":
        partes = [f"{n} ~{fmt_curto(v)}" for n, v in sorted(por_nome.items(), key=lambda x: -x[1])]
        resto = [n for n in nomes if n not in por_nome]
        r["texto"] = ("NÃO IDENTIFICADA: pode ser " + (", ".join(nomes) if nomes else "uma das únicas dessa base") + "\n"
                      + ("preço (a mais barata à venda de cada): " + "; ".join(partes) if partes else "")
                      + (f"\nsem anúncio agora: {', '.join(resto)}" if resto else "")
                      + "\nidentifica para saber qual (a chance de ser a cara é a mesma das outras)")
        if por_nome:
            r["ex"] = min(por_nome.values())    # o piso: a pior que ela pode ser
    r["busca"] = f"únicas de {it['base']} (não identificada)"
    return r


def so_limpas(q, it):
    """28/12: Rathpith Globe limpo custa 25 chaos e o corrompido 1 chaos. Única limpa só se compara com limpa."""
    if not it.get("corrompido"):
        q["query"]["filters"].setdefault("misc_filters", {"filters": {}})["filters"]["corrupted"] = {"option": "false"}


def preco_unica(it):
    """Única vale pela ROLAGEM: o mais barato pelo nome é a de rolagem ruim. Funil: todas -> mesmo
    DPS (arma) ou os atributos que variam, perto do teu (95%). O preço sai da última camada com item."""
    STATS_PRONTO.wait(180)
    cat0 = CATEGORIA.get(it["classe"], "")
    passos = [([], {}, "todas")]
    # Única que sobe o nível de UMA habilidade (Prism of Belief: '+2 to Level of all Combat Frenzy Skills'):
    # o preço é da HABILIDADE e do nível, não do nome. Compara só com a mesma habilidade e nível (10/12, ele:
    # 'tem um milhão desse por 1 ex' e o avaliador dizia 'oportunidade, o normal é 1 div').
    for m in it["mods"]:
        if m["tipo"] in ("explicit", "implicit") and re.search(r"to Level of all .+ Skills", m["texto"]):
            ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) or STATS.get(("explicit", norm_mod(m["texto"])))
            v = [x for x in valores(m["texto"]) if x]
            if ids and v:
                passos = [([{"id": ids[0], "value": {"min": v[0]}, "_txt": m["texto"]}], {},
                           curto_mod(m["texto"], None))]
                break
    # Pale Sovereign's Demand: o preço é dos Affinity que ela tem (28/12: dizia 10 div numa de 35)
    af = []
    for m in it["mods"]:
        ids = STATS.get(("explicit", norm_mod(m["texto"]))) if "Affinity" in m["texto"] else None
        if ids:
            af.append({"id": ids[0], "_txt": m["texto"]})
    sem_greater = []               # a tua não tem Affinity 'Greater': as que têm um a mais custam 3x e não são iguais
    if af and not any("Greater" in x["_txt"] for x in af):
        sem_greater = [{"id": i[0]} for (t, n), i in STATS.items()
                       if t == "explicit" and "greater" in n.lower() and "affinity" in n.lower()]
    if af and not passos[0][0]:
        passos = [(af, {}, " + ".join(x["_txt"].replace("Grants ", "") for x in af))]
    # cinto único com 2 ou 3 espaços de charm vale mais que o de 1: compara só com os que têm o mesmo tanto
    for m in it["mods"]:
        g = re.search(r"Has (\d+)(?:\([^)]*\))? Charm Slot", m["texto"], re.I)
        if g and int(g[1]) >= 2 and m["tipo"] == "implicit" and not passos[0][0]:
            passos = [([{"id": "implicit.stat_1416292992", "value": {"min": int(g[1])}, "_txt": m["texto"]}], {},
                       f"{g[1]} espaços de charm")]
            break
    # contagem pequena no topo da faixa ('+3(1-3) Charm Slots'): a de 3 vale bem mais que a de 1, compara só com iguais
    for m in it["mods"]:
        g = re.match(r"^\+?(\d+)\((\d+)-(\d+)\) [A-Z]", m["texto"])
        ids = STATS.get(("explicit", norm_mod(m["texto"]))) if g and m["tipo"] == "explicit" else None
        if ids and not passos[0][0] and int(g[2]) < int(g[3]) <= 5 and int(g[1]) == int(g[3]):
            passos = [([{"id": ids[0], "value": {"min": int(g[1])}, "_txt": m["texto"]}], {}, curto_mod(m["texto"], None))]
            break
    equip = numeros_equip(it, cat0)
    if equip.get("pdps") or equip.get("dps"):
        k = "pdps" if equip.get("pdps") else "dps"
        p = it.get("prop", {})
        meu = (p.get("fis", 0) if k == "pdps" else p.get("fis", 0) + p.get("ele", 0) + p.get("caos", 0)) * p["aps"]
        passos.append(([], {k: {"min": math.floor(meu * 0.95)}}, f"DPS {'físico ' if k == 'pdps' else ''}{math.floor(meu * 0.95)}+ (o teu {meu:.0f})"))
    if (it.get("encaixes") or 0) >= 3:   # 3+ encaixes só vem de corrupção: é o que separa a tua das comuns
        passos.append(([], {**passos[-1][1], "rune_sockets": {"min": it["encaixes"]}}, f"+ {it['encaixes']} encaixes"))
    fs = []
    for m in sorted((m for m in it["mods"] if m["tipo"] in ("explicit", "implicit") and tem_faixa(m)
                     and nota_mod(m) >= 0.4 and not (equip and eh_local(m, cat0))),   # arma: o DPS já cobre o dano local
                    key=nota_mod, reverse=True):
        ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) or STATS.get(("explicit", norm_mod(m["texto"])))
        v = [x for x in valores(m["texto"]) if x]
        if not ids or not v:
            continue
        alvo = sum(v) / len(v)                     # 'adds 43 to 68' o trade compara pela média
        mn, frouxo = minimo_unica(m, alvo)
        fs.append({"id": ids[0], "value": {"min": mn}, "_txt": m["texto"], "_frouxo": frouxo})
        if len(fs) >= 2:
            break
    if not fs and not passos[-1][1]:
        # nenhum atributo da lista VALOR_MOD: usa o que a única tem de próprio (o que varia nela), em vez de
        # ignorar calado e dar o preço de qualquer uma. 'reduced/less' fica fora: ali o menor é que pode ser o bom.
        for m in sorted(it["mods"], key=nota_mod, reverse=True):
            serve = m["tipo"] == "explicit" and tem_faixa(m) and not (equip and eh_local(m, cat0))
            ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) if serve else None
            v = [x for x in valores(m["texto"]) if x]
            if ids and len(v) == 1 and v[0] > 0 and valor_base(m["texto"]) >= 0.2 \
                    and not re.search(r"reduced|less|slower", m["texto"], re.I):
                mn, frouxo = minimo_unica(m, v[0])
                fs.append({"id": ids[0], "value": {"min": mn}, "_txt": m["texto"], "_frouxo": frouxo})
                break
    base_f = passos[0][0]          # o filtro da habilidade (se tiver) vai junto em todas as camadas
    fs = [f for f in fs if not base_f or f["id"] != base_f[0]["id"]]
    for i in range(1, len(fs) + 1):
        passos.append((base_f + fs[:i], passos[-1][1], "+ " + curto_mod(fs[i - 1]["_txt"], None)))
    passos = passos[:3]          # única: todas -> DPS/1º atributo -> 2º (no máximo 3 buscas)
    camadas, ultimo, completo = [], None, False

    def consultar(filtros, eq):
        q = consulta_base()
        q["query"]["name"] = it["nome"]
        q["query"]["type"] = it["base"]
        if filtros:
            q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"} for x in filtros]}]
        if sem_greater:
            q["query"].setdefault("stats", []).append({"type": "not", "filters": sem_greater})
        if eq:
            q["query"]["filters"]["equipment_filters"] = {"filters": eq}
        so_limpas(q, it)
        return buscar_trade(q)

    # começa pela busca mais parecida com a tua: com 20 ou mais iguais à venda o preço já é esse e as outras buscas
    # não acrescentam nada (menos buscas = resposta mais rápida e menos bloqueio do site)
    pronto = consultar(*passos[-1][:2]) if len(passos) > 1 else None
    if pronto and pronto["total"] < 5 and any(x["value"]["min"] > x["_frouxo"] for x in fs):
        for x in fs:                    # quase nenhuma igual: aceita as um pouco piores (95%), senão vira pedido e não preço
            x["value"]["min"] = x["_frouxo"]
        pronto = consultar(*passos[-1][:2])
    if pronto and pronto["total"] >= 20 and pronto.get("precos"):
        passos = [passos[0], passos[-1]]
        camadas.append(" ".join(p for p in [curto_mod(f["_txt"], None) for f in passos[-1][0]] if p) or passos[-1][2])
        camadas[0] += f": {pronto['total']} (de {fmt_curto(pronto['precos'][0])})"
        ultimo, completo = pronto, True
    for i, (filtros, eq, rot) in enumerate([] if completo else passos):
        res = pronto if pronto and i == len(passos) - 1 else consultar(filtros, eq)
        if not res:
            break
        camadas.append(f"{rot}: {res['total']}" + (f" (de {fmt_curto(res['precos'][0])})" if res.get("precos") else ""))
        if res["total"] == 0:
            break
        ultimo = res
        completo = i == len(passos) - 1
    # Única com muitas iguais (Ventor's Gamble): os outros atributos bons (resistência, raridade) também mudam o
    # preço. Uma busca a mais, e só vale se sobrar bastante anúncio (com poucos vira pedido, não preço).
    if completo and len(fs) >= 1 and not equip and ultimo["total"] >= 200:
        ja = {f["id"] for f in base_f + fs}
        mais = []
        for m in sorted(it["mods"], key=nota_mod, reverse=True):
            ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) or STATS.get(("explicit", norm_mod(m["texto"])))
            v = [x for x in valores(m["texto"]) if x]
            if m["tipo"] != "explicit" or not tem_faixa(m) or nota_mod(m) < 0.3 or not ids or ids[0] in ja or len(v) != 1 \
                    or v[0] < 10:          # negativo ou quase zero não ajuda a vender
                continue
            mais.append({"id": ids[0], "value": {"min": math.floor(v[0] * 0.8)}, "_txt": m["texto"]})
            if len(mais) >= 2:
                break
        if mais:
            q = consulta_base()
            q["query"]["name"], q["query"]["type"] = it["nome"], it["base"]
            q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"}
                                                                for x in base_f + fs + mais]}]
            so_limpas(q, it)
            res = buscar_trade(q)
            if res:
                camadas.append("+ " + " + ".join(curto_mod(f["_txt"], None) for f in mais) + f": {res['total']}"
                               + (f" (de {fmt_curto(res['precos'][0])})" if res.get("precos") else ""))
                if res["total"] >= 20 and res.get("precos"):
                    ultimo = res
    r = resumo_preco(ultimo, "iguais")
    if ultimo is None and camadas:   # o trade respondeu, só não tem nenhuma à venda (liga nova, única rara)
        r = {"estado": "ok", "ex": 0, "n": 0, "texto": "sem anúncio"}
    if ultimo is not None and len(passos) > 1 and r.get("estado") == "ok" and ultimo.get("precos"):
        p = ultimo["precos"]
        if not completo or ultimo["total"] <= 10:
            # poucas tão boas quanto a tua: é PEDIDO de vendedor (venda ninguém vê), não preço fechado
            comum = camadas[0].split("(de ")[-1].rstrip(")") if "(de " in camadas[0] else "?"
            # anúncio parado há semanas = pedido que ninguém pagou (800 div, 1 Mirror...): não é preço
            agora = time.time()
            recentes = 0
            for l in ultimo.get("lista") or []:
                try:
                    quando = datetime.datetime.fromisoformat(l["listing"]["indexed"].replace("Z", "+00:00")).timestamp()
                except Exception:
                    continue
                recentes += agora - quando < 7 * 86400
            if not recentes:
                r.update(ex=0, estimado=True, incerto=True)
                r["texto"] = (f"SEM PREÇO CONFIÁVEL: as {ultimo['total']} tão boas quanto a tua pedem {fmt_curto(p[0])} a "
                              f"{fmt_curto(p[-1])}, mas estão paradas há semanas (ninguém pagou isso)\n"
                              f"a comum sai {comum}; a tua vale mais que isso: se for vender, pede pouco (1-3 div) e vê se sai")
            else:
                r.update(ex=p[0], estimado=True)
                r["texto"] = (f"POUCAS TÃO BOAS QUANTO A TUA: {ultimo['total']} à venda, a partir de {fmt_curto(p[0])}"
                              f" (a comum sai {comum})\n"
                              "é o que pedem, não o que vendeu: anuncia abaixo da mais barata e baixa aos poucos\n"
                              + (ultimo.get("liq") or ""))
    r["camadas"] = " → ".join(camadas)
    r["busca"] = it["nome"] + (" com rolagem perto da tua" if len(passos) > 1 else "")
    return r


# ------------------------------------------- triagem dos atributos ---
# Quanto o atributo vale para o mercado (0 a 1), antes de olhar o tier. Ordem importa: o 1º que casa vale.
# 26/12: revisto com 750 raras do trade (2 div+ contra até 2 ex; capacete, luva, bota, anel, amuleto, cinto, peito)
VALOR_MOD = [
    (r"of armour also applies to elemental damage", 0.6),          # 40 caras, 8 baratas (peito 13 a 0); antes 0,2
    (r"explicit resistance modifier magnitudes", 0.6),             # cinto: 5 a 0
    (r"^immune to chill", 0.55),                                   # bota: 6 a 0
    (r"charm effect duration", 0.5),                               # 13 a 3; caía em 'charm' (0,1)
    (r"deflection rating equal to", 0.4),
    (r"to level of all .*skills", 1.0),
    # multiplicador de dano (Ryslatha's Coil: '31% more maximum Physical Attack Damage'): é o que dá o preço da única;
    # sem isto caía na nota padrão e a busca olhava só a vida (24/12)
    (r"% more .*damage", 0.95),
    (r"to spirit", 1.0),
    (r"increased movement speed", 1.0),
    (r"to maximum life$", 0.9),
    (r"to all elemental resistances", 0.9),
    (r"increased physical damage$", 0.9),
    (r"adds .* physical damage", 0.85),
    (r"of damage as extra", 0.85),
    (r"critical (spell )?(hit chance|damage bonus)", 0.75),
    (r"increased (attack|cast) speed", 0.8),
    (r"to chaos resistance", 0.75),
    (r"to (fire|cold) and (cold|lightning) resistances", 0.75),
    (r"to (fire|cold|lightning) and chaos resistances", 0.75),     # duas resistências num atributo só: ficava fora da busca
    (r"increased (evasion and energy shield|armour and evasion|armour and energy shield)", 0.55),   # tanto na cara quanto na barata
    (r"increased evasion rating( and | ?$)", 0.6),
    (r"increased (energy shield|armour)( and | ?$)", 0.7),
    (r"to maximum energy shield$", 0.6),
    (r"increased maximum (energy shield|life|mana)", 0.7),
    (r"magnitude of (poison|bleeding|ignite)|chance to (poison|bleed|ignite)|poison duration", 0.6),
    (r"^minions? |companions? ", 0.55),
    (r"damage with (bows|crossbows|spears|quarterstaves|maces|swords|axes|daggers|claws|flails|wands|staves)", 0.6),
    (r"stun threshold equal to|of maximum energy shield", 0.4),
    (r"adds .* (fire|cold|lightning|chaos) damage", 0.65),
    (r"increased (spell|elemental|fire|cold|lightning|chaos|projectile) damage", 0.6),
    (r"to (fire|cold|lightning) resistance", 0.65),
    (r"increased rarity of items", 0.55),
    (r"to strength$", 0.6),              # 55 caras, 17 baratas: igual a resistência
    (r"to (dexterity|intelligence)$", 0.4),
    (r"to all attributes", 0.75),
    (r"to (evasion rating|armour)$", 0.35),
    (r"to maximum mana$", 0.3),
    (r"leech|life on hit|gain .* life per enemy", 0.3),
    (r"life regeneration per second|increased life regeneration rate", 0.25),   # 12 caras, 30 baratas: só o T1 entra
    (r"increased mana regeneration rate", 0.3),
    (r"mana regeneration", 0.25),
    (r"per enemy killed", 0.3),
    (r"^# to # \w+ thorns damage$", 0.3),       # build de espinhos: só o T1 entra na busca (30/12)
    (r"to accuracy rating", 0.2),
    (r"light radius|thorns|attribute requirements|stun|knockback|flask|charm", 0.1),
]
FATOR_TIER = {1: 1.0, 2: 0.9, 3: 0.8, 4: 0.65, 5: 0.5, 6: 0.4, 7: 0.3}   # T8 em diante: 0.2


def valor_base(texto):
    t = norm_mod(texto)
    for padrao, v in VALOR_MOD:
        if re.search(padrao, t):
            return v
    return 0.2


def marcar_da_base(it):
    """Força/Destreza/Inteligência vale mais na peça que já é dessa build (25/12: Inteligência em tiara de escudo de
    energia, que é peça de mago, ficava de fora como atributo fraco)."""
    p, c = it.get("prop") or {}, it.get("classe") or ""
    serve = {n for n, k in (("intelligence", "es"), ("dexterity", "ev"), ("strength", "ar")) if p.get(k)}
    if c in ("Wands", "Staves", "Sceptres", "Foci"):
        serve.add("intelligence")
    for m in it["mods"]:
        a = re.search(r"to (strength|dexterity|intelligence)$", norm_mod(m["texto"]))
        if a and a.group(1) in serve:
            m["da_base"] = True


PORCENTO_LOCAL = r"increased (armour|evasion|energy shield|physical damage$)"


def nota_mod(m):
    """Nota do atributo (0 a 1) = o quanto ele é procurado × o quão bom é o tier."""
    if m["tipo"] in ("rune", "enchant") or m["texto"].startswith("Grants Skill"):
        return 0
    base = max(valor_base(m["texto"]), 0.55 if m.get("da_base") else 0)
    if m.get("duplo") and re.search(PORCENTO_LOCAL, norm_mod(m["texto"])):
        base *= 0.6          # T1 do duplo é ~40%, o do atributo puro passa de 100% (buckler de 26/12)
    tier = m.get("tier")
    fator = FATOR_TIER.get(tier, 0.2) if tier else 0.6   # sem Ctrl+Alt+C não dá para saber o tier
    n = base * fator
    if tier == 1 and base >= 0.25:
        n = max(n, PRESTA)       # T1 de atributo útil sempre entra na busca: é o topo que dá para rolar
    return round(n, 2)


PRESTA = 0.45     # a partir dessa nota o atributo entra na busca e conta como 'presta'


def marcar_mods(it):
    """Cada atributo com a triagem: ★★ forte, ★ presta, fraco (cinza); ✓ quando é da tua build."""
    boas = [p.lower() for p in PERFIL.get("palavras_boas", [])]
    saida = []
    if it.get("classe") == "Escolha na tela":
        return [{"texto": m["texto"], "marcas": ["★"] if m.get("melhor") else [], "tier": None, "nota": 0.0}
                for m in it["mods"]]
    if eh_waystone(it):
        return [{"texto": m["texto"], "marcas": [], "tier": None, "nota": 0.0} for m in it["mods"]]
    for m in it["mods"]:
        if m["tipo"] in ("rune", "enchant") or m["texto"].startswith("Grants Skill"):
            continue
        n = nota_mod(m)
        marcas = []
        if n >= 0.7:
            marcas.append("★★")
        elif n >= PRESTA:
            marcas.append("★")
        if m.get("tier"):
            marcas.append(f"T{m['tier']}")
        if n >= PRESTA and any(k in m["texto"].lower() for k in boas):
            marcas.append("✓")
        if n < PRESTA:
            marcas = []          # fraco: fica cinza, sem marca
        saida.append({"texto": m["texto"], "marcas": marcas, "tier": m.get("tier"), "nota": n})
    return saida


def linhas_afixos(it, usados):
    """Uma linha por prefixo/sufixo para a janelinha: [(texto, é forte?)]. O duplo sai junto, com o tier dele.
    30/12 (ele: 'quantidade de coisas que tem nesse peito e não está buscando'): prefixo e sufixo aparecem SEMPRE, os
    fracos em branco; escondidos, parecia que o item não tinha sido lido."""
    marcas = {x["texto"]: x["marcas"] for x in marcar_mods(it)}
    grupos = {}
    for i, m in enumerate(it["mods"]):
        if m["texto"] in marcas:
            grupos.setdefault(m.get("afixo") or f"linha{i}", []).append(m)
    saida = []
    for g in grupos.values():
        if not g[0].get("lado") and not any(marcas[m["texto"]] or m["texto"] in usados for m in g):
            continue
        texto = " e ".join(re.sub(r"(\d)\([\d.]+-[\d.]+\)", r"\1", m["texto"]) for m in g)
        if g[0].get("lado"):
            texto = g[0]["lado"] + (f" T{g[0]['tier']}" if g[0].get("tier") else "") + ": " + texto
        saida.append((texto, any(x.startswith("★") for m in g for x in marcas[m["texto"]])))
    return saida


def peso_mod(m):
    return nota_mod(m)

# Em arma, dano/velocidade/crítico/precisão são LOCAIS: já estão somados no DPS. Em armadura, as defesas
# locais já estão somadas na armadura/evasão/ES da base. Esses não entram como atributo solto na busca.
# Só a linha INTEIRA é local: "Allies in your Presence have #% increased Attack Speed" (cetro, 26/12) não é da arma.
LOCAL_ARMA = (r"^#% increased (physical damage|attack speed|critical hit chance)$|^adds # to # \w+ damage$"
              r"|^#% to critical hit chance$|^# to accuracy rating$")
LOCAL_ARMADURA = (r"^# to (armour|evasion rating|maximum energy shield)$"
                  r"|^#% increased (?:(?:armour|evasion(?: rating)?|energy shield)(?:, | and |$))+$")


def eh_local(m, cat):
    t = norm_mod(m["texto"])
    if cat.startswith("weapon."):
        return bool(re.search(LOCAL_ARMA, t))
    if cat.startswith("armour."):
        return bool(re.search(LOCAL_ARMADURA, t))
    return False


def numeros_equip(it, cat):
    """Filtros de DPS (arma) ou de defesa (armadura) a partir das propriedades lidas."""
    p = it.get("prop", {})
    f = {}
    # o trade mostra dano físico e defesa como se o item já tivesse 20% de qualidade (menos o corrompido); conferido em
    # 20 itens em 24/12. Sem esta conta, item sem qualidade saía barato demais.
    qual = it.get("qualidade") or 0
    ate20 = 1.2 / (1 + qual / 100) if qual < 20 and not it.get("corrompido") else 1
    if cat.startswith("weapon.") and p.get("aps"):
        fis1 = p.get("fis", 0) * ate20
        fis = fis1 * p["aps"]
        tot = (fis1 + p.get("ele", 0) + p.get("caos", 0)) * p["aps"]
        if fis >= 20:
            f["pdps"] = {"min": math.floor(fis * 0.9)}
        if tot >= 20:
            f["dps"] = {"min": math.floor(tot * 0.9)}
    elif cat.startswith("armour."):
        for k in ("ar", "ev", "es"):
            if p.get(k, 0) >= 20:
                f[k] = {"min": math.floor(p[k] * ate20 * 0.85)}
    return f


def ordem_tier(m):
    """Melhor tier primeiro (T1 > T2...); sem tier, pela nota."""
    return (m.get("tier") or 99, -nota_mod(m))


def somar_iguais(mods):
    """O mesmo atributo em duas linhas vira um só com a soma, que é o que o comprador vê (26/12: peito com +49 e +113
    de vida era buscado como 44+ de vida e saiu a 15 ex; os parecidos de verdade custavam uns 158 ex)."""
    grupos, saida = {}, []
    for m in mods:
        v = valores(m["texto"])
        if m["tipo"] not in ("explicit", "fractured", "desecrated", "crafted") or len(v) != 1 or v[0] <= 0:
            saida.append(m)
            continue
        k = norm_mod(m["texto"])
        if k not in grupos:
            grupos[k] = dict(m)
            saida.append(grupos[k])
            continue
        g = grupos[k]
        g.setdefault("partes", [g["texto"]]).append(m["texto"])
        g["soma"] = round(g.get("soma", valores(g["partes"][0])[0]) + v[0], 2)
        num = str(int(g["soma"])) if g["soma"] == int(g["soma"]) else str(g["soma"])
        g["texto"] = NUM.sub(("+" if m["texto"].startswith("+") else "") + num, m["texto"], count=1)
        g["tier"] = min(x for x in (g.get("tier") or 99, m.get("tier") or 99))
        g["tier"] = None if g["tier"] == 99 else g["tier"]
        g["tipo"], g["duplo"] = "explicit", False
    return saida


def filtro_mod(m, folga=0.9):
    """Filtro do trade para um atributo; a vida somada usa o total do trade, que junta todas as linhas."""
    ids = STATS.get((m["tipo"], norm_mod(m["texto"]))) or STATS.get(("explicit", norm_mod(m["texto"])))
    if not ids:
        return None
    vida = m.get("partes") and norm_mod(m["texto"]) == "# to maximum life"
    f = {"id": "pseudo.pseudo_total_life" if vida else ids[0], "_txt": m["texto"]}
    if m.get("partes"):
        f["_partes"] = m["partes"]
    v = valores(m["texto"])
    if len(v) == 1 and v[0] > 0:
        f["value"] = {"min": v[0] if v[0] <= 5 else math.floor(v[0] * folga)}
    elif len(v) == 2 and "thorns damage" in norm_mod(m["texto"]):
        f["value"] = {"min": math.floor(sum(v) / 2 * folga)}      # 'X to Y': o trade filtra pela média
    return f


def anuncio_limpo(i):
    """Item do trade sem craft, sem dessecrado, sem fraturado e sem corrupção: ainda dá para trabalhar em cima."""
    if any(i.get(k) for k in ("fractured", "desecrated", "crafted", "corrupted", "mirrored", "sanctified")):
        return False
    for k, v in i.items():
        if k in ("craftedMods", "desecratedMods", "fracturedMods") and v:
            return False
        if k.endswith("Mods") and isinstance(v, list):
            for m in v:
                if isinstance(m, dict) and any((m.get("flags") or {}).get(x) for x in ("crafted", "desecrated", "fractured")):
                    return False
    return True


def preco_limpo(it, r, res):
    """26/12 (ele): a bota veio pronta do chão, sem craft nenhum, e quem compra ainda pode craftar em cima. As baratas
    da lista já estavam mexidas; as limpas custavam mais. Só sobe até 1,5x, porque as limpas costumam ser melhores."""
    if it.get("mexido") or it.get("corrompido") or not r.get("ex"):
        return r
    limpos = []
    for l in res.get("lista") or []:
        pr = ((l or {}).get("listing") or {}).get("price") or {}
        ex = MERCADO.em_ex(float(pr.get("amount", 0) or 0), pr.get("currency", "")) if pr else 0
        if ex and anuncio_limpo(l.get("item") or {}):
            limpos.append(ex)
    if limpos and min(limpos) > r["ex"]:
        novo = min(min(limpos), r["ex"] * 1.5)
        r["texto"] = (f"LIMPO (sem craft): dá para craftar em cima e vale mais. {len(limpos)} limpos nos "
                      f"{len(res.get('lista') or [])} mais baratos, a partir de {fmt_curto(min(limpos))}\n") + r["texto"]
        r["ex"] = round(novo, 2)
    return r


def preco_pe_no_chao(r, res):
    """Busca de 'quase igual': todos os anúncios já são iguais ou MELHORES que o item, então o preço é o do começo da
    lista. Usar o meio (regra da oportunidade) dava 20 div numa bota cuja gêmea estava a 5 (26/12)."""
    ps = sorted(res.get("precos") or [])
    if len(ps) >= 2 and (r.get("ex") or 0) > ps[1]:
        r["ex"] = round(ps[1], 2)
        if r.get("oportunidade"):
            r["texto"] = r["texto"].replace(r["oportunidade"] + "\n", "", 1)
            r["oportunidade"] = ""
        r["texto"] = f"VENDE RÁPIDO perto de {fmt_curto(ps[0])}; dá para tentar {fmt_curto(ps[1])}\n" + r["texto"]
    return r


def preco_armadura_igual(it, mods, equip, cat0, extra):
    """Última conferência da armadura rara: valores quase iguais (3% de folga), com o implícito, o nível do item, sem
    corrupção e fraturado se for. A busca larga aceitava peça bem mais fraca e o preço saía dela."""
    fs = []
    for m in mods:
        if m["tipo"] not in ("explicit", "implicit", "fractured", "desecrated") or m["texto"].startswith("Grants Skill") \
                or eh_local(m, cat0) or (m["tipo"] != "implicit" and nota_mod(m) < 0.25):
            continue
        f = filtro_mod(m, 0.97)
        if f and "value" in f:
            fs.append(f)
    if len(fs) < 2:
        return None, ""
    fs = fs[:7]
    frat = any(o.strip().lower() == "fractured item" for o in it["outros"])
    for com_craft in ((True, False) if frat or it["ilvl"] >= 75 else (False,)):
        q = consulta_base(json.loads(json.dumps(extra)))
        q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"} for x in fs]}]
        q["query"]["filters"]["equipment_filters"] = {"filters": {k: {"min": math.floor(v["min"] / 0.85 * 0.97)}
                                                                  for k, v in equip.items()}}
        misc = {} if it.get("corrompido") else {"corrupted": {"option": "false"}}
        if com_craft:
            if frat:
                misc["fractured_item"] = {"option": "true"}
            if it["ilvl"] >= 75:
                q["query"]["filters"].setdefault("type_filters", {"filters": {}})["filters"]["ilvl"] = {"min": min(it["ilvl"], 82)}
        if misc:
            q["query"]["filters"]["misc_filters"] = {"filters": misc}
        res = buscar_trade(q)
        if not res:
            return None, ""
        if len(res.get("precos") or []) >= 3:
            rot = "QUASE IGUAL ao teu, com o implícito"
            if com_craft:
                rot += (", fraturado" if frat else "") + (f", nível {min(it['ilvl'], 82)}+" if it["ilvl"] >= 75 else "")
            return res, rot
    return None, ""


JOIA_BOA = 2.2      # soma das notas dos 5 melhores atributos: abaixo disso não gasta a busca a mais


def preco_joia_igual(it, mods, extra):
    """Anel, amuleto, cinto e aljava: o mesmo que preco_armadura_igual faz na armadura. 01/01: o Woe Grip dele (6 atributos)
    era comparado por 4, com 10% de folga, e o preço saía de peça pior. Primeiro todos os atributos; sem 3 anúncios, tira os mais fracos."""
    fs = []
    for m in sorted(mods, key=lambda m: (m["tipo"] == "implicit", -nota_mod(m))):
        if m["tipo"] not in ("explicit", "implicit", "fractured", "desecrated") or m["texto"].startswith("Grants Skill") \
                or (m["tipo"] != "implicit" and nota_mod(m) < 0.25):
            continue
        f = filtro_mod(m, 0.95)
        if f and "value" in f:
            fs.append(f)
    explicitos = len([m for m in mods if m["tipo"] != "implicit" and nota_mod(m) >= 0.25])
    poucas = None
    for n in sorted({len(fs), min(len(fs), max(4, explicitos - 1))}, reverse=True):      # no máximo 2 buscas
        if n < 4:
            continue
        q = consulta_base(json.loads(json.dumps(extra)))
        q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"} for x in fs[:n]]}]
        if not it.get("corrompido"):
            q["query"]["filters"]["misc_filters"] = {"filters": {"corrupted": {"option": "false"}}}
        res = buscar_trade(q)
        if not res:
            break
        if len(res.get("precos") or []) >= 3 and res["total"] >= 10:
            rot = f"QUASE IGUAL ao teu, {n} atributos juntos"
            if poucas:
                rot += f" ({poucas[0]} com todos, pedindo de {fmt_curto(poucas[1])}"
                rot += ": começa alto e baixa aos poucos)" if poucas[1] > 2 * res["precos"][0] else ")"
            return res, rot
        if res.get("precos"):
            poucas = poucas or (res["total"], res["precos"][0])
    return None, (f"RARO: só {poucas[0]} igual(is) à venda, pedindo a partir de {fmt_curto(poucas[1])}. Anuncia alto e baixa aos poucos" if poucas else "")


def preco_rara(it, sem_corte=None):
    STATS_PRONTO.wait(180)
    cat0 = CATEGORIA.get(it["classe"], "")
    if sem_corte is None:
        # mágica tem no máximo 2 atributos: a busca leva TODOS, porque o preço é o da combinação exata
        sem_corte = "Jewel" in it["classe"] or it.get("raridade") == "Magic"   # joia: a minha lista de 'procurados' não serve; vale o mercado
    filtros = []
    mods = somar_iguais(it["mods"])
    ordem = sorted(mods, key=ordem_tier) if sem_corte else sorted(mods, key=peso_mod, reverse=True)
    for m in ordem:
        if m["tipo"] not in ("explicit", "implicit", "fractured", "desecrated") or m["texto"].startswith("Grants Skill"):
            continue
        if eh_local(m, cat0):
            continue
        if nota_mod(m) < PRESTA and not sem_corte:
            break            # daqui para baixo só atributo fraco: não entra na busca
        f = filtro_mod(m)            # +1/+2 de nível: exato; o resto com 10% de folga
        if not f:
            continue
        filtros.append(f)
        if len(filtros) >= 3:
            break
    # O que torna o item raro é a COMBINAÇÃO: atributos do mesmo tema de build (ex.: magia + elemental +
    # crítico no cajado) entram no funil mesmo com tier baixo, porque juntos é que são difíceis de achar.
    tema = combina(it)
    if tema and not sem_corte and len(filtros) < 4:
        nomes = [n.strip() for n in tema.replace("(vida/resistência)", "").split("+")]
        nomes += ["crítico"] if any(n in ("magia", "ataque", "projétil") for n in nomes) else []
        rxs = [rx for n, rx in TEMAS if n in nomes]
        ja = {f["_txt"] for f in filtros}
        cand = []
        for m in mods:
            if m["texto"] in ja or m["tipo"] not in ("explicit", "implicit", "fractured", "desecrated") \
                    or m["texto"].startswith("Grants Skill") or eh_local(m, cat0) or nota_mod(m) < 0.25:
                continue
            if any(re.search(rx, norm_mod(m["texto"])) for rx in rxs):
                cand.append(m)
        for m in sorted(cand, key=nota_mod, reverse=True):
            f = filtro_mod(m)
            if not f:
                continue
            filtros.append(f)
            if len(filtros) >= 4:
                break
    equip = numeros_equip(it, cat0)
    if not filtros and not equip:
        if not sem_corte and it["mods"]:
            return preco_rara(it, sem_corte=True)   # nenhum 'procurado': deixa o mercado dizer
        return {"estado": "sem", "texto": "não achei os mods no trade; use o Ctrl+D do Exiled Exchange"}
    extra = {}
    cat = CATEGORIA.get(it["classe"])
    if cat:
        extra["type_filters"] = {"filters": {"category": {"option": cat}}}
    if it["raridade"] == "Magic":    # base mágica se compara com mágica (quem compra quer craftar em cima)
        extra.setdefault("type_filters", {"filters": {}})["filters"]["rarity"] = {"option": "magic"}
    # FUNIL (o jeito dele): começa ABERTO (os parentes) e vai FECHANDO filtro a filtro; em cada camada
    # conta quantos sobram. Onde a contagem despenca é o que torna o item raro; o preço sai da última
    # camada que ainda tem item (se a completa der zero, o teu é mais raro que tudo à venda).
    passos = []
    if filtros:
        f1 = {k: v for k, v in filtros[0].items() if k not in ("value",)}
        passos.append(([f1], {}, "parentes (com " + re.sub(r"[+-]?\d+(?:\.\d+)?%?\s*", "", curto_mod(filtros[0]['_txt'], None), count=1).strip() + ")"))
        for i in range(2, len(filtros) + 1):
            passos.append((filtros[:i], {}, f"+ {curto_mod(filtros[i - 1]['_txt'], filtros[i - 1].get('value', {}).get('min'))}"))
        if len(filtros) == 1:
            passos.append((filtros[:1], {}, f"com {curto_mod(filtros[0]['_txt'], filtros[0].get('value', {}).get('min'))}"))
        if equip:
            passos.append((filtros, equip, "+ " + ", ".join(f"{k} {v['min']}+" for k, v in equip.items())))
    elif equip:
        solto = {k: {"min": math.floor(v["min"] * 0.7)} for k, v in equip.items()}
        passos.append(([], solto, "parentes"))
        passos.append(([], equip, "+ " + ", ".join(f"{k} {v['min']}+" for k, v in equip.items())))
    camadas, ultimo, res_final, completo = [], None, None, False
    # funil de no máximo 3 buscas (antes 5): a cota do trade acaba rápido; a camada do DPS/defesa (a última) fica
    # 18/12 (ele: 'tudo é 1 exalted, não está filtrando'): cortar o funil em 3 deixava o último atributo
    # (ou o DPS) FORA da busca e o preço saía de itens mais fracos. Agora: parentes, o meio e a COMPLETA.
    if len(passos) > 3:
        passos = [passos[0], passos[len(passos) // 2], passos[-1]]
    armadura = cat0.startswith("armour.") and it["raridade"] == "Rare" and bool(equip) and not sem_corte
    if armadura and len(passos) == 3:
        passos = [passos[0], passos[-1]]      # a busca do meio dá lugar à do quase igual, para não gastar mais cota
    # 31/12: a COMPLETA vem primeiro. Achou anúncio, o preço já é dela e as largas não rodam (eram 2 ou 3 buscas por
    # item, e é isso que gasta a cota do trade). Só desce para as largas se ninguém anuncia igual.
    # 01/01: armadura e anel/amuleto/cinto vão direto na do QUASE IGUAL (era a 2ª busca e o preço já saía dela).
    joalheria = cat0.startswith("accessory.") or cat0 == "armour.quiver"
    igual = None
    if armadura:
        igual = preco_armadura_igual(it, mods, equip, cat0, extra)
    elif joalheria and not equip and it["raridade"] == "Rare" and not sem_corte \
            and sum(sorted((nota_mod(m) for m in mods), reverse=True)[:5]) >= JOIA_BOA:
        igual = preco_joia_igual(it, mods, extra)
    direto = bool(igual and igual[0])
    if direto:
        ultimo, completo = igual[0], True
    for i, (fs, eq, rot) in [] if direto else reversed(list(enumerate(passos))):
        q = consulta_base(extra)
        if not cat:
            q["query"]["type"] = it["base"]
        q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"} for x in fs]}]
        if eq:
            q["query"]["filters"]["equipment_filters"] = {"filters": eq}
        res = buscar_trade(q)
        if not res:
            break                       # trade em pausa/anti-robô: fica com o que tem
        camadas.insert(0, f"{rot}: {res['total']}" + (f" (de {fmt_curto(res['precos'][0])})" if res.get("precos") else ""))
        if res["total"] == 0:
            continue
        ultimo = res
        completo = i == len(passos) - 1
        break
    if ultimo is None:
        r = resumo_preco(res_final if camadas else None, "parecidos")
        if camadas:
            r.update(estado="ok", ex=0, n=0, texto="sem anúncio", raro=True)
    else:
        r = resumo_preco(ultimo, "parecidos")
        if not completo and r.get("estado") == "ok":
            r["estimado"] = True
            ps = ultimo.get("precos") or []
            topo = ps[-1] if ps else (r.get("ex") or 0)
            r["ex"] = round(topo, 2)   # os mais fracos vendem até aqui: o teu vale PELO MENOS isso
            r["texto"] = (f"SEM IGUAL À VENDA: ninguém anuncia essa combinação inteira (o teu é mais raro).\n"
                          f"Os parecidos MAIS FRACOS ({ultimo['total']}) vão de {fmt_curto(ps[0]) if ps else '?'} a {fmt_curto(topo)}: "
                          "o teu vale ACIMA disso. Anuncia alto e baixa aos poucos.")
        r["raro"] = (not completo) or ultimo["total"] <= 5
        r["n_iguais"] = ultimo["total"] if completo else 0
    # Arma sem igual à venda: quem compra olha o DANO. Se há muitas com dano igual ou melhor, o preço é o delas.
    # Arma com +nível de habilidade fica de fora: ali o que vale não é o dano da arma.
    if not completo and camadas and cat0.startswith("weapon.") and "dps" in equip and filtros \
            and not any("to Level of" in f["_txt"] for f in filtros):
        q = consulta_base(extra)
        q["query"]["filters"]["equipment_filters"] = {"filters": equip}
        res = buscar_trade(q)
        if res and res["total"] >= 20 and res.get("precos"):
            r = resumo_preco(res, "parecidos")
            r["raro"], r["n_iguais"] = False, res["total"]
            r["texto"] = f"PELO DANO: {res['total']} à venda com dano igual ou melhor\n" + r["texto"]
            camadas.append(f"só o dano: {res['total']} (de {fmt_curto(res['precos'][0])})")
            completo = True
    # 24/12: a espada dele (Greatsword, 595) saiu a 278 ex e as iguais custavam 2 divines: a busca aceitava 10% menos
    # dano e qualquer base. Arma que já vale algo é comparada com a MESMA base e praticamente o mesmo dano e velocidade.
    if r.get("estado") == "ok" and (r.get("ex") or 0) >= 20 and it["raridade"] == "Rare" and "dps" in equip \
            and cat0.startswith("weapon."):
        p = it["prop"]
        justo = {k: {"min": math.floor(v["min"] / 0.9 * 0.97)} for k, v in equip.items()}
        justo["aps"] = {"min": round(p["aps"] * 0.92, 2)}
        q = consulta_base(extra)
        q["query"]["type"] = it["base"]
        q["query"]["filters"]["equipment_filters"] = {"filters": justo}
        if not it.get("corrompido"):
            q["query"]["filters"]["misc_filters"] = {"filters": {"corrupted": {"option": "false"}}}
        # 31/12: a Sorrow Bane (+3 melee, 702 de pDPS, 70 div) saiu a 19 div: arma com +nível pulava esta conferência e
        # ficava com a folga de 10% no dano. Agora entra também, levando o +nível na busca.
        niveis = [{k: v for k, v in f.items() if k[0] != "_"} for f in filtros if "to Level of" in f["_txt"]]
        rot = f"MESMA BASE ({it['base']}) com o mesmo dano e velocidade" + (" e o +nível" if niveis else "")
        if niveis:
            q["query"]["stats"] = [{"type": "and", "filters": niveis}]
        res = buscar_trade(q)
        if niveis and res and len(res.get("precos") or []) < 3:     # base pouco vendida: qualquer base com o mesmo dano
            q = json.loads(json.dumps(q))
            q["query"].pop("type", None)
            res = buscar_trade(q)
            rot = "QUALQUER BASE com o mesmo dano, velocidade e +nível"
        if res and len(res.get("precos") or []) >= 3:
            antes = r["ex"]
            r = preco_pe_no_chao(resumo_preco(res, "parecidos"), res)
            r["raro"], r["n_iguais"] = res["total"] <= 5, res["total"]
            r["texto"] = rot + "\n" + r["texto"]
            camadas.append(f"mesma base: {res['total']} (de {fmt_curto(res['precos'][0])})")
            log(f"mesma base: {it['nome']} {antes} -> {r['ex']} ex")
            completo = True
    if armadura and completo and r.get("estado") == "ok":
        res, rot = igual
        if res:
            antes = r.get("ex")
            r = preco_pe_no_chao(resumo_preco(res, "parecidos"), res)
            r["raro"], r["n_iguais"] = res["total"] <= 5, res["total"]
            r["texto"] = rot + "\n" + r["texto"]
            r = preco_limpo(it, r, res)
            camadas.append(f"quase igual: {res['total']} (de {fmt_curto(res['precos'][0])})")
            log(f"quase igual: {it['nome']} {antes} -> {r['ex']} ex ({res['total']})")
    if joalheria and igual and completo and r.get("estado") == "ok":
        res, rot = igual
        if res:
            antes = r.get("ex") or 0
            novo = preco_pe_no_chao(resumo_preco(res, "parecidos"), res)
            if direto or (novo.get("ex") or 0) > antes:        # só sobe: a busca larga já mostra por quanto sai a mais fraca
                r = novo
                r["raro"], r["n_iguais"] = res["total"] <= 5, res["total"]
                r["texto"] = rot + "\n" + r["texto"]
            camadas.append(f"quase igual: {res['total']} (de {fmt_curto(res['precos'][0])})")
            log(f"joia quase igual: {it['nome']} {antes} -> {r['ex']} ex ({res['total']})")
        elif rot:
            r["texto"] = rot + "\n" + (r.get("texto") or "")
            r["raro"] = True
    # 28/12: o amuleto dele saiu a 19 div e havia parecidos a 11 e 15: a busca cortava por 2 de vida ou 1% de
    # resistência. Rara cara (1 div ou mais) sem arma/armadura: olha também as um pouco piores (mais 8% de folga).
    # Quem compra escolhe entre todas elas; o preço vira o do 3º mais barato, para um ou dois anúncios soltos não derrubarem.
    if completo and not equip and it["raridade"] == "Rare" and len(filtros) >= 2 and r.get("estado") == "ok" \
            and (r.get("ex") or 0) >= MERCADO.em_ex(1, "divine"):
        larga = [dict(f, value={"min": math.floor(f["value"]["min"] * 0.92)}) if (f.get("value") or {}).get("min", 0) > 5
                 else f for f in filtros]
        q = consulta_base(extra)
        q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in x.items() if k[0] != "_"} for x in larga]}]
        res = buscar_trade(q)
        ps = sorted((res or {}).get("precos") or [])
        if len(ps) >= 4 and ps[2] < r["ex"] * 0.95:
            log(f"vizinhas mais baratas: {it['nome']} {r['ex']} -> {round(ps[2], 2)} ex")
            r["texto"] = (f"HÁ QUASE IGUAIS MAIS BARATAS: de {fmt_curto(ps[0])}, {fmt_curto(ps[1])}, {fmt_curto(ps[2])}. "
                          f"As iguais ou melhores começam em {fmt_curto(r['ex'])}\n" + (r.get("texto") or ""))
            r["ex"], r["link"] = round(ps[2], 2), res["link"]
            camadas.append(f"quase iguais: {res['total']} (de {fmt_curto(ps[0])})")
    r["base_busca"] = {"extra": extra, "filtros": filtros, "equip": equip}
    nomes = {"pdps": "DPS físico", "dps": "DPS total", "ar": "armadura", "ev": "evasão", "es": "ES"}
    partes = [f"{nomes[k]} {v['min']}+" for k, v in equip.items()] + [curto_mod(f["_txt"], f.get("value", {}).get("min")) for f in filtros]
    r["busca"] = (it["classe"].lower() + ": " if cat else "") + ", ".join(partes)
    r["camadas"] = " → ".join(camadas)
    tema = combina(it)
    if tema:
        r["combina"] = tema
    if it["raridade"] == "Magic" and filtros and r.get("estado") == "ok":
        try:
            r["craft"] = analise_craft(it, extra, filtros[:2], r.get("ex") or 0)
        except Exception as e:
            log("craft", e)
    r["curva"] = curva({"total": r.get("n", 0)}) if r.get("estado") == "ok" and completo else ""
    return r


# ---------------------------------------------------- waystones ---
# 01/01/2027, ele: "não quero saber o debuff, quero saber o quão forte elas me dão o drop" e "não é por vender".
# Então: sem preço, sem busca no trade e sem dificuldade; só os números do topo e para que ela serve.
# (propriedade, nome, a partir de quanto é MUITO alto, serve para). Bom = 60% disso. Cortes escolhidos por mim com as que ele copiou.
RENDE_WAYSTONE = [("item rarity", "Item Rarity", 45, "chefe"), ("pack size", "Pack Size", 25, "Ritual"),
                  ("monster rarity", "Monster Rarity", 50, "Ritual")]


def eh_waystone(it):
    return "waystone" in (it.get("classe") or "").lower() or (it.get("base") or "").startswith("Waystone (")


def props_waystone(it):
    p = {}
    for s in it["outros"]:
        m = re.match(r"^([A-Za-z ]+):\s*\+?(\d+)", s)
        if m:
            p[m.group(1).strip().lower()] = int(m.group(2))
    return p


def renda_waystone(it):
    """O quanto a waystone rende de drop e o que fazer com ela, para a janelinha. Não gasta busca."""
    pr = props_waystone(it)
    tier = int((re.search(r"Tier (\d+)", it["base"]) or [0, 0])[1])
    nota = sorted(((pr.get(k, 0) / topo, rot, pr.get(k, 0), uso) for k, rot, topo, uso in RENDE_WAYSTONE), reverse=True)
    muito, bons = [x for x in nota if x[0] >= 1], [x for x in nota if x[0] >= 0.6]
    usos = list(dict.fromkeys(x[3] for x in muito))
    if muito:
        titulo = "RENDE MUITO: guarda para " + " ou ".join(usos)
    else:
        pode_vaal = tier == 15 and not it.get("corrompido")
        faz = ("deixa rara primeiro" if it["raridade"] != "Rare" and not it.get("corrompido") else "joga o Vaal" if pode_vaal else "mapa comum")
        titulo = ("RENDE BEM: " if len(bons) >= 2 else "RENDE POUCO: ") + faz
    linhas = [{"v": f"+{v}%", "t": rot, "obs": "muito alto" if n >= 1 else "bom" if n >= 0.6 else "baixo"} for n, rot, v, _ in nota]
    linhas += [{"v": f"+{pr[k]}%", "t": rot, "obs": ""} for k, rot in (("monster effectiveness", "Monster Effectiveness"),
                                                                     ("waystone drop chance", "Waystone Drop Chance")) if pr.get(k)]
    return {"estado": "ok", "ex": 0, "n": 0, "titulo_lista": titulo, "opcoes": linhas, "texto": titulo,
            "curva": " · ".join(f"{x['t']} {x['v']}" for x in linhas)}


# Cor do veredito, como as raridades do jogo: cinza (comum), azul (vende), amarelo (bom), laranja (tem bala)
CORES = {"cinza": ("#9a9a9a", "COMUM"), "azul": ("#7fa8ff", "VENDE"),
         "amarelo": ("#e8d45a", "BOM"), "laranja": ("#f08a3c", "TEM BALA")}


def cor_do_item(item):
    p = item.get("preco") or {}
    if p.get("estado") not in ("ok",):
        return None
    ex = p.get("ex") or 0
    div = MERCADO.divine() or 180
    raro, comb = p.get("raro"), p.get("combina")
    if ex >= div or (raro and comb and ex >= 50):
        cor = "laranja"
    elif ex >= 20:
        cor = "amarelo"
    elif ex >= 3:
        cor = "azul"
    else:
        cor = "cinza"
    if p.get("incerto"):   # melhor que a comum, mas sem preço de verdade: vende, sem prometer bala
        cor = "azul"
    motivos = []
    if comb:
        motivos.append(f"combina: {comb}")
    if raro and p.get("estado") == "ok" and not p.get("moeda"):
        motivos.append("raro" + (f" ({p['n_iguais']} iguais à venda)" if p.get("n_iguais") else " (nenhum igual à venda)"))
    return {"cor": cor, "hex": CORES[cor][0], "rotulo": CORES[cor][1], "porque": " · ".join(motivos)}


def custo_craft(it):
    """Mágica -> rara boa: Augmentation (se tem 1 só atributo), Regal e ~2 Exalted, pelo poe2scout."""
    def px(n):
        p = MERCADO.preco(n)
        return p["ex"] if p else 0
    aug = px("Orb of Augmentation") if num_afixos(it) < 2 else 0
    return round(aug + px("Regal Orb") + 2 * (px("Exalted Orb") or 1), 1)


def dica_base_craft(it):
    """Mágica/branca de item level alto com tier de topo e espaço livre: base para Exalted Greater/Perfect."""
    if it.get("raridade") not in ("Normal", "Magic") or it.get("ilvl", 0) < 75:
        return ""
    bons = [m for m in it["mods"] if m["tipo"] == "explicit" and (m.get("tier") or 99) <= 2 and nota_mod(m) >= 0.25]
    if it.get("raridade") == "Magic" and not bons:
        return ""
    livres = 6 - num_afixos(it)
    return (f"BASE BOA PARA CRAFT: item level {it['ilvl']} (aceita os T1), {num_afixos(it, lambda m: m in bons)} atributo(s) T1/T2, "
            f"{livres} espaço(s) livre(s): Regal + Exalted Greater/Perfect puxam tier alto")


def analise_craft(it, extra, f1, valor_base):
    """Base mágica: vende como está, crafta, ou compra a rara pronta? Compara os três números."""
    ex2 = json.loads(json.dumps(extra))
    ex2.setdefault("type_filters", {"filters": {}})["filters"]["rarity"] = {"option": "rare"}
    q = consulta_base(ex2)
    if "category" not in ex2["type_filters"]["filters"]:
        q["query"]["type"] = it["base"]
    fs = f1 if isinstance(f1, list) else [f1]
    q["query"]["stats"] = [{"type": "and", "filters": [{k: v for k, v in f.items() if k[0] != "_"} for f in fs]}]
    res = buscar_trade(q)
    if not res or not res.get("precos"):
        return "rara pronta com esse atributo: ninguém vendendo (craftar pode valer: sem concorrência)"
    p = res["precos"][:5]
    pronta = statistics.median(p)
    custo = custo_craft(it)
    base = f"base {fmt_curto(valor_base)} · craft ~{fmt_curto(custo)} · rara pronta (com os mesmos atributos) {fmt_curto(pronta)}"
    dica = dica_base_craft(it)
    if dica:
        base = dica + "\n" + base
    if valor_base >= custo and valor_base >= pronta * 0.5:
        return base + " → VENDE A BASE (ela vale mais que o trabalho)"
    if pronta - valor_base - custo < (MERCADO.divine() or 368):
        return base + f" → NÃO VALE (a rara pronta sai por ~{fmt_curto(pronta)}: não dá 1 divine de lucro)"
    if pronta >= (valor_base + custo) * 3:
        return base + " → VALE CRAFTAR (a rara com esse atributo vale bem mais)"
    return base + " → COMPRA PRONTA (craftar não compensa)"


# Atributos que fazem o preço subir, por tipo de peça: (lado, texto do trade, mínimo, nome curto). O lado (P/S) saiu
# dos itens que ele copiou com os detalhes do jogo (25/12).
RES = [("S", "#% to fire resistance", 25, "resistência"), ("S", "#% to cold resistance", 25, "resistência"),
       ("S", "#% to lightning resistance", 25, "resistência"), ("S", "#% to chaos resistance", 15, "res. de caos")]
VIDA = [("P", "# to maximum life", 70, "vida")]
# defesa da própria peça (01/01/2027): é o que mais paga em peito, elmo, luva e bota; só entra a que a base aceita
DEFESA = [("P", f"#% increased {d}", 60, "% de defesa") for d in
          ("armour", "evasion rating", "energy shield", "armour and evasion", "armour and energy shield", "evasion and energy shield")]
BONS_CRAFT = {
    "weapon.staff": [("P", "#% increased spell damage", 60, "dano de magia"), ("S", "#% increased cast speed", 15, "cast speed"),
                     ("S", "#% increased critical hit chance for spells", 40, "crítico de magia")],
    "weapon.wand": [("P", "#% increased spell damage", 40, "dano de magia"), ("S", "#% increased cast speed", 12, "cast speed"),
                    ("S", "#% increased critical hit chance for spells", 30, "crítico de magia")],
    "armour.chest": VIDA + RES + [("P", "# to spirit", 30, "spirit")],
    "armour.boots": VIDA + RES + [("P", "#% increased movement speed", 25, "velocidade")],
    "armour.gloves": VIDA + RES + [("S", "# to level of all melee skills", 1, "nível de melee"),
                                   ("P", "adds # to # physical damage to attacks", 8, "dano físico")],
    "armour.helmet": VIDA + RES,
    "armour.shield": VIDA + RES, "armour.buckler": VIDA + RES, "armour.targe": VIDA + RES,
    "armour.focus": RES + [("S", "#% increased cast speed", 18, "cast speed"), ("S", "#% increased critical hit chance for spells", 40, "crítico de magia"),
                           ("P", "#% more spell damage", 14, "dano de magia"), ("P", "# to level of all spell skills", 1, "nível de habilidade")],
    "accessory.belt": VIDA + RES,
    "accessory.ring": VIDA + RES + [("S", "#% to all elemental resistances", 8, "todas as resistências"),
                                    ("P", "#% increased rarity of items found", 10, "raridade"),
                                    ("S", "#% increased cast speed", 10, "cast speed")],
    "accessory.amulet": VIDA + RES + [("P", "# to spirit", 30, "spirit"), ("S", "#% increased critical hit chance", 20, "crítico"),
                                      ("S", "#% to all elemental resistances", 8, "todas as resistências")],
}
# "+X ao nível das habilidades": é o que mais paga em amuleto, varinha e cajado
for _c, _l, _mn, _qs in (("accessory.amulet", "S", 2, ("melee", "projectile", "minion", "spell")), ("armour.helmet", "S", 1, ("minion",)),
                         ("weapon.wand", "P", 3, ("spell", "fire spell", "cold spell", "lightning spell", "chaos spell", "physical spell")),
                         ("weapon.staff", "P", 4, ("spell", "fire spell", "cold spell", "lightning spell", "chaos spell", "physical spell"))):
    BONS_CRAFT[_c] = BONS_CRAFT[_c] + [(_l, f"# to level of all {_q} skills", _mn, "nível de habilidade") for _q in _qs]
# no 1.0 a varinha e o cajado dão dano de magia "more" e dano extra de elemento (conferido nos tiers do jogo)
for _c, _m, _g in (("weapon.wand", 40, 20), ("weapon.staff", 70, 40)):
    BONS_CRAFT[_c] = BONS_CRAFT[_c] + [("P", "#% more spell damage", _m, "dano de magia")] + [
        ("P", f"gain #% of damage as extra {_e} damage", _g, "dano extra") for _e in ("fire", "cold", "lightning")]
for _c in BONS_CRAFT:
    if _c.startswith("armour."):
        BONS_CRAFT[_c] = BONS_CRAFT[_c] + DEFESA


def livres_ps(it):
    """(prefixos, sufixos) livres de um raro com os detalhes do jogo; (0, 0) quando não dá para pôr nada."""
    if it.get("raridade") != "Rare" or it.get("corrompido") or not it.get("com_cab") or it.get("nao_ident"):
        return 0, 0
    if any("Mirrored" in o for o in it.get("outros", [])):
        return 0, 0
    maxi = 2 if "Jewel" in it["classe"] else 3
    return max(0, maxi - it["prefixos"]), max(0, maxi - it["sufixos"])


def espacos_craft(it):
    """(prefixos, sufixos) que ainda dá para pôr, contando virar raro. Branco: 3 e 3; mágico e raro: o que sobra."""
    if it["raridade"] == "Normal" and not it.get("corrompido") and not any("Mirrored" in o for o in it.get("outros", [])):
        return 3, 3
    if it["raridade"] == "Magic":
        return livres_ps(dict(it, raridade="Rare"))
    return livres_ps(it)


VALE_TROCA = re.compile(r"^(?:# to level of all (?:attack|spell) skills|gain #% of damage as extra (?:physical|fire|cold|lightning) damage|"
                        r"#% increased maximum life)$")          # o que a Perfect Essence põe e a galera paga


def estado_craft(it, p, pool):
    """O raro do jeito que o motor entende: um (lado, grupos, guarda?, nível do atributo, fixo?) por prefixo/sufixo.
    guarda = entrou na busca do preço ou é procurado: perder esse atributo estraga o item. O resto é lixo, pode tirar."""
    if it.get("raridade") != "Rare" or it.get("corrompido") or not it.get("com_cab") or it.get("nao_ident") \
            or any("Mirrored" in o for o in it.get("outros", [])):
        return []
    usados = {x for f in (p.get("base_busca") or {}).get("filtros") or [] for x in [f.get("_txt")] + (f.get("_partes") or [])}
    dano = ({n for k in mais_dano(it) for n in k} | {"#% increased critical hit chance", "#% to critical hit chance", "#% to critical damage bonus"}
            if ((p.get("base_busca") or {}).get("equip") or {}).get("dps") else set())
    g = {}
    for m in it["mods"]:
        if m.get("afixo") and m.get("lado"):
            g.setdefault(m["afixo"], []).append(m)
    r = []
    for ms in g.values():
        ns = {norm_mod(m["texto"]) for m in ms}
        do = next((x for x in pool if set(x["n"]) == ns), None)
        tier = ms[0].get("tier")
        nivel = do["t"][-min(tier, len(do["t"]))][0] if do and tier else 1
        guarda = any(m["texto"] in usados or nota_mod(m) >= 0.3 or norm_mod(m["texto"]) in dano for m in ms)
        r.append((ms[0]["lado"][0], frozenset(do["g"] if do else ()) or frozenset(ns), guarda, nivel, any(m["tipo"] == "fractured" for m in ms)))
    return r


def pool_craft(it):
    return pesos_craft().get("pools", {}).get(pesos_craft().get("bases", {}).get(it["base"])) or []


def tem_troca(it, p):
    """Tem atributo que não presta para tirar E algum bom para guardar?"""
    e = estado_craft(it, p, pool_craft(it))
    return any(not x[2] and not x[4] for x in e) and any(x[2] for x in e)


OSSO = {"armour": "Rib", "weapon": "Jawbone", "accessory": "Collarbone"}


def pode_craft(it, p):
    """Vale oferecer a conta do craft? Peça com espaço, com preço, e de um tipo que eu sei comparar.
    01/01/2027: barata também ('não só é barato lixo'): ele quer aprender a craftar; a conta diz se vale ou não."""
    cat = CATEGORIA.get(it["classe"], "")
    if p.get("estado") != "ok" or it.get("ilvl", 0) < 60 or not pesos_craft().get("bases") \
            or not (any(espacos_craft(it)) or tem_troca(it, p)):         # sem a tabela de chances, o craft fica desligado
        return False
    if it["raridade"] in ("Normal", "Magic"):
        return cat in BONS_CRAFT and it["base"] in pesos_craft().get("bases", {})
    return bool(p.get("ex") and p.get("base_busca") and (cat in BONS_CRAFT or p["base_busca"].get("equip", {}).get("dps")))


PESOS = {}


def pesos_craft():
    if not PESOS:
        PESOS.update(ler_json(os.path.join(DADOS, "craft_pesos.json"), None) or {"bases": {}})
    return PESOS


def promete(it, p):
    """Só convida para o craft o que pode virar divine: já vale algo, ou tem 2+ atributos bons de T1/T2."""
    return pode_craft(it, p) and ((p.get("ex") or 0) > lixo_ate()
                                  or num_afixos(it, lambda m: (m.get("tier") or 99) <= 2 and nota_mod(m) >= 0.6) >= 2)


def teto_unico(nome, media):
    """O mais caro que um único desse nome já deu com os atributos lidos (Ctrl+C), se passa muito da média; senão 0.
    30/12: Windscream vale 5 ex na média e 273 com 20% de cast speed; no Ritual saiu como lixo e ele quase perdeu."""
    maior = 0
    for i in list(ITENS):
        l, p = i.get("lido") or {}, i.get("preco") or {}
        if l.get("raridade") == "Unique" and l.get("nome") == nome and p.get("estado") == "ok" and not l.get("corrompido"):
            maior = max(maior, p.get("ex") or 0)
    return maior if maior > lixo_ate() and maior >= 3 * (media or 0) else 0


def lixo_ate():
    """Até quanto é LIXO para ele: 10% de 1 divine (25/12: 'só vale a pena se virar divine, senão é lixo')."""
    return max(5, (MERCADO.divine() or 0) * 0.1)


def px_craft(nome):
    q = MERCADO.preco(nome)
    return preco_real(q)["ex"] if q else None


def um_em(ch):
    """A chance do jeito que se fala: '~60%' ou '1 em cada 12'."""
    return f"~{max(5, round(ch * 20) * 5)}%" if ch >= 0.2 else f"1 em cada {max(5, round(1 / ch))}" if ch > 0.002 else "quase zero"


def nomes_do_item(it):
    """Os atributos que já ocupam lugar, um por afixo (o duplo tem duas linhas)."""
    g = {}
    for i, m in enumerate(it["mods"]):
        if m["tipo"] not in ("implicit", "rune", "enchant") and not m["texto"].startswith("Grants Skill"):
            g.setdefault(m.get("afixo") or f"l{i}", []).append(norm_mod(m["texto"]))
    return [tuple(x) for x in g.values()]


def mais_dano(it):
    """Quanto cada atributo de arma precisa ter para o DPS subir 20%: {nomes: (lado, mínimo, nome curto)}."""
    p = it.get("prop", {})
    fis, tot = p.get("fis", 0), p.get("fis", 0) + p.get("ele", 0) + p.get("caos", 0)
    inc = sum(valores(m["texto"])[0] for m in it["mods"] if norm_mod(m["texto"]) == "#% increased physical damage" and m["tipo"] != "rune")
    if not tot:
        return {}
    r = {("#% increased attack speed",): ("S", 20, "velocidade de ataque")}
    if fis:
        r[("#% increased physical damage",)] = ("P", 0.2 * tot / fis * (100 + inc), "% de dano físico")
        r[("adds # to # physical damage",)] = ("P", 0.2 * tot / (1 + inc / 100), "dano físico")
    if fis < tot * 0.7:          # arma física paga pelo DPS físico: elemental nela não sobe o preço
        for e, n in (("fire", "fogo"), ("cold", "gelo"), ("lightning", "raio")):
            r[(f"adds # to # {e} damage",)] = ("P", 0.2 * tot, "dano de " + n)
    return r


def quais(nomes):
    ns = list(dict.fromkeys(nomes))
    return " ou ".join([", ".join(ns[:-1]), ns[-1]] if len(ns) > 1 else ns)


def preco_com(q, grupos):
    """(preço de venda, quantos à venda, link) dos raros com esses grupos de atributos; None se o trade não respondeu."""
    q = json.loads(json.dumps(q))
    q["query"]["stats"] = grupos
    res = buscar_trade(q)
    if not res:
        return None
    ps = sorted(res.get("precos") or [])          # o 3º mais barato: quem compra leva o barato, então a conta não sonha alto
    return ps[min(2, len(ps) - 1)] if ps else 0, res["total"], res.get("link")


def craft_raro(it, p):
    """Vale craftar? Até 2 buscas: por quanto saem os iguais a este já com 1 atributo bom a mais, e com 2. Depois calcula a
    CHANCE (pesos do Craft of Exile, estimados pela comunidade) e escolhe a receita que mais rende na média."""
    import craft as motor
    branco, magico = it["raridade"] == "Normal", it["raridade"] == "Magic"
    pl, sl = espacos_craft(it)
    livre = {"P": pl, "S": sl}
    cat, bb = CATEGORIA.get(it["classe"], ""), p.get("base_busca") or {}
    pool_id = pesos_craft()["bases"].get(it["base"])
    pool = pesos_craft().get("pools", {}).get(pool_id) or []
    usados = motor.grupos_do_item(pool, nomes_do_item(it))
    estado, cap = [] if branco or magico else estado_craft(it, p, pool), 2 if "Jewel" in it["classe"] else 3
    lixo = {l: sum(x[0] == l and not x[2] and not x[4] for x in estado) for l in "PS"}
    # cabe = espaço livre + atributo que não presta e dá para tirar (pedido dele, 01/01/2027: o jogo deixa trocar o que já está no item)
    cabe = {l: livre[l] + lixo[l] for l in "PS"}
    presos = {x for m in estado if m[2] or m[4] for x in m[1]} if estado else usados
    tem = {n for x in nomes_do_item(it) for n in x}
    ilvl, agora = it.get("ilvl") or 82, p.get("ex") or 0
    def filtro(txt, mn):
        loc = STATS.get(("explicit", txt + " (local)")) if cat.startswith("armour.") else None      # defesa da peça, não a global
        return {"id": (loc or STATS[("explicit", txt)])[0], "value": {"min": math.floor(mn)}}
    extra = {k: v for k, v in json.loads(json.dumps(bb.get("extra") or {})).items() if k != "type_filters"}
    extra["type_filters"] = {"filters": {"rarity": {"option": "rare"}, **({"category": {"option": cat}} if cat else {})}}
    q = consulta_base(extra)
    atuais = [{k: v for k, v in f.items() if k[0] != "_"} for f in bb.get("filtros") or []]
    equip = json.loads(json.dumps(bb.get("equip") or {}))
    arma = bool(equip.get("dps")) and not branco and not magico

    if arma:
        alvo = mais_dano(it)
    else:       # só o que cabe: lado livre, grupo livre e tier que esse item level alcança
        alvo = {(txt,): (lado, mn, nome) for lado, txt, mn, nome in BONS_CRAFT.get(cat, [])
                if STATS.get(("explicit", txt)) and txt not in tem and cabe[lado]}
    pode = {tuple(m["n"]): m for m in pool if not (set(m["g"]) & presos)}
    lista = motor.sorteaveis(list(pode.values()), ilvl, 0, ({k: v[1] for k, v in alvo.items()},) * 2)
    vivos = {k for k, x in zip([k for k, m in pode.items() if any(t[0] <= ilvl and t[1] for t in m["t"])], lista) if x[1][0] and cabe[x[2]]}
    alvo = {k: v for k, v in alvo.items() if k in vivos}
    if not alvo:          # (todo lugar já ocupado por atributo bom)
        return {"titulo": "NÃO VALE CRAFTAR", "frase": "nem enchendo nem trocando cabe algo que suba o preço", "bom": False, "n": 0}
    bons = {k: v[1] for k, v in alvo.items()}
    # FORTE = um dos 3 melhores tiers que esse item level alcança: é o que paga (vida 70 sai por 1 ex; vida 200 não)
    forte = dict(bons) if arma else {k: max(bons[k], motor.minimo_forte(pode[k], ilvl)) for k in bons}
    vez = lambda ks: quais(f"{alvo[k][2]} {math.ceil(forte[k])}+" for k in ks)
    todos = [filtro(k[0], forte[k]) for k in alvo]

    # o atributo que só a Perfect Essence põe (tira um e põe esse): uma busca com todos os que servem nesta base
    trocas = [e for e in pesos_craft().get("trocas", []) if any(lixo.values()) and (e["b"].get(pool_id) or {}).get("ilvl", 99) <= ilvl
              and VALE_TROCA.match(e["b"][pool_id]["n"][0]) and STATS.get(("explicit", e["b"][pool_id]["n"][0]))
              and px_craft(e["n"]) is not None and px_craft(e["n"]) < 3 * (MERCADO.divine() or 368)]
    q_ess = json.loads(json.dumps(q))
    if equip:
        q_ess["query"]["filters"]["equipment_filters"] = {"filters": json.loads(json.dumps(equip))}

    # 1) por quanto sai pronto
    soma = lambda k: k[2] + k[3]          # k = (prefixos bons, sufixos bons, prefixos fortes, sufixos fortes)
    if arma:
        for k in ("dps", "pdps"):
            if k in equip:
                equip[k]["min"] = math.floor(equip[k]["min"] / 0.9 * 1.2)
        q["query"]["filters"]["equipment_filters"] = {"filters": equip}
        metas = [(preco_com(q, [{"type": "and", "filters": atuais}]), lambda k: soma(k) >= 1, vez(alvo))]
    elif branco or magico:
        # o que ele já tem entra pelo valor DELE (a varinha com +4 não se compara com a de +3)
        dele = {norm_mod(m["texto"]): valores(m["texto"]) for m in it["mods"] if m["tipo"] not in ("implicit", "rune", "enchant")}
        ja = [filtro(t, dele[t][0] if dele[t][0] <= 5 else dele[t][0] * 0.9) for l, t, mn, n in BONS_CRAFT[cat]
              if dele.get(t) and dele[t][0] >= mn and STATS.get(("explicit", t))]
        if cat.startswith("armour."):
            q["query"]["type"] = it["base"]           # mesma base: a defesa é parecida
        def meta(n):
            return (preco_com(q, [{"type": "and", "filters": ja}, {"type": "count", "value": {"min": n}, "filters": todos}]),
                    lambda k: soma(k) >= n, f"{n} destes: {vez(alvo)}")
        n = min(max(1, 3 - len(ja)), len(todos))
        metas = [meta(n)]
        if metas[0][0]:          # já paga com esses? tenta com um a menos, que é mais fácil; não paga? um a mais
            paga = metas[0][0][0] >= (MERCADO.divine() or 368)
            outro = n - 1 if paga or n == len(todos) else n + 1
            if outro:
                metas.append(meta(outro))
    else:
        if equip:
            q["query"]["filters"]["equipment_filters"] = {"filters": equip}
        base = [{"type": "and", "filters": atuais}]
        mais1 = {"type": "count", "value": {"min": 1}, "filters": todos}
        r1 = preco_com(q, base + [mais1])
        if r1 and r1[1] < 3 and len(atuais) >= 2:      # quase ninguém vende igual: aceita os que têm metade do que este tem
            base = [{"type": "count", "value": {"min": math.ceil(len(atuais) / 2)}, "filters": atuais}]
            r1 = preco_com(q, base + [mais1])
        metas = [(r1, lambda k: soma(k) >= 1, vez(alvo))]
        fs = {l: [(filtro(k[0], v[1]), f"{v[2]} {math.ceil(v[1])}+") for k, v in alvo.items() if v[0] == l] for l in "PS"}
        nm = {l: quais(n for _, n in fs[l]) for l in "PS"}
        g2 = None
        if fs["P"] and fs["S"]:
            g2, ok2, nm2 = ([{"type": "count", "value": {"min": 1}, "filters": [f for f, _ in fs[l]]} for l in "PS"],
                            lambda k: k[0] and k[1], f"{nm['P']} E {nm['S']}")
        else:
            l = "P" if fs["P"] else "S"
            if cabe[l] >= 2 and len(fs[l]) >= 2:
                g2, ok2, nm2 = [{"type": "count", "value": {"min": 2}, "filters": [f for f, _ in fs[l]]}], lambda k: k[0] + k[1] >= 2, "2 destes: " + nm[l]
        if g2 and r1:
            metas.append((preco_com(q, base + g2), ok2, nm2))
    if trocas and metas[0][0]:
        fe = [filtro(x["n"][0], sum(v[0] if isinstance(v, list) else v for v in x["v"]) / len(x["v"])) for x in (e["b"][pool_id] for e in trocas)]
        fe = list({f["id"]: f for f in fe}.values())
        metas.append((preco_com(q_ess, [{"type": "and", "filters": atuais}, {"type": "count", "value": {"min": 1}, "filters": fe}]),
                      lambda k: len(k) > 4 and k[4], "o atributo da essência"))
    if not any(m[0] for m in metas):
        return {"titulo": "", "frase": "o trade não respondeu: tenta de novo daqui a pouco", "bom": False, "falhou": True}
    metas = [m for m in metas if m[0] and m[0][1] and m[0][0]]
    if not metas:
        return {"titulo": "SEM COMPARAÇÃO", "frase": "ninguém vende um pronto parecido", "bom": False, "n": 0}

    # 2) a receita que mais rende na média
    if branco or magico:
        rs = motor.receitas_magico(pool, pool_id, ilvl, livre, usados, (bons, forte), px_craft, pesos_craft().get("essencias", []), branco)
        perde = 0           # raro estragado não vale a base que era
    else:
        rs, perde = motor.receitas_raro(pool, ilvl, livre, usados, (bons, forte), px_craft) if any(livre.values()) else [], agora
        osso = None if any(m["tipo"] == "desecrated" for m in it["mods"]) else OSSO.get(cat.split(".")[0])
        rs += motor.receitas_troca(pool, ilvl, estado, cap, (bons, forte), px_craft, [m[1] for m in metas], trocas, pool_id, osso)
    # perdeu um atributo bom na troca = item estragado, conto zero
    vale = lambda k: 0 if len(k) > 5 and k[5] else max([perde] + [m[0][0] for m in metas if m[1](k)])
    if not rs:
        return {"titulo": "", "frase": "sem preço das moedas agora", "bom": False, "falhou": True}
    melhor = None
    for r in rs:
        for preco, acerta, nome in metas:
            ch = sum(v for k, v in r["dist"].items() if acerta(k) and not (len(k) > 5 and k[5]))
            # média: cada resultado vende pelo maior preço que ele alcança
            med = sum(v * vale(k) for k, v in r["dist"].items())
            c = {"ch": ch, "vira": preco[0], "n": preco[1], "link": preco[2], "nome": nome, "r": r, "lucro": med - agora - r["custo"],
                 "estraga": sum(v for k, v in r["dist"].items() if len(k) > 5 and k[5])}
            # o preço mostrado é o da meta que mais pesa no ganho
            c["peso"] = ch * (preco[0] - perde)
            if melhor is None or (c["lucro"], c["peso"]) > (melhor["lucro"], melhor["peso"]):
                melhor = c
    return contar_craft(melhor, agora, branco or magico)


def contar_craft(c, agora, vira_raro):
    """Frase curta + os passos com desenho. VALE = na média sobra dinheiro E, acertando, dá 1 divine ou mais de lucro."""
    div, custo = MERCADO.divine() or 368, max(1, round(c["r"]["custo"]))
    ganho = c["vira"] - agora - custo
    bom = c["lucro"] > 0 and ganho >= div * 0.95 and c["ch"] >= 0.01
    passos = []
    for p in c["r"]["passos"]:
        lado = {"P": " (só prefixo)", "S": " (só sufixo)"}.get(p["lado"], "")
        if p.get("tira"):
            lado = {"P": ": troca um prefixo", "S": ": troca um sufixo", "baixo": ": troca o de nível mais baixo"}.get(p["tira"], ": troca um, na sorte")
            if p.get("certo"):
                lado += f" por {p['certo'].replace('#', 'X')}"
        if p.get("osso"):
            lado += ". No Well of Souls, escolhe o melhor"
        if p.get("ate"):
            lado += " (para quando vier)"
        txt = " + ".join(i.replace("Omen of ", "Omen ").replace(" Orb", "").replace("Orb of ", "") for i in p["itens"])
        passos.append({"ids": [x for x in (id_troca(i) for i in p["itens"]) if x], "vezes": p["vezes"],
                       "txt": txt + (": põe 2" if p["poe"] == 2 else "") + lado})
    teto = round(c["r"].get("teto") or custo)
    linhas = [f"Gasta ~{fmt_curto(custo)}" + (f" (até {fmt_curto(teto)})" if teto > custo * 1.3 else "") + f" · chance {um_em(c['ch'])}", f"Tem que vir {c['nome']}"]
    if c.get("estraga", 0) >= 0.05:
        linhas.append(f"Risco de estragar: {round(c['estraga'] * 20) * 5}%")
    if bom:
        linhas.append("Veio? Para e vende. Não veio? Larga e tenta em outro")
        if c["n"] < 5:
            linhas.append(f"Só {c['n']} à venda: preço incerto")
    elif ganho <= 0 and agora >= 20:          # a varinha mágica +4 vale 76 ex e, craftada, 6
        linhas.append(f"VENDE ASSIM: do jeito que está vale mais (~{fmt_curto(agora)})")
    elif ganho < div * 0.95:
        linhas.append("Nem acertando dá 1 divine de lucro" +
                      (f". Mas é barato: bom para treinar (na média sobra ~{fmt_curto(c['lucro'])})" if c["lucro"] >= 1 else ""))
    else:
        linhas.append("Na média tu perde dinheiro")
    return {"titulo": ("VALE" if bom else "NÃO VALE") + f" CRAFTAR · vira ~{fmt_curto(c['vira'])}", "bom": bom, "frase": "\n".join(linhas),
            "passos": passos, "ex": c["vira"], "chance": round(c["ch"], 3), "custo": custo, "lucro_medio": round(c["lucro"]),
            "n": c["n"], "link": c["link"]}


def id_troca(nome):
    return (nomes_da_troca().get(nome.lower()) or (None, None))[1]


def pedir_craft(item):
    """2º Ctrl+C com a janelinha aberta no mesmo item: faz a conta do craft (gasta 1 busca do trade)."""
    p = item.get("preco") or {}
    if p.get("craft_raro") and not p["craft_raro"].get("falhou"):
        return
    if time.time() < LIM.bloqueio:
        p["craft_raro"] = {"titulo": "", "bom": False, "falhou": True,
                           "frase": "o trade pediu pausa até " + time.strftime("%H:%M", time.localtime(LIM.bloqueio))}
        avisar(item)
        return
    p["craft_raro"] = {"titulo": "", "frase": "calculando o craft..." if LIM.sobra()[1] < 5 else espera_do_trade(), "bom": False, "falhou": True}
    avisar(item)
    item["quer_craft"] = True
    if item["id"] not in FILA:
        FILA.append(item["id"])
    FILA_EV.set()


TEMAS = [
    ("veneno", r"poison|chaos damage|bleed|ailment"),
    ("projétil", r"projectile|arrow|bow|quiver|pierce|fork|chain"),
    ("crítico", r"critical"),
    ("ataque", r"attack speed|attacks|attack damage|physical damage|accuracy"),
    ("lacaio", r"minion|companion"),
    ("magia", r"spell|cast speed|energy shield|mana|intelligence"),
    ("elemental", r"fire|cold|lightning|elemental|ignite|shock|freez|chill"),
    ("defesa", r"maximum life|resistance|evasion|armour|block|deflection|stun threshold"),
    ("velocidade", r"movement speed"),
]


def combina(it):
    """Os atributos conversam entre si? Tema com 2+ atributos (ex.: veneno + projétil) = combina."""
    conta = {}
    for m in it["mods"]:
        if m["tipo"] in ("rune", "enchant") or nota_mod(m) < 0.25:
            continue
        t = norm_mod(m["texto"])
        for nome, rx in TEMAS:
            if re.search(rx, t):
                conta[nome] = conta.get(nome, 0) + 1
    fortes = sorted([n for n, c in conta.items() if c >= 2], key=lambda n: -conta[n])
    ataque = [n for n in fortes if n != "defesa"]
    if len(ataque) >= 2:
        return f"{ataque[0]} + {ataque[1]}"
    if ataque:   # tema forte + outro de ataque com 1 atributo (veneno + projétil)
        extra = [n for n, c in sorted(conta.items(), key=lambda x: -x[1]) if n not in ("defesa", ataque[0])
                 and n != "velocidade"]
        if extra:
            return f"{ataque[0]} + {extra[0]}"
    if ataque:
        return ataque[0] + (" + defesa" if "defesa" in fortes else "")
    if "defesa" in fortes:
        return "defesa (vida/resistência)"
    return ""

def curto_mod(texto, minimo):
    """'+1 to Level of all Projectile Skills' -> '+1 nível projétil'... sem traduzir tudo: tira números e põe o mínimo."""
    t = re.sub(r"\(\s*[\d.+-]+\s*-\s*[\d.+-]+\s*\)", "", texto)
    if minimo is not None:
        t = re.sub(r"[+-]?\d+(?:\.\d+)?", f"{minimo}+", t, count=1)
    return t.strip()


def curva(res):
    """O quanto o item é comum: muitos parecidos à venda = comum; poucos = fora da curva."""
    n = (res or {}).get("total", 0)
    if n >= 200:
        return "comum (muitos iguais à venda)"
    if n >= 20:
        return "normal"
    if n > 0:
        return "fora da curva (poucos parecidos à venda)"
    return "ninguém vendendo parecido"


def vendavel(ex):
    """REGRA DO PROJETO (09/12, ele): no jogo não se vende 1 item por 2,2 divine. Preço é divine INTEIRO (o mais
    perto) a partir de ~1 div; abaixo disso, exalted inteiro. Fração de divine só existe vendendo vários juntos."""
    d = MERCADO.divine()
    if d and ex >= d * 0.95:
        return "divine", max(1, round(ex / d))
    return "exalted", max(1, round(ex)) if ex >= 0.5 else 0


def em_lote(un_ex, qtd=99):
    """Quando o inteiro mais perto perde muito (1,4 div vira 1), o jeito é vender em lote: 'N por M div'."""
    d = MERCADO.divine()
    if not d or un_ex < d * 0.95 or qtd < 2:
        return ""
    r = un_ex / d
    if abs(r - round(r)) / r < 0.12:
        return ""
    for n in range(2, min(qtd, 10) + 1):
        m = round(r * n)
        if m and abs(m / n - r) / r < 0.06:
            return f"{n} por {m} div"
    return ""


def fmt_curto(ex):
    moeda, n = vendavel(ex)
    return f"{n} div" if moeda == "divine" else f"{n} ex"


def fmt_ex(ex):
    d = MERCADO.divine()
    if d and ex >= d * 0.95:
        return f"{vendavel(ex)[1]} div (~{ex:.0f} ex)"
    if ex >= 10:
        return f"{ex:.0f} ex"
    if ex >= 1:
        return f"{ex:.1f} ex"
    return f"{ex:.2f} ex"

# ------------------------------------------------------- leitura ---

def ler_propriedade(p, s):
    rot, val = s.split(":", 1)
    rot = rot.strip().lower()
    faixas = [(float(a), float(b)) for a, b in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", val)]
    num = re.search(r"(\d+(?:\.\d+)?)", val)
    if rot == "physical damage" and faixas:
        p["fis"] = sum((a + b) / 2 for a, b in faixas)
    elif rot in ("elemental damage", "fire damage", "cold damage", "lightning damage") and faixas:
        p["ele"] = p.get("ele", 0) + sum((a + b) / 2 for a, b in faixas)
    elif rot == "chaos damage" and faixas:
        p["caos"] = sum((a + b) / 2 for a, b in faixas)
    elif rot == "attacks per second" and num:
        p["aps"] = float(num.group(1))
    elif rot == "critical hit chance" and num:
        p["crit"] = float(num.group(1))
    elif rot == "armour" and num:
        p["ar"] = float(num.group(1))
    elif rot == "evasion rating" and num:
        p["ev"] = float(num.group(1))
    elif rot == "energy shield" and num:
        p["es"] = float(num.group(1))
    elif rot == "spirit" and num:
        p["spirit"] = float(num.group(1))


_TIPOS = []


def base_do_nome(nome):
    """A base dentro do nome de um item mágico (o maior nome de base que aparece nele)."""
    if not _TIPOS:
        d = ler_json(os.path.join(DADOS, "items_trade.json"), None) or {}
        tipos = {e["type"] for g in d.get("result", []) for e in g.get("entries", []) if e.get("type")}
        _TIPOS.extend(sorted(tipos, key=len, reverse=True))
    return next((b for b in _TIPOS if b in nome), None)


def ler_item(texto):
    """Lê o texto que o PoE2 põe na área de transferência."""
    if "Item Class:" not in texto[:200] and "Rarity:" not in texto[:200]:
        return None
    # 'You cannot use this item. Its stats will be ignored' vem com uma linha divisória antes do nome (28/12: Cloak of
    # Flame ficou sem nome e o trade recusou a busca)
    texto = re.sub(r"(?m)^You cannot use this item.*\n(?:-{6,}\n)?", "", texto.replace("\r", ""))
    blocos = [b.strip().splitlines() for b in re.split(r"\n-{6,}\n", texto.replace("\r", ""))]
    it = {"classe": "", "raridade": "", "nome": "", "base": "", "ilvl": 0, "nivel_req": 0,
          "req": {}, "pilha": 1, "mods": [], "corrompido": False, "outros": [], "prop": {},
          "prefixos": 0, "sufixos": 0, "com_cab": False}
    cab = blocos[0]
    nomes = []
    for l in cab:
        if l.startswith("Item Class:"):
            it["classe"] = l.split(":", 1)[1].strip()
        elif l.startswith("Rarity:"):
            it["raridade"] = l.split(":", 1)[1].strip()
        elif l.strip() and "cannot use this item" not in l and "stats will be ignored" not in l:
            nomes.append(l.strip())
    if it["raridade"] in ("Rare", "Unique") and len(nomes) >= 2:
        it["nome"], it["base"] = nomes[0], nomes[1]
    elif nomes:
        it["nome"] = it["base"] = nomes[0]
        if it["raridade"] == "Magic":   # 'Grand Time-Lost Ruby of X' -> base 'Time-Lost Ruby'
            it["base"] = base_do_nome(nomes[0]) or nomes[0]
    # 'Exceptional Chiming Staff': o trade só conhece 'Chiming Staff' e recusava a busca (29/12). Moeda fica como está
    # ('Exceptional Verisium' é o nome dela mesmo)
    m = re.match(r"(Exceptional|Superior) (.+)", it["base"])
    if m and it["raridade"] in ("Normal", "Magic", "Rare", "Unique") and base_do_nome(it["base"]) != it["base"]:
        it["base"] = m.group(2)
        it["excepcional"] = m.group(1) == "Exceptional"
    for b in blocos[1:]:
        tier_atual = None     # cada seção nova começa sem tier; o cabeçalho { } define
        lado = ""
        tipo_cab = None
        for l in b:
            # o jogo cola isto no fim do atributo e aí o trade não o reconhece (28/12: joia de 33 div saía por 13)
            s = re.sub(r"\s*(?:\(\.\.\.\))?\s*(?:[—–-]+\s*Unscalable Value)?$", "", l.strip())
            if not s:
                continue
            m = re.match(r"Stack Size:\s*([\d.,]+)\s*/", s)
            if m:
                it["pilha"] = int(re.sub(r"[.,]", "", m.group(1)))
                continue
            m = re.match(r"Item Level:\s*(\d+)", s)
            if m:
                it["ilvl"] = int(m.group(1))
                continue
            m = re.match(r"Level:\s*(\d+)", s)
            if m and (it["raridade"] == "Gem" or "Gem" in it["classe"]) and "nivel_gema" not in it:
                it["nivel_gema"] = int(m.group(1))
                continue
            m = re.match(r"Quality:\s*\+?(\d+)%", s)
            if m:
                it["qualidade"] = int(m.group(1))
            if s.startswith("Requires") or s.startswith("Level:") or re.match(r"(Str|Dex|Int):\s*\d+", s):
                for k, v in re.findall(r"(Level|Str|Dex|Int)\D{0,3}(\d+)", s):
                    if k == "Level":
                        it["nivel_req"] = int(v)
                    else:
                        it["req"][k.lower()] = int(v)
                for v, k in re.findall(r"(\d+)\s+(?:\([a-z]+\)\s+)?(Str|Dex|Int)\b", s):
                    it["req"][k.lower()] = int(v)
                m2 = re.search(r"Level\s+(\d+)", s)
                if m2:
                    it["nivel_req"] = int(m2.group(1))
                continue
            if s in ("Corrupted", "Twice Corrupted"):
                it["corrompido"] = True
                continue
            m = re.match(r"Sockets:\s*(.*)", s)
            if m:
                it["encaixes"] = len(re.findall(r"\S", m.group(1).replace("-", "")))
                it["outros"].append(s)
                continue
            m = re.match(r"\{\s*(.*?)\s*\}$", s)
            if m:   # cabeçalho do Ctrl+Alt+C
                lado = "Prefixo" if "Prefix" in m.group(1) else "Sufixo" if "Suffix" in m.group(1) else ""
                mt = re.search(r"Tier:\s*(\d+)", m.group(1))
                tier_atual = int(mt.group(1)) if mt else None
                tipo_cab = "implicit" if "Implicit" in m.group(1) else "explicit"
                if "Prefix" in m.group(1):      # um cabeçalho = um afixo (o híbrido tem 2 linhas e conta 1)
                    it["prefixos"] += 1
                    it["com_cab"] = True
                elif "Suffix" in m.group(1):
                    it["sufixos"] += 1
                    it["com_cab"] = True
                continue
            # 'Rótulo: valor' é propriedade da base (dano, ataques por segundo, defesas...), não atributo
            if re.match(r"^[A-Za-z][A-Za-z ']*:\s", s) and not s.startswith("Grants Skill"):
                ler_propriedade(it["prop"], s)
                it["outros"].append(s)
                continue
            tipo = tipo_cab or "explicit"
            for marca, t in (("(implicit)", "implicit"), ("(rune)", "rune"), ("(enchant)", "enchant"),
                             ("(fractured)", "fractured"), ("(desecrated)", "desecrated"),
                             ("(crafted)", "crafted")):
                if s.endswith(marca):
                    tipo, s = t, s[: -len(marca)].strip()
            if re.search(r"\d", s) or s.lower().startswith(("grants", "has ", "you ", "cannot")) or RAIO.match(s) \
                    or (lado and not s.startswith("(") and not re.search("Waystone|Tablet", it["classe"])):   # sem número também é atributo
                if ":" in s.split(" ")[0] or s.startswith(("Quality", "Armour:", "Evasion Rating", "Energy Shield:",
                                                          "Physical Damage", "Elemental Damage", "Critical Hit Chance",
                                                          "Attacks per Second", "Spirit:", "Reload Time", "Block chance",
                                                          "Lasts", "Consumes", "Currently has", "Recovers", "Sockets",
                                                          "Limited to", "Charm Slots", "Area Level", "Number of Trials",
                                                          "Cost", "Level", "Cast Time", "Waystone Tier")):
                    it["outros"].append(s)
                    continue
                it["mods"].append({"texto": s, "tipo": tipo, "tier": tier_atual,
                                   "afixo": it["prefixos"] + it["sufixos"] if tipo_cab == "explicit" else 0,
                                   "lado": lado if tipo_cab == "explicit" else ""})
            else:
                it["outros"].append(s)
    it["mexido"] = bool(re.search(r"\{ (?:Crafted|Desecrated|Fractured) |\((?:crafted|desecrated|fractured)\)|^Fractured Item", texto, re.M))
    grupos = [m["afixo"] for m in it["mods"] if m["afixo"]]
    for m in it["mods"]:
        if grupos.count(m["afixo"]) > 1:
            m["duplo"] = True        # duas linhas do mesmo prefixo/sufixo
    it["texto_mods"] = " | ".join(m["texto"] for m in it["mods"])
    it["nao_ident"] = any(o.strip().lower() == "unidentified" for o in it["outros"])
    return it

# ------------------------------------------------------ regras ---

def eh_moeda(it):
    c = it["classe"].lower()
    return (it["raridade"] == "Currency" or "currency" in c or "socketable" in c or "omen" in c
            or "essence" in c or c in ("idols", "rune", "runes", "soul cores", "uncut gems")
            or it["nome"].lower().startswith("uncut ")
            # gema única (Lineage) se negocia no Currency Exchange: no trade de itens aparece "ninguém vendendo"
            or (it["raridade"] == "Gem" and it["nome"].lower() in MERCADO.precos)
            # convite, chave e fragmento (30/12: Kulemak's Invitation de 3,8 div saiu sem preço)
            or (it["raridade"] == "Normal" and not it.get("ilvl") and it["nome"].lower() in MERCADO.precos))


def nota_build(it):
    t = (it["texto_mods"] + " " + " ".join(it["outros"])).lower()
    achadas = [p for p in PERFIL["palavras_boas"] if p in t]
    return achadas


def pode_usar(it):
    if it["classe"] not in PERFIL["classes_usaveis"]:
        return False, "não é peça da tua build"
    if it["nivel_req"] > PERFIL["nivel"] + 2:
        return False, f"pede nível {it['nivel_req']}"
    falta = [f"{v} {k.upper()}" for k, v in it["req"].items() if v > PERFIL["atributos"].get(k, 0)]
    if falta:
        return False, "falta " + ", ".join(falta)
    return True, ""


# ------------------------------------------- estimativa sem busca ---
# 31/12 (ele): 'estimativa do que vale fazer a pesquisa, então não gastamos nossa cota à toa e avalio muito item'. Os pesos
# vêm de ferramentas/treinar_estimativa.py, que aprende com os itens já pesquisados. Rara que parece lixo não vai ao trade;
# copiar de novo pesquisa assim mesmo, e 1 em cada 10 vai de qualquer jeito, para conferir se a estimativa continua certa.
ARQ_ESTIMATIVA = os.path.join(DADOS, "estimativa.json")
ESTIMATIVA = ler_json(ARQ_ESTIMATIVA, {})


def da_para_estimar(it):
    return (it.get("raridade") == "Rare" and bool(it.get("mods")) and not it.get("nao_ident")
            and it.get("classe") in CATEGORIA and it.get("classe") not in ("Tablet", "Waystones"))


def tracos(it):
    """O item em números: as notas dos atributos, tier, nível, dano, defesa e o tipo de peça."""
    marcar_da_base(it)
    ms = [m for m in somar_iguais(it["mods"]) if m["tipo"] in ("explicit", "implicit", "fractured", "desecrated", "crafted")]
    n = sorted((nota_mod(m) for m in ms), reverse=True) + [0] * 6
    p, cat = it.get("prop") or {}, CATEGORIA.get(it["classe"], "")
    dps = (p.get("fis", 0) + p.get("ele", 0) + p.get("caos", 0)) * p.get("aps", 0)
    duas = cat in ("weapon.twosword", "weapon.twomace", "weapon.twoaxe", "weapon.warstaff", "weapon.bow", "weapon.crossbow")
    f = {"n1": n[0], "n2": n[1], "n3": n[2], "n4": n[3], "soma": sum(n), "n12": n[0] * n[1], "n123": n[0] * n[1] * n[2],
         "presta": sum(x >= 0.45 for x in n), "forte": sum(x >= 0.7 for x in n), "t1": sum(m.get("tier") == 1 for m in ms),
         "t2": sum((m.get("tier") or 9) <= 2 for m in ms), "ilvl": (it.get("ilvl") or 0) / 82,
         "alto": float((it.get("ilvl") or 0) >= 75), "nmod": len(ms) / 6, "corr": float(bool(it.get("corrompido"))),
         "nivel": float(any("to Level of" in m["texto"] for m in ms)), "req": (it.get("nivel_req") or 0) / 80,
         "dps": min(dps / (400 if duas else 250), 3)}
    # o que o comprador soma: resistência total, vida, velocidade (bota de 3 div com atributos médios saía como lixo)
    tot = dict.fromkeys(("res", "vida", "vel", "espirito", "crit", "fisico"), 0)
    for m in ms:
        v = [x for x in valores(m["texto"]) if x > 0]
        if not v or eh_local(m, cat):
            continue
        x = norm_mod(m["texto"])
        if re.search(r"^#% to all elemental resistances$", x):
            tot["res"] += 3 * v[0]
        elif re.search(r"^#% to (fire|cold|lightning|chaos)( and \w+)? resistances?$", x):
            tot["res"] += v[0] * (2 if " and " in x else 1)
        elif x == "# to maximum life":
            tot["vida"] += v[0]
        elif x == "#% increased movement speed":
            tot["vel"] += v[0]
        elif x == "# to spirit":
            tot["espirito"] += v[0]
        elif "critical" in x:
            tot["crit"] += v[0]
        elif re.search(r"^adds # to # physical damage", x) and len(v) == 2:
            tot["fisico"] += sum(v) / 2
    f.update(res=tot["res"] / 100, vida=tot["vida"] / 100, vel=tot["vel"] / 30, espirito=tot["espirito"] / 50,
             crit=min(tot["crit"] / 40, 3), fisico=tot["fisico"] / 15)
    f["vida_res"], f["vel_vida"], f["vel_res"] = f["vida"] * f["res"], f["vel"] * f["vida"], f["vel"] * f["res"]
    f["dps2"] = f["dps"] ** 2
    f["defe"] = min(max(p.get("ar", 0) / 800, p.get("ev", 0) / 800, p.get("es", 0) / 250), 3)
    for g in ("weapon", "jewel", "armour", "accessory"):
        f["g_" + g] = float(cat.split(".")[0] == g)
        f["soma_" + g] = f["g_" + g] * f["soma"]
    return f


def sempre_busca(f):
    """Combinação que o comprador procura e de que há poucos exemplos para aprender: vai ao trade seja qual for o chute."""
    return (f["vel"] >= 0.8 and (f["vida"] >= 0.6 or f["res"] >= 0.5)) or (f["vida"] >= 0.7 and f["res"] >= 0.6)


def chance_de_valer(it):
    """0 a 1: a chance de a rara valer 10 ex ou mais. None se não dá para estimar."""
    e = ESTIMATIVA
    if not e.get("pesos") or not da_para_estimar(it):
        return None
    f = tracos(it)
    if sempre_busca(f):
        return 1.0
    z = e["pesos"][0] + sum(b * (f[k] - m) / d for k, m, d, b in zip(e["nomes"], e["media"], e["desvio"], e["pesos"][1:]))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def chute_na_hora(it):
    """Enquanto o trade não responde: a faixa de preço pelos atributos, aprendida com o que já foi pesquisado."""
    w = ESTIMATIVA.get("pesos_preco")
    if not w or not da_para_estimar(it):
        return ""
    f = tracos(it)
    ex = math.exp(min(12, w[0] + sum(b * (f[k] - m) / d for k, m, d, b in
                                     zip(ESTIMATIVA["nomes"], ESTIMATIVA["media"], ESTIMATIVA["desvio"], w[1:]))))
    return ("PARECE CARO: guarda, ~100 ex ou mais\n" if ex >= 100 else "PARECE BOM: guarda, 10 ex ou mais\n" if ex >= 10
            else "PARECE BARATO: menos de 10 ex\n")


def espera_do_trade():
    """'confirmo em ~2 min', para ele não ficar parado olhando."""
    _, falta = LIM.sobra()
    return "confirmando no trade..." if falta < 5 else f"confirmo no trade em ~{max(1, math.ceil(falta / 60))} min; pode seguir jogando"


def renovar_estimativa():
    """Uma vez por dia reaprende com o que foi pesquisado (1 s, em segundo plano e sem janela)."""
    if time.time() - ESTIMATIVA.get("hora", 0) < 86400:
        return
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(PASTA, "ferramentas", "treinar_estimativa.py")],
                           capture_output=True, timeout=120, creationflags=0x08000000 | 0x40)
        ESTIMATIVA.update(ler_json(ARQ_ESTIMATIVA, {}))
        log("estimativa:", r.stdout.decode("utf-8", "replace").strip()[-300:] or r.stderr.decode("utf-8", "replace")[-200:])
    except Exception as e:
        log("estimativa:", e)


def sinais_valor(it):
    s = []
    for m in it["mods"]:
        t = m["texto"]
        mm = re.search(r"\+(\d+) to Level of all (.+?) Skills", t)
        if mm and int(mm.group(1)) >= 1:
            s.append(f"+{mm.group(1)} {mm.group(2)}")
        if "Spirit" in t and m["tipo"] == "explicit":
            s.append("spirit")
        if "Movement Speed" in t:
            v = valores(t)
            if v and v[0] >= 25:
                s.append(f"{int(v[0])}% de velocidade")
    t1 = num_afixos(it, lambda m: m.get("tier") == 1)
    if t1 >= 2:
        s.append(f"{t1} mods T1")
    if it["ilvl"] >= 80 and it["raridade"] in ("Normal", "Magic"):
        s.append(f"base ilvl {it['ilvl']}")
    return s


def classificar(item):
    it = item["lido"]
    lim = PERFIL.get("limite_venda_ex", 5)
    preco = item.get("preco") or {}
    ex = preco.get("ex")
    nome = it["nome"]
    if eh_moeda(it):
        total = (ex or 0)
        item["grupo"] = "moeda"
        if nome in PERFIL["moedas_de_craft"]:
            item["motivo"] = "moeda de craft: guarda"
        elif ex is not None and total >= lim:
            item["motivo"] = "vale vender ou trocar"
        elif ex is not None:
            item["motivo"] = "vale pouco"
        else:
            item["motivo"] = ""
        return
    if "Gem" in it["classe"]:
        t = (" ".join(it["outros"]) + it["texto_mods"]).lower()
        if any(k in t for k in ("poison", "chaos", "bow", "arrow", "projectile")):
            item["grupo"], item["motivo"] = "pra_ti", "gema que conversa com veneno/arco"
        else:
            item["grupo"], item["motivo"] = "lixo", "gema de outra build (vende ou guarda se for subir outro boneco)"
        return
    if it["classe"] in ("Relics",) or "Barya" in nome or "Trial" in it["classe"]:
        item["grupo"], item["motivo"] = "pra_ti", "da Trial of the Sekhemas (pontos de ascendência)"
        return
    usa, porque = pode_usar(it)
    boas = nota_build(it)
    sinais = sinais_valor(it)
    if preco.get("chute"):
        item["grupo"], item["motivo"] = "lixo", "pela estimativa vale pouco (sem pesquisar)"
        return
    if preco.get("base") and ex is not None:
        if ex >= lim:
            item["grupo"] = "vender"
            item["motivo"] = f"a BASE vale dinheiro (Orb of Chance pode virar única, ou é base de craft)"
        else:
            item["grupo"], item["motivo"] = "lixo", "base comum: vale pouco no trade"
        return
    if ex is not None and ex >= lim:
        item["grupo"] = "vender"
        item["motivo"] = "tem mercado" + (": " + ", ".join(sinais) if sinais else "")
        if usa and len(boas) >= 3:
            item["grupo"] = "pra_ti"
            item["motivo"] = "serve pra ti E vale dinheiro: " + ", ".join(boas[:5])
        return
    if usa and len(boas) >= 2:
        item["grupo"], item["motivo"] = "pra_ti", "serve na tua build: " + ", ".join(boas[:5])
        return
    if sinais and ex is None:
        item["grupo"], item["motivo"] = "vender", "pode valer: " + ", ".join(sinais)
        return
    if preco.get("estado") in (None, "fila") and it["raridade"] in ("Rare", "Unique", "Normal"):
        item["grupo"], item["motivo"] = "avaliando", "procurando preço no trade..."
        return
    item["grupo"] = "lixo"
    item["motivo"] = (porque + "; " if porque else "") + ("vale pouco no trade" if ex is not None else "sem sinal de valor")

# ------------------------------------------------------ estado ---

ITENS = ler_json(ARQ_ITENS, [])
TRAVA = threading.Lock()
FILA = deque()
FILA_EV = threading.Event()


def salvar():
    with TRAVA:
        gravar_json(ARQ_ITENS, ITENS)


def novo_item(texto, da_tela=False):
    """da_tela: o nome veio do balão lido na tela, fora da bolsa: não liga à casa da grade nem aprende o desenho dela."""
    it = ler_item(texto)
    if not it:
        return
    with TRAVA:
        for x in ITENS:
            if x["texto"] == texto:
                x["hora"] = time.time()
                x["lido"] = it          # relê com a versão atual (itens guardados antes de uma mudança)
                avisar(x, mover=True)
                velho = x
                break
        else:
            velho = None
    if velho:
        if not da_tela:
            ligar_casa(velho)
        try:
            velho["compara"] = comparar(it, texto)     # o equipado pode ter mudado desde a última vez
        except Exception as e:
            log("erro comparando:", e)
        p0 = velho.get("preco") or {}
        aberta = JANELINHA.get("aberta") == velho["id"] and time.time() - JANELINHA.get("desde", 0) > 1
        if aberta and pode_craft(it, p0) and velho.get("versao_preco") == VERSAO_PRECO:
            pedir_craft(velho)
            return
        if p0.get("chute"):
            if time.time() - velho.get("avaliado", 0) < 1.5:       # o mesmo toque lido duas vezes
                return
            velho["forcar"] = True          # ele copiou de novo: quer o preço de verdade
        sem_resposta = p0.get("chute") or p0.get("estado") in ("sem", "erro") and time.time() - velho.get("avaliado", 0) > 60
        logica_velha = velho.get("versao_preco") != VERSAO_PRECO or eh_waystone(it) and not p0.get("opcoes")    # avaliado antes de uma mudança na lógica
        if sem_resposta or logica_velha or time.time() - velho.get("avaliado", 0) > 1800:   # sem preço, ou com mais de 30 min
            velho["preco"] = None
            avaliar(velho)
        return
    with TRAVA:
        item ={"id": f"{int(time.time()*1000)}", "hora": time.time(), "texto": texto, "lido": it, "preco": None}
        ITENS.append(item)
    log("copiado:", it["raridade"], it["nome"], "/", it["base"])
    if not da_tela:
        ULTIMA_COPIA["t"] = time.time()
        ligar_casa(item)
    avisar(item, mover=True)
    avaliar(item)


VERSAO_PRECO = 21   # subir quando a lógica do preço mudar: item já visto é reavaliado no próximo Ctrl+Alt+C


def avaliar(item):
    it = item["lido"]
    marcar_da_base(it)
    item["avaliado"] = time.time()
    item["versao_preco"] = VERSAO_PRECO
    try:
        item["compara"] = comparar(it, item["texto"])
    except Exception as e:
        log("erro comparando:", e)
    if it["raridade"] == "Gem":
        MERCADO.atualizar()
    if eh_moeda(it):
        MERCADO.atualizar()
        p = MERCADO.preco(it["nome"])
        if p:
            pr = preco_real(p)
            un = pr["ex"]
            confia = "" if p["qtd"] >= 10 and not pr["pico"] else " (pouco negociado: desconfie)"
            lote = em_lote(un, it["pilha"])
            lote = f"vende em lote: {lote} (1 por vez não dá, o jogo só aceita divine inteiro)" if lote else ""
            hist = "\n".join(x for x in (pr["pico"], lote, pr["sugestao"], historico_moeda(p)) if x)
            item["preco"] = {"estado": "ok", "ex": round(un * it["pilha"], 3), "unidade": un,
                             "texto": f"{fmt_ex(un)} cada × {it['pilha']} = {fmt_ex(un * it['pilha'])}{confia}",
                             "n": p["qtd"], "moeda": p.get("id"), "pilha": it["pilha"], "confia": not confia,
                             "hist": hist, "fonte": pr["fonte"]}
            icone(p.get("id"))
            if p.get("id") and time.time() - ULTIMA_COPIA.get("t", 0) < 3:
                if modo_tecla():
                    casa = casa_do_mouse()      # a foto da casa sai no próximo Ctrl+Alt+I (uma leitura por tecla)
                    if casa:
                        PENDENTES[casa] = p["id"]
                else:
                    threading.Thread(target=aprender_molde, args=(p["id"],), daemon=True).start()
            item["cor"] = cor_do_item(item)
        else:   # o poe2scout não lista (ídolo raro, runa nova...): pergunta ao trade pelo nome exato
            item["preco"] = {"estado": "fila", "texto": "o poe2scout não lista esse; perguntando ao trade..."}
            item["pelo_trade"] = True
            FILA.append(item["id"])
            FILA_EV.set()
        classificar(item)
        avisar(item)
        salvar()
        return
    # só gasta busca no trade com o que pode valer: única, ou rara/mágica com atributo procurado ou de tier alto
    fortes = sum(1 for m in marcar_mods(it) if "$" in m["marcas"] or any(x.startswith("★") for x in m["marcas"]))
    precisa = it["raridade"] == "Unique" or (it["raridade"] == "Rare" and len(it["mods"]) >= 1) \
        or (it["raridade"] == "Magic" and (fortes >= 2 or len(it["mods"]) >= 2 or "Jewel" in it["classe"])) \
        or (it["raridade"] == "Normal" and it["classe"] in CATEGORIA) \
        or (it["raridade"] in ("Magic", "Rare") and mod_raio(it) is not None)
    if it["raridade"] in ("Rare", "Magic") and not precisa and it["mods"]:
        item["preco"] = {"estado": "sem", "texto": "nenhum atributo procurado: nem busquei no trade"}
    mapa = BASES.get(it["base"]) if it["raridade"] == "Normal" else None
    if precisa and mapa and it["ilvl"] < 75 and time.time() - mapa.get("quando", 0) < 86400:
        # base já consultada pelo mapa (o item level só importa para craft, de 75 para cima)
        item["preco"] = {"estado": "ok", "ex": mapa["ex"], "n": mapa["n"], "base": True,
                         "texto": f"mapa das bases: {mapa['n']} à venda na compra imediata; o mais barato"}
        precisa = False
    if eh_gema(it) or eh_waystone(it):
        precisa = True
    if it.get("nao_ident") and (it["raridade"] == "Unique" or it["classe"] in CATEGORIA):
        precisa = True          # não identificado: única pela média das únicas da base; mágica/rara pela base
    chance = chance_de_valer(it) if precisa and it["raridade"] == "Rare" else None
    item["chance"] = round(chance, 3) if chance is not None else None
    # com poucas buscas sobrando, só as mais promissoras vão ao trade (as outras ficam com a estimativa; copiar de novo força)
    livres = LIM.sobra()[0] if chance is not None else 99
    corte = max(ESTIMATIVA.get("corte", 0), 0.5 if livres <= 2 else 0.3 if livres <= 5 else 0)
    if chance is not None and chance < corte and not item.pop("forcar", False):
        if chance >= ESTIMATIVA["corte"]:
            precisa = False
            item["preco"] = {"estado": "sem", "chute": True,
                             "texto": chute_na_hora(it) + "Chance baixa de valer: guardei a busca\ncopia de novo se quiser pesquisar"}
            log("estimativa: guardei a busca", it["nome"], round(chance, 3), "| sobram", livres)
        elif livres < 8 or random.random() >= 0.1:
            precisa = False
            item["preco"] = {"estado": "sem", "chute": True,
                             "texto": "ESTIMATIVA: LIXO (abaixo de 10 ex). Não gastei busca\ncopia de novo se quiser pesquisar"}
            log("estimativa: lixo", it["nome"], round(chance, 3))
        else:
            item["controle"] = True
    if precisa:
        txt = "na fila do trade..."
        if time.time() < LIM.bloqueio:
            ate = time.strftime("%H:%M", time.localtime(LIM.bloqueio))
            txt = estimativa_unica(it) + f"o trade pediu pausa até {ate}: o preço chega sozinho depois"
        elif LIM.sobra()[1] >= 5:
            txt = estimativa_unica(it) + espera_do_trade()
        item["preco"] = {"estado": "fila", "texto": txt}
        if chance is not None and not item.get("controle"):
            item["preco"]["texto"] = (chute_na_hora(it) or "ESTIMATIVA: vale conferir\n") + txt
        # o último que ele copiou passa na frente; a de controle e a sem atributo procurado esperam a vez no fim
        if item.get("controle") or it["raridade"] in ("Rare", "Magic") and not fortes:
            FILA.append(item["id"])
        else:
            FILA.appendleft(item["id"])
        FILA_EV.set()
    classificar(item)
    avisar(item)
    salvar()


# ------------------------------------------------- vale trocar? ---
# Ctrl+Alt+E marca o último item copiado como 'o que estou usando' (dados/equipado.json, por encaixe). Daí todo item
# copiado do mesmo encaixe ganha a conta: o que ganha, o que perde e se vale trocar, com os pesos da build
# (perfil 'comparacao.pesos'; o padrão é para ataque com crítico e evasão). O nível vem do Client.txt do jogo.
ARQ_EQUIPADO = os.path.join(DADOS, "equipado.json")
EQUIPADO = ler_json(ARQ_EQUIPADO, {})
def _achar_client_txt():
    """O log do jogo (dá o nível). Perfil 'client_txt' manda; senão procura nas pastas comuns da Steam e do launcher."""
    if PERFIL.get("client_txt"):
        return PERFIL["client_txt"]
    cands = []
    for letra in "CDEFGH":
        for base in (r"\Program Files (x86)\Steam", r"\Program Files\Steam", r"\SteamLibrary", r"\Steam"):
            cands.append(letra + ":" + base + r"\steamapps\common\Path of Exile 2\logs\Client.txt")
        cands.append(letra + r":\Program Files (x86)\Grinding Gear Games\Path of Exile 2\logs\Client.txt")
        cands.append(letra + r":\Grinding Gear Games\Path of Exile 2\logs\Client.txt")
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


CLIENT_TXT = _achar_client_txt()

UMA_MAO = ("Daggers", "Claws", "One Hand Swords", "One Hand Maces", "One Hand Axes", "Wands", "Sceptres",
           "Spears", "Flails")
DUAS_MAOS = ("Bows", "Crossbows", "Two Hand Swords", "Two Hand Maces", "Two Hand Axes", "Quarterstaves",
             "Staves", "Warstaves")
ENCAIXE = {"Body Armours": "peito", "Helmets": "elmo", "Gloves": "luvas", "Boots": "botas", "Belts": "cinto",
           "Amulets": "amuleto", "Rings": "anel", "Quivers": "aljava", "Shields": "escudo", "Foci": "escudo",
           "Bucklers": "escudo"}
ENCAIXE.update({c: "arma" for c in UMA_MAO + DUAS_MAOS})
DOIS_ENCAIXES = ("anel", "arma")       # dois anéis; duas armas de uma mão (adagas duplas)

PESOS_PADRAO = {"dps": 1.5, "vida": 1.0, "es": 0.8, "evasao": 0.08, "armadura": 0.05, "res": 1.6, "res_caos": 1.2,
                "dex": 0.8, "str": 0.3, "int": 0.5, "vel_mov": 4.0, "vel_ataque": 5.0, "crit": 1.2,
                "dano_crit": 1.2, "nivel_skill": 40.0, "spirit": 1.0, "mana": 0.2, "precisao": 0.05,
                "dano_ataque": 4.0, "regen": 2.0}
ROT_CMP = {"dps": "DPS da arma", "vida": "vida", "es": "escudo de energia", "evasao": "evasão", "armadura": "armadura",
          "res_fogo": "res. fogo", "res_frio": "res. frio", "res_raio": "res. raio", "res_caos": "res. caos",
          "dex": "destreza", "str": "força", "int": "inteligência", "vel_mov": "% velocidade",
          "vel_ataque": "% vel. de ataque", "crit": "% chance de crítico", "dano_crit": "% dano crítico",
          "nivel_skill": "nível de habilidade", "spirit": "spirit", "mana": "mana", "precisao": "precisão",
          "dano_ataque": "dano nos ataques", "regen": "vida/s"}


def nivel_do_jogo():
    """Nível do personagem pelo log do jogo (a última linha 'is now level')."""
    try:
        with open(CLIENT_TXT, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 3_000_000))
            t = f.read().decode("utf-8", "ignore")
        m = re.findall(r": (\S+) \(([^)]+)\) is now level (\d+)", t)
        if m:
            return {"nome": m[-1][0], "classe": m[-1][1], "nivel": int(m[-1][2])}
    except OSError:
        pass
    return None


def stats_do_item(it):
    """Os números que importam numa troca, somados das propriedades e dos atributos (fora os locais)."""
    s = {}
    p = it.get("prop", {})
    cat = "weapon." if it["classe"] in UMA_MAO + DUAS_MAOS else ("armour." if it["classe"] in (
        "Body Armours", "Helmets", "Gloves", "Boots", "Shields", "Foci", "Bucklers") else "")

    def soma(k, v):
        s[k] = s.get(k, 0) + v
    if cat == "weapon." and p.get("aps"):
        soma("dps", (p.get("fis", 0) + p.get("ele", 0) + p.get("caos", 0)) * p["aps"])
    if cat == "armour.":
        soma("evasao", p.get("ev", 0)); soma("armadura", p.get("ar", 0)); soma("es", p.get("es", 0))
    for m in it["mods"]:
        if cat and eh_local(m, cat):
            continue
        t = re.sub(r"\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)", "", m["texto"])   # '6(4-6)' -> '6'
        n = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", t)]
        if not n:
            continue
        v = n[0]
        tl = t.lower()
        if "to maximum life" in tl:
            soma("vida", v)
        elif "to maximum energy shield" in tl and cat != "armour.":
            soma("es", v)
        elif "life regeneration per second" in tl:
            soma("regen", v)
        elif "to maximum mana" in tl:
            soma("mana", v)
        elif "to evasion rating" in tl and cat != "armour.":
            soma("evasao", v)
        elif "to armour" in tl and cat != "armour.":
            soma("armadura", v)
        elif "resistance" in tl and "to all elemental" in tl:
            for e in ("fogo", "frio", "raio"):
                soma("res_" + e, v)
        elif "resistance" in tl:
            for en, e in (("fire", "fogo"), ("cold", "frio"), ("lightning", "raio"), ("chaos", "caos")):
                if en in tl:
                    soma("res_" + e, v)
        elif "to all attributes" in tl:
            for k in ("str", "dex", "int"):
                soma(k, v)
        elif re.search(r"to (strength|dexterity|intelligence)", tl):
            for en, k in (("strength", "str"), ("dexterity", "dex"), ("intelligence", "int")):
                if en in tl:
                    soma(k, v)
        elif "increased movement speed" in tl:
            soma("vel_mov", v)
        elif "reduced movement speed" in tl:      # Bronzebeard: -10%
            soma("vel_mov", -v)
        elif "increased attack speed" in tl:
            soma("vel_ataque", v)
        elif "critical damage bonus" in tl:
            soma("dano_crit", v)
        elif "critical hit chance" in tl and "increased" in tl:
            soma("crit", v)
        elif re.search(r"to level of all .*skills", tl):
            soma("nivel_skill", v)
        elif "to spirit" in tl:
            soma("spirit", v)
        elif "to accuracy rating" in tl:
            soma("precisao", v)
        elif tl.startswith("adds") and "damage to attacks" in tl and len(n) >= 2:
            soma("dano_ataque", (n[0] + n[1]) / 2)
    return s


# Pesos por classe (o log do jogo diz a ascendência: 'DemonClear (Assassin)'). Quem usar o programa com outra
# classe ganha a conta certa sem mexer em nada; o perfil 'comparacao.pesos' ainda manda por cima.
_ATAQUE_DEX = {}                                                         # = PESOS_PADRAO (ataque, crítico, evasão)
_MAGIA = {"dps": 0.1, "dano_ataque": 0.3, "vel_ataque": 0.5, "precisao": 0, "es": 1.2, "int": 1.0, "dex": 0.2,
          "str": 0.2, "evasao": 0.03, "nivel_skill": 60, "mana": 0.5, "crit": 0.6, "dano_crit": 0.6}
_FORCA = {"armadura": 0.12, "evasao": 0.03, "es": 0.3, "str": 1.0, "dex": 0.3, "int": 0.2, "vida": 1.3}
_MONGE = {"evasao": 0.08, "es": 1.0, "dex": 0.8, "int": 0.8}
PESOS_CLASSE = {c: _ATAQUE_DEX for c in ("Ranger", "Deadeye", "Pathfinder", "Assassin", "Shadow", "Trickster",
                                          "Saboteur", "Huntress", "Amazon", "Ritualist", "Mercenary", "Witchhunter",
                                          "Gemling Legionnaire", "Tactician")}
PESOS_CLASSE.update({c: _MAGIA for c in ("Sorceress", "Stormweaver", "Chronomancer", "Witch", "Infernalist",
                                         "Blood Mage", "Lich", "Abyssal Lich", "Disciple of Varashta", "Druid",
                                         "Oracle", "Shaman")})
PESOS_CLASSE.update({c: _FORCA for c in ("Warrior", "Titan", "Warbringer", "Smith of Kitava")})
# Duelista (força + destreza, espada grande, dano físico, armadura): ataque como o padrão, mas defesa de armadura.
_DUELISTA = {"armadura": 0.12, "evasao": 0.04, "es": 0.3, "str": 0.8, "dex": 0.6, "int": 0.2, "vida": 1.3,
             "crit": 0.6, "dano_crit": 0.6}
PESOS_CLASSE.update({c: _DUELISTA for c in ("Duelist", "Master at Arms")})
PESOS_CLASSE.update({c: _MONGE for c in ("Monk", "Invoker", "Acolyte of Chayula")})
RES_TETO = 75
RES_ELEM = ("res_fogo", "res_frio", "res_raio")


def pesos_atuais():
    jogo = nivel_do_jogo() or {}
    return dict(PESOS_PADRAO, **PESOS_CLASSE.get(jogo.get("classe", ""), {}),
                **(PERFIL.get("comparacao") or {}).get("pesos", {}))


def totais_equipados(sem=None):
    """Soma do que está guardado como equipado (sem = um item a tirar da conta)."""
    tot = {}
    for vs in EQUIPADO.values():
        for x in (vs if isinstance(vs, list) else [vs]):
            if sem is not None and x["texto"] == sem["texto"]:
                continue
            for k, v in stats_do_item(x["lido"]).items():
                tot[k] = tot.get(k, 0) + v
    return tot


def res_base():
    """O que NÃO vem do equipamento: árvore, penalidade dos atos. O perfil 'comparacao.res_base' acerta
    (ex.: {"res_fogo": -10}); sem isso conta só o equipamento."""
    c = PERFIL.get("comparacao") or {}
    jogo = nivel_do_jogo() or {}
    por = c.get("res_base_personagem") or {}
    if por:   # cada personagem tem a sua (a penalidade muda com o ato; a árvore muda com a build)
        return por.get(jogo.get("nome", ""), {})
    return c.get("res_base", {})


def res_efetiva(tot):
    b = res_base()
    teto = (PERFIL.get("comparacao") or {}).get("res_teto", RES_TETO)
    return {k: min(tot.get(k, 0) + b.get(k, 0), teto) for k in RES_ELEM}


def pontos(s):
    pesos = pesos_atuais()
    tot = 0.0
    for k, v in s.items():
        tot += v * pesos.get("res" if k in ("res_fogo", "res_frio", "res_raio") else k, 0)
    return tot


def guardados(enc):
    g = EQUIPADO.get(enc) or []
    return g if isinstance(g, list) else [g]


def comparar(it, texto=None, alvo=None):
    """Texto curto: vale trocar o que estou usando por esse? None quando não é peça de equipamento."""
    enc = ENCAIXE.get(it["classe"])
    if not enc:
        return None
    meus = guardados(enc)
    if enc == "arma":   # arco não se compara com adaga
        duas = it["classe"] in DUAS_MAOS
        meus = [x for x in meus if (x["lido"]["classe"] in DUAS_MAOS) == duas]
    if not meus:
        t = (f"Pra comparar: passa o mouse no {enc} que tu está vestindo e aperta Ctrl+Alt+E. "
             "Depois Ctrl+Alt+C no item novo.")
        return {"veredito": "?", "texto": t, "titulo": "TROCA? (ainda não sei o teu " + enc + ")", "frase": t}
    if any(x["texto"] == texto for x in meus):
        return {"veredito": "=", "texto": f"é o teu {enc} equipado", "titulo": "É O TEU " + enc.upper() + " EQUIPADO",
                "frase": "Copia outro " + enc + " com Ctrl+Alt+C que eu comparo com esse."}
    if alvo is None and len(meus) > 1:
        # anel/adaga: compara com CADA um e diz no lugar de qual vale trocar
        rs = [(m, comparar(it, texto, alvo=m)) for m in meus]
        rs.sort(key=lambda r: -r[1].get("rel", 0))
        (m1, r1), outros = rs[0], rs[1:]
        nome1 = m1["lido"]["nome"]
        tit = {"sim": "TROCA? SIM", "talvez": "TROCA? TANTO FAZ", "nao": "TROCA? NÃO",
               "depois": "TROCA? SIM, MAS DEPOIS"}[r1["veredito"]]
        if r1["veredito"] in ("sim", "depois", "talvez"):
            tit += f"  (no lugar do {nome1})"
        else:
            tit += "  (pior que os teus dois)"
        frase = f"Contra o {nome1}: " + r1["frase"]
        for m, r in outros:
            frase += f"\nContra o {m['lido']['nome']}: " + {"sim": "também vale", "talvez": "parecido",
                     "nao": "não vale", "depois": "vale, mas depois"}[r["veredito"]]
        texto_ = "\n\n".join(f"[{m['lido']['nome']}]\n" + r["texto"] for m, r in rs)
        return {"veredito": r1["veredito"], "texto": texto_, "titulo": tit, "frase": frase, "rel": r1.get("rel", 0)}
    pior = alvo if alvo is not None else meus[0]
    sn, sv = stats_do_item(it), stats_do_item(pior["lido"])
    pn, pv = pontos(sn), pontos(sv)
    # resistência acima do teto não vale nada; abaixo dele vale mais (o furo mata)
    resto = totais_equipados(sem=pior)
    antes_r = res_efetiva({k: resto.get(k, 0) + sv.get(k, 0) for k in RES_ELEM})
    depois_r = res_efetiva({k: resto.get(k, 0) + sn.get(k, 0) for k in RES_ELEM})
    pr = pesos_atuais().get("res", 1.6)
    for k in RES_ELEM:
        bruto = sn.get(k, 0) - sv.get(k, 0)
        efet = depois_r[k] - antes_r[k]
        pn += (efet - bruto) * pr + min(efet, 0) * pr        # furo abaixo do teto pesa o dobro
        # resistência NEGATIVA é o que mata: o pedaço abaixo de 0 que o item tapa (ou abre) vale o dobro
        pn += (min(depois_r[k], 0) - min(antes_r[k], 0)) * pr
    dif = {k: sn.get(k, 0) - sv.get(k, 0) for k in set(sn) | set(sv)}
    dif = {k: v for k, v in dif.items() if abs(v) >= (1 if k not in ("evasao", "armadura", "dps") else 5)}
    ganha = sorted((k for k in dif if dif[k] > 0), key=lambda k: -abs(dif[k]) * PESOS_PADRAO.get(k, 1.6))
    perde = sorted((k for k in dif if dif[k] < 0), key=lambda k: -abs(dif[k]) * PESOS_PADRAO.get(k, 1.6))

    def fmt(k):
        v = dif[k]
        pct = "%" if k.startswith("res_") else ""
        return f"{'+' if v > 0 else '-'}{num(abs(v))}{pct} {ROT_CMP.get(k, k)}"
    base = max(pv, 30.0)
    rel = (pn - pv) / base
    if rel >= 0.10:
        ver, cab = "sim", "✔ VALE TROCAR"
    elif rel > -0.05:
        ver, cab = "talvez", "≈ PARECIDO"
    else:
        ver, cab = "nao", "✘ NÃO TROCA"
    linhas = [f"{cab} (contra o teu {enc}{' mais fraco' if len(meus) > 1 else ''}: {pior['lido']['nome']})"]
    if ganha:
        linhas.append("ganha: " + ", ".join(fmt(k) for k in ganha[:5]))
    if perde:
        linhas.append("perde: " + ", ".join(fmt(k) for k in perde[:5]))
    mud = [f"{ROT_CMP[k].replace('res. ', '')} {num(antes_r[k])}→{num(depois_r[k])}" for k in RES_ELEM
           if antes_r[k] != depois_r[k]]
    if mud:
        linhas.append("resistências (teto 75): " + ", ".join(mud))
    res_perdida = -sum(depois_r[k] - antes_r[k] for k in RES_ELEM if depois_r[k] < antes_r[k])
    if ver != "nao" and res_perdida >= 10:
        linhas.append(f"cuidado: tua resistência cai {num(res_perdida)}% abaixo do teto; compensa em outra peça")
    # perder atributo pode deixar OUTRA peça sem requisito (ex.: luva sem int e o elmo pede int)
    for k, nome_req in (("str", "Str"), ("dex", "Dex"), ("int", "Int")):
        if dif.get(k, 0) < 0:
            precisam = []
            for e2, vs in EQUIPADO.items():
                for x in (vs if isinstance(vs, list) else [vs]):
                    if x is pior or x["texto"] == pior["texto"]:
                        continue
                    r = x["lido"].get("req", {}).get(k, 0)
                    if r:
                        precisam.append(f"{x['lido']['nome']} pede {r}")
            if precisam:
                linhas.append(f"cuidado: perde {num(-dif[k])} {ROT_CMP.get(k, k)} e "
                              + ", ".join(precisam[:3]) + "; confere se ainda dá pra usar")
    # a FUNÇÃO da peça (única): o que ela faz na build além dos números, e como suprir se trocar
    papel = PERFIL.get("comparacao", {}).get("papeis", {}).get(pior["lido"]["nome"])
    if papel and papel.get("chave", "").lower() not in (texto or "").lower():
        linhas.append(f"cuidado: perde a função do {pior['lido']['nome']}: {papel['faz']}. "
                      f"Pra suprir: {papel['suprir']}")
        if ver == "sim":
            ver = "talvez"
            linhas[0] = linhas[0].replace("✔ VALE TROCAR", "≈ NÚMEROS MELHORES, MAS PERDE A FUNÇÃO")
    jogo = nivel_do_jogo()
    if jogo and it.get("nivel_req", 0) > jogo["nivel"]:
        linhas.append(f"ainda não dá: pede nível {it['nivel_req']} (o {jogo['nome']} está no {jogo['nivel']})")
        if ver == "sim":
            ver = "depois"
    def lista(ks):
        xs = [fmt(k).lstrip("+-") for k in ks[:3]]
        return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " e " + xs[-1]
    frase = []
    if ganha:
        frase.append("ganha " + lista(ganha))
    if perde:
        frase.append((", mas " if ganha else "") + "perde " + lista(perde))
    extra_ = [l for l in linhas[1:] if l.startswith(("cuidado", "ainda", "resistências"))]
    titulo = {"sim": "TROCA? SIM", "talvez": "TROCA? TANTO FAZ", "nao": "TROCA? NÃO",
              "depois": "TROCA? SIM, MAS DEPOIS"}[ver]
    return {"veredito": ver, "rel": rel, "texto": "\n".join(linhas), "titulo": titulo + f"  (contra o teu {pior['lido']['nome']})",
            "frase": ("Tu " + "".join(frase).replace(" , mas", ", mas") + "." if frase else "Igualzinho ao teu.") + "".join("\n" + l for l in extra_)}


# Painel de equipamento (inventário aberto, tela 1920x1080 dele): a parte de cima do painel da direita, acima da
# grade. Copiar um item ali = é o que ele está usando (guarda sozinho, sem Ctrl+Alt+E). Lado: anel e arma têm 2.
EQUIP_AREA = (1270, 95, 1905, 582)
EQUIP_MEIO_X = 1587


def mouse_xy():
    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def no_painel_equip(x, y):
    x0, y0, x1, y1 = EQUIP_AREA
    return x0 <= x <= x1 and y0 <= y <= y1


def letreiro_inventario():
    """O letreiro do alto do painel: 'Inventory' ou 'Inventário' (o OCR pode errar o acento)."""
    return "INVENT" in " ".join(o["t"] for o in ocr_regiao(1440, 40, 300, 60)).upper()


def inventario_aberto():
    try:
        return letreiro_inventario()
    except Exception as e:
        log("checar inventário falhou:", e)
        return False


def guardar_equipado(item, lado=None, auto=False):
    """Guarda o item como o equipado do encaixe dele. lado 0/1 = esquerda/direita do painel (anel, arma)."""
    it = item["lido"]
    enc = ENCAIXE.get(it["classe"])
    if not enc:
        if not auto:
            item["compara"] = {"veredito": "?", "texto": "isso não é peça de equipamento (não guardei)"}
            avisar(item, mover=True)
        return
    antes = [x for x in guardados(enc)]
    if any(x["texto"] == item["texto"] for x in antes) and auto:
        return                                          # já era esse: nada muda
    novo = {"texto": item["texto"], "lido": it, "hora": time.time(), "lado": lado}
    if enc in DOIS_ENCAIXES and it["classe"] not in DUAS_MAOS:
        lista = [x for x in antes if x["texto"] != item["texto"] and x["lido"]["classe"] not in DUAS_MAOS]
        # o mesmo item mudado (corrompido, com runa nova, reforjado): troca ele, não o outro anel
        lista = [x for x in lista if (x["lido"]["nome"], x["lido"]["base"]) != (it["nome"], it["base"])]
        while len(lista) >= 2:
            lista.remove(min(lista, key=lambda x: x["hora"]))   # o mais antigo sai (marca os dois que tu usa, um depois do outro)
        lista.append(novo)
    else:
        lista = [novo]
    EQUIPADO[enc] = lista
    gravar_json(ARQ_EQUIPADO, EQUIPADO)
    lado_txt = {0: " da esquerda", 1: " da direita"}.get(lado, "") if enc in DOIS_ENCAIXES else ""
    t = f"guardei como o teu {enc}{lado_txt} equipado"
    if enc in DOIS_ENCAIXES and it["classe"] not in DUAS_MAOS:
        t = "teus " + {"anel": "anéis", "arma": "armas"}.get(enc, enc) + " guardados: " + " e ".join(x["lido"]["nome"] for x in lista)
    item["compara"] = {"veredito": "=", "texto": t, "titulo": "✔ " + t.upper(),
                       "frase": "Agora copia outro " + enc + " com Ctrl+Alt+C e eu digo se vale trocar.\n"
                                + resumo_res()}
    log("equipado:", enc, lado_txt.strip(), it["nome"], "(sozinho, painel)" if auto else "(Ctrl+Alt+E)")
    avisar(item, mover=True)


def resumo_res():
    tot = totais_equipados()
    b = res_base()
    partes = []
    for k in RES_ELEM + ("res_caos",):
        v = tot.get(k, 0) + b.get(k, 0)
        falta = RES_TETO - v
        nome = ROT_CMP[k].replace("res. ", "")
        partes.append(f"{nome} {num(v)}" + (f" (falta {num(falta)})" if falta > 0 and k != "res_caos" else ""))
    return "Tuas resistências (equipamento + penalidade dos atos): " + ", ".join(partes)


def item_por_texto(texto):
    with TRAVA:
        return next((x for x in ITENS if x["texto"] == texto), None)


def depois_de_copiar(texto, x, y):
    """Item copiado com o mouse no painel de equipamento e o inventário aberto = o equipado: guarda sozinho."""
    if not no_painel_equip(x, y):
        return
    it = ler_item(texto)
    if not it or not ENCAIXE.get(it["classe"]):
        return
    if not inventario_aberto():
        return
    item = item_por_texto(texto)
    if item:
        guardar_equipado(item, 0 if x < EQUIP_MEIO_X else 1, auto=True)


def marcar_equipado():
    """Ctrl+Alt+E: copia o item que está EMBAIXO DO MOUSE agora (manda o Ctrl+Alt+C ao jogo) e guarda como o
    equipado. Só usa o último copiado se o jogo não responder."""
    x, y = mouse_xy()
    seq = user32.GetClipboardSequenceNumber()
    VK_CONTROL, VK_MENU, VK_C, UP = 0x11, 0x12, 0x43, 0x0002
    for vk, fl in ((VK_CONTROL, 0), (VK_MENU, 0), (VK_C, 0), (VK_C, UP), (VK_MENU, UP), (VK_CONTROL, UP)):
        user32.keybd_event(vk, 0, fl, 0)
        time.sleep(0.02)
    texto = None
    for _ in range(30):
        time.sleep(0.05)
        if user32.GetClipboardSequenceNumber() != seq:
            time.sleep(0.05)
            t = ler_area()
            if t and ("Item Class:" in t[:120] or "Rarity:" in t[:120]):
                texto = t
            break
    item = None
    if texto:
        novo_item(texto)                 # o vigia da área também vai ver; novo_item não duplica
        item = item_por_texto(texto)
    if not item:
        with TRAVA:
            recentes = [i for i in ITENS if time.time() - i.get("hora", 0) < 300]
            item = max(recentes, key=lambda i: i["hora"]) if recentes else None
        if not item:
            log("Ctrl+Alt+E: nenhum item embaixo do mouse nem copiado nos últimos 5 min")
            return
    guardar_equipado(item, None)


def estimativa_unica(it):
    """Enquanto o trade não responde: o preço médio da única no poe.ninja (não gasta a cota)."""
    if it["raridade"] != "Unique":
        return ""
    x = next((u for u in UNICOS["itens"] if u["nome"] == it["nome"]), None)
    return f"ENQUANTO ISSO: a média dela no poe.ninja é {fmt_curto(x['ex'])} (não conta a rolagem da tua)\n" if x else ""


PRINCIPAL = False         # só o programa aberto grava os itens; um script que importa este arquivo não mexe na lista


def avisar_pausa():
    """O trade pediu pausa: os itens que esperam na fila passam a dizer até quando."""
    if not PRINCIPAL:
        return
    try:
        ate = time.strftime("%H:%M", time.localtime(LIM.bloqueio))
        for x in ITENS:
            p = x.get("preco") or {}
            if p.get("estado") == "fila":
                p["texto"] = chute_na_hora(x["lido"]) + estimativa_unica(x["lido"]) + (f"o trade pediu pausa até {ate} (muitas consultas seguidas): "
                              "o preço chega sozinho depois")
                if x["id"] == ULTIMO.get("id"):
                    ULTIMO["mudou"] = time.time()
        salvar()
    except Exception as e:
        log("aviso de pausa falhou:", e)


def trabalhador():
    while True:
        FILA_EV.wait()
        while FILA:
            iid = FILA.popleft()
            with TRAVA:
                item = next((x for x in ITENS if x["id"] == iid), None)
            if not item:
                continue
            if item.pop("quer_craft", False) and item.get("preco"):
                try:
                    item["preco"]["craft_raro"] = craft_raro(item["lido"], item["preco"])
                    log("craft:", item["lido"]["nome"], item["preco"]["craft_raro"])
                except Exception as e:
                    item["preco"]["craft_raro"] = {"titulo": "", "frase": "não consegui calcular", "bom": False, "falhou": True}
                    log("erro no craft", e)
                avisar(item)
                salvar()
                continue
            if time.time() < LIM.bloqueio:
                ate = time.strftime("%H:%M", time.localtime(LIM.bloqueio))
                with TRAVA:
                    em_fila = [x for x in ITENS if x["id"] in FILA or x["id"] == iid]
                for x in em_fila:
                    x["preco"] = {"estado": "fila", "texto": chute_na_hora(x["lido"]) + estimativa_unica(x["lido"]) + f"o trade pediu pausa até {ate} (a cota é dividida "
                                  "com o Exiled Exchange e o PoE Overlay); o preço chega sozinho depois"}
                    avisar(x)
            try:
                MERCADO.atualizar()
                it = ler_item(item.get("texto", "")) or item["lido"]
                item["lido"] = it
                item["preco"] = (preco_pelo_nome(it) if item.get("pelo_trade")
                                 else preco_gema(it) if eh_gema(it)
                                 else renda_waystone(it) if eh_waystone(it)
                                 else preco_unica_nao_ident(it) if it.get("nao_ident") and it["raridade"] == "Unique"
                                 else preco_base(it) if it.get("nao_ident")
                                 else preco_unica(it) if it["raridade"] == "Unique"
                                 else preco_base(it) if it["raridade"] == "Normal"
                                 else preco_joia_raio(it) if mod_raio(it) else preco_rara(it))
                item["cor"] = cor_do_item(item)
                esp = espacos(it)
                if esp and item["preco"].get("estado") in ("ok", "sem"):
                    item["preco"]["curva"] = " · ".join(x for x in (item["preco"].get("curva"), esp) if x)
            except Exception as e:
                item["preco"] = {"estado": "erro", "texto": f"erro: {e}"}
                log("erro avaliando", e)
            if item.get("chance") is not None and item["preco"].get("estado") == "ok":
                log(f"estimativa conferida: {it['nome']} chance {item['chance']} -> {item['preco'].get('ex')} ex"
                    + (" (controle)" if item.pop("controle", False) else ""))
            classificar(item)
            avisar(item)
            salvar()
            if (item.get("preco") or {}).get("estado") == "fila":
                FILA.append(iid)        # o site barrou: volta para a fila e tenta quando a pausa acabar
                time.sleep(5)
        FILA_EV.clear()

# ------------------------------------------ área de transferência ---

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.GetClipboardData.restype = ctypes.c_void_p
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]


def ler_area():
    for _ in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        h = user32.GetClipboardData(13)   # CF_UNICODETEXT
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            t = ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
        if traducao_pt.eh_pt(t):          # jogo em português: vira o texto em inglês que o resto entende
            try:
                t = traducao_pt.traduzir(t)
            except Exception as e:
                log("erro traduzindo do português", e)
        return t
    finally:
        user32.CloseClipboard()


def vigia_area():
    ultimo = user32.GetClipboardSequenceNumber()
    while True:
        time.sleep(0.25)
        n = user32.GetClipboardSequenceNumber()
        if n == ultimo:
            continue
        ultimo = n
        mx, my = mouse_xy()
        t = ler_area()
        if t and ("Item Class:" in t[:120] or "Rarity:" in t[:120]):
            try:
                novo_item(t)
            except Exception as e:
                log("erro lendo item", e)
            if PERFIL.get("equip_automatico", False) and no_painel_equip(mx, my):
                threading.Thread(target=depois_de_copiar, args=(t, mx, my), daemon=True).start()

# ------------------------------------- escolhas lidas da tela (OCR) ---
# Janelas que não são item (Runeshape Combinations, recompensas): Ctrl+Alt+P tira uma foto da faixa da tela em
# volta do mouse, o OCR do Windows lê os nomes (ocr_tela.ps1) e cada opção ganha o preço do poe2scout.
import difflib
import subprocess

OCR_PS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_tela.ps1")
_QTD = re.compile(r"^\s*([0-9lIi|]{1,2}|[tT])\s*[xX×]\s+(.+)$")
# trocas que o OCR faz quando a letra do jogo sai borrada (31/12: 'tx Creater Orb', 'Uncut Skill Cem')
_TROCAS_OCR = [(re.compile(r"\b[CG]reat[ec]r\b"), "Greater"), (re.compile(r"\bCem\b"), "Gem"), (re.compile(r"\bLncut\b"), "Uncut")]
_QTD_PT = re.compile(r"^\s*([0-9lIi|]{1,2})\s+(\D.{3,})$")      # em português o jogo escreve sem o x: '1 Runa da Caçada'


def ler_tela(arquivo=None, largura=1400, guardar=None):
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS]
    args += ["-Arquivo", arquivo] if arquivo else ["-Mouse", "-Largura", str(largura)]
    if guardar:
        args += ["-Guardar", guardar]
    r = subprocess.run(args, capture_output=True, timeout=40, creationflags=0x08000000)   # sem janela
    return [l.strip() for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]


def nome_incompleto(nome, nomes):
    """O OCR come palavras da linha ('Girt's of Wildness' = Thane Girt's Rune of Wildness): se todas as palavras lidas
    estão, na ordem, em UM só item conhecido, é ele. Com dois candidatos não chuta."""
    ps = nome.lower().split()
    if len([w for w in ps if len(w) > 3]) < 2:
        return None
    def cabe(k):
        it = iter(k.split())
        return all(w in it for w in ps)
    c = [k for k in nomes if cabe(k)]
    return c[0] if len(c) == 1 else None


def limpar_linha(l, nomes):
    """Tira sujeira antes da quantidade ('0 10 lx Thane...') e devolve o '1x' que o OCR perdeu, só em item conhecido."""
    if _QTD.match(l):
        return l
    m = re.search(r"(?:^|\s)([0-9lIi|]{1,2}[xX×]\s+\D.{3,})$", l)
    if m:
        resto = _QTD.match(m.group(1)).group(2).lower()
        if resto in nomes or difflib.get_close_matches(resto, nomes, n=1, cutoff=0.9):
            return m.group(1)
    # sem quantidade: título de item vem em MAIÚSCULAS e não é opção
    if not l.isupper() and len(l.split()) >= 2 and l.lower() in nomes:
        return "1x " + l
    if not l.isupper() and len(l.split()) >= 4 and nome_incompleto(l, nomes):
        return "1x " + l
    return l


def nome_pelo_balao(pedaco, linhas):
    """'1x M' + balão 'THRUD'S MIGHT' = Thrud's Might. Só com UM título possível; senão fica sem preço."""
    ps = re.findall(r"[a-z']+", pedaco.lower())
    if not ps:
        return []
    c = set()
    for l in linhas:
        k = nome_da_troca(l) if l.isupper() else None
        if k in MERCADO.precos and all(any(w.startswith(p) for w in k.split()) for p in ps):
            c.add(k)
    return list(c) if len(c) == 1 else []


def gema_sem_nivel(l):
    """'Uncut Skill Gem' sem nível (Runeshape): o preço muda muito com o nível. Conta pelo mais barato dos 3 níveis mais
    altos, que é o que sai em mapa alto, e avisa quanto vale o melhor."""
    m = re.match(r"^(?:[0-9lIi|tT]{1,2}\s*[xX×]\s+)?(uncut (?:skill|support|spirit) gem)$", l.strip(" ,.-"), re.I)
    if not m:
        return None
    niveis = {}
    for k, p in MERCADO.precos.items():
        g = re.match(re.escape(m.group(1).lower()) + r" \(level (\d+)\)$", k)
        if g:
            niveis[int(g.group(1))] = preco_real(p)["ex"]
    if not niveis:
        return None
    altos = sorted(niveis)[-3:]
    return {"nome": m.group(1).title(), "qtd": 1, "ex": min(niveis[n] for n in altos),
            "obs": f"depende do nível: {altos[-1]} vale {fmt_curto(niveis[altos[-1]])}"}


def opcoes_da_tela(linhas):
    """Cada linha que parece uma opção ('1x Nome', 'Unique X', 'Skill: X') com o preço."""
    MERCADO.atualizar()
    nomes = list(MERCADO.precos)
    saida = []
    for l in linhas:
        l = l.replace("’", "'").replace("`", "'").strip(" ,.-")
        for rx, certo in _TROCAS_OCR:
            l = rx.sub(certo, l)
        l = re.sub(r"(\s+[^\w\s]+)+\s*$", "", l)          # sobra da borda: 'Augmentation . )'
        gema = None if l.isupper() else gema_sem_nivel(l)
        if gema:
            saida.append(gema)
            continue
        crua, l = l, limpar_linha(l, MERCADO.precos)
        m = _QTD.match(l)
        ingles = None
        if not m:                       # sem o x só vale se o resto for um item conhecido (senão é texto solto)
            m = _QTD_PT.match(l)
            ingles = traducao_pt.nome_da_tela(m.group(2).strip(" ,.-")) if m else None
            if m and not ingles and m.group(2).strip(" ,.-").lower() not in MERCADO.precos:
                m = None
        else:
            n0 = m.group(2).strip(" ,.-")
            ingles = traducao_pt.nome_da_tela(n0) or traducao_pt.nome_ingles(n0)
        qtd, nome = 1, l
        if m:
            q = re.sub("[tT]", "1", m.group(1)).replace("l", "1").replace("I", "1").replace("i", "1").replace("|", "1")
            qtd, nome = (int(q) if q.isdigit() else 1), m.group(2).strip(" ,.-")
        if re.match(r"^unique\s+\w+", nome, re.I):
            saida.append({"nome": nome, "qtd": 1, "ex": None, "obs": "sorteio de única"})
            continue
        if not m and not re.match(r"^(skill|support)\s*:", nome, re.I):
            continue          # título, rodapé, 'Undiscovered'...
        alvo = (ingles or nome).lower()
        if ingles:      # nome certo do dicionário: sem chute de item parecido
            achou = [alvo] if alvo in MERCADO.precos else []
        else:
            certo = None if alvo in MERCADO.precos else nome_incompleto(alvo, nomes)
            achou = [certo] if certo else difflib.get_close_matches(alvo, nomes, n=1, cutoff=0.78)
            if certo:
                nome = certo.title().replace("'S ", "'s ").replace(" Of ", " of ").replace(" The ", " the ")
        if not achou and not ingles and len(alvo) >= 8:   # nome cortado na borda ('Vorana's Sag'): procura pelo começo
            achou = [k for k in nomes if k.startswith(alvo[:max(8, len(alvo) - 2)])]
            achou = achou if len(achou) == 1 else []        # dois que começam igual: não chuta
        if not achou and not ingles:    # sobrou um pedaço ('1x M'): o balão aberto na frente diz o nome inteiro
            achou = nome_pelo_balao(alvo, linhas)
            if achou:
                nome = nomes_da_troca().get(achou[0], (achou[0].title(),))[0]
        if not achou and not ingles and len(alvo) < 8:
            nome = f"não consegui ler ({nome})"
        if achou:
            p = MERCADO.precos[achou[0]]
            pr = preco_real(p)          # o que se negocia, não o anúncio mais alto
            obs = [] if p.get("qtd", 0) >= 3 else ["poucos negócios"]
            if pr["atual"] > pr["ex"] * 2:
                obs.append(f"pedem {fmt_curto(pr['atual'] * qtd)}")
            if pr["pico"]:
                obs.append(pr["pico"].split(";")[0].lower())
            saida.append({"nome": nome, "qtd": qtd, "ex": pr["ex"] * qtd, "un": pr["ex"], "n": p.get("qtd", 0),
                          "id": p.get("id"), "obs": " · ".join(obs), "chave": achou[0], "remendo": l != crua})
        else:
            ex = preco_tela_trade(ingles) if ingles else None
            saida.append({"nome": nome, "qtd": qtd, "ex": ex * qtd if ex else None,
                          "obs": "pelo trade" if ex else "ninguém vendendo no trade" if ex == 0 else "sem preço"})
    # linha remendada que repete outra opção (o jogo ou o próprio avaliador mostram o nome duas vezes): fica uma só
    vistas, limpa = {o["chave"] for o in saida if o.get("chave") and not o["remendo"]}, []
    for o in saida:
        if o.get("remendo"):
            if o["chave"] in vistas:
                continue
            vistas.add(o["chave"])
        limpa.append(o)
    return limpa


_TELA_TRADE = {}        # nome em inglês -> (hora, ex): a mesma runa aparece várias vezes na mesma meia hora


def preco_tela_trade(ingles):
    """Opção que o poe2scout não lista: uma consulta no trade pelo nome exato (guarda 30 min por causa da cota)."""
    hora, ex = _TELA_TRADE.get(ingles, (0, None))
    if time.time() - hora < 1800:
        return ex
    if time.time() < LIM.bloqueio:
        return None
    try:
        q = consulta_base()
        q["query"]["type"] = ingles
        res = resumo_preco(buscar_trade(q), "iguais")
        if res.get("estado") != "ok":       # trade fora/barrando: não guarda, tenta na próxima
            return None
        ex = res.get("ex") or 0             # 0 = ninguém vendendo
    except Exception as e:
        log("preço da opção da tela falhou:", ingles, e)
        return None
    _TELA_TRADE[ingles] = (time.time(), ex)
    return ex


def aviso_curto(o):
    """O aviso da opção em 1 ou 2 palavras, para a lista caber na janelinha."""
    t = o.get("obs") or ""
    for chave, curto in (("sorteio", "sorteio"), ("depende do nível", "vê o nível"), ("ninguém", "ninguém vende"), ("sem preço", "sem preço"),
                         ("caindo", "caindo"), ("pico", "subiu agora"), ("poucos", "pouca venda")):
        if chave in t:
            return curto
    return ""


LISTA = {"hora": 0, "ops": [], "paginas": []}   # última lista: a janela das runas rola, e a leitura seguinte completa a anterior
JANELINHA = {"esconder": False}     # a leitura da tela pede para a janelinha sair da frente


def rolou(velha, nova):
    """A leitura nova é a mesma lista, rolada? O fim de uma emenda no começo da outra, com 3+ iguais na mesma ordem,
    e a nova traz opção que a velha não tinha. Folga de 1 linha, porque o OCR às vezes perde uma."""
    comum = [k for k in velha if k in nova]
    if len(comum) < 3 or set(nova) <= set(velha) or comum != [k for k in nova if k in velha]:
        return False
    n = len(comum)
    fim = lambda pag: pag.index(comum[0]) >= len(pag) - n - 1
    comeco = lambda pag: pag.index(comum[-1]) <= n
    return (fim(velha) and comeco(nova)) or (comeco(velha) and fim(nova))


def juntar_lista(ops):
    """Leu, rolou e leu de novo em menos de 40 s: junta as partes. Senão é outra lista e começa do zero.
    23/12: outra tumba com 3 opções iguais às da anterior era juntada (só contava as iguais, sem olhar a ordem)."""
    chave = lambda o: (o["qtd"], o.get("chave") or o["nome"].lower())
    nova = list(dict.fromkeys(chave(o) for o in ops))
    paginas = LISTA["paginas"] if time.time() - LISTA["hora"] < 40 else []
    repetida = nova in paginas                      # leu de novo a mesma parte: continua mostrando a lista inteira
    if repetida or any(rolou(p, nova) for p in paginas):
        ops = ops + [o for o in LISTA["ops"] if chave(o) not in nova]
        paginas = paginas if repetida else paginas + [nova]
    else:
        paginas = [nova]
    LISTA.update(hora=time.time(), ops=list(ops), paginas=paginas)
    return ops, len(paginas) > 1


ABAS_BOLSA = {"owned", "popular", "currency", "essences", "delirium", "breach", "abyss", "atziri's temple", "fragments",
              "runes", "ritual", "soul cores", "idols", "uncut gems", "expedition", "gems", "conquerors"}
BOLSA = {"hora": 0, "itens": {}}      # a janela do Currency Exchange rola: leituras seguidas se juntam


def e_bolsa(linhas):
    """A janela de escolher item do Currency Exchange ('I Have' / 'I Want') tem a coluna de abas à esquerda."""
    return len(ABAS_BOLSA & {l.strip(" .,").lower().replace("’", "'") for l in linhas}) >= 7


DIGITOS_BOLSA = {}


def quantidade_do_icone(w, h, bgra, qx, qy):
    """O número do canto do ícone na janela do Currency Exchange. O jogo desenha branco com contorno preto, sempre igual:
    cada molde (digitos_bolsa.json) tem os pontos claros e os do contorno. 0 = não deu para ler."""
    if not DIGITOS_BOLSA:
        with open(os.path.join(PASTA, "digitos_bolsa.json"), encoding="utf-8") as f:
            DIGITOS_BOLSA.update(json.load(f))
    m = [[min(bgra[(y * w + x) * 4:(y * w + x) * 4 + 3]) if 0 <= x < w and 0 <= y < h else 0
          for x in range(qx - 4, qx + 44)] for y in range(qy - 2, qy + 20)]

    def nota(t, x, y):
        if sum(m[y + j][x + i] > 150 for i, j in t["claro"][::4]) < len(t["claro"][::4]) * 0.6:
            return 0              # nem os primeiros pontos batem: não perde tempo com o resto
        c = sum(m[y + j][x + i] > 150 for i, j in t["claro"]) / len(t["claro"])
        e = sum(m[y + j][x + i] < 60 for i, j in t["escuro"]) / len(t["escuro"])
        return min(c, e) - (0.1 if t.get("desenhado") else 0)      # 0 e 8 foram desenhados à mão: só ganham com folga

    def melhor(xs, ys):
        return max((nota(t, x, y), d, x, y) for d, t in DIGITOS_BOLSA.items() for x in xs for y in ys)
    n, d, x, y = melhor(range(2, 14), range(2, 11))
    if n < 0.6:
        return 0
    while x > 5:                  # o que casou melhor pode ser o 2º algarismo: volta até o primeiro
        n2, d2, x2, _ = melhor(range(max(2, x - 11), x - 2), (y,))
        if n2 < 0.75:
            break
        d, x = d2, x2
    num, larg = d, max(i for i, _ in DIGITOS_BOLSA[d]["claro"])
    while len(num) < 4:
        n, d, x, y2 = melhor(range(x + larg + 1, min(x + larg + 5, 36)), (y,)) if x + larg + 1 < 36 else (0, "", 0, 0)
        if n < 0.7:
            break
        num, larg = num + d, max(i for i, _ in DIGITOS_BOLSA[d]["claro"])
    return int(num)


def itens_da_bolsa(w, h, bgra, linhas):
    """[{chave, qtd}] dos quadros da janela; o nome vem do OCR (1 ou 2 linhas) e a quantidade, do canto do ícone."""
    abas = [l for l in linhas if l["t"].strip(" .,").lower().replace("’", "'") in ABAS_BOLSA]
    for l in linhas:              # o OCR às vezes gruda o número do ícone no nome ('2 Ancient Rune of')
        ps = l["t"].split()
        if len(ps) > 2 and not re.match(r"^[A-Z][a-z'’]+$", ps[0]) and re.match(r"^[A-Z][a-z'’]+$", ps[1]):
            l.update(t=" ".join(ps[1:]), x0=l["x0"] + 41)
    esq = [l for l in abas if abs(l["x0"] - min(a["x0"] for a in abas)) < 25]
    ax, ay = min(l["x0"] for l in esq), min(l["y0"] for l in esq)
    dentro = [l for l in linhas if ax + 225 <= l["x0"] <= ax + 740 and ay - 60 <= l["y0"] <= ay + 760
              and not l["t"].isupper() and len(l["t"]) > 2]
    nomes, usadas, achados, perdidos = list(MERCADO.precos), set(), [], []

    def acha(t):
        t = re.sub(r"\s+", " ", t.replace("’", "'").replace("`", "'")).strip(" .,-").lower()
        if t in MERCADO.precos:
            return t
        for k in difflib.get_close_matches(t, nomes, 3, 0.9):
            if len(k.split()) == len(t.split()) and k.split()[0] == t.split()[0] \
                    and re.findall(r"\d+", k) == re.findall(r"\d+", t):
                return k
        return _nome_pt_do_balao(t, [])
    for i, l in enumerate(sorted(dentro, key=lambda l: l["y0"])):
        if id(l) in usadas:
            continue
        baixo = next((o for o in dentro if id(o) not in usadas and o is not l and abs(o["x0"] - l["x0"]) < 10
                      and 10 < o["y0"] - l["y0"] < 28), None)
        grupo = [l, baixo] if baixo else [l]
        usadas.update(id(o) for o in grupo)
        texto = " ".join(o["t"] for o in grupo)
        chave = acha(texto)
        # o ícone fica à esquerda do nome, centrado na altura dele; o número, no canto de cima
        meio = (min(o["y0"] for o in grupo) + max(o["y1"] for o in grupo)) / 2
        qtd = quantidade_do_icone(w, h, bgra, min(o["x0"] for o in grupo) - 42, round(meio) - 20)
        if chave:
            achados.append({"chave": chave, "qtd": qtd})
        elif len(texto) > 5 and texto[0].isupper():
            perdidos.append(texto)
    return achados, perdidos


def bolsa_na_tela(arquivo=None):
    """Ctrl+Alt+P na janela do Currency Exchange: o preço de tudo o que ele tem, do que rende mais para o que rende menos."""
    MERCADO.atualizar()
    if arquivo:
        w, h, px = _ler_png(arquivo)
        bgra = b"".join(bytes((b, g, r, 255)) for lin in px for r, g, b in lin)
    else:
        pt = Pt()
        user32.GetCursorPos(ctypes.byref(pt))
        x0, y0, x1, y1 = area_do_monitor(pt.x, pt.y)
        w, h = x1 - x0, y1 - y0
        bgra = capturar(x0, y0, w, h)
    linhas = ocr_imagem(w, h, bgra)
    quero = any(re.search(r"\bWANT\b", l["t"]) for l in linhas)
    achados, perdidos = itens_da_bolsa(w, h, bgra, linhas)
    novas = {a["chave"]: a["qtd"] for a in achados}
    antes = BOLSA["itens"] if time.time() - BOLSA["hora"] < 40 and BOLSA.get("quero") == quero else {}
    if len(set(antes) & set(novas)) < 3:      # outra aba ou outra janela: começa do zero
        antes = {}
    itens = {**antes, **novas}
    BOLSA.update(hora=time.time(), itens=itens, quero=quero)
    ops, total = [], 0
    for chave, qtd in itens.items():
        p = MERCADO.precos[chave]
        pr = preco_real(p)
        nome = p.get("nome") or chave.title().replace("'S ", "'s ").replace(" Of ", " of ").replace(" The ", " the ")
        q = 1 if quero else qtd or 1
        obs = "pouca venda" if p.get("qtd", 0) < 10 else "subiu agora" if pr["pico"] else ""
        if not qtd and not quero:
            obs = "não li a quantidade"
        ops.append({"nome": nome, "qtd": q, "un": pr["ex"], "ex": pr["ex"] * q, "obs": obs})
        total += pr["ex"] * q
    ops.sort(key=lambda o: -o["ex"])
    log("bolsa lida:", len(novas), "itens,", len(perdidos), "sem preço", "| total", round(total), "ex", perdidos[:6])
    un = lambda o: f"{o['un']:.1f} ex cada" if o["un"] < 10 else f"{fmt_curto(o['un'])} cada"
    vis = ops[:26]
    linhas_j = [{"t": o["nome"] if quero else f"{o['qtd']}x {o['nome']}", "v": fmt_curto(o["ex"]) if o["ex"] >= 1 else f"{o['ex']:.1f} ex",
                 "obs": " · ".join(x for x in ("" if quero or o["qtd"] == 1 else un(o), o["obs"]) if x)} for o in vis]
    if len(ops) > len(vis):
        linhas_j.append({"t": f"e mais {len(ops) - len(vis)} que valem pouco", "v": f"{sum(o['ex'] for o in ops[len(vis):]):.0f} ex", "obs": ""})
    for t in perdidos[:3]:
        linhas_j.append({"t": t, "v": "—", "obs": "sem preço"})
    d = MERCADO.divine() or 0
    texto = f"{len(ops)} itens, uns {total:.0f} ex" + (f" ({total / d:.1f} div)" if d and total >= d else "")
    lido = {"classe": "Escolha na tela", "raridade": "Currency", "nome": "Currency Exchange", "base": "Currency Exchange",
            "ilvl": 0, "nivel_req": 0, "req": {}, "pilha": 1, "corrompido": False, "outros": [], "prop": {}, "prefixos": 0,
            "sufixos": 0, "com_cab": False, "texto_mods": "",
            "mods": [{"texto": f"{o['v']:>9}   {o['t']}  {o['obs']}", "tipo": "tela", "tier": None, "melhor": False} for o in linhas_j]}
    preco = {"estado": "ok" if ops else "sem", "ex": None if quero else total or None, "texto": texto, "tela": True,
             "opcoes": linhas_j, "fixa": True,
             "titulo_lista": "Preço de cada" if quero else f"Tua bolsa: {texto}"}
    item = {"id": f"{int(time.time() * 1000)}", "hora": time.time(), "texto": "BOLSA\n" + "\n".join(l["t"] for l in linhas),
            "lido": lido, "preco": preco, "grupo": "moeda", "motivo": texto}
    if arquivo:
        return item, novas, perdidos
    with TRAVA:
        ITENS.append(item)
    avisar(item, mover=True)
    salvar()
    return ops


def escolha_na_tela(arquivo=None):
    ini = time.time()
    if not arquivo and CAMADA["ate"] > time.time():
        # janela de escolha aberta: as etiquetas do baú ficavam por cima do texto e estragavam a leitura
        tirar_area("bau")
        CAMADA.update(esconder=True, mudou=time.time())
        time.sleep(0.3)
    if not arquivo:
        JANELINHA["esconder"] = True        # a janelinha da leitura anterior tapava a lista
        time.sleep(0.4)
    try:
        linhas = ler_tela(arquivo)
        log(f"foto da tela lida em {time.time() - ini:.1f} s") if not arquivo and time.time() - ini > 6 else None
    finally:
        if CAMADA.get("esconder"):
            CAMADA.update(esconder=False, mudou=time.time())
    if not arquivo and e_bolsa(linhas):
        return bolsa_na_tela()
    achadas = opcoes_da_tela(linhas)
    if not arquivo:
        # nada na 1ª foto (janela ainda abrindo, letra borrada): tira outra, mais de perto, até 2 vezes
        for largura in (900, 1100):
            if achadas:
                break
            log("tela sem opções, tento de novo:", " | ".join(linhas)[:200])
            time.sleep(0.4)
            linhas = ler_tela(largura=largura, guardar=os.path.join(DADOS, "tela_falhou.png"))
            achadas = opcoes_da_tela(linhas)
    ops, juntou = juntar_lista(achadas)
    log("tela lida:", len(linhas), "linhas,", len(ops), "opções" + (" (juntou com a leitura anterior)" if juntou else ""))
    d = MERCADO.divine() or 1
    ops.sort(key=lambda o: -(o["ex"] or -1))
    melhor = ops[0] if ops and ops[0]["ex"] else None

    def v(o):
        if o["ex"] is None:
            return "?"
        return fmt_curto(o["ex"])
    mods = []
    for i, o in enumerate(ops):
        txt = f"{v(o):>9}   {o['qtd']}x {o['nome']}" + (f"  ({o['obs']})" if o.get("obs") else "")
        mods.append({"texto": txt, "tipo": "tela", "tier": None, "melhor": i == 0 and melhor is not None})
    if not ops:
        texto = "não achei opções na tela: deixa o mouse em cima da lista e aperta Ctrl+Alt+P de novo"
    else:
        texto = f"escolhe: {melhor['qtd']}x {melhor['nome']}" if melhor else "nenhuma opção com preço"
        if len(ops) > 1 and melhor and ops[1]["ex"]:
            texto += f"  (a 2ª vale {v(ops[1])})"
    lido = {"classe": "Escolha na tela", "raridade": "Currency", "nome": "Escolha na tela", "base": "Escolha na tela",
            "ilvl": 0, "nivel_req": 0, "req": {}, "pilha": 1, "mods": mods, "corrompido": False, "outros": [],
            "prop": {}, "prefixos": 0, "sufixos": 0, "com_cab": False, "texto_mods": ""}
    preco = {"estado": "ok", "ex": melhor["ex"] if melhor else None, "texto": texto, "tela": True,
             "curva": "preço: poe2scout (média do mercado); confere com Ctrl+Alt+C antes de vender",
             "opcoes": [{"t": f"{o['qtd']}x {o['nome']}", "v": v(o) if o["ex"] else "—", "obs": aviso_curto(o)} for o in ops],
             "titulo_lista": f"Qual vale mais ({len(ops)} opções, lista juntada)" if juntou else "Qual vale mais"}
    if not melhor:
        preco["estado"] = "sem"
    item = {"id": f"{int(time.time() * 1000)}", "hora": time.time(), "texto": "TELA\n" + "\n".join(linhas),
            "lido": lido, "preco": preco}
    item["cor"] = cor_do_item(item)
    item["grupo"], item["motivo"] = "moeda", texto
    with TRAVA:
        ITENS.append(item)
    avisar(item, mover=True)
    salvar()
    return ops


# ------------------------------------------------- inventário na tela (Ctrl+Alt+I) ---
# Foto do inventário (e da aba do baú, se aberta): cada moeda é reconhecida pelo ÍCONE (os do poe2scout) e a pilha
# pelos algarismos (moldes em dados/digitos.json, tirados da tela 1920x1080 dele). Itens de várias casas ficam fora.

INV_PS = os.path.join(PASTA, "inventario.ps1")
DIGITOS = {}
_BW, _BH = 34, 13
def _glifos(fx):
    b = [[fx[y * _BW + x] == "1" for x in range(_BW)] for y in range(_BH)]
    cols = [sum(b[y][x] for y in range(_BH)) for x in range(_BW)]
    runs, x = [], 0
    while x < _BW:
        if not cols[x]:
            x += 1; continue
        s = x
        while x < _BW and cols[x]: x += 1
        e = x
        while e - s > 8: runs.append((s, s + 7)); s += 7
        runs.append((s, e))
    out, last = [], None
    for s, e in runs:
        if last is None and s > 9: break
        if last is not None and s - last > 3: break
        last = e
        rows = [y for y in range(_BH) if any(b[y][s:e])]
        if not rows or rows[-1] - rows[0] + 1 < 8:
            if not out: continue
            break
        out.append([row[s:e] for row in b[rows[0]:rows[-1] + 1]])
    return out
def _norm_glifo(g, W=6, H=10):
    h, w = len(g), len(g[0]); o = []
    for j in range(H):
        for i in range(W):
            y0, y1 = j * h / H, (j + 1) * h / H; x0, x1 = i * w / W, (i + 1) * w / W
            tot = cnt = 0.0
            for y in range(int(y0), min(h, int(y1 + 0.999))):
                for x in range(int(x0), min(w, int(x1 + 0.999))):
                    a = max(0, min(y + 1, y1) - max(y, y0)) * max(0, min(x + 1, x1) - max(x, x0))
                    tot += a * g[y][x]; cnt += a
            o.append(1 if cnt and tot / cnt > 0.4 else 0)
    return o


def ler_pilha(faixa):
    return numero_da_faixa(faixa) or 1


def numero_da_faixa(faixa):
    """O número escrito no canto da casa, ou 0 se não tem (equipamento não tem número)."""
    if not DIGITOS:
        try:
            with open(os.path.join(DADOS, "digitos.json"), encoding="utf-8") as f:
                DIGITOS.update(json.load(f))
        except OSError:
            return 0
    s = ""
    for g in _glifos(faixa or ""):
        n = _norm_glifo(g)
        dist, ch = min((sum(a != b for a, b in zip(n, t)), k) for k, ts in DIGITOS.items() for t in ts)
        if dist > 12:
            break
        s += ch
    return int(s) if s.isdigit() and int(s) > 0 else 0


_RW, _RH = 43, 17
def ler_romano(fx):
    """Algarismo romano no rodapé da casa (I, V, X): cada traço branco ligado vira uma letra."""
    if not fx or len(fx) != _RW * _RH:
        return ""
    b = [[fx[y * _RW + x] == "1" for x in range(_RW)] for y in range(_RH)]
    visto, comps = set(), []
    for y in range(_RH):
        for x in range(_RW):
            if b[y][x] and (y, x) not in visto:
                pilha, pts = [(y, x)], []
                visto.add((y, x))
                while pilha:
                    cy, cx = pilha.pop(); pts.append((cy, cx))
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < _RH and 0 <= nx < _RW and b[ny][nx] and (ny, nx) not in visto:
                            visto.add((ny, nx)); pilha.append((ny, nx))
                ys = [p[0] for p in pts]; xs = [p[1] for p in pts]
                comps.append((min(xs), max(xs), min(ys), max(ys), pts))
    letras = []
    for c in comps:
        if c[3] - c[2] < 7 or c[0] < 5 or c[1] - c[0] > 22:
            continue
        if c[1] - c[0] > 11:      # duas letras encostadas (X e V): divide no meio
            m = (c[0] + c[1]) // 2
            for lado in ([q for q in c[4] if q[1] <= m], [q for q in c[4] if q[1] > m]):
                xs = [q[1] for q in lado]; ys = [q[0] for q in lado]
                letras.append((min(xs), max(xs), min(ys), max(ys), lado))
        else:
            letras.append(c)
    if not letras:
        return ""
    # todas na mesma faixa de altura e lado a lado
    letras.sort()
    base = max(c[3] for c in letras)
    letras = [c for c in letras if abs(c[3] - base) <= 2]
    out = ""
    for i, (x0, x1, y0, y1, pts) in enumerate(letras):
        if i and x0 - letras[i - 1][1] > 6:
            out = ""      # buraco grande: recomeça (fica o grupo da direita)
        w = x1 - x0 + 1
        if w <= 4:
            out += "I"; continue
        topo = [x for y, x in pts if y <= y0 + 1]
        fundo = [x for y, x in pts if y >= y1 - 1]
        lt, lf = max(topo) - min(topo), max(fundo) - min(fundo)
        out += "V" if lf < lt * 0.5 else "X"
    return out if 0 < len(out) <= 6 else ""


def valor_romano(r):
    """'XIV' -> 14; só aceita algarismo bem formado até 20 (nível de gema, tier II/III)."""
    if not re.fullmatch(r"X{0,2}(IX|IV|V?I{0,3})", r or "") or not r:
        return 0
    v, ant = 0, 0
    for c in reversed(r):
        x = {"I": 1, "V": 5, "X": 10}[c]
        v = v - x if x < ant else v + x
        ant = max(ant, x)
    return v


GRADES = {"inv": (1270.0, 588.0, 52.75, 12, 5), "bau": (17.0, 127.0, 52.15, 12, 12)}   # tela 1920x1080 dele
GRADES_NORMAIS = dict(GRADES)
GRADE_RITUAL = (306.6, 266.4, 52.63, 12, 10)      # janela 'Favours' do Ritual (medida em 25/12)


def ritual_ligado():
    return "rit" in GRADES


def usar_grades(ritual):
    """A janela do Ritual fica por cima do lugar do baú: enquanto ela está aberta, vale a grade dela."""
    if ritual == ritual_ligado():
        return
    GRADES.pop("bau" if ritual else "rit", None)
    if ritual:
        GRADES["rit"] = GRADE_RITUAL
    else:
        GRADES["bau"] = GRADES_NORMAIS["bau"]


def ritual_aberto():
    """O letreiro 'Favours' no alto da janela do Ritual."""
    try:
        return bool(re.search(r"FAVOU?R", " ".join(o["t"] for o in ocr_regiao(500, 130, 260, 48)).upper()))
    except Exception as e:
        log("checar ritual falhou:", e)
        return False


PASTA_MOLDES = os.path.join(DADOS, "moldes")
CAMADA = {"mudou": 0, "casas": [], "ate": 0}
_HASH_ICONE = {}


def mesmo_desenho(a, b):
    """Duas moedas com o MESMO ícone no poe2scout (Greater/Perfect): só o algarismo II/III separa."""
    def h(i):
        if i not in _HASH_ICONE:
            try:
                with open(os.path.join(PASTA_ICONES, i + ".png"), "rb") as f:
                    _HASH_ICONE[i] = hash(f.read())
            except OSError:
                _HASH_ICONE[i] = None
        return _HASH_ICONE[i]
    return h(a) is not None and h(a) == h(b)


def _png(w, h, bgra):
    import zlib
    zero, sig = bytes([0]), bytes([137, 80, 78, 71, 13, 10, 26, 10])
    rgba = bytearray(len(bgra))
    rgba[0::4], rgba[1::4], rgba[2::4] = bgra[2::4], bgra[1::4], bgra[0::4]
    rgba[3::4] = bytes([255]) * (len(bgra) // 4)
    linhas = b"".join(zero + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def bloco(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return sig + bloco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + bloco(b"IDAT", zlib.compress(linhas)) + bloco(b"IEND", b"")


def capturar(x, y, w, h):
    """Pedaço da tela (BGRA), pelo GDI do Windows."""
    gdi = ctypes.windll.gdi32
    tela = user32.GetDC(0)
    mem = gdi.CreateCompatibleDC(tela)
    bmp = gdi.CreateCompatibleBitmap(tela, w, h)
    gdi.SelectObject(mem, bmp)
    gdi.BitBlt(mem, 0, 0, w, h, tela, x, y, 0x00CC0020)
    info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0) + bytes(4)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi.GetDIBits(mem, bmp, 0, h, buf, ctypes.c_char_p(info), 0)
    gdi.DeleteObject(bmp); gdi.DeleteDC(mem); user32.ReleaseDC(0, tela)
    return buf.raw


def tem_etiqueta(area, col, lin):
    return CAMADA.get("ate", 0) > time.time() and any((e["area"], e["col"], e["lin"]) == (area, col, lin) and not e.get("duvida") for e in etiquetas_atuais())


def molde_seguro(casa=None):
    """Só guarda desenho se a minha etiqueta não está em cima da casa (com as etiquetas aparecendo na live,
    elas entram na foto da tela)."""
    if CAMADA.get("excluida"):
        return True
    return not (casa and tem_etiqueta(*casa))


def aprender_molde(apiid):
    """Ctrl+Alt+C numa moeda: guarda o desenho da casa embaixo do mouse como molde (a tela dele, do jeito que o jogo
    desenha). Na próxima soma do inventário essa moeda é reconhecida de primeira."""
    try:
        class Pt(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
        for gx, gy, p, C, L in list(GRADES.values()):
            c, l = int((pt.x - gx) // p), int((pt.y - gy) // p)
            if 0 <= c < C and 0 <= l < L:
                if gx != GRADES["inv"][0] and (ritual_ligado() or ritual_aberto()):
                    return          # no Ritual a casa tem outro lugar e o item pode estar em cinza: não aprende
                area = next(a for a, g in GRADES.items() if g[0] == gx and g[1] == gy)
                if not molde_seguro((area, c, l)):
                    return
                x0, y0, lado = int(round(gx + c * p)), int(round(gy + l * p)), int(p)
                os.makedirs(PASTA_MOLDES, exist_ok=True)
                arq = os.path.join(PASTA_MOLDES, re.sub(r"[^a-z0-9_-]", "", apiid.lower()) + ".png")
                with open(arq, "wb") as f:
                    f.write(_png(lado, lado, capturar(x0, y0, lado, lado)))
                log("aprendi o desenho de", apiid)
                return
    except Exception as e:
        log("molde falhou:", e)

# ---- ÚNICOS no Ritual pelo DESENHO (25/12, ele: 'baita ideia'). O jogo põe um canto laranja em cima à esquerda e
# embaixo à direita de cada único: dá a casa e o tamanho. O desenho é comparado com os do poe.ninja, que já dá o preço:
# nenhuma busca no trade. Tudo em Python puro (o programa não depende de pacote).
UNICOS = {"itens": [], "hora": 0}
ARQ_UNICOS = os.path.join(DADOS, "unicos.json")
QUAD = 8                   # cada casa vira 8x8 pontos na comparação
TIPOS_NINJA = ("UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueJewels", "UniqueFlasks", "UniqueCharms")


def ler_png(dados):
    """PNG de 8 bits -> (w, h, bytes RGBA). Só o que os ícones e as fotos usam (RGB, RGBA e paleta)."""
    if dados[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("não é PNG")
    i, idat, plte, trns = 8, [], b"", b""
    while i < len(dados):
        n = int.from_bytes(dados[i:i + 4], "big"); t = dados[i + 4:i + 8]; c = dados[i + 8:i + 8 + n]; i += 12 + n
        if t == b"IHDR":
            w, h, bits, tipo, _, _, entrel = struct.unpack(">IIBBBBB", c)
        elif t == b"PLTE":
            plte = c
        elif t == b"tRNS":
            trns = c
        elif t == b"IDAT":
            idat.append(c)
    bpp = {2: 3, 6: 4, 3: 1}.get(tipo)
    if bits != 8 or not bpp or entrel or w * h > 9_000_000:
        raise ValueError("PNG de outro tipo")
    cru, passo = zlib.decompress(b"".join(idat)), w * bpp
    ant, out, k = bytearray(passo), bytearray(), 0
    for _ in range(h):
        f, lin = cru[k], bytearray(cru[k + 1:k + 1 + passo]); k += 1 + passo
        if f == 1:
            for x in range(bpp, passo):
                lin[x] = (lin[x] + lin[x - bpp]) & 255
        elif f == 2:
            for x in range(passo):
                lin[x] = (lin[x] + ant[x]) & 255
        elif f == 3:
            for x in range(passo):
                lin[x] = (lin[x] + (((lin[x - bpp] if x >= bpp else 0) + ant[x]) >> 1)) & 255
        elif f == 4:
            for x in range(passo):
                a = lin[x - bpp] if x >= bpp else 0
                b, c = ant[x], ant[x - bpp] if x >= bpp else 0
                q = a + b - c
                pa, pb, pc = abs(q - a), abs(q - b), abs(q - c)
                lin[x] = (lin[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += lin
        ant = lin
    if tipo == 6:
        return w, h, bytes(out)
    rgba = bytearray(w * h * 4)
    if tipo == 2:
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = out[0::3], out[1::3], out[2::3], b"\xff" * (w * h)
    else:
        tr = trns + b"\xff" * (256 - len(trns)); pl = plte + bytes(768 - len(plte))
        for j in range(4):
            tab = bytes(tr[v] if j == 3 else pl[v * 3 + j] for v in range(256))
            rgba[j::4] = out.translate(tab)
    return w, h, bytes(rgba)


def reduzir(w, h, px, x0, y0, lw, lh, nx, ny, ordem=(0, 1, 2)):
    """Média de cor em nx x ny pontos do pedaço (x0, y0, lw, lh): lista de [r, g, b, a]."""
    out = []
    for j in range(ny):
        ya, yb = int(y0 + j * lh / ny), max(int(y0 + j * lh / ny) + 1, int(y0 + (j + 1) * lh / ny))
        for i in range(nx):
            xa, xb = int(x0 + i * lw / nx), max(int(x0 + i * lw / nx) + 1, int(x0 + (i + 1) * lw / nx))
            t = [0, 0, 0, 0]; n = 0
            for y in range(ya, min(yb, h)):
                li = px[(y * w + xa) * 4:(y * w + min(xb, w)) * 4]
                n += len(li) // 4
                for c in range(4):
                    t[c] += sum(li[c::4])
            n = n or 1
            out.append([round(t[ordem[0]] / n), round(t[ordem[1]] / n), round(t[ordem[2]] / n), round(t[3] / n)])
    return out


def carregar_unicos():
    """Preço e desenho de cada única, do poe.ninja (1x a cada 6 h; o desenho baixa uma vez só e fica guardado)."""
    velho = ler_json(ARQ_UNICOS, None) or {}
    UNICOS.update(itens=velho.get("itens", []), hora=velho.get("hora", 0))
    if time.time() - UNICOS["hora"] < 6 * 3600 and velho.get("liga") == LIGA:
        return
    tem = {x["icone"]: x["pontos"] for x in UNICOS["itens"] if x.get("pontos")}
    itens = []
    for t in TIPOS_NINJA:
        try:
            req = urllib.request.Request("https://poe.ninja/poe2/api/economy/stash/current/item/overview?" +
                                         urllib.parse.urlencode({"league": LIGA, "type": t}), headers={"User-Agent": "Mozilla/5.0 (poe2-avaliador)"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                d = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            log("únicos, poe.ninja:", t, e)
            continue
        taxa = ((d.get("core") or {}).get("rates") or {}).get("exalted")
        for l in d.get("lines") or []:
            url, base = l.get("icon") or "", l.get("baseType") or ""
            if not taxa or l.get("corrupted") or re.match(r"Rune(forged|mastered) ", base) \
                    or urllib.parse.urlparse(url).hostname != "web.poecdn.com":
                continue
            try:                # o tamanho (casas) vem escrito dentro do endereço do ícone
                m = url.split("/gen/image/")[1].split("/")[0]
                info = json.loads(base64.urlsafe_b64decode(m + "=" * (-len(m) % 4)))[2]
                w, h = int(info["w"]), int(info["h"])
            except Exception:
                continue
            itens.append({"nome": l["name"], "base": base, "ex": round(l["primaryValue"] * taxa, 2),
                          "qtd": l.get("listingCount") or 0, "w": w, "h": h, "icone": url, "pontos": tem.get(url)})
        time.sleep(0.5)
    if len(itens) < 50:
        log("únicos: o poe.ninja não respondeu direito; fico com a lista antiga")
        return
    novos = 0
    for x in itens:
        if x["pontos"]:
            continue
        try:
            req = urllib.request.Request(x["icone"], headers={"User-Agent": "Mozilla/5.0 (poe2-avaliador)"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                w, h, px = ler_png(resp.read())
            x["pontos"] = reduzir(w, h, px, 0, 0, w, h, x["w"] * QUAD, x["h"] * QUAD)
            novos += 1
            time.sleep(0.02)
        except Exception as e:
            log("único sem desenho:", x["nome"], e)
    UNICOS.update(itens=itens, hora=time.time())
    with open(ARQ_UNICOS + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"hora": UNICOS["hora"], "liga": LIGA, "itens": itens}, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(ARQ_UNICOS + ".tmp", ARQ_UNICOS)
    log(f"únicos: {len(itens)} com preço, {novos} desenhos novos")


def vigia_unicos():
    while True:
        try:
            carregar_unicos()
        except Exception as e:
            log("únicos:", e)
        time.sleep(3600)


def parecido(a, b, cinza):
    """Correlação (0 a 1) entre o pedaço da tela e o desenho, só onde o desenho não é transparente."""
    xs, ys = [], []
    for p, q in zip(a, b):
        if q[3] < 170:
            continue
        if cinza:                  # sem Tribute para pagar, o jogo pinta o item de cinza
            xs.append(p[0] * 0.3 + p[1] * 0.59 + p[2] * 0.11); ys.append(q[0] * 0.3 + q[1] * 0.59 + q[2] * 0.11)
        else:
            xs += p[:3]; ys += q[:3]
    n = len(xs)
    if n < 12:
        return 0
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx, syy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx and syy else 0


def unicos_do_ritual(w, h, px, bgr=True):
    """Acha os únicos na janela do Ritual: [{col, lin, w, h, cinza, achou: [(nota, item), ...]}]."""
    gx, gy, pp, nc, nl = GRADE_RITUAL
    R, B = (2, 0) if bgr else (0, 2)

    def canto(c, l, fim):
        """'laranja', 'cinza' ou '' no canto da casa (o de cima à esquerda, ou o de baixo à direita)."""
        x0 = int(gx + (c + 1) * pp) - 12 if fim else int(gx + c * pp) + 1
        y0 = int(gy + (l + 1) * pp) - 12 if fim else int(gy + l * pp) + 1
        la = ci = verm = 0
        for y in range(y0, y0 + 12):
            for x in range(x0, x0 + 12):
                k = (y * w + x) * 4
                r, g, b = px[k + R], px[k + 1], px[k + B]
                la += r > 110 and r > g * 1.35 and g > b * 1.3
                ci += r > 48 and g > 34 and b > 34 and r < g * 1.5 and abs(g - b) < 6
                verm += r > 33 and r > g * 1.6 and r > b * 1.6      # o fundo vermelho de quem não dá para pagar
        return "laranja" if la >= 18 else "cinza" if ci >= 25 and verm >= 25 else ""
    out, ocupadas = [], set()          # casa de item já reconhecido não começa outro
    for l in range(nl):
        for c in range(nc):
            tom = canto(c, l, False) if (c, l) not in ocupadas else ""
            if not tom:
                continue
            tam = [(iw, ih) for ih in range(1, 5) for iw in range(1, 3)
                   if c + iw <= nc and l + ih <= nl and canto(c + iw - 1, l + ih - 1, True) == tom]
            notas = []
            for iw, ih in tam:
                a = reduzir(w, h, px, gx + c * pp, gy + l * pp, iw * pp, ih * pp, iw * QUAD, ih * QUAD, (R, 1, B))
                for x in UNICOS["itens"]:
                    if (x["w"], x["h"]) == (iw, ih) and x.get("pontos"):
                        notas.append((parecido(a, x["pontos"], tom == "cinza"), x))
            notas.sort(key=lambda t: -t[0])
            if notas and notas[0][0] >= 0.6:
                x = notas[0][1]
                if notas[0][0] >= 0.75:
                    ocupadas |= {(c + i, l + j) for i in range(x["w"]) for j in range(x["h"])}
                out.append({"col": c, "lin": l, "w": x["w"], "h": x["h"], "cinza": tom == "cinza", "achou": notas[:4]})
    return out


def inventario_na_tela(arquivo=None, ritual=False):
    """Ctrl+Alt+I: cada casa do inventário (e do baú aberto) vira moeda + pilha + preço; lista e etiqueta na tela."""
    MERCADO.atualizar()
    for k in list(ICONES_URL):         # ícone que faltar (moeda nova): baixa uma vez
        if not os.path.exists(os.path.join(PASTA_ICONES, re.sub(r"[^a-z0-9_-]", "", k.lower()) + ".png")):
            icone(k)
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", INV_PS, "-Icones", PASTA_ICONES,
            "-Moldes", PASTA_MOLDES]
    if arquivo:
        args += ["-Arquivo", arquivo]
    if ritual:
        args += ["-Ritual"]
    foto = (1920, 1080, capturar(0, 0, 1920, 1080)) if ritual and not arquivo else None
    r = subprocess.run(args, capture_output=True, timeout=90, creationflags=0x08000000)
    try:
        casas = json.loads(r.stdout.decode("utf-8-sig", "replace") or "[]")
    except ValueError:
        log("inventário: não li a saída", r.stderr.decode("utf-8", "replace")[:300])
        casas = []
    por_id = {v.get("id"): n for n, v in MERCADO.precos.items() if v.get("id")}
    d = MERCADO.divine() or 1

    def lista_cand(cs):
        return [(c.rsplit(":", 1)[0], float(c.rsplit(":", 1)[1])) for c in (cs or "").split("|") if ":" in c]

    def grupo(cs):          # os candidatos empatados com o 1º (o mesmo desenho)
        cs = lista_cand(cs)
        return [i for i, v in cs if v - cs[0][1] < 0.15] if cs else []

    def base_tier(n):
        return re.sub(r"^(greater|perfect|lesser) ", "", n)

    grupos, duvidas, etiquetas = {}, [], []
    for c in casas:
        rom = ler_romano(c.get("faixaR"))
        gC, gL, cM = grupo(c.get("cand")), grupo(c.get("candL")), lista_cand(c.get("candM"))
        # 1º: o molde tirado da tela dele (exato); 2º: as duas comparações com os ícones do site concordando
        certeza = "molde"
        if c["area"] == "rit":
            # favores: só o que tem número no canto é moeda/omen; o resto é equipamento (Ctrl+C nele)
            cR = lista_cand(c.get("cand"))
            if not numero_da_faixa(c.get("faixa")) or not cR or cR[0][1] > 32:
                continue
            gC = gL = grupo(c.get("cand"))
            outros = [(i, v) for i, v in cR if i not in gC]
            if outros and outros[0][1] - cR[0][1] < 2.5:      # dois desenhos parecidos (em cinza a cor não ajuda): não chuta
                pares = [i for i, v in cR if v - cR[0][1] < 2.5]
                ps = {i: preco_real(MERCADO.precos[por_id[i]])["ex"] or 0 for i in pares if i in por_id}
                if ps:
                    duvidas.append(f"{onde(c)}: " + " ou ".join(f"{nome_bonito(por_id[i])} ({fmt_curto(v)})" for i, v in sorted(ps.items(), key=lambda t: -t[1])[:3]))
                    if max(ps.values()) >= 10:
                        etiquetas.append({"area": c["area"], "col": c["col"], "lin": c["lin"], "duvida": True})
                continue
        cC, cL = lista_cand(c.get("cand")), lista_cand(c.get("candL"))
        if c["area"] == "rit":
            certeza, escolha = "ritual", gC[0]
        elif cM and cM[0][1] < 8 and (len(cM) < 2 or cM[1][1] - cM[0][1] >= 6):
            escolha = cM[0][0]
        else:
            certeza = "icone"
            ids = [i for i in gC if i in gL]
            if ids and (cC[0][1] > 32 or cL[0][1] > 34):       # longe demais do desenho do site: não confia
                ids = []
            if not ids:
                if gC and gL:
                    nomes = [nome_bonito(por_id.get(x, x)) for x in (gC[0], gL[0])]
                    duvidas.append(f"{onde(c)}: talvez {nomes[0]}" if nomes[0] == nomes[1] else f"{onde(c)}: {nomes[0]} ou {nomes[1]}?")
                    etiquetas.append({"area": c["area"], "col": c["col"], "lin": c["lin"], "duvida": True})
                continue
            escolha = ids[0]
        if escolha.startswith("uncut-"):          # gema bruta: o nível é o algarismo romano
            nv = valor_romano(rom)
            if not nv:
                duvidas.append(f"{onde(c)}: {nome_bonito(por_id.get(escolha, escolha))}, não li o nível")
                continue
            escolha = re.sub(r"-\d+$", f"-{nv}", escolha)
        nome = por_id.get(escolha)
        if not nome:
            continue
        # mesmo desenho em Greater/Perfect: o jogo põe II/III no canto
        empate = set(gC) | set(gL) | {escolha}
        fam = [n for n in MERCADO.precos if base_tier(n) == base_tier(nome)
               and (MERCADO.precos[n]["id"] in empate or mesmo_desenho(MERCADO.precos[n]["id"], escolha))]
        if len(fam) > 1:
            quer = {"II": "greater ", "III": "perfect "}.get(rom, "")
            certo = [n for n in fam if n.startswith(quer) and (quer or not n.startswith(("greater ", "perfect ")))]
            if certo:
                nome = certo[0]
        un = preco_real(MERCADO.precos[nome])["ex"] or 0
        if certeza == "icone" and un >= d * 0.5:
            # caro e reconhecido só pelo ícone do site: pode ser engano (o site desenha diferente do jogo)
            duvidas.append(f"{onde(c)}: talvez {nome_bonito(nome)} ({fmt_curto(un)})")
            etiquetas.append({"area": c["area"], "col": c["col"], "lin": c["lin"], "duvida": True})
            continue
        qtd = ler_pilha(c.get("faixa"))
        g = grupos.setdefault(nome, {"nome": nome, "qtd": 0, "cada": un, "onde": [], "giro": MERCADO.precos[nome].get("qtd") or 0})
        g["qtd"] += qtd
        g["onde"].append(onde(c, curto=True))
        etiquetas.append({"area": c["area"], "col": c["col"], "lin": c["lin"], "ex": un * qtd, "lido": c["area"] == "rit"})
    if ritual and UNICOS["itens"]:
        try:
            if foto is None:
                with open(arquivo, "rb") as f:
                    fw, fh, fpx = ler_png(f.read())
            else:
                fw, fh, fpx = foto
            for u in unicos_do_ritual(fw, fh, fpx, bgr=foto is not None):
                nota, x = u["achou"][0]
                rivais = [y for n2, y in u["achou"][1:] if nota - n2 < 0.03 and y["nome"] != x["nome"]]
                lugar = {"area": "rit", "col": u["col"], "lin": u["lin"], "w": u["w"], "h": u["h"]}
                if nota < 0.75 or rivais:
                    duvidas.append(f"único l{u['lin'] + 1} c{u['col'] + 1}: talvez {x['nome']} ({fmt_curto(x['ex'])}), confere com Ctrl+C")
                    etiquetas.append({**lugar, "duvida": True})
                    continue
                g = grupos.setdefault("único " + x["nome"], {"nome": x["nome"], "qtd": 0, "cada": x["ex"], "onde": [], "giro": x["qtd"]})
                g["qtd"] += 1
                g["onde"].append(f"l{u['lin'] + 1} c{u['col'] + 1}")
                etiquetas.append({**lugar, "ex": x["ex"], "lido": True, "unico": True,
                                  "teto": teto_unico(x["nome"], x["ex"]) if x["ex"] <= lixo_ate() else 0})
                log(f"único no Ritual: {x['nome']} {x['ex']} ex (parecido {nota:.2f})")
        except Exception as e:
            log("únicos do Ritual:", e)
    lista = sorted(grupos.values(), key=lambda g: -(g["cada"] * g["qtd"]))
    total = sum(g["cada"] * g["qtd"] for g in lista)
    mods = []
    for g in lista:
        if g["cada"] * g["qtd"] < 1 and len(lista) > 15:
            continue            # balela: abaixo de 1 ex não entra na lista
        txt = f"{fmt_curto(g['cada'] * g['qtd']):>9}   {g['qtd']}x {nome_bonito(g['nome'])}" + (f"  (cada {fmt_curto(g['cada'])})" if g["qtd"] > 1 else "")
        txt += "   · " + ", ".join(g["onde"][:3]) + (" ..." if len(g["onde"]) > 3 else "")
        if em_lote(g["cada"], g["qtd"]):
            txt += f"  · em lote: {em_lote(g['cada'], g['qtd'])}"
        if g["giro"] < 10:
            txt += "  · pouco negociado"
        mods.append({"texto": txt, "tipo": "tela", "tier": None, "melhor": False})
    for t in duvidas[:10]:
        mods.append({"texto": "        ?   " + t, "tipo": "tela", "tier": None, "melhor": False})
    texto = (f"moedas na tela: {fmt_curto(total)} ({len(lista)} tipos)" + (f" · {len(duvidas)} sem certeza" if duvidas else "") if lista
             else "Ritual: nenhum Omen ou moeda que eu conheça" if ritual else "não achei moedas: abre o inventário (I) e aperta Ctrl+Alt+I")
    if ritual and lista:
        bons = [g for g in lista if g["cada"] * g["qtd"] >= 10]
        texto = ("vale olhar: " + ", ".join(f"{nome_bonito(g['nome'])} {fmt_curto(g['cada'] * g['qtd'])}" for g in bons[:3]) if bons
                 else "nada que valha: o melhor é " + f"{nome_bonito(lista[0]['nome'])}, {fmt_curto(lista[0]['cada'] * lista[0]['qtd'])}")
    titulo = "Favores do Ritual" if ritual else "Inventário"
    lido = {"classe": "Inventário", "raridade": "Currency", "nome": titulo, "base": titulo,
            "ilvl": 0, "nivel_req": 0, "req": {}, "pilha": 1, "mods": mods, "corrompido": False, "outros": [],
            "prop": {}, "prefixos": 0, "sufixos": 0, "com_cab": False, "texto_mods": ""}
    preco = {"estado": "ok" if lista else "sem", "ex": total or None, "texto": texto, "tela": True,
             "curva": "l = linha, c = coluna (de cima, da esquerda). ? = não tive certeza (fora do total): passa o Ctrl+Alt+C nela que eu aprendo o desenho"}
    item = {"id": f"{int(time.time() * 1000)}", "hora": time.time(), "texto": "INVENTÁRIO", "lido": lido, "preco": preco}
    item["cor"] = cor_do_item(item)
    item["grupo"], item["motivo"] = "moeda", texto
    with TRAVA:
        ITENS.append(item)
    CAMADA["casas"] = etiquetas
    if not arquivo and modo_tecla():
        if CAMADA["ate"] > time.time():                 # (se ele desligou no meio, não religa)
            CAMADA.update(mudou=time.time())
    elif not arquivo:
        CAMADA.update(ate=max(CAMADA["ate"], time.time() + 60), mudou=time.time())
    # sem a janelinha grande: as etiquetas bastam (ele pediu); a lista completa fica na página
    if ritual and not arquivo and not etiquetas:      # 25/12: a soma da lista confundia ('não é 7'); só avisa se não leu nada
        avisar(item, mover=True)
    salvar()
    log("ritual:" if ritual else "inventário:", len(casas), "casas,", len(lista), "tipos,", round(total), "ex,", len(duvidas), "dúvidas")
    return lista


def nome_bonito(n):
    return " ".join(w.capitalize() if w not in ("of", "the") else w for w in n.split())


def onde(c, curto=False):
    lugar = {"bau": "baú", "rit": "ritual"}.get(c["area"], "inv")
    return f"{lugar} l{c['lin'] + 1}c{c['col'] + 1}"



# ------------------------------------------- modo leitura (Ctrl+Alt+I + mouse parado no item) ---
# Ele passa o mouse; quando o mouse para numa casa, leio o NOME no balão do jogo (OCR, como no Ctrl+Alt+P), a pilha
# pelos algarismos da casa e ponho a etiqueta. O desenho da casa vira molde (na próxima vez já sai na foto).
LEITURA = {"casas": {}, "feitas": set(), "ativa": False}
_OCR = {"p": None, "trava": threading.Lock()}


def ocr_imagem(w, h, bgra):
    """OCR do Windows numa foto já tirada, pelo ocr_servidor.ps1 que fica aberto (~0,2 s por pedido)."""
    with _OCR["trava"]:
        if not _OCR["p"] or _OCR["p"].poll() is not None:
            _OCR["p"] = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                          os.path.join(PASTA, "ocr_servidor.ps1")], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        _OCR["n"] = (_OCR.get("n", 0) + 1) % 8       # o OCR do Windows segura o arquivo um tempo: alterna os nomes
        arq = os.path.join(os.environ.get("TEMP", PASTA), f"poe2_leitura{os.getpid()}_{_OCR['n']}.png")
        with open(arq, "wb") as f:
            f.write(_png(w, h, bgra))
        _OCR["p"].stdin.write((arq + "\n").encode("utf-8"))
        _OCR["p"].stdin.flush()
        r = json.loads(_OCR["p"].stdout.readline().decode("utf-8-sig") or "[]")
        try:
            os.remove(arq)          # o OCR lê o arquivo para a memória: a foto não precisa ficar no disco
        except OSError:
            pass
        return r


def ocr_regiao(x, y, w, h):
    linhas = ocr_imagem(w, h, capturar(x, y, w, h))
    for l in linhas:
        l["x0"] += x; l["x1"] += x; l["y0"] += y; l["y1"] += y
    return linhas


def _faixa_da_casa(bgra, lado):
    out = []
    for yy in range(13):
        for xx in range(34):
            k = ((4 + yy) * lado + 3 + xx) * 4
            b, g, r = bgra[k], bgra[k + 1], bgra[k + 2]
            out.append("1" if min(r, g, b) > 160 and max(r, g, b) - min(r, g, b) < 60 else "0")
    return "".join(out)


_NOMES_PT = {}


def _nome_pt_do_balao(texto, linhas):
    """Título em português -> o nome do poe2scout. Só nomes que têm preço; gema bruta pega o nível de outra linha."""
    if not _NOMES_PT:
        for pt, en in traducao_pt._dic()["nomes"].items():
            if en.lower() in MERCADO.precos:
                _NOMES_PT[pt.lower()] = en.lower()
    t = re.sub(r"\s+", " ", texto.replace("’", "'")).strip(" .,-").lower()
    if len(t) < 4:
        return None
    if t.startswith("gema ") and "brut" in t and "nível" not in t:
        nv = next((mm.group(1) for o in linhas for mm in [re.search(r"(?i)n[íi]vel[:\s]*(\d+)", o["t"])] if mm), None)
        t = f"{t} (nível {nv})" if nv else t
    if t in _NOMES_PT:
        return _NOMES_PT[t]
    nums = re.findall(r"\d+", t)
    for k in difflib.get_close_matches(t, list(_NOMES_PT), 3, 0.9):
        # 'Runa Robusta' x 'Runa Robusta Maior': mesma quantidade de palavras, e os números iguais
        if len(k.split()) == len(t.split()) and re.findall(r"\d+", k) == nums:
            return _NOMES_PT[k]
    return None


def nome_da_troca(txt):
    """Texto lido -> nome conhecido. Se tiver número (Tier, Level), ele tem que ser igual."""
    t = re.sub(r"[^a-z0-9()':, -]", "", txt.lower().replace("’", "'")).strip()
    if len(t) < 4:
        return None
    todos = set(MERCADO.precos) | set(nomes_da_troca())
    if t in todos:
        return t
    nums = re.findall(r"\d+", t)
    for k in difflib.get_close_matches(t, list(todos), 3, 0.92):
        if re.findall(r"\d+", k) == nums and k.split()[0] == t.split()[0]:
            return k
    return None


def _titulo_do_balao(linhas, mx, my, so_maiusculo=False):
    """O nome do item é o TÍTULO do balão, que nasce colado no mouse (em geral logo acima).
    Antes eu pegava qualquer nome na faixa da tela: um texto de outro lugar virava o item (runa lida como essência)."""
    if so_maiusculo:            # Ctrl+C no Currency Exchange: vale tudo que se negocia lá, com ou sem preço na lista
        # o balão nasce em cima do mouse; embaixo ficam os títulos das seções ('VERISIUM'), que também são nome de item
        achados = [(my - l["y0"] if l["y0"] <= my else (l["y0"] - my) * 5 + 300, nome_da_troca(l["t"]), l) for l in linhas
                   if l["t"].isupper() and abs((l["x0"] + l["x1"]) / 2 - mx) <= 650]
        achados = [a for a in achados if a[1]]
        if achados:
            return min(achados, key=lambda a: a[0])
    nomes = list(MERCADO.precos)
    melhor = None
    for l in linhas:
        if so_maiusculo and not l["t"].isupper():     # na lista do Currency Exchange o nome da linha vizinha confundia
            continue
        cx, cy = (l["x0"] + l["x1"]) / 2, (l["y0"] + l["y1"]) / 2
        if abs(cx - mx) > (650 if so_maiusculo else 420):
            continue
        dist = (my - cy) if cy <= my else (cy - my) * 3     # abaixo do mouse só quando não coube em cima
        if dist > 700:
            continue
        t = re.sub(r"[^a-z' ]", "", l["t"].lower().replace("’", "'")).strip()
        if len(t) < 4:
            continue
        nome = None
        if t in MERCADO.precos:
            nome = t
        else:
            m = difflib.get_close_matches(t, nomes, 1, 0.9)
            if m and t.split()[0] == m[0].split()[0]:      # o 1º nome (Greater/Perfect...) tem que bater
                nome = m[0]
            elif t.startswith("uncut "):       # gema bruta: o nível vem em outra linha
                nv = next((int(mm.group(1)) for o in linhas for mm in [re.search(r"(?i)level[:\s]*(\d+)", o["t"])] if mm), 0)
                if nv and f"{t} (level {nv})" in MERCADO.precos:
                    nome = f"{t} (level {nv})"
        nome = nome or _nome_pt_do_balao(l["t"], linhas)
        if nome and (not melhor or dist < melhor[0]):
            melhor = (dist, nome, l)
    return melhor


def _ler_png(arq):
    """PNG -> (w, h, linhas RGB) com os 5 filtros do formato (os moldes vêm do _png e do PIL)."""
    import zlib
    with open(arq, "rb") as f:
        dado = f.read()
    w, h, prof, tipo = struct.unpack(">IIBB", dado[16:26])
    cru, k = b"", 8
    while k < len(dado):
        n = struct.unpack(">I", dado[k:k + 4])[0]
        if dado[k + 4:k + 8] == b"IDAT":
            cru += dado[k + 8:k + 8 + n]
        k += 12 + n
    bpp = {2: 3, 6: 4}[tipo]
    px, st, ant, out = zlib.decompress(cru), w * bpp, bytearray(w * bpp), []
    for y in range(h):
        f, lin = px[y * (st + 1)], bytearray(px[y * (st + 1) + 1:(y + 1) * (st + 1)])
        for x in range(st):
            a = lin[x - bpp] if x >= bpp else 0
            b = ant[x]
            c = ant[x - bpp] if x >= bpp else 0
            if f == 1: lin[x] = (lin[x] + a) & 255
            elif f == 2: lin[x] = (lin[x] + b) & 255
            elif f == 3: lin[x] = (lin[x] + (a + b) // 2) & 255
            elif f == 4:
                pp = a + b - c; pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                lin[x] = (lin[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out.append([(lin[x], lin[x + 1], lin[x + 2]) for x in range(0, st, bpp)])
        ant = lin
    return w, h, out


def _parecido(cel, apiid):
    """Diferença média entre a casa (BGRA) e o desenho guardado do item: mesmo item fica baixo, outro item 40+."""
    arq = os.path.join(PASTA_MOLDES, apiid + ".png")
    if not os.path.exists(arq):
        return None
    try:
        w, h, rgb = _ler_png(arq)
        lado = int((len(cel) // 4) ** 0.5)
        soma = cont = 0
        for yy in range(8, min(h, lado) - 8, 2):
            for xx in range(8, min(w, lado) - 8, 2):
                r, g, b = rgb[yy][xx]
                k = (yy * lado + xx) * 4
                soma += abs(r - cel[k + 2]) + abs(g - cel[k + 1]) + abs(b - cel[k])
                cont += 3
        return soma / max(1, cont)
    except Exception:
        return None


def ler_casa_do_mouse(area, col, lin, mx, my=None):
    """Só enquanto lê (item ainda sem preço): as etiquetas embaixo do balão saem da frente e voltam logo."""
    CAMADA.update(lendo=(area, col, lin), mudou=time.time())
    time.sleep(0.2)             # dá tempo de redesenhar sem elas
    try:
        return _ler_casa_do_mouse(area, col, lin, mx, my)
    finally:
        CAMADA.update(lendo=None, mudou=time.time())


def _ler_casa_do_mouse(area, col, lin, mx, my=None):
    gx, gy, p = GRADES[area][:3]
    x0, y0, lado = int(round(gx + col * p)), int(round(gy + lin * p)), int(p)
    if my is None:
        my = y0 + lado // 2
    cel = capturar(x0, y0, lado, lado)
    rx, ry = max(0, mx - 480), max(0, my - 760)
    linhas = ocr_regiao(rx, ry, min(1920, mx + 480) - rx, min(1080, my + 300) - ry)
    achado = _titulo_do_balao(linhas, mx, my)
    if not achado:
        return None
    # 2ª leitura: o balão do item anterior pode estar sumindo; só vale se a mesma leitura se repetir
    time.sleep(0.15)
    de_novo = _titulo_do_balao(ocr_regiao(rx, ry, min(1920, mx + 480) - rx, min(1080, my + 300) - ry), mx, my)
    if not de_novo or de_novo[1] != achado[1]:
        log("leitura incerta, ignorada:", achado[1], "x", de_novo and de_novo[1])
        return None
    _, nome, tit = achado
    apiid = re.sub(r"[^a-z0-9_-]", "", (MERCADO.precos[nome]["id"] or "").lower())
    rotulada = not molde_seguro((area, col, lin))
    dif = None if rotulada else _parecido(cel, apiid)
    if dif is not None and dif > 70:      # só recusa quando é outro desenho com certeza (mesmo item vai até ~55)
        log(f"leitura recusada: li '{nome}' mas a casa não parece o desenho dele (diferença {dif:.0f})")
        return None
    # a pilha: 'Stack Size: 385/1000' logo abaixo do título (os algarismos da casa o realce do mouse apaga)
    qtd = 0
    for l in linhas:
        mm = re.search(r"(?i)(?:stack\s*size|tamanho\s*da\s*pilha)[:\s]*([\d.,]+)\s*/", l["t"])
        if mm and 0 <= l["y0"] - tit["y0"] < 140:
            qtd = int(re.sub(r"\D", "", mm.group(1)) or 0)
    qtd = qtd or ler_pilha(_faixa_da_casa(cel, lado))
    un = preco_real(MERCADO.precos[nome])["ex"] or 0
    if dif is None and not rotulada and not os.path.exists(os.path.join(PASTA_MOLDES, apiid + ".png")):     # 1ª vez desse item: guarda o desenho (com leitura dupla e título colado no mouse)
        try:
            os.makedirs(PASTA_MOLDES, exist_ok=True)
            with open(os.path.join(PASTA_MOLDES, apiid + ".png"), "wb") as f:
                f.write(_png(lado, lado, cel))
        except Exception:
            pass
    log("li no balão:", nome, "x", qtd, "=", round(un * qtd), "ex")
    return {"area": area, "col": col, "lin": lin, "ex": un * qtd, "nome": nome, "qtd": qtd, "lido": True}


def vigia_leitura():
    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    ultima, desde = None, 0
    while CAMADA["ate"] > time.time():
        pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
        casa = None
        for area, (gx, gy, p, C, L) in list(GRADES.items()):
            c, l = int((pt.x - gx) // p), int((pt.y - gy) // p)
            if 0 <= c < C and 0 <= l < L:
                casa = (area, c, l)
        if casa != ultima:
            ultima, desde = casa, time.time()
        elif casa and casa not in LEITURA["feitas"] and time.time() - desde > 0.35:
            LEITURA["feitas"].add(casa)
            try:
                e = ler_casa_do_mouse(*casa, pt.x, pt.y)
                if e:
                    LEITURA["casas"][casa] = e
                    LEITURA["vazias"].discard(casa)
                    CAMADA["mudou"] = time.time()
            except Exception as ex:
                log("leitura falhou:", ex)
        time.sleep(0.1)
    LEITURA["ativa"] = False


def vazias_agora():
    """Item que saiu da casa (jogado fora, mandado pro baú): a etiqueta daquela casa some, as outras ficam."""
    if ritual_ligado():
        return                # item em cinza parece casa vazia
    casas = {(e["area"], e["col"], e["lin"]) for e in etiquetas_atuais()}
    mouse = None if modo_tecla() else casa_do_mouse()
    for area, c, l in casas:
        if (area, c, l) == mouse:
            continue
        gx, gy, p = GRADES[area][:3]
        x0, y0, lado = int(round(gx + c * p)), int(round(gy + l * p)), int(p)
        px = capturar(x0 + 10, y0 + 4, lado - 20, 18)   # acima da etiqueta (y 24+)
        lum = [px[k] + px[k + 1] + px[k + 2] for k in range(0, len(px), 16)]
        m = sum(lum) / len(lum)
        dp = (sum((v - m) ** 2 for v in lum) / len(lum)) ** 0.5
        if dp < 40 and m < 200:          # casa lisa e escura = vazia
            LEITURA.setdefault("vazias", set()).add((area, c, l))
            LEITURA["feitas"].discard((area, c, l))      # item novo ali: lê de novo
            LEITURA["casas"].pop((area, c, l), None)
            LEITURA.get("itens", {}).pop((area, c, l), None)
            CAMADA["mudou"] = time.time()


# ------------------------------------------- item no chão (Ctrl+Alt+I) ---
# Ctrl+C não pega item do chão. Com o mouse no item, o Ctrl+Alt+I lê o balão (uma leitura por tecla) e monta o
# mesmo texto do Ctrl+C: o resto do avaliador trata igual (moeda pelo poe2scout, base, única não identificada).
_CLASSE_SING = {"Staves": "Staff", "Quarterstaves": "Quarterstaff", "Foci": "Focus"}


def _classe_da_linha(t):
    t = t.strip().lower()
    for k in CATEGORIA:
        sing = _CLASSE_SING.get(k) or (k[:-1] if k.endswith("s") else k)
        if t in (k.lower(), sing.lower()):
            return k
    return ""


def _raridade_pela_cor(l):
    """A cor do título diz a raridade: azul mágica, amarelo rara, laranja única, branco comum."""
    x0, y0 = int(l["x0"]), int(l["y0"])
    w, h = max(4, int(l["x1"] - l["x0"])), max(4, int(l["y1"] - l["y0"]))
    px = capturar(x0, y0, w, h)
    rs = gs = bs = n = 0
    for k in range(0, len(px), 4):
        b, g, r = px[k], px[k + 1], px[k + 2]
        if max(r, g, b) > 110:              # só a letra (o fundo do balão é escuro)
            rs += r; gs += g; bs += b; n += 1
    if not n:
        return "Normal"
    r, g, b = rs / n, gs / n, bs / n
    if b > r + 30 and b > g + 15:
        return "Magic"
    if r > 150 and g > 150 and b < r * 0.75:
        return "Rare"
    if r > 120 and g < r * 0.8 and b < r * 0.55:
        return "Unique"
    return "Normal"


def _caixa_normal(t):
    """O balão do jogo vem em CAIXA ALTA no OCR: volta para o jeito do Ctrl+C ('Requires: 63 Str, 63 Dex')."""
    t = t.strip()
    if t.isupper() or t == t.upper():
        t = t[:1].upper() + t[1:].lower()
        t = re.sub(r"\b(str|dex|int)\b", lambda m: m.group(1).capitalize(), t)
    return t


def _nome_normal(t):
    t = t.strip()
    if t == t.upper():
        t = " ".join(w if w.lower() in ("of", "the") else w.capitalize() for w in t.lower().split())
        t = re.sub(r"\b(Of|The)\b", lambda m: m.group(1).lower(), t)
    return t


def jogo_em_foco():
    b = ctypes.create_unicode_buffer(120)
    user32.GetWindowTextW(ctypes.c_void_p(user32.GetForegroundWindow()), b, 120)
    return b.value.strip().lower() == "path of exile 2"


def moeda_do_balao(linhas, mx, my):
    """Nome (do poe2scout) no título do balão aberto. O título vem em maiúsculas; as linhas da lista, não."""
    nome = _linha_do_mouse(linhas, mx, my)      # a casa embaixo do mouse nunca fica tapada: é a mais certa
    if nome:
        return nome
    t = _titulo_do_balao(linhas, mx, my, so_maiusculo=True)
    return t[1] if t else None


def _linha_do_mouse(linhas, mx, my):
    """O nome escrito na própria casa da lista (desenho à esquerda, texto à direita, ~215 px), que pode
    vir em duas linhas ('Ancient Rune of' / 'Retaliation'). Só nome exato ou quase; o mouse tem que estar nela."""
    perto = [l for l in linhas if not l["t"].isupper() and l["x0"] - 46 <= mx <= l["x0"] + 178]
    cand = [(l["t"], l["y0"], l["y1"]) for l in perto]
    cand += [(a["t"] + " " + b["t"], a["y0"], b["y1"]) for a in perto for b in perto
             if 0 < b["y0"] - a["y0"] < 30 and abs(a["x0"] - b["x0"]) < 15]
    achados = []
    for txt, y0, y1 in cand:
        if not y0 - 14 <= my <= y1 + 14:
            continue
        m = nome_da_troca(txt)
        if m:
            achados.append((abs((y0 + y1) / 2 - my), m))
    return min(achados)[1] if achados else None


def copiar_pelo_balao():
    """Ctrl+C onde o jogo não copia (lista do Currency Exchange): uma leitura do balão embaixo do mouse."""
    mx, my = mouse_xy()
    if not (0 <= mx < 1920 and 0 <= my < 1080):
        return
    MERCADO.atualizar()
    JANELINHA["esconder"] = True        # a janelinha do item anterior podia tapar a lista
    time.sleep(0.3)
    x0, y0 = max(0, mx - 700), max(0, my - 750)
    nome = moeda_do_balao(ocr_regiao(x0, y0, min(1920 - x0, 1400), min(1080 - y0, 1150)), mx, my)
    if not nome:
        log("Ctrl+C sem cópia do jogo: não achei moeda no balão")
        return
    bonito = (nomes_da_troca().get(nome) or
              (" ".join(w.capitalize() if w not in ("of", "the") else w for w in nome.split()),))[0]
    log("Ctrl+C pelo balão:", nome)
    novo_item(f"Item Class: Stackable Currency\nRarity: Currency\n{bonito}\n--------\nStack Size: 1/1", da_tela=True)


def vigia_ctrl_c():
    """Só escuta a tecla (não tira o Ctrl+C de ninguém). Se o jogo copiou, a área de transferência muda e não faz nada."""
    antes = False
    seq = user32.GetClipboardSequenceNumber()
    while True:
        time.sleep(0.03)
        agora = bool(user32.GetAsyncKeyState(0x43) & 0x8000 and user32.GetAsyncKeyState(0x11) & 0x8000)
        if not agora or antes:
            antes = agora
            seq = user32.GetClipboardSequenceNumber()
            continue
        antes = True
        try:
            if not jogo_em_foco():
                continue
            time.sleep(0.4)
            if user32.GetClipboardSequenceNumber() == seq:
                copiar_pelo_balao()
        except Exception as e:
            log("erro no Ctrl+C pelo balão:", e)


def ler_item_do_chao():
    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
    mx, my = pt.x, pt.y
    x0, y0 = max(0, mx - 700), max(0, my - 750)
    linhas = ocr_regiao(x0, y0, min(1920 - x0, 1400), min(1080 - y0, 1150))
    # 1) moeda/runa/essência: o nome está no poe2scout
    t = _titulo_do_balao(linhas, mx, my)
    if t:
        _, nome, l = t
        pilha = 1
        for o in linhas:
            m = re.search(r"(?i)(?:stack size|tamanho da pilha)[:\s]*([\d.,]+)", o["t"])
            if m and abs(o["y0"] - l["y0"]) < 200:
                pilha = int(re.sub(r"[.,]", "", m.group(1)) or 1)
        nome_bonito = " ".join(w.capitalize() if w not in ("of", "the") else w for w in nome.split())
        texto = f"Item Class: Stackable Currency\nRarity: Currency\n{nome_bonito}\n--------\nStack Size: {pilha}/{pilha}"
        log("chão:", nome, "x", pilha)
        novo_item(texto)
        return
    # 2) equipamento: o título tem uma base conhecida; a linha com o tipo (Shield, Bow...) logo abaixo
    base_do_nome("")                    # carrega a lista das bases
    tipos = {b.lower(): b for b in _TIPOS}
    melhor = None
    for i, l in enumerate(linhas):
        txt = re.sub(r"[^A-Za-z' -]", "", l["t"]).strip()
        b = tipos.get(txt.lower()) or base_do_nome(txt.title())
        if not b:
            continue
        cx, cy = (l["x0"] + l["x1"]) / 2, (l["y0"] + l["y1"]) / 2
        dist = abs(cy - my) + abs(cx - mx) * 0.3
        if not melhor or dist < melhor[0]:
            melhor = (dist, l, b, txt)
    if not melhor:
        log("chão: não achei o balão do item perto do mouse")
        CAMADA["mudou"] = time.time()
        return
    _, tl, base, txt = melhor
    rar = _raridade_pela_cor(tl)
    cx = (tl["x0"] + tl["x1"]) / 2
    # o balão: as linhas embaixo do título, centradas nele
    corpo = sorted((o for o in linhas if o["y0"] > tl["y0"] + 5 and o["y0"] < tl["y0"] + 700
                    and abs((o["x0"] + o["x1"]) / 2 - cx) < 260), key=lambda o: o["y0"])
    acima = [o for o in linhas if tl["y0"] - 45 < o["y0"] < tl["y0"] - 5 and abs((o["x0"] + o["x1"]) / 2 - cx) < 200]
    nome = _nome_normal(acima[-1]["t"]) if acima and rar in ("Rare", "Unique") else ""
    txt = _nome_normal(txt)
    classe = next((c for c in (_classe_da_linha(o["t"]) for o in corpo[:3]) if c), "")
    cab = f"Item Class: {classe}\nRarity: {rar}\n" + (f"{nome}\n{base}" if nome else txt if rar == "Magic" else base)
    corpo = [o for o in corpo if not re.fullmatch(r"[\d\s.,]+", o["t"].strip())]   # número solto = pilha do inventário ao lado
    nao_ident = any("unidentified" in o["t"].lower() for o in corpo) or (rar == "Unique" and not nome)
    corpo = [o for o in corpo if "unidentified" not in o["t"].lower()]
    texto = cab + "\n--------\n" + "\n".join(_caixa_normal(o["t"]) for o in corpo if not _classe_da_linha(o["t"]))
    if nao_ident:
        texto += "\n--------\nUnidentified"     # única não identificada: o nome no chão é só a base
    log("chão:", rar, nome or txt, "/", base, "classe", classe or "?")
    novo_item(texto)


def inventario_ou_chao():
    """Mouse em cima da grade, mas o inventário pode estar fechado (a grade do baú cobre meia tela)."""
    if letreiro_inventario():
        iniciar_leitura()
    else:
        ler_item_do_chao()


def mouse_na_grade():
    """Com o mouse num item o balão pode cobrir o letreiro INVENTORY: aí não conta como 'fechou'."""
    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
    return any(0 <= (pt.x - gx) // p < C and 0 <= (pt.y - gy) // p < L for gx, gy, p, C, L in list(GRADES.values()))


def casa_do_mouse():
    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    pt = Pt(); user32.GetCursorPos(ctypes.byref(pt))
    for area, (gx, gy, p, C, L) in list(GRADES.items()):
        c, l = int((pt.x - gx) // p), int((pt.y - gy) // p)
        if 0 <= c < C and 0 <= l < L:
            return (area, c, l)
    return None


TOPO_BAU = (180, 58, 300, 26)      # faixa do alto da janela do baú (tela 1920x1080)


def tirar_area(area):
    CAMADA["casas"] = [e for e in CAMADA["casas"] if e["area"] != area]
    for d in (LEITURA["casas"], LEITURA.get("itens", {})):
        for k in [k for k in d if k[0] == area]:
            d.pop(k, None)
    LEITURA["feitas"] = {k for k in LEITURA["feitas"] if k[0] != area}
    CAMADA["mudou"] = time.time()
    log("baú fechado: etiquetas do baú tiradas")


def ligar_casa(item):
    """Ctrl+C com as etiquetas no ar: o preço daquele item fica em cima da casa dele."""
    casa = casa_do_mouse()
    mid = (item.get("preco") or {}).get("moeda")
    if casa and mid and modo_tecla():
        PENDENTES[casa] = mid           # 2ª cópia de uma moeda também ensina o desenho
    if CAMADA["ate"] > time.time():
        if casa and casa[0] == "rit":       # item grande: a etiqueta fica na 1ª casa dele, não onde está o mouse
            for e in CAMADA["casas"]:
                if e["area"] == "rit" and 0 <= casa[1] - e["col"] < e.get("w", 1) and 0 <= casa[2] - e["lin"] < e.get("h", 1):
                    casa = ("rit", e["col"], e["lin"])
                    break
        if casa:
            LEITURA.setdefault("itens", {})[casa] = item
            LEITURA.setdefault("vazias", set()).discard(casa)
            CAMADA["mudou"] = time.time()


def etiquetas_atuais():
    d = {(e["area"], e["col"], e["lin"]): e for e in CAMADA["casas"]}
    d.update(LEITURA["casas"])
    for casa, item in list(LEITURA.get("itens", {}).items()):
        p = item.get("preco") or {}
        if p.get("estado") == "ok":
            d[casa] = {"area": casa[0], "col": casa[1], "lin": casa[2], "ex": p.get("ex") or 0, "lido": True,
                       "unico": item["lido"].get("raridade") == "Unique"}
    for casa in LEITURA.get("vazias", ()):
        d.pop(casa, None)
    return list(d.values())


# DOIS MODOS (ele alterna com Ctrl+Alt+M, fica salvo no perfil):
#  'mouse' = o de sempre: Ctrl+Alt+I e passar o mouse; o programa lê o balão sozinho e vê quando o inventário fecha.
#  'tecla' = dentro da regra da GGG (ler a tela só 1 vez por tecla): Ctrl+Alt+I tira UMA foto (liga/atualiza; 2 toques
#            rápidos desliga) e cada item ganha etiqueta pelo Ctrl+C do jogo. Os símbolos e o reconhecimento são os mesmos.
def modo_tecla():
    return PERFIL.get("modo_leitura", "mouse") == "tecla"


PENDENTES = {}      # modo tecla: casa -> moeda copiada cujo desenho sai no próximo Ctrl+Alt+I


def leitura_do_toque(nova):
    """Modo tecla: um toque no Ctrl+Alt+I = uma leitura da tela."""
    if nova:
        LEITURA.update(casas={}, feitas=set(), ativa=True, itens={}, vazias=set())
    CAMADA.update(esconder=True, mudou=time.time())
    time.sleep(0.25)            # as etiquetas saem da frente antes da foto
    try:
        for casa, apiid in list(PENDENTES.items()):
            gx, gy, pp = GRADES[casa[0]][:3]
            x0, y0, lado = int(round(gx + casa[1] * pp)), int(round(gy + casa[2] * pp)), int(pp)
            try:
                os.makedirs(PASTA_MOLDES, exist_ok=True)
                with open(os.path.join(PASTA_MOLDES, re.sub(r"[^a-z0-9_-]", "", apiid.lower()) + ".png"), "wb") as f:
                    f.write(_png(lado, lado, capturar(x0, y0, lado, lado)))
                log("aprendi o desenho de", apiid)
            except Exception:
                pass
        PENDENTES.clear()
        if not nova:
            vazias_agora()
        if CAMADA.get("toque"):
            CAMADA.update(ate=time.time() + 1200)
            inventario_na_tela()
    finally:
        CAMADA.update(esconder=False, mudou=time.time())


def trocar_modo():
    PERFIL["modo_leitura"] = "mouse" if modo_tecla() else "tecla"
    with open(ARQ_PERFIL, "w", encoding="utf-8") as f:
        json.dump(PERFIL, f, ensure_ascii=False, indent=1)
    CAMADA.update(ate=0, mudou=time.time())
    texto = ("MODO TECLA: Ctrl+Alt+I tira a foto (de novo = atualiza, 2x rápido = desliga); Ctrl+C no item põe a etiqueta"
             if modo_tecla() else "MODO MOUSE: Ctrl+Alt+I e passa o mouse nos itens (como antes)")
    log("modo de leitura:", PERFIL["modo_leitura"])
    lido = {"classe": "Aviso", "raridade": "Currency", "nome": "Modo de leitura", "base": "Modo de leitura",
            "ilvl": 0, "nivel_req": 0, "req": {}, "pilha": 1, "mods": [], "corrompido": False, "outros": [],
            "prop": {}, "prefixos": 0, "sufixos": 0, "com_cab": False, "texto_mods": ""}
    item = {"id": f"{int(time.time() * 1000)}", "hora": time.time(), "texto": "MODO", "lido": lido,
            "preco": {"estado": "ok", "ex": None, "texto": texto, "tela": True}}
    item["cor"] = cor_do_item(item)
    item["grupo"], item["motivo"] = "moeda", texto
    avisar(item, mover=True)


def iniciar_leitura():
    if modo_tecla():
        CAMADA["toque"] = time.time()
        threading.Thread(target=leitura_do_toque, args=(True,), daemon=True).start()
        return
    LEITURA.update(casas={}, feitas=set(), ativa=True, itens={}, vazias=set())
    CAMADA.update(casas=[], ate=time.time() + 1200, mudou=time.time())   # até fechar o inventário (ou 20 min)
    threading.Thread(target=vigia_leitura, daemon=True).start()
    threading.Thread(target=inventario_na_tela, daemon=True).start()


def ler_ritual():
    """Ctrl+Alt+I com a janela do Ritual aberta: um toque = uma foto. Reroll: aperta de novo."""
    LEITURA.update(casas={}, feitas=set(), itens={}, vazias=set())
    CAMADA.update(casas=[], esconder=True, mudou=time.time())
    time.sleep(0.25)          # as etiquetas saem da frente antes da foto
    try:
        usar_grades(True)
        CAMADA["ate"] = time.time() + 600
        inventario_na_tela(ritual=True)
    finally:
        CAMADA.update(esconder=False, mudou=time.time())


def toque_inventario(hora):
    """Ctrl+Alt+I: Ritual aberto = favores; senão, inventário/baú ou item no chão, como sempre."""
    if ritual_aberto():
        return ler_ritual()
    if ritual_ligado():       # o Ritual fechou: as etiquetas dele saem e o toque vale para o resto
        CAMADA.update(ate=0, casas=[], mudou=time.time())
        LEITURA.update(casas={}, feitas=set(), itens={}, vazias=set())
        usar_grades(False)
    if modo_tecla():
        if hora - CAMADA.get("toque", 0) < 1.0 and CAMADA["ate"] > time.time():
            CAMADA.update(ate=0, mudou=time.time(), toque=0)     # 2 toques rápidos: desliga
        else:
            CAMADA["toque"] = hora
            leitura_do_toque(CAMADA["ate"] <= time.time())
    elif not mouse_na_grade():
        ler_item_do_chao()                           # item no chão
    elif CAMADA["ate"] > time.time():
        CAMADA.update(ate=0, mudou=time.time())      # 2º toque: tira as etiquetas
    else:
        inventario_ou_chao()


def toque_seguro(hora):
    try:
        toque_inventario(hora)
    except Exception as e:
        log("erro no Ctrl+Alt+I:", e)


def vigia_atalho():
    """Ctrl+Alt+P lê a escolha da tela; Ctrl+Alt+I soma as moedas do inventário/baú (o jogo em foco também)."""
    MOD = 0x0002 | 0x0001 | 0x4000      # Ctrl + Alt + sem repetição
    if not user32.RegisterHotKey(None, 7, MOD, ord("P")):
        log("não consegui registrar Ctrl+Alt+P (outro programa usa?)")
    if not user32.RegisterHotKey(None, 8, MOD, ord("I")):
        log("não consegui registrar Ctrl+Alt+I (outro programa usa?)")
    if not user32.RegisterHotKey(None, 9, MOD, ord("M")):
        log("não consegui registrar Ctrl+Alt+M (outro programa usa?)")
    if not user32.RegisterHotKey(None, 10, MOD, ord("E")):
        log("não consegui registrar Ctrl+Alt+E (outro programa usa?)")
    msg = ctypes.create_string_buffer(64)
    while user32.GetMessageW(msg, None, 0, 0) != 0:
        if int.from_bytes(msg.raw[8:12], "little") == 0x0312:   # WM_HOTKEY (o campo message, em 64 bits)
            qual = int.from_bytes(msg.raw[16:24], "little")      # wParam = o id do atalho
            try:
                if qual == 10:
                    marcar_equipado()
                elif qual == 9:
                    trocar_modo()
                elif qual == 8:
                    threading.Thread(target=toque_seguro, args=(time.time(),), daemon=True).start()
                else:
                    escolha_na_tela()
            except Exception as e:
                log("erro lendo a tela:", e)

# ------------------------------------------------------ página ---

class Pagina(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, cod, corpo, tipo="application/json; charset=utf-8"):
        b = corpo if isinstance(corpo, bytes) else corpo.encode("utf-8")
        self.send_response(cod)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            with open(os.path.join(PASTA, "pagina.html"), encoding="utf-8") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/bases":
            d = MERCADO.divine() or 200
            lista = sorted(({"base": b, **v} for b, v in BASES.items() if v.get("ex", 0) >= VALIOSA_EX),
                           key=lambda x: -x["ex"])
            return self.responder(200, json.dumps({"bases": lista, "divine": d, "mapa": ESTADO_MAPA,
                                                   "corte": VALIOSA_EX}, ensure_ascii=False))
        if u.path == "/api/itens":
            with TRAVA:
                lista = [{"id": x["id"], "hora": x["hora"], "nome": x["lido"]["nome"], "base": x["lido"]["base"],
                          "raridade": x["lido"]["raridade"], "classe": x["lido"]["classe"],
                          "ilvl": x["lido"]["ilvl"], "nivel": x["lido"]["nivel_req"], "pilha": x["lido"]["pilha"],
                          "mods": [m["texto"] for m in x["lido"]["mods"]][:8],
                          "corrompido": x["lido"]["corrompido"],
                          "grupo": x.get("grupo", "lixo"), "motivo": x.get("motivo", ""),
                          "preco": x.get("preco")} for x in ITENS]
            return self.responder(200, json.dumps({"itens": lista, "divine": MERCADO.divine(), "liga": LIGA,
                                                   "fila": len(FILA), "perfil": PERFIL}, ensure_ascii=False))
        self.responder(404, "{}")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/api/limpar":
            with TRAVA:
                ITENS.clear()
            salvar()
            return self.responder(200, "{}")
        if u.path == "/api/remover":
            iid = q.get("id", [""])[0]
            with TRAVA:
                ITENS[:] = [x for x in ITENS if x["id"] != iid]
            salvar()
            return self.responder(200, "{}")
        if u.path == "/api/reavaliar":
            iid = q.get("id", [""])[0]
            with TRAVA:
                item = next((x for x in ITENS if x["id"] == iid), None)
            if item:
                item["preco"] = None
                avaliar(item)
            return self.responder(200, "{}")
        if u.path == "/api/grupo":
            iid, g = q.get("id", [""])[0], q.get("g", [""])[0]
            with TRAVA:
                for x in ITENS:
                    if x["id"] == iid:
                        x["grupo"], x["motivo"] = g, "posto por ti"
            salvar()
            return self.responder(200, "{}")
        self.responder(404, "{}")


def ja_rodando():
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORTA}/api/itens", timeout=1)
        return True
    except Exception:
        return False


# --------------------------------------------- mapa das bases valiosas ---
# Consulta no trade (compra imediata) o preço de cada base BRANCA, uma a cada 40 s, só quando tu não está
# avaliando nada. Base cara = vira única cara no Orb of Chance ou é base de craft. Atualiza 1x por dia.

ARQ_BASES = os.path.join(DADOS, "bases.json")
BASES = ler_json(ARQ_BASES, {})          # base -> {"ex", "n", "quando", "grupo"}
ESTADO_MAPA = {"total": 0, "feitas": 0, "rodando": False}
ULTIMA_COPIA = {"t": 0}
ORDEM_GRUPOS = ["accessory", "jewel", "flask", "weapon", "armour"]
INTERVALO_MAPA = 40      # folga na cota do trade para o Ctrl+Alt+C dele e o Exiled Exchange
VALIOSA_EX = 50          # a partir daqui a base ganha destaque no filtro


def lista_bases():
    d = ler_json(os.path.join(DADOS, "items_trade.json"), None)
    if not d or time.time() - os.path.getmtime(os.path.join(DADOS, "items_trade.json")) > 7 * 86400:
        d = http(TRADE + "/data/items", politica="data") or d
        if d:
            gravar_json(os.path.join(DADOS, "items_trade.json"), d)
    if not d:
        return []
    saida = []
    for passada in (0, 1):     # 1ª passada: bases normais; 2ª: as variações rúnicas
        for g in ORDEM_GRUPOS:
            grupo = next((x for x in d.get("result", []) if x["id"] == g), None)
            for e in (grupo or {}).get("entries", []):
                if e.get("name") or not e.get("type"):
                    continue
                runica = e["type"].startswith(("Runeforged ", "Runemastered "))
                if runica == bool(passada):
                    saida.append((e["type"], g))
    return saida


def precificar_base(base):
    q = consulta_base({"type_filters": {"filters": {"rarity": {"option": "normal"}}},
                       "misc_filters": {"filters": {"corrupted": {"option": "false"}}}})
    q["query"]["type"] = base
    res = buscar_trade(q)
    if not res:
        return None
    p = res["precos"]
    return {"ex": round(p[0], 2) if p else 0, "n": res["total"], "quando": time.time()}


def mapeador():
    time.sleep(30)
    while True:
        bases = lista_bases()
        ESTADO_MAPA.update(total=len(bases), rodando=True)
        feitas = sum(1 for b, _ in bases if time.time() - BASES.get(b, {}).get("quando", 0) < 86400)
        ESTADO_MAPA["feitas"] = feitas
        novas = 0
        for base, grupo in bases:
            if time.time() - BASES.get(base, {}).get("quando", 0) < 86400:
                continue
            # espera tu parar de avaliar: fila vazia, nada copiado há 90 s, trade sem pausa
            while FILA or time.time() - ULTIMA_COPIA["t"] < 90 or time.time() < LIM.bloqueio:
                time.sleep(5)
            try:
                r = precificar_base(base)
            except Exception as e:
                log("mapa: erro em", base, e)
                r = None
            if r:
                r["grupo"] = grupo
                BASES[base] = r
                feitas += 1
                novas += 1
                ESTADO_MAPA["feitas"] = feitas
                if r["ex"] >= VALIOSA_EX:
                    log(f"mapa: base valiosa {base} = {fmt_ex(r['ex'])} ({r['n']} à venda)")
                gravar_json(ARQ_BASES, BASES)     # guarda cada uma: fechar o programa não perde nada

                if novas % 25 == 0:
                    gerar_filtro()
            time.sleep(INTERVALO_MAPA)
        gravar_json(ARQ_BASES, BASES)
        if novas:
            gerar_filtro()
        ESTADO_MAPA["rodando"] = False
        time.sleep(3600)

# ----------------------------------------------------- o filtro do jogo ---

PASTA_FILTROS = next((p for p in (os.path.expanduser(r"~\OneDrive\Documentos\My Games\Path of Exile 2"),
                                  os.path.expanduser(r"~\Documents\My Games\Path of Exile 2"))
                      if os.path.isdir(p)), None)
FILTRO_BASE = "NeverSink's filter 2 - 4-VERY-STRICT.filter"   # nível 87, endgame (09/12; antes Strict)
FILTRO_SAIDA = "Tieta - raio estrito.filter"

BLOCO_BUILD = """
Show # Tieta: WAYSTONE 15-16 = o farm (rara/corrompida aparece igual)
	Class == "Waystones"
	WaystoneTier >= 15
	SetFontSize 45
	SetTextColor 255 255 255 255
	SetBorderColor 28 200 180 255
	SetBackgroundColor 6 60 56 240
	PlayEffect Cyan
	MinimapIcon 0 Cyan Square

Show # Tieta: Vaal Orb (Vaal na waystone 15 pode virar 16)
	BaseType == "Vaal Orb"
	SetFontSize 44
	SetTextColor 255 255 255 255
	SetBorderColor 220 60 60 255
	SetBackgroundColor 80 10 10 240
	PlayEffect Red
	MinimapIcon 1 Red Circle

Show # Tieta: waystone até tier 12 = pequena (no 87 não compensa rodar)
	Class == "Waystones"
	WaystoneTier <= 12
	Corrupted False
	SetFontSize 30

Show # Tieta: arco/aljava RARO item level 81+ (o resto do raro é ruído no 87)
	Class == "Bows" "Quivers"
	Rarity Rare
	ItemLevel >= 81
	SetFontSize 42
	SetTextColor 255 255 255 255
	SetBorderColor 28 200 180 255
	SetBackgroundColor 6 60 56 220
	MinimapIcon 2 Cyan Star

Show # Tieta: GEMINI BOW (a base do teu arco: flecha extra) para craftar
	BaseType == "Gemini Bow"
	Rarity Normal Magic Rare
	ItemLevel >= 80
	SetFontSize 45
	SetTextColor 255 255 255 255
	SetBorderColor 28 200 180 255
	SetBackgroundColor 6 90 84 245
	PlayEffect Cyan
	MinimapIcon 0 Cyan Star

Show # Tieta: Warding Rune (algumas valem 2-15 div)
	BaseType "Warding Rune"
	SetFontSize 45
	SetTextColor 255 255 255 255
	SetBorderColor 255 140 60 255
	SetBackgroundColor 90 40 10 240
	PlayEffect Orange
	MinimapIcon 0 Orange Diamond

Show # Tieta: Catalyst (20-500 ex; o Refined vale divines)
	BaseType "Catalyst"
	SetFontSize 44
	SetTextColor 255 255 255 255
	SetBorderColor 200 120 255 255
	SetBackgroundColor 50 20 80 240
	PlayEffect Purple
	MinimapIcon 1 Purple Diamond

Show # Tieta: Wombgift (Lavish = moeda/Catalyst na Genesis Tree)
	BaseType "Wombgift"
	SetFontSize 42
	SetTextColor 255 220 255 255
	SetBorderColor 200 120 255 255
	PlayEffect Purple Temp
	MinimapIcon 1 Purple Circle

Show # Tieta: Greater Iron Rune (vai no arco e no peito)
	BaseType == "Greater Iron Rune"
	SetFontSize 40
	SetBorderColor 28 200 180 255
	MinimapIcon 2 Cyan Triangle
"""


def _nomes(lista):
    return " ".join('"' + b.replace('"', '') + '"' for b in sorted(lista))


def gerar_filtro():
    """Refaz o filtro: destaques da build + bases brancas valiosas do mapa + o NeverSink Strict."""
    if not PASTA_FILTROS:
        return
    orig = os.path.join(PASTA_FILTROS, FILTRO_BASE)
    if not os.path.exists(orig):
        log("filtro: não achei", FILTRO_BASE)
        return
    d = MERCADO.divine() or 200
    caras = [b for b, v in BASES.items() if v.get("ex", 0) >= d * 0.8]
    boas = [b for b, v in BASES.items() if VALIOSA_EX <= v.get("ex", 0) < d * 0.8]
    blocos = ["#" + "=" * 110,
              "# TIETA - feito pelo avaliador (" + time.strftime("%d/%m %H:%M") + "). Vem antes do NeverSink.",
              "#" + "=" * 110, BLOCO_BUILD]
    if caras:
        blocos.append(f"""Show # Tieta: BASE BRANCA que vale 1 divine ou mais (mapa do avaliador)
	Rarity Normal
	Corrupted False
	BaseType == {_nomes(caras)}
	SetFontSize 45
	SetTextColor 255 255 255 255
	SetBorderColor 127 178 255 255
	SetBackgroundColor 20 40 90 240
	PlayEffect Blue
	MinimapIcon 0 Blue Diamond
""")
    if boas:
        blocos.append(f"""Show # Tieta: base branca que vale {VALIOSA_EX} ex ou mais (mapa do avaliador)
	Rarity Normal
	Corrupted False
	BaseType == {_nomes(boas)}
	SetFontSize 40
	SetTextColor 220 235 255 255
	SetBorderColor 127 178 255 255
	MinimapIcon 2 Blue Diamond
""")
    with open(orig, encoding="utf-8-sig") as f:
        linhas = f.read().splitlines()
    i = next((n for n, l in enumerate(linhas) if l.startswith("Show")), 0)
    texto = "\n".join(linhas[:i] + "\n".join(blocos).splitlines() + [""] + linhas[i:]) + "\n"
    destino = os.path.join(PASTA_FILTROS, FILTRO_SAIDA)
    with open(destino + ".tmp", "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(destino + ".tmp", destino)
    log(f"filtro: refeito com {len(caras)} bases de 1 div+ e {len(boas)} de {VALIOSA_EX} ex+")


# ------------------------------------------------- janelinha no mouse ---

ROTULO = {"pra_ti": ("LUXO PRA TI", "#1cc8b4"), "vender": ("LUXO PRA VENDER", "#7fb2ff"),
          "lixo": ("LIXO", "#e0706a"), "moeda": ("MOEDA", "#c9d6d4"), "avaliando": ("AVALIANDO...", "#c9d6d4")}
ULTIMO = {"id": None, "mudou": 0, "mover": False}


def avisar(item, mover=False):
    ULTIMO["id"] = item["id"]
    if mover:
        ULTIMO["mover"] = True
    ULTIMO["mudou"] = time.time()
    if any(x is item for x in LEITURA.get("itens", {}).values()):
        CAMADA["mudou"] = time.time()       # o preço chegou depois do Ctrl+C: redesenha a etiqueta da casa


class _Ret(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]


class _InfoMon(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _Ret), ("rcWork", _Ret), ("dwFlags", ctypes.c_ulong)]


def area_do_monitor(x, y):
    """Área útil (sem a barra de tarefas) do monitor onde está o mouse."""
    try:
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        h = user32.MonitorFromPoint(ctypes.c_longlong((y << 32) | (x & 0xFFFFFFFF)), 2)
        mi = _InfoMon()
        mi.cbSize = ctypes.sizeof(_InfoMon)
        user32.GetMonitorInfoW(ctypes.c_void_p(h), ctypes.byref(mi))
        r = mi.rcWork
        return r.l, r.t, r.r, r.b
    except Exception:
        return 0, 0, 1920, 1040


def num(v):
    return f"{v:.1f}".rstrip("0").rstrip(".") if v < 10 else f"{v:,.0f}".replace(",", ".")


def partes_preco(p):
    """O preço como ícone + número: [(img, apiid) | (txt, texto) | (pequeno, texto)]."""
    ex = p.get("ex")
    if ex is None or p.get("estado") != "ok":
        return []
    d = MERCADO.divine()

    def valor(v):
        moeda, n = vendavel(v)
        if moeda == "divine":
            return [("img", "divine"), ("txt", str(n)), ("pequeno", "~"), ("img", "exalted"), ("pequeno", num(v))]
        return [("img", "exalted"), ("txt", str(n))]
    if p.get("moeda"):
        return [("img", p["moeda"]), ("txt", f"×{p.get('pilha', 1)}"), ("pequeno", "=")] + valor(ex)
    if ex == 0:
        return [("txt", "ninguém vendendo")]
    if (p.get("texto") or "").startswith("SEM IGUAL"):
        return [("pequeno", "mais de")] + valor(ex)
    if ex < 2 and not p.get("raro"):     # 1 ex = o piso do trade: na prática não vende
        return [("txt", "LIXO"), ("pequeno", "(o piso do trade, ~1 ex)")]
    return valor(ex)



def raridade_mercado(p):
    """Uma linha: o item é RARO ou COMUM no mercado (pelo número de iguais à venda)."""
    if not p or p.get("estado") != "ok":
        return (p or {}).get("texto", "")[:80] if p else ""
    t = p.get("texto") or ""
    if t.startswith("SEM IGUAL") or (p.get("raro") and not p.get("n_iguais") and p.get("estimado")):
        return "RARO · ninguém vende igual (vale acima do preço)"
    n = p.get("n_iguais") if p.get("n_iguais") is not None else p.get("n")
    if n is None:
        return ""
    if (p.get("ex") or 0) < 20 and p.get("raro") is not None and not p.get("estimado"):
        # 01/01 (ele, num peito de 3 ex): "RARO" em destaque faz guardar lixo. Pouca gente anuncia porque não paga o anúncio
        return "BARATO · pouca procura" if n <= 5 else f"BARATO · {n if n < 10000 else '10 mil+'} à venda"
    if n <= 5:
        return f"RARO · só {n} igua{'l' if n == 1 else 'is'} à venda"
    if n <= 50:
        return f"POUCO COMUM · {n} à venda"
    return f"COMUM · {n if n < 10000 else '10 mil+'} à venda"

def janelinha():
    import tkinter as tk

    class Pt(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    raiz = tk.Tk()
    raiz.withdraw()
    raiz.overrideredirect(True)
    raiz.attributes("-topmost", True)
    raiz.attributes("-alpha", 0.94)
    raiz.configure(bg="#061012")
    quadro = tk.Frame(raiz, bg="#061012", highlightthickness=1, highlightbackground="#1cc8b4", padx=9, pady=5)
    quadro.pack()
    l_raridade = tk.Label(quadro, bg="#061012", fg="#8fb5b0", font=("Segoe UI", 7, "bold"), justify="left")
    l_nome = tk.Label(quadro, bg="#061012", fg="#e6f4f2", font=("Segoe UI", 9, "bold"), justify="left", wraplength=260)
    l_grupo = tk.Label(quadro, bg="#061012", font=("Segoe UI", 16, "bold"), justify="left")
    l_preco = tk.Label(quadro, bg="#061012", fg="#e6f4f2", font=("Segoe UI", 12), justify="left", wraplength=420)
    l_motivo = tk.Label(quadro, bg="#061012", fg="#8fb5b0", font=("Segoe UI", 10), justify="left", wraplength=420)
    linha_preco = tk.Frame(quadro, bg="#061012")
    l_troca = tk.Label(quadro, bg="#061012", font=("Segoe UI", 15, "bold"), justify="left", wraplength=420)
    l_troca_frase = tk.Label(quadro, bg="#061012", fg="#e6f4f2", font=("Segoe UI", 11), justify="left", wraplength=420)
    for w in (l_raridade, l_nome, l_troca, l_troca_frase, l_grupo, linha_preco, l_preco, l_motivo):
        w.pack(anchor="w")
    fotos = {}

    def imagem(apiid):
        """Ícone da moeda em ~32 px (guardado para o tk não apagar)."""
        if apiid in fotos:
            return fotos[apiid]
        arq = icone(apiid) if os.path.exists(os.path.join(PASTA_ICONES, apiid + ".png")) else None
        if not arq:
            threading.Thread(target=icone, args=(apiid,), daemon=True).start()
            return None
        try:
            img = tk.PhotoImage(file=arq)
            fotos[apiid] = img.zoom(3).subsample(max(1, round(img.width() * 3 / 22)))
        except Exception as e:
            log("imagem", apiid, e)
            fotos[apiid] = None
        return fotos[apiid]

    def imagem_grande(apiid):
        """O ícone da moeda em ~32 px, para o preço."""
        ch = ("g", apiid)
        if not fotos.get(ch):
            if not imagem(apiid):
                return None
            im = tk.PhotoImage(file=os.path.join(PASTA_ICONES, apiid + ".png"))
            fotos[ch] = im.zoom(3).subsample(max(1, round(im.width() * 3 / 32)))
        return fotos[ch]
    caixa_mods = tk.Frame(quadro, bg="#061012")
    caixa_mods.pack(anchor="w", pady=(6, 0))
    estado = {"visto": 0, "id": None, "ate": 0}
    # janela que não rouba o foco do jogo (sem ativar, fora da barra de tarefas, sempre por cima)
    raiz.update_idletasks()
    hwnd = user32.GetParent(raiz.winfo_id()) or raiz.winfo_id()
    GWL_EXSTYLE, NOACT, TOOL, TOP = -20, 0x08000000, 0x00000080, 0x00000008
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, user32.GetWindowLongW(hwnd, GWL_EXSTYLE) | NOACT | TOOL | TOP)

    pos = {"x": 0, "y": 0, "w": 300, "h": 120}

    # etiquetas por cima do inventário (Ctrl+Alt+I): janela transparente que o mouse atravessa
    CHAVE = "#010203"
    camada = tk.Toplevel(raiz)
    camada.withdraw()
    camada.overrideredirect(True)
    camada.attributes("-topmost", True)
    camada.configure(bg=CHAVE)
    camada.attributes("-transparentcolor", CHAVE)
    camada.geometry("1920x1080+0+0")
    tela = tk.Canvas(camada, width=1920, height=1080, bg=CHAVE, highlightthickness=0)
    tela.pack()
    camada.update_idletasks()
    hc = user32.GetParent(camada.winfo_id()) or camada.winfo_id()
    user32.SetWindowLongW(hc, GWL_EXSTYLE, user32.GetWindowLongW(hc, GWL_EXSTYLE) | NOACT | TOOL | TOP | 0x00080000 | 0x00000020)
    # etiquetas na live: por padrão APARECEM no OBS (captura de monitor). Com "etiquetas_na_live": false no perfil,
    # as minhas janelas ficam fora de qualquer captura (OBS inclusive) e nunca sujam as fotos da tela.
    if not PERFIL.get("etiquetas_na_live", True):
        CAMADA["excluida"] = all(user32.SetWindowDisplayAffinity(h, 0x11) for h in (hc, hwnd))
    mini = {}

    def icone_mini(apiid):
        if apiid not in mini:
            try:
                img = tk.PhotoImage(file=icone(apiid))
                mini[apiid] = img.zoom(4).subsample(max(1, round(img.width() * 4 / 26)))   # ~26 px (ele pediu maior)
            except Exception:
                mini[apiid] = None
        return mini[apiid]
    cam = {"visto": 0, "on": False}

    def desenhar_camada():
        tela.delete("all")
        dv = MERCADO.divine() or 1
        sob = CAMADA.get("lendo")         # lendo um item novo: o balão do jogo abre em cima dele
        for e in etiquetas_atuais():
            if e["area"] not in GRADES:
                continue
            gx, gy, pp = GRADES[e["area"]][:3]
            x0, y0 = gx + e["col"] * pp, gy + e["lin"] * pp
            if sob and e["area"] == sob[0] and e["lin"] < sob[2] and abs(e["col"] - sob[1]) * pp < 330:
                continue          # fica embaixo do balão: tapava o nome do item (e eu não conseguia ler)
            if e.get("duvida"):
                if e["area"] != "rit":
                    continue          # sem certeza: não desenha (poluía a tela); passa o mouse que eu leio
                tela.create_rectangle(x0 + 30, y0 + 2, x0 + pp - 3, y0 + 18, fill="#061012", outline="#5f7f7b")
                tela.create_text(x0 + pp - 12, y0 + 10, text="?", fill="#8fb5b0", font=("Segoe UI", 9, "bold"))
                continue
            v = e.get("ex") or 0
            if e.get("teto") and v <= lixo_ate():           # na média é lixo, mas com atributo alto já valeu bem: conferir
                tela.create_rectangle(x0 + 1, y0 + pp - 28, x0 + pp - 1, y0 + pp - 1, fill="#061012", outline="#1cc8b4", width=2)
                tela.create_text(x0 + pp // 2, y0 + pp - 15, text="VER", fill="#1cc8b4", font=("Segoe UI", 11, "bold"))
                continue
            if e.get("unico") and v <= lixo_ate():          # único que não paga o Tribute: a lixeira
                if "lixo" not in mini:
                    try:
                        mini["lixo"] = tk.PhotoImage(file=os.path.join(PASTA, "lixo.png")).zoom(3).subsample(5)
                    except Exception:
                        mini["lixo"] = None
                if mini["lixo"]:
                    tela.create_rectangle(x0 + 1, y0 + pp - 30, x0 + 30, y0 + pp - 1, fill="#061012", outline="#5f7f7b")
                    tela.create_image(x0 + 16, y0 + pp - 15, image=mini["lixo"])
                    continue
            if v >= dv * 0.95:
                ic, t, cor = "divine", str(vendavel(v)[1]), "#e6f4f2"
            elif v >= 10:
                ic, t, cor = "exalted", str(vendavel(v)[1]), "#e6f4f2" if v >= dv * 0.1 else "#8fb5b0"
            else:
                if e.get("lido"):  # li o nome e não vale nada: marca discreta de 'lixo', para ele saber que já passou
                    if "lixinho" not in mini:      # 25/12: o pontinho confundia ('não sei se não achou o preço')
                        try:
                            mini["lixinho"] = tk.PhotoImage(file=os.path.join(PASTA, "lixo.png")).zoom(2).subsample(5)
                        except Exception:
                            mini["lixinho"] = None
                    tela.create_rectangle(x0 + 1, y0 + pp - 20, x0 + pp - 1, y0 + pp - 1, fill="#061012", outline="#0b3533")
                    tela.create_text(x0 + 21, y0 + pp - 10, text=str(max(1, round(v))) if v else "?", anchor="w", fill="#8fb5b0",
                                     font=("Segoe UI", 9, "bold"))       # o valor sempre aparece, mesmo sendo lixo
                    if v and "exalted_p" not in mini:      # o símbolo do Exalted do lado do número (ele pediu)
                        g = icone_mini("exalted")
                        mini["exalted_p"] = g.zoom(2).subsample(3) if g else None
                    if v and mini.get("exalted_p"):
                        tela.create_image(x0 + pp - 11, y0 + pp - 10, image=mini["exalted_p"])
                    if mini["lixinho"]:
                        tela.create_image(x0 + 11, y0 + pp - 10, image=mini["lixinho"])
                continue          # balela: menos de 10 ex não ganha etiqueta
            yb = y0 + pp - 28
            tela.create_rectangle(x0 + 1, yb, x0 + pp - 1, y0 + pp - 1, fill="#061012",
                                  outline="#1cc8b4" if v >= dv * 0.1 else "#0b3533", width=2)
            img = icone_mini(ic)
            if img:
                tela.create_image(x0 + 14, yb + 13, image=img)
            tela.create_text(x0 + 27, yb + 13, text=t, anchor="w", fill=cor,
                             font=("Segoe UI", 12 if len(t) < 4 else 10, "bold"))

    def mostrar():
        user32.SetWindowPos(hwnd, -1, pos["x"], pos["y"], pos["w"], pos["h"], 0x0010)  # topo, sem ativar
        user32.ShowWindow(hwnd, 4)   # SW_SHOWNOACTIVATE
        user32.SetWindowPos(hwnd, -1, pos["x"], pos["y"], pos["w"], pos["h"], 0x0010)

    def esconder():
        user32.ShowWindow(hwnd, 0)

    def ciclo():
        try:
            mc = casa_do_mouse() if CAMADA["ate"] > time.time() else None
            cam["mouse_casa"] = mc
            if CAMADA["mudou"] != cam["visto"]:
                cam["visto"] = CAMADA["mudou"]
                if cam.get("rit") != ritual_ligado():
                    cam["rit"] = ritual_ligado(); cam.pop("titulo", None); cam.pop("bau", None)
                if CAMADA["ate"] > time.time() and etiquetas_atuais() and not CAMADA.get("esconder"):
                    desenhar_camada()
                    user32.ShowWindow(hc, 4)
                    user32.SetWindowPos(hc, -1, 0, 0, 1920, 1080, 0x0010)
                    cam["on"] = True
                    if not cam.get("mouse_casa") or "titulo" not in cam:   # com o balão aberto a foto sairia suja
                        cam["titulo"] = capturar(*((560, 138, 130, 28) if ritual_ligado() else (1480, 58, 220, 26)))     # o letreiro INVENTORY: se sumir, fechou
                    cam["olhou"] = time.time()
                    if "bau" not in cam and not cam.get("mouse_casa") and any(e["area"] == "bau" for e in etiquetas_atuais()):
                        cam["bau"] = capturar(*TOPO_BAU)            # o alto do baú: se mudar, o baú fechou/trocou
                        cam["bau_fora"] = 0
                else:
                    user32.ShowWindow(hc, 0); cam["on"] = False; cam.pop("bau", None); cam.pop("titulo", None)
            if cam["on"] and not modo_tecla() and time.time() - cam.get("olhou", 0) > 0.6 and not mouse_na_grade():
                cam["olhou"] = time.time()
                agora = capturar(*((560, 138, 130, 28) if ritual_ligado() else (1480, 58, 220, 26)))
                dif = sum(abs(a - b) for a, b in zip(agora[::16], cam["titulo"][::16])) / max(1, len(agora) // 16)
                arrastando = user32.GetAsyncKeyState(1) & 0x8000 or user32.GetAsyncKeyState(2) & 0x8000
                cam["fora"] = cam.get("fora", 0) + 1 if dif > 25 and not arrastando else 0
                if cam["fora"] >= 4:          # ~2,4 s sem o letreiro INVENTORY: fechou de verdade
                    CAMADA["ate"] = 0; cam["fora"] = 0
                    if ritual_ligado():
                        CAMADA["casas"] = []; LEITURA["itens"] = {}
                        usar_grades(False)
                elif not arrastando:
                    vazias_agora()
                    if "bau" in cam:          # baú fechado (ou outra janela no lugar, como a das runas): some o do baú
                        ab = capturar(*TOPO_BAU)
                        db = sum(abs(a - b) for a, b in zip(ab[::16], cam["bau"][::16])) / max(1, len(ab) // 16)
                        cam["bau_fora"] = cam["bau_fora"] + 1 if db > 25 else 0
                        if cam["bau_fora"] >= 2:
                            tirar_area("bau"); cam.pop("bau", None)
            if cam["on"] and time.time() > CAMADA["ate"]:
                user32.ShowWindow(hc, 0); cam["on"] = False
            if JANELINHA["esconder"]:
                JANELINHA["esconder"] = False
                if estado["ate"]:
                    esconder()
                    estado["ate"] = 0
            if ULTIMO["mudou"] != estado["visto"]:
                estado["visto"] = ULTIMO["mudou"]
                with TRAVA:
                    item = next((x for x in ITENS if x["id"] == ULTIMO["id"]), None)
                copiou = ULTIMO["mover"]
                ULTIMO["mover"] = False
                # preço que chega atrasado só atualiza a janelinha se ela ainda está aberta nesse item
                if item and not copiou and not (estado["ate"] and item["id"] == estado["id"]):
                    item = None
                if item:
                    novo = copiou or item["id"] != estado["id"]
                    estado["id"] = item["id"]
                    it = item["lido"]
                    nome = it["nome"] if it["nome"] == it["base"] else f"{it['nome']}  ({it['base']})"
                    l_nome.config(text=nome)
                    # cor do veredito (cinza/azul/amarelo/laranja), como as raridades do jogo
                    cv = item.get("cor")
                    moeda_simples = bool((item.get("preco") or {}).get("moeda")) or eh_moeda(it)
                    if moeda_simples:         # moeda: só o nome e o preço de mercado (ele pediu, 10/12)
                        quadro.config(highlightbackground="#1cc8b4")
                        l_grupo.pack_forget()
                    elif cv:
                        quadro.config(highlightbackground=cv["hex"])
                        l_grupo.config(text="● " + cv["rotulo"] + (f"   {cv['porque']}" if cv.get("porque") else ""),
                                       fg=cv["hex"], font=("Segoe UI", 12, "bold"))
                        l_grupo.pack(anchor="w", after=l_nome)
                    else:
                        quadro.config(highlightbackground="#1cc8b4")
                        l_grupo.pack_forget()
                    p = item.get("preco") or {}
                    estado["link"] = p.get("link")
                    for w in linha_preco.winfo_children():
                        w.destroy()
                    partes = [] if p.get("opcoes") else partes_preco(p)     # na escolha o preço vai na lista
                    if p.get("opcoes"):
                        linha_preco.pack_forget(); l_preco.pack_forget(); l_motivo.pack_forget()
                    elif not linha_preco.winfo_manager():
                        if not caixa_mods.winfo_manager():
                            caixa_mods.pack(anchor="w", pady=(6, 0))
                        for w in (linha_preco, l_preco):
                            w.pack(anchor="w", before=caixa_mods)
                    # 25/12 (ele: 'mostrar se é lixo e valor, com a imagenzinha, um LIXO bem grande, e embaixo se vale craft')
                    rar = {"Normal": "NORMAL", "Magic": "MÁGICO", "Rare": "RARO", "Unique": "ÚNICO"}.get(it["raridade"], "")
                    l_raridade.config(text="ITEM " + rar if rar and not p.get("opcoes") else "")
                    if rar and not p.get("opcoes"):
                        l_raridade.pack(anchor="w", before=l_nome)
                    else:
                        l_raridade.pack_forget()
                    ex_ = p.get("ex") or 0
                    lixo = bool(partes) and not moeda_simples and p.get("estado") == "ok" and 0 < ex_ <= lixo_ate() \
                        and not p.get("raro") and not (p.get("texto") or "").startswith("SEM IGUAL")
                    if lixo:
                        quadro.config(highlightbackground="#e0706a")
                        if "lixo" not in fotos:       # a lixeira no lugar da palavra (25/12, ele pediu)
                            try:
                                fotos["lixo"] = tk.PhotoImage(file=os.path.join(PASTA, "lixo.png"))
                            except Exception:
                                fotos["lixo"] = None
                        tk.Label(linha_preco, bg="#061012", fg="#e0706a", font=("Segoe UI", 14, "bold"),
                                 **({"image": fotos["lixo"]} if fotos["lixo"] else {"text": "LIXO"})).pack(side="left", padx=(0, 8))
                        partes = [("img", "exalted"), ("pequeno", str(max(1, round(ex_))))]
                    for tipo, v in partes:
                        # a 1ª moeda é o preço: imagem e número grandes; o resto (o equivalente em exalted) fica pequeno
                        grande = not lixo and v == next((x for t, x in partes if t == "img"), None)
                        foto = (imagem_grande(v) if grande else imagem(v)) if tipo == "img" else None
                        if foto:
                            tk.Label(linha_preco, image=foto, bg="#061012").pack(side="left")
                        else:
                            pequeno = tipo in ("pequeno", "img")
                            tk.Label(linha_preco, text=v, bg="#061012", fg="#8fb5b0" if pequeno else "#e6f4f2",
                                     font=("Segoe UI", 10 if pequeno else 17, "bold")).pack(side="left", padx=(2, 6))
                    # 18/12 (ele: 'layout poluído; preço em exalted/divine e mostrar se é raro ou não'):
                    # janelinha LIMPA = nome, preço, RARO/COMUM numa linha, e só os atributos que pesam.
                    if p.get("moeda"):
                        det = f"~{fmt_ex(p['unidade'])} cada" if (it.get("pilha") or 1) > 1 else ""
                    else:
                        det = raridade_mercado(p)
                    l_preco.config(text=det, fg=("#1cc8b4" if det.startswith("RARO") else "#8fb5b0"),
                                   font=("Segoe UI", 9, "bold"))
                    cmp_ = item.get("compara") or {}
                    # 23/12 (ele: 'essa parte do troca sim está estranha, melhor deixar sem por enquanto'): o perfil
                    # 'comparacao.mostrar': false tira o TROCA?; a confirmação do Ctrl+Alt+E (começa com ✔) continua
                    ver_troca = (PERFIL.get("comparacao") or {}).get("mostrar", True) \
                        or str(cmp_.get("titulo") or "").startswith("✔")
                    if cmp_.get("titulo") and not moeda_simples and ver_troca:
                        cor_t = {"sim": "#1cc8b4", "depois": "#1cc8b4", "nao": "#e07a6a", "talvez": "#d6d6d6"}.get(
                            cmp_.get("veredito"), "#8fb5b0")
                        l_troca.config(text=cmp_["titulo"], fg=cor_t)
                        l_troca_frase.config(text=cmp_.get("frase", ""))
                        l_troca.pack(anchor="w", after=l_nome)
                        l_troca_frase.pack(anchor="w", after=l_troca, pady=(0, 6))
                    else:
                        l_troca.pack_forget(); l_troca_frase.pack_forget()
                    l_motivo.pack_forget()       # vazio, só abria um buraco na janelinha
                    l_grupo.pack_forget()
                    for w in caixa_mods.winfo_children():
                        w.destroy()
                    if p.get("opcoes"):       # runas/recompensas: a lista do maior para o menor valor (20/12: tinha sumido)
                        l_nome.config(text=p.get("titulo_lista") or "Qual vale mais")
                        l_preco.config(text="")
                        for i, o in enumerate(p["opcoes"]):
                            topo = i == 0 and o["v"] != "—"
                            f = ("Segoe UI", 13 if topo else 11, "bold" if topo else "normal")
                            for c, (txt, cor) in enumerate(((o["v"], "#1cc8b4" if topo else "#e6f4f2"),
                                                            (o["t"], "#1cc8b4" if topo else "#c9d6d4"),
                                                            (o["obs"], "#8fb5b0"))):
                                tk.Label(caixa_mods, text=txt, bg="#061012", fg=cor,
                                         font=f if c < 2 else ("Segoe UI", 9)).grid(
                                    row=i, column=c, sticky="e" if c == 0 else "w", padx=(0, 10))
                    elif not moeda_simples:
                        # o que entrou na busca do preço aparece sempre, mesmo o fraco (senão parece que foi ignorado)
                        usados = {t for f in (p.get("base_busca") or {}).get("filtros", [])
                                  for t in [f.get("_txt")] + (f.get("_partes") or [])}
                        for texto, forte in linhas_afixos(it, usados)[:6]:
                            cor = "#1cc8b4" if forte else "#e6f4f2"
                            tk.Label(caixa_mods, text="• " + texto, bg="#061012", fg=cor, justify="left",
                                     wraplength=260, font=("Segoe UI", 8)).pack(anchor="w")
                    if not moeda_simples and not p.get("opcoes") and p.get("estado") == "ok":
                        cr = p.get("craft_raro")
                        if not cr and p.get("craft") and " → " in p["craft"]:     # mágico: a conta já veio com o preço
                            tit, _, fr = p["craft"].split(" → ")[-1].partition(" (")
                            cr = {"titulo": tit, "frase": fr.rstrip(")"), "bom": "VALE" in tit and "NÃO" not in tit}
                        esp = espacos(it).split(" (dá para")[0] if it.get("com_cab") else ""
                        convida = not p.get("craft_raro") and pode_craft(it, p)
                        if lixo and not convida and not (cr and (cr.get("bom") or p.get("craft_raro"))):
                            cr = esp = None          # lixo é lixo: sem conversa de craft
                        if cr or esp:
                            tk.Frame(caixa_mods, bg="#1d3a37", height=1).pack(fill="x", pady=(4, 2))
                            if cr and cr.get("titulo"):
                                tk.Label(caixa_mods, text=("" if "CRAFTAR" in cr["titulo"] else "CRAFT: ") + cr["titulo"], bg="#061012",
                                         fg="#1cc8b4" if cr.get("bom") else "#e6f4f2",
                                         font=("Segoe UI", 10, "bold")).pack(anchor="w")
                            if cr and cr.get("frase"):
                                tk.Label(caixa_mods, text=cr["frase"], bg="#061012", fg="#c9d6d4", justify="left",
                                         wraplength=260, font=("Segoe UI", 8)).pack(anchor="w")
                            for k, ps in enumerate((cr or {}).get("passos") or [], 1):        # a receita em desenho
                                lin = tk.Frame(caixa_mods, bg="#061012")
                                lin.pack(anchor="w", pady=(2, 0))
                                tk.Label(lin, text=f"{k}.", bg="#061012", fg="#8fb5b0", font=("Segoe UI", 9, "bold")).pack(side="left")
                                for apiid in ps["ids"]:
                                    im = imagem_grande(apiid)
                                    if im:
                                        tk.Label(lin, image=im, bg="#061012").pack(side="left", padx=(3, 0))
                                tk.Label(lin, text=(f"{ps['vezes']}x " if ps["vezes"] > 1 else "") + ps["txt"], bg="#061012", fg="#e6f4f2",
                                         justify="left", wraplength=185, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(5, 0))
                            if esp and not (cr or {}).get("passos"):
                                tk.Label(caixa_mods, text=esp[0].upper() + esp[1:], bg="#061012", fg="#8fb5b0",
                                         font=("Segoe UI", 8)).pack(anchor="w")
                            if convida:
                                tk.Label(caixa_mods, text="Ctrl+C de novo: vale craftar?", bg="#061012", fg="#1cc8b4",
                                         font=("Segoe UI", 8, "bold")).pack(anchor="w")
                    if p.get("link") and not p.get("opcoes"):
                        tk.Label(caixa_mods, text="clique: abre no trade", bg="#061012",
                                 fg="#5f7f7b", font=("Segoe UI", 7)).pack(anchor="w", pady=(2, 0))
                    if caixa_mods.winfo_children():
                        caixa_mods.pack(anchor="w", pady=(6, 0))
                    else:
                        caixa_mods.pack_forget()      # o quadro vazio guardava o tamanho do item anterior
                    ligar_clique(quadro)
                    if novo:
                        pt = Pt()
                        user32.GetCursorPos(ctypes.byref(pt))
                        estado["pt"] = (pt.x, pt.y)
                        estado["aberta"] = time.time()
                        JANELINHA["desde"] = time.time()
                    if estado.get("pt"):
                        x, y = estado["pt"]
                        raiz.update_idletasks()
                        w, h = raiz.winfo_reqwidth(), raiz.winfo_reqheight()
                        esq, cima, dir_, baixo = area_do_monitor(x, y)
                        nx = x + 24 if x + 24 + w <= dir_ else x - 24 - w
                        ny = y + 18 if y + 18 + h <= baixo else y - 18 - h
                        if p.get("fixa"):         # lista do Currency Exchange: encosta na direita e fica
                            nx, ny = dir_ - w - 12, cima + 12
                        nx, ny = max(esq, nx), max(cima, ny)
                        pos.update(x=nx, y=ny, w=w, h=h)
                        raiz.geometry(f"{w}x{h}+{nx}+{ny}")
                        raiz.update_idletasks()
                    mostrar()
                    estado["fixa"] = bool(p.get("fixa"))
                    if novo and estado["fixa"]:
                        estado["ate"] = time.time() + 120   # 2 min para vender olhando; clique nela fecha antes
                        estado["esperando"] = False
                    elif novo:
                        estado["ate"] = time.time() + 600   # sem relógio: some quando o mouse sai do item
                        estado["esperando"] = False
                    elif estado.get("esperando") and p.get("estado") != "fila":
                        estado["ate"] = time.time() + 20    # o preço chegou: mais 20 s para ler
                        estado["esperando"] = False
            longe = False
            if estado["ate"] and estado.get("pt") and time.time() - estado.get("aberta", 0) > 0.6:
                pt = Pt()
                user32.GetCursorPos(ctypes.byref(pt))
                sobre = pos["x"] - 30 <= pt.x <= pos["x"] + pos["w"] + 30 and pos["y"] - 30 <= pt.y <= pos["y"] + pos["h"] + 30
                if sobre:
                    estado["ate"] = max(estado["ate"], time.time() + 3)   # lendo a janelinha: não some
                longe = not sobre and not estado.get("fixa") and abs(pt.x - estado["pt"][0]) + abs(pt.y - estado["pt"][1]) > 160   # saiu do item (e não está na janelinha)
            if estado["ate"] and time.time() > estado["ate"] and not longe:
                # preço ainda na fila: a janelinha espera (até 2 min) enquanto o mouse fica no item
                with TRAVA:
                    atual = next((x for x in ITENS if x["id"] == estado["id"]), None)
                if atual and (atual.get("preco") or {}).get("estado") == "fila" \
                        and time.time() - estado.get("aberta", 0) < 120:
                    estado["ate"] = time.time() + 1
                    estado["esperando"] = True
            if estado["ate"] and (time.time() > estado["ate"] or longe):
                esconder()
                estado["ate"] = 0
        except Exception as e:
            log("erro na janelinha", e)
        JANELINHA["aberta"] = estado["id"] if estado["ate"] else None
        raiz.after(150, ciclo)

    def clicou(e=None):
        """Clique na janelinha: abre a busca exata no trade (navegador) e some."""
        if estado.get("link"):
            webbrowser.open(estado["link"])
        esconder()
        estado["ate"] = 0

    def ligar_clique(w):
        w.bind("<Button-1>", clicou)
        for filho in w.winfo_children():
            ligar_clique(filho)

    ligar_clique(quadro)
    raiz.after(150, ciclo)
    raiz.mainloop()


def main():
    if ja_rodando():
        webbrowser.open(f"http://127.0.0.1:{PORTA}/")
        return
    global PRINCIPAL
    PRINCIPAL = True
    limpar_buscas()
    threading.Thread(target=MERCADO.atualizar, daemon=True).start()
    threading.Thread(target=carregar_stats, daemon=True).start()
    # o que ficou na fila quando o programa fechou volta para a fila
    for x in ITENS:
        p = x.get("preco") or {}
        if p.get("estado") == "fila" or str(p.get("texto", "")).startswith("não achei os mods"):
            FILA.append(x["id"])
    if FILA:
        FILA_EV.set()
    threading.Thread(target=trabalhador, daemon=True).start()
    if PERFIL.get("mapa_bases", False):   # desligado: o volume dele acionou a proteção anti-robô do trade
        threading.Thread(target=mapeador, daemon=True).start()
    threading.Thread(target=vigia_unicos, daemon=True).start()
    threading.Thread(target=renovar_estimativa, daemon=True).start()
    threading.Thread(target=vigia_area, daemon=True).start()
    threading.Thread(target=vigia_atalho, daemon=True).start()
    threading.Thread(target=vigia_ctrl_c, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORTA), Pagina)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"avaliador no ar: http://127.0.0.1:{PORTA}/  (liga {LIGA})")
    if "--abrir-pagina" in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORTA}/")
    janelinha()


if __name__ == "__main__":
    main()
