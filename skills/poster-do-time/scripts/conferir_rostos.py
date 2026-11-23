#!/usr/bin/env python3
"""Recorta cada rosto do pôster e monta uma prancha foto-real x rosto-gerado para conferir semelhança.

    python3 conferir_rostos.py <poster.png> <fotos_rotuladas> <prancha.jpg>

Ordem dos rostos: de cima para baixo, da esquerda para a direita. Confira a prancha olhando (vision) e
diga quem é quem: a prancha só põe lado a lado, não decide a identidade. Pôster com menos rostos que
pessoas = alguém sumiu ou ficou pequeno demais (rosto < 8% da largura).
"""
import json, os, sys
import cv2
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(__file__))
from rotular_fotos import yunet, fonte


def main(poster, fotos, saida):
    im = cv2.imread(poster)
    h, w = im.shape[:2]
    det = cv2.FaceDetectorYN.create(yunet(), "", (w, h), 0.6)
    _, faces = det.detect(im)
    faces = [f for f in (faces if faces is not None else []) if f[2] > 0.08 * w]
    linha = h / 6
    faces.sort(key=lambda f: (round(f[1] / linha), f[0]))
    ordem = json.load(open(os.path.join(fotos, "ordem.json"), encoding="utf-8"))
    print(f"{len(faces)} rostos grandes no pôster; {len(ordem)} fotos de referência")
    col = 4
    ref_lin = (len(ordem) + col - 1) // col
    pos_lin = (len(faces) + col - 1) // col
    sheet = Image.new("RGB", (col * 230, (ref_lin + pos_lin) * 250 + 60), "white")
    d = ImageDraw.Draw(sheet)
    f = fonte(20)
    d.text((6, 4), "FOTOS (referência)", fill="black", font=f)
    for k, o in enumerate(ordem):
        r = Image.open(os.path.join(fotos, o["arquivo"])).convert("RGB")
        r.thumbnail((215, 215))
        sheet.paste(r, ((k % col) * 230, 30 + (k // col) * 250))
    topo = 30 + ref_lin * 250
    d.text((6, topo), "ROSTOS DO PÔSTER (ordem de leitura)", fill="black", font=f)
    for k, fc in enumerate(faces):
        x, y, fw, fh = [int(v) for v in fc[:4]]
        m = int(fh * 0.5)
        c = im[max(0, y - m):y + fh + m // 2, max(0, x - m // 2):x + fw + m // 2]
        p = Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB))
        p.thumbnail((215, 200))
        X, Y = (k % col) * 230, topo + 26 + (k // col) * 250
        sheet.paste(p, (X, Y + 24))
        d.text((X + 4, Y), f"#{k + 1}", fill="black", font=f)
    sheet.save(saida, quality=85)
    print(f"prancha: {saida} (em cima as fotos com nome; embaixo os rostos do pôster numerados)")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
