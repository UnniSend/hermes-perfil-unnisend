"""Kit da consultoria Torriani dentro do Hermes da UnniSend.

O kit vale numa conversa quando se sabe o negócio (sendflow|unnichat) e a pasta do clone do kit. Os dois vêm,
nesta ordem:
  1. do terminal que abriu a conversa: `torriani send|unni` (scripts/torriani.sh) exporta UNNISEND_TORRIANI_NEGOCIO
     e UNNISEND_TORRIANI_REPO, e o perfil manda esses nomes ao gateway (terminal.client_env_passthrough). Desde que o
     chat roda no gateway, o ambiente do gateway NÃO é o do terminal da pessoa: o valor chega por conversa. Conversa
     aberta por um terminal só usa o que esse terminal mandou (mais o .env do perfil), nunca o ambiente do gateway,
     que pode ter vindo de outro terminal;
  2. do .env do PRÓPRIO perfil: no servidor da web um único processo atende todos os perfis e o ambiente dele não
     tem o negócio de ninguém (conferido em /proc/<pid>/environ, 25/11); cada perfil web tem
     UNNISEND_TORRIANI_NEGOCIO e UNNISEND_TORRIANI_REPO no .env. Sem isto o /me-guia da web perguntava
     "SendFlow ou UnniChat?" e opinava sobre o negócio errado (Ari, 25/11);
  3. do ambiente do processo (Hermes antigo, em que a conversa rodava dentro do próprio terminal).
A decisão é tomada a cada conversa nova (a seção do prompt é calculada na hora), não no import do plugin.
Com negócio e pasta válidos:
  1. põe no prompt de sistema o negócio fixado e a regra de não trocar de negócio (o kit do Torriani exige escolha
     explícita; o isolamento entre SendFlow e UnniChat vem daí);
  2. /torriani lista os comandos de barra do negócio (as skills do kit, ligadas por link simbólico em
     <perfil>/torriani-skills pelo launcher) e a versão do kit.
As skills em si são carregadas pelo próprio Hermes (skills.external_dirs: torriani-skills no config do perfil).
Fora do kit o plugin não acrescenta nada ao prompt e /torriani só explica como abrir o kit. Da chave de imagem só
confere se existe; nunca imprime chave.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

# Pasta do perfil = onde este plugin está instalado (<perfil>/plugins/<nome>/). Não usar HERMES_HOME: dentro do
# gateway ele aponta para a casa de OUTRO perfil (no Mac do Israel, ~/.hermes), e o plugin lia o .env errado (06/11).
# O Hermes importa uma cópia deste módulo por perfil (o arquivo de cada perfil), então _HOME é sempre o perfil certo.
_HOME = Path(__file__).resolve().parent.parent.parent
_SKILLS = _HOME / "torriani-skills"
NOMES = {"sendflow": "SendFlow", "unnichat": "UnniChat"}
_APELIDOS = {"sendflow": "sendflow", "send": "sendflow", "sendi": "sendflow", "unnichat": "unnichat", "unni": "unnichat"}


def _env_do_perfil() -> dict[str, str]:
    """KEY=valor do .env deste perfil, lido na hora (o .env pode mudar com o gateway no ar)."""
    valores: dict[str, str] = {}
    try:
        texto = (_HOME / ".env").read_text(encoding="utf-8-sig")
    except OSError:
        return valores
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha.startswith("export "):
            linha = linha[len("export "):].lstrip()
        nome, sep, valor = linha.partition("=")
        if sep and nome and not nome.startswith("#"):
            valores[nome.strip()] = valor.strip().strip('"').strip("'")
    return valores


def _env_da_conversa() -> dict | None:
    """O que o terminal que abriu esta conversa mandou ao gateway; None quando a conversa não veio de um terminal
    (web, Desktop, Hermes antigo) ou fora de uma conversa."""
    try:
        from agent.session_client_env import bound_client_env
        env = bound_client_env()
    except Exception:
        return None
    return env if isinstance(env, dict) else None


def _valor(nome: str, env_perfil: dict[str, str]) -> str:
    conversa = _env_da_conversa()
    if conversa is not None and str(conversa.get(nome) or "").strip():
        return str(conversa[nome]).strip()
    if (env_perfil.get(nome) or "").strip():
        return env_perfil[nome].strip()
    if conversa is None:  # conversa aberta por terminal não herda o ambiente do gateway (pode ser de outro terminal)
        return (os.environ.get(nome) or "").strip()
    return ""


def _kit() -> tuple[str, Path, dict[str, str]] | None:
    """(negócio, pasta do kit, .env do perfil) desta conversa, ou None fora do kit."""
    env_perfil = _env_do_perfil()
    negocio = _APELIDOS.get(_valor("UNNISEND_TORRIANI_NEGOCIO", env_perfil).lower(), "")
    pasta = _valor("UNNISEND_TORRIANI_REPO", env_perfil)
    if not negocio or not pasta:
        return None
    repo = Path(pasta).expanduser()
    return (negocio, repo, env_perfil) if repo.is_dir() else None


def _versao(repo: Path) -> str:
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%h de %ad", "--date=format:%d/%m %H:%M"],
                           cwd=str(repo), capture_output=True, text=True, timeout=5, check=False)
        return r.stdout.strip() or "?"
    except Exception:
        return "?"


def _comandos() -> list[str]:
    try:
        return sorted(p.name for p in _SKILLS.iterdir() if (p / "SKILL.md").exists())
    except OSError:
        return []


def _comando_torriani(raw: str) -> str:
    kit = _kit()
    if kit is None:
        return ("O kit do Torriani não está aberto nesta conversa. No terminal: `torriani send` (SendFlow) "
                "ou `torriani unni` (UnniChat).")
    negocio, repo, _ = kit
    cmds = _comandos()
    linhas = [f"Kit da consultoria Torriani, versão {_versao(repo)}, negócio fixado: {NOMES[negocio]}.",
              f"Pasta: {repo / 'ContextOS'}", "",
              f"Comandos deste negócio ({len(cmds)}):"]
    linhas += [f"  /{c}" for c in cmds]
    linhas += ["", "Para o outro negócio, feche e abra com `torriani send` ou `torriani unni`.",
               "Entregas vão para outputs/<negócio>/ dentro da pasta; o repositório é só leitura (nada sobe para o GitHub daqui)."]
    return "\n".join(linhas)


def _secao(info=None) -> str:
    """Bloco do prompt de sistema desta conversa ("" fora do kit: o Hermes não acrescenta nada)."""
    kit = _kit()
    if kit is None:
        return ""
    negocio, repo, env_perfil = kit
    tem_imagem = bool(_valor("UNNISEND_IMAGEM_OR", env_perfil))  # só a presença; o valor nunca sai daqui
    return (
        f"# Kit da consultoria Torriani (sessão fixada em {NOMES[negocio]})\n"
        f"Você está dentro de {repo / 'ContextOS'}. O AGENTS.md dessa pasta é o contrato do Torriani e manda. "
        f"Negócio explícito desta sessão: `{negocio}`. Não troque de negócio nem leia negocios/ do outro; "
        f"use só as skills {negocio}-* (comandos de barra) e os squads por elas indicados; grave em outputs/{negocio}/. "
        "Não instale nada no HOME, não publique, não gaste, não conecte serviço externo: este kit é preparado, não integrado. "
        "Se um script do kit falhar, mostre o erro completo e diga que o Torriani precisa corrigir no repositório dele.\n"
        "Arquivos: o clone traz só texto, logos (svg) e fontes (ttf/otf/woff). Artes do Instagram, fotos, prints, manuais em PDF "
        "e acervos ficam no GitHub. Imagem ou arquivo de referência que não estiver no disco: rode "
        "`buscar-arquivo.sh <caminho relativo a ContextOS/>` (está no PATH; `--listar <pasta>` mostra o que existe) ANTES de dizer "
        "que não existe. Baixe só o que for usar, nunca a pasta artes/ inteira."
        + ("\nImagem: OPENROUTER_API_KEY está disponível nos comandos de terminal desta sessão (confira com `test -n \"$OPENROUTER_API_KEY\" && echo ok`); "
           "é a chave da empresa, com limite mensal, só para google/gemini-2.5-flash-image. Nunca a imprima, nunca a grave em arquivo, "
           "nunca a mande para outro endereço que não openrouter.ai." if tem_imagem else
           "\nImagem: a chave do OpenRouter não veio para esta sessão (sua área não tem acesso ou o servidor não respondeu); se pedirem imagem, diga isso e pare.")
    )


def register(ctx) -> None:
    try:
        # Calculada a cada conversa nova: o negócio é da conversa (terminal) ou do perfil (.env), não do processo.
        ctx.register_system_prompt_section("unnisend.torriani", _secao, position="after_memory", max_chars=2000)
    except TypeError:  # Hermes antigo, que só aceita texto pronto: decide agora, como antes
        texto = _secao()
        if texto:
            ctx.register_system_prompt_section("unnisend.torriani", texto, position="after_memory", max_chars=2000)
    # Sempre registrado: no gateway o negócio só aparece na conversa, não na hora em que o plugin carrega.
    # Fora do kit, /torriani explica como abrir.
    ctx.register_command("torriani", _comando_torriani, description="Kit do Torriani: negócio fixado, versão e comandos disponíveis")
