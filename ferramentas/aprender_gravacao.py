"""Aprende os desenhos das moedas a partir de uma gravação em que ele passa o mouse nos itens (inventário/baú aberto).
Para cada momento com o balão do item: o NOME vem do título do balão (OCR) e a CASA vem da dica 'Quick Move' que o
jogo põe ao lado do mouse. O desenho de cada casa (mediana dos quadros, sem o mouse) vira dados/moldes/<id>.png.
Uso (venv com numpy e Pillow): python ferramentas/aprender_gravacao.py <video.mp4>"""
import collections, difflib, glob, json, os, re, subprocess, sys, tempfile
import numpy as np
from PIL import Image

PASTA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PASTA)
import avaliador as A   # noqa: E402

video = sys.argv[1]
tmp = tempfile.mkdtemp(prefix="poe2_aprender_")
subprocess.run(["ffmpeg", "-loglevel", "error", "-i", video, "-vf", "fps=4", os.path.join(tmp, "%05d.png")], check=True)
r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    os.path.join(PASTA, "ferramentas", "ocr_linhas.ps1"), "-Pasta", tmp], capture_output=True)
linhas = json.loads(r.stdout.decode("utf-8-sig") or "[]")
A.MERCADO.atualizar()
nomes = list(A.MERCADO.precos)
por = collections.defaultdict(list)
for x in linhas:
    por[x["f"]].append(x)
votos = collections.defaultdict(collections.Counter)
for f, ls in por.items():
    dica = next((x for x in ls if "move" in x["t"].lower() and re.search(r"(?i)qu|qut", x["t"])), None)
    if not dica:
        continue
    melhor = None
    for x in ls:
        t = re.sub(r"[^a-z' ]", "", x["t"].lower().replace("’", "'")).strip()
        if len(t) < 5:
            continue
        m = difflib.get_close_matches(t, nomes, 1, 0.82)
        if m:
            q = difflib.SequenceMatcher(None, t, m[0]).ratio()
            if not melhor or q > melhor[0]:
                melhor = (q, m[0])
    if not melhor:
        continue
    cx, cy = dica["x0"] - 100, dica["y0"] - 50          # o mouse fica ~100 px à esquerda e 50 acima da dica
    for area, (gx, gy, p, C, L) in A.GRADES.items():
        c, l = int((cx - gx) // p), int((cy - gy) // p)
        if 0 <= c < C and 0 <= l < L:
            votos[melhor[1]][(area, c, l)] += 1
quadros = sorted(glob.glob(os.path.join(tmp, "*.png")))
pilha = np.stack([np.asarray(Image.open(q).convert("RGB")) for q in quadros[::2]])
os.makedirs(A.PASTA_MOLDES, exist_ok=True)
feitos = []
dono = {}          # uma casa, um nome: fica o que teve mais quadros
for nome, cont in votos.items():
    casa, n = cont.most_common(1)[0]
    if n >= 2 and (casa not in dono or n > dono[casa][1]):
        dono[casa] = (nome, n)
for (area, c, l), (nome, n) in dono.items():
    gx, gy, p = A.GRADES[area][:3]
    x0, y0, lado = int(round(gx + c * p)), int(round(gy + l * p)), int(p)
    cels = pilha[:, y0:y0 + lado, x0:x0 + lado].astype(int)
    # quadros sem a MINHA etiqueta em cima (borda verde-água #1cc8b4 aparece na gravação/live)
    verde = ((abs(cels[..., 0] - 28) < 30) & (abs(cels[..., 1] - 200) < 40) & (abs(cels[..., 2] - 180) < 40)).sum((1, 2))
    limpos = cels[verde < 6]
    if len(limpos) < 3:
        continue        # a casa ficou com etiqueta o tempo todo: não dá desenho limpo
    cel = np.median(limpos, 0).astype("uint8")
    if cel[6:-6, 6:-6].std() < 18:
        continue        # casa vazia (o nome era de outra)
    arq = os.path.join(A.PASTA_MOLDES, A.MERCADO.precos[nome]["id"] + ".png")
    if os.path.exists(arq) and "--refazer" not in sys.argv:
        continue        # já tem desenho limpo
    Image.fromarray(cel).save(os.path.join(A.PASTA_MOLDES, A.MERCADO.precos[nome]["id"] + ".png"))
    feitos.append(f"{nome} ({area} l{l + 1}c{c + 1})")
for q in quadros:
    os.remove(q)
os.rmdir(tmp)
print(len(feitos), "desenhos aprendidos:")
print("\n".join(feitos))
