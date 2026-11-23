#!/usr/bin/env python3
"""Junta a ficha de rosto de cada pessoa (equipe.json) com a cena do pôster (cena.json) num prompt JSON.

    python3 montar_prompt.py <pasta_do_time> <cena.json> <fotos_rotuladas> > prompt.txt

A ordem das pessoas no prompt é a ordem das fotos (ordem.json de rotular_fotos.py): "imagem 1" do
prompt é a primeira foto enviada. Só entra no pôster quem aparece em cena.json -> "pessoas".
A saída é TEXTO (uma linha de instrução + o JSON): o CLI do Higgsfield recusa prompt que seja só um
objeto JSON ("prompt should be string, got object").
"""
import json, os, sys

REGRA_ROSTO = ("IDENTIDADE DOS ROSTOS É A PRIORIDADE. Cada pessoa tem uma foto de referência (imagem N, com o nome "
               "escrito embaixo). Reproduza o rosto exatamente como na foto: largura e formato do rosto, queixo, pele, "
               "olhos, sobrancelhas, nariz, boca, sorriso, cabelo, barba, óculos. Não embelezar, não afinar nem alargar o "
               "rosto, não mudar idade, não misturar traços entre pessoas, não inventar ninguém. Cada pessoa aparece uma vez.")
REGRA_COR = ("Gradação natural de cinema: pretos ricos, sombras azul-petróleo, pele com tom natural. A cor da marca entra "
             "SÓ como luz de recorte, título e brilho de telas. Nunca tingir rosto com a cor da marca. Sem monocromático, sem duotone.")


def main(pasta, cena_arq, fotos):
    eq = {p["nome"]: p for p in json.load(open(os.path.join(pasta, "equipe.json"), encoding="utf-8"))["pessoas"]}
    ordem = json.load(open(os.path.join(fotos, "ordem.json"), encoding="utf-8"))
    cena = json.load(open(cena_arq, encoding="utf-8"))
    quem = {p["nome"]: p for p in cena["pessoas"]}
    faltam = [n for n in quem if n not in eq]
    if faltam:
        sys.exit(f"sem ficha no equipe.json: {', '.join(faltam)}")
    pessoas = []
    for o in ordem:
        if o["nome"] in quem:
            pessoas.append({"imagem": o["imagem"], "nome": o["nome"], **eq[o["nome"]]["rosto"],
                            "no_poster": quem[o["nome"]].get("missao", "")})
    spec = {
        "tipo": cena.get("tipo", "pôster de filme blockbuster, vertical, fotografia cinematográfica realista (key art de estúdio)"),
        "regra_principal": REGRA_ROSTO + f" Exatamente {len(pessoas)} pessoas.",
        "cor": cena.get("cor_marca", "") + " " + REGRA_COR,
        "figurino": cena.get("figurino", "smart casual escuro"),
        "composicao": cena["composicao"],
        "pessoas": pessoas,
        "texto_no_poster": {**cena["texto"], "regra": "escrever exatamente assim, com acentos; nenhum outro texto, sem logos inventados, sem nomes escritos sobre as pessoas"},
    }
    usar = [o["arquivo"] for o in ordem if o["nome"] in quem]
    print("Gere a imagem seguindo exatamente esta especificação em JSON:")
    print(json.dumps(spec, ensure_ascii=False, indent=1))
    sys.stderr.write("fotos, nesta ordem: " + " ".join(usar) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
