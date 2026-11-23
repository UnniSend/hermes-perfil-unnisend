---
name: poster-do-time
description: Use quando pedirem pôster de filme, capa ou arte com o rosto das pessoas do time (sprint, campanha, evento, celebração). Monta a ficha de rosto em JSON + fotos com nome, gera no GPT Image 2.5 (Higgsfield) e confere rosto por rosto antes de entregar.
---

# Pôster do time (rostos reais)

Quem usa: o Ryan (marketing). Serve para pôster de filme da sprint, capa de projeto, arte de evento interno:
qualquer imagem em que pessoas reais do time precisam sair reconhecíveis.

O que faz a diferença na semelhança (testado em 23/11/2026, 8 pessoas do Marketing SendFlow):

| Jeito | Semelhança média |
|---|---|
| GPT Image 2, prompt em texto, fotos sem nome | ~6,5 de 10, dois homens de barba saíram com o mesmo rosto |
| GPT Image 2.5 `max`, ficha JSON + fotos com nome (prova completa deste roteiro) | 1ª imagem: um homem saiu com o rosto de outro parecido; depois de 2 correções: todos presentes, notas 7 a 8 |

## 1. Juntar o material (antes de gastar crédito)

- **Assunto da semana:** a página da planning no Notion (metas, entregáveis por pessoa, datas) e a transcrição da
  reunião. Tire dali a missão de cada pessoa e 3 datas para o rodapé. Não invente número nem prazo.
- **Pasta do time** (fica no computador de quem pede, NUNCA neste repositório, que é público): `equipe.json` + uma
  foto de cada pessoa. Modelo em `templates/equipe.json`.
  - Foto boa = rosto de frente, colorida, com o rosto ocupando boa parte da foto. Foto de corpo inteiro e foto em
    preto e branco derrubam a semelhança daquela pessoa; peça outra quando der.
  - A ficha `rosto` de cada pessoa descreve só traço físico: formato do rosto, pele, olhos, sobrancelhas, nariz,
    boca, cabelo (cor, comprimento, textura, risca), barba, óculos, idade aparente. Seja específico no que distingue
    uma pessoa da outra (ex.: "barba mais curta e rente que a do colega de barba", "óculos SEMPRE"). Escreva a ficha olhando a
    foto (vision), não de memória.
- **Cena:** copie `templates/cena.json`, escreva a composição (quem fica em cada fileira), a missão de cada pessoa e
  os textos do pôster com acento.

## 2. Gerar

```
S=<pasta desta skill>
python3 $S/scripts/rotular_fotos.py <pasta_do_time> <pasta_trabalho>/fotos
python3 $S/scripts/montar_prompt.py <pasta_do_time> <pasta_trabalho>/cena.json <pasta_trabalho>/fotos > <pasta_trabalho>/prompt.txt
```

O segundo comando imprime a ordem das fotos. Mande as fotos NESSA ordem ("imagem 1" do prompt = primeira foto):

```
cd <pasta_trabalho>/fotos
higgsfield generate create gpt_image_2_5 --prompt "$(cat ../prompt.txt)" \
  --image 01-....jpg --image 02-....jpg ... \
  --aspect_ratio 2:3 --resolution 2k --quality max --wait --wait-timeout 9m
```

- Custo: 7 créditos por imagem em `max` (2,25 em `high`). Confira antes com `higgsfield generate cost ...` (mesmos
  parâmetros) e diga o valor a quem pediu.
- O prompt vai como TEXTO com o JSON dentro (o `montar_prompt.py` já faz assim). JSON puro no `--prompt` dá
  `prompt should be string, got object`.
- Cor: o script já pede gradação natural e a cor da marca só como luz e título. Pedir "só preto e amarelo" pinta os
  rostos de dourado e fica feio.
- Até 8 pessoas por imagem funciona. Mais que isso, os rostos ficam pequenos: divida em dois pôsteres ou escolha
  quem aparece.

## 3. Conferir rosto por rosto (obrigatório)

```
curl -s -o <pasta_trabalho>/poster.png "<url que o higgsfield devolveu>"
python3 $S/scripts/conferir_rostos.py <pasta_trabalho>/poster.png <pasta_trabalho>/fotos <pasta_trabalho>/prancha.jpg
```

Abra a prancha (vision) e, para cada rosto do pôster, diga de quem é e dê nota de 1 a 10 de semelhança com a foto.
Olhar só o pôster inteiro não pega troca de rosto. Procure em especial: alguém faltando, alguém repetido (o modelo
copia o rosto de uma pessoa parecida no lugar de outra) e gênero trocado. A prancha pode trazer um rosto a mais
(robô, mascote, pessoa no palco): ignore. Confira também se o texto saiu igual ao pedido, com acento.

## 4. Corrigir só quem ficou ruim

Não gere tudo de novo. Edite o pôster mandando ele como imagem 1 e só as fotos de quem precisa de correção:

```
higgsfield generate create gpt_image_2_5 --prompt "$(cat correcao.txt)" \
  --image poster.png --image fotos/06-fulano.jpg --image fotos/08-beltrano.jpg \
  --aspect_ratio 2:3 --resolution 2k --quality max --wait --wait-timeout 9m
```

`correcao.txt`: "Edite a imagem 1. Mantenha TUDO igual (composição, posições, roupas, luz, cores, textos e TODOS os
outros rostos). Corrija SOMENTE estes rostos:" + JSON com `posicao` (ex.: "meio, à direita, homem de óculos e
moletom"), `pessoa`, `referencia` ("imagem 2") e `detalhes`. Peça para não alargar nem arredondar os rostos: esse
modelo tende a deixar todo mundo com o rosto mais largo e mais velho.

- A edição pode estragar outra pessoa (na prova, corrigir um rosto transformou uma mulher do lado num homem de cabelo longo).
  Por isso: na correção, cite pelo lugar quem já está certo e deve ficar igual, diga o gênero da pessoa corrigida
  ("é uma MULHER: sem barba") e confira a prancha inteira de novo depois de cada edição, não só o rosto corrigido.
- Um pôster de 8 pessoas costuma pedir 1 a 2 correções. Conte isso no custo: 7 créditos por rodada (prova de
  23/11: 1 geração + 2 correções = 21 créditos, todo mundo presente, notas 7 a 8).

## 5. Entregar

- Um arquivo PNG com dd/mm no nome. Junto, em poucas linhas: quem ficou bem, quem ficou mais fraco e por quê
  (normalmente a foto de referência), créditos gastos.
- Semelhança perfeita não existe com foto única: nota 7 a 8 é o normal. Para nota 9+, o caminho é treinar o
  rosto da pessoa no Higgsfield (Soul ID, 10 a 20 fotos dela); isso só com autorização do Israel.
- Não publique nem mande ao time sem o OK de quem pediu.

## Se o `higgsfield` não estiver no computador

Os créditos são da conta da empresa (equipe@sendflow.com.br). Instalar e entrar nessa conta é com o Israel: diga
isso à pessoa e pare. Não use outro gerador para "quebrar o galho" (o Gemini do kit não segura rosto de foto).
