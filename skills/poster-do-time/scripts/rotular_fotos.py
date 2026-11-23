#!/usr/bin/env python3
"""Prepara as fotos de referência do time para o gerador de imagem.

    python3 rotular_fotos.py <pasta_do_time> <pasta_saida>

<pasta_do_time> tem equipe.json e as fotos citadas em cada pessoa ("foto").
Para cada pessoa: corrige a rotação, recorta o rosto quando a foto é de corpo inteiro (rosto pequeno),
reduz para até 1024 px e escreve o NOME numa faixa branca embaixo. Sem o nome escrito, o modelo
mistura pessoas parecidas (dois homens de barba saem com o mesmo rosto).
Saída: <pasta_saida>/<NN>-<nome>.jpg na ordem do equipe.json, mais ordem.json com essa ordem.
"""
import json, os, sys, unicodedata, urllib.request
from PIL import Image, ImageDraw, ImageFont, ImageOps

YUNET_URL = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"


def yunet():
    caminho = os.path.join(os.path.expanduser("~"), ".cache", "poster-do-time", "yunet.onnx")
    if not os.path.exists(caminho):
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        urllib.request.urlretrieve(YUNET_URL, caminho)
    return caminho


def fonte(tam):
    for f in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            return ImageFont.truetype(f, tam)
    return ImageFont.load_default()


def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else "-" for c in s).strip("-")


def recortar_se_pequeno(im):
    """Rosto menor que 25% da largura = foto de longe: recorta em volta do rosto."""
    try:
        import cv2, numpy as np
    except ImportError:
        return im, "sem opencv: foto usada inteira"
    arr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
    h, w = arr.shape[:2]
    det = cv2.FaceDetectorYN.create(yunet(), "", (w, h), 0.6)
    _, faces = det.detect(arr)
    if faces is None or len(faces) == 0:
        return im, "AVISO: nenhum rosto achado na foto"
    x, y, fw, fh = [int(v) for v in max(faces, key=lambda f: f[2] * f[3])[:4]]
    if fw >= 0.25 * w:
        return im, "ok"
    m = int(fh * 1.2)
    box = (max(0, x - m), max(0, y - m), min(w, x + fw + m), min(h, y + fh + int(m * 1.6)))
    c = im.crop(box)
    if c.width < 700:
        c = c.resize((700, int(700 * c.height / c.width)), Image.LANCZOS)
    return c, "recortada (rosto pequeno na foto original)"


def main(pasta, saida):
    eq = json.load(open(os.path.join(pasta, "equipe.json"), encoding="utf-8"))
    os.makedirs(saida, exist_ok=True)
    ordem = []
    for i, p in enumerate(eq["pessoas"], 1):
        im = ImageOps.exif_transpose(Image.open(os.path.join(pasta, p["foto"]))).convert("RGB")
        im, nota = recortar_se_pequeno(im)
        im.thumbnail((1024, 1024))
        nome = p["nome"].upper()
        f = fonte(max(40, im.width // 12))
        faixa = int(f.size * 1.7)
        cv = Image.new("RGB", (im.width, im.height + faixa), "white")
        cv.paste(im, (0, 0))
        d = ImageDraw.Draw(cv)
        d.text(((im.width - d.textlength(nome, font=f)) / 2, im.height + (faixa - f.size) / 2 - 4), nome, fill="black", font=f)
        arq = f"{i:02d}-{slug(p['nome'])}.jpg"
        cv.save(os.path.join(saida, arq), quality=92)
        pb = " | foto em preto e branco: cor de cabelo/pele vai ser estimada" if im.convert("HSV").split()[1].getextrema()[1] < 25 else ""
        print(f"{arq}: {nota}{pb}")
        ordem.append({"imagem": i, "nome": p["nome"], "arquivo": arq})
    json.dump(ordem, open(os.path.join(saida, "ordem.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
