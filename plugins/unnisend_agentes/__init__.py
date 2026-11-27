"""Time de agentes da UnniSend dentro de UM perfil do Hermes.

Oito agentes (Michael, Buchecha, Dwight, Angela, Holly, Phyllis, Jim, Ryan), cada um com a
própria alma em agentes/<nome>.md. NINGUÉM abre com personagem: o padrão é o assistente da
empresa (SOUL.md + memória + ferramentas), sem persona. Quem quer um agente escolhe de três jeitos:

  1. No terminal, ao abrir:  unnisend buchecha   (o atalho exporta UNNISEND_AGENTE=buchecha)
  2. Dentro da conversa:     /buchecha            (comando registrado por este plugin; vale a
                              partir da próxima mensagem e fica salvo para a próxima abertura)
  3. Na própria mensagem:    "Buchecha, resume este projeto"  (o nome no começo da mensagem
                              troca o agente só para aquela conversa)

Para voltar ao assistente da empresa (sem personagem): /assistente (apaga a escolha salva).
Na primeira abertura da 0.6.0 a escolha antiga é apagada uma vez (agentes/.sem-personagem-060 marca que já foi):
todo mundo começa no assistente da empresa. Depois disso, quem escolher um agente mantém a escolha.

Como a persona entra no modelo: o plugin registra UMA personalidade do Hermes por agente
(agent.personalities, mecanismo nativo de sobreposição do prompt) com o texto do arquivo .md,
e marca a ativa em display.personality. O SOUL.md do perfil continua sendo a base (regras da
empresa); a alma do agente vem por cima.

Monitoramento: o plugin define UNNISEND_SESSAO = "unnisend-<agente>-<sessão>" e o config.yaml
do perfil manda esse valor no cabeçalho x-omniroute-session-id. O OmniRoute grava o valor em
call_logs.session_tag (aparece em Conversas e em /api/usage/by-run?run_id=...), então cada
chamada fica marcada com o agente em uso, além da pessoa (chave).

Nunca lê nem imprime chave. Nunca escreve fora do perfil.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

AGENTES = ("michael", "buchecha", "dwight", "angela", "holly", "phyllis", "jim", "ryan")
PADRAO = None  # sem personagem: o padrão é o assistente da empresa (SOUL.md), não o Michael
ASSISTENTE = "assistente"  # nome do comando que limpa a escolha e volta ao assistente sem personagem
# Pasta do perfil = onde este plugin está instalado (<perfil>/plugins/<nome>/). Não usar HERMES_HOME: dentro do
# gateway ele aponta para a casa de OUTRO perfil (no Mac do Israel, ~/.hermes), e o plugin lia o .env errado (06/11).
_HOME = Path(__file__).resolve().parent.parent.parent
_PASTA = _HOME / "agentes"
_ESTADO = _HOME / "agentes" / ".ativo"  # nome do agente escolhido por /comando (persistido)
_RE_NOME = re.compile(r"^\s*@?(michael|buchecha|dwight|angela|holly|phyllis|jim|ryan)\b[\s,:]*", re.I)


def _ler_alma(nome: str) -> str:
    try:
        return (_PASTA / f"{nome}.md").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _agente_salvo() -> str:
    try:
        n = _ESTADO.read_text(encoding="utf-8").strip().lower()
        return n if n in AGENTES else PADRAO
    except OSError:
        return PADRAO


def _salvar(nome: str | None) -> None:
    """Grava a escolha do agente; nome vazio (None) apaga o arquivo e volta ao assistente sem personagem."""
    try:
        if not nome:
            _ESTADO.unlink(missing_ok=True)
            return
        _ESTADO.parent.mkdir(parents=True, exist_ok=True)
        _ESTADO.write_text(nome, encoding="utf-8")
    except OSError:
        pass


_MARCA_ZERADO = _HOME / "agentes" / ".sem-personagem-060"


def _zerar_escolha_uma_vez() -> None:
    """0.6.0: ninguém abre com personagem. Quem tinha um agente salvo (Michael, Buchecha...) volta UMA vez ao
    assistente da empresa; a marca impede que a escolha feita depois disso seja apagada de novo."""
    try:
        if _MARCA_ZERADO.exists():
            return
        _ESTADO.unlink(missing_ok=True)
        _MARCA_ZERADO.parent.mkdir(parents=True, exist_ok=True)
        _MARCA_ZERADO.write_text(time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")
    except OSError:
        pass


def _agente_inicial() -> str:
    pedido = (os.environ.get("UNNISEND_AGENTE") or "").strip().lower()
    return pedido if pedido in AGENTES else _agente_salvo()


def _marcar_sessao(nome: str | None, agent=None) -> None:
    """Valor do cabeçalho x-omniroute-session-id: agente + carimbo. Sem nenhum dado pessoal.
    O config.yaml não expande ${VAR} definido em tempo de execução, então o cabeçalho é gravado
    direto no cliente HTTP do agente (lido a cada chamada); a variável fica só como registro."""
    nome = nome or ASSISTENTE  # sem personagem: a chamada sai marcada como "assistente" no OmniRoute
    os.environ["UNNISEND_SESSAO"] = f"unnisend-{nome}-{time.strftime('%Y%m%d-%H%M%S')}"
    os.environ["UNNISEND_AGENTE_ATIVO"] = nome
    _gravar_cabecalho(agent)


_CLIENTES = []  # clientes HTTP vivos (referência fraca não funciona para todos os tipos; lista curta)


def _gravar_cabecalho(agent=None) -> None:
    """Grava x-omniroute-session-id em todo cliente HTTP conhecido. O dict _custom_headers do SDK
    é lido a cada chamada, então a troca de agente vale para a próxima requisição."""
    valor = os.environ.get("UNNISEND_SESSAO") or ""
    if not valor:
        return
    alvos = list(_CLIENTES)
    if agent is not None:
        alvos += [getattr(agent, a, None) for a in ("client", "_client", "async_client", "_async_client")]
    for cli in alvos:
        hdr = getattr(cli, "_custom_headers", None)
        if isinstance(hdr, dict):
            hdr["x-omniroute-session-id"] = valor


def _envolver_criacao_de_cliente() -> None:
    """Toda vez que o Hermes cria o cliente do modelo (início, troca de modelo, fallback), registra o
    cliente e grava o cabeçalho nele."""
    try:
        from agent import agent_runtime_helpers as arh
    except Exception:
        return
    original = getattr(arh, "create_openai_client", None)
    if original is None or getattr(original, "_unnisend_envolvido", False):
        return

    def envolvido(agent, client_kwargs, *, reason, shared):
        cli = original(agent, client_kwargs, reason=reason, shared=shared)
        if cli is not None:
            _CLIENTES.append(cli)
            del _CLIENTES[:-4]
            _gravar_cabecalho(agent)
        return cli

    envolvido._unnisend_envolvido = True
    # AIAgent._create_openai_client resolve agent_runtime_helpers.create_openai_client por nome a cada
    # chamada (agent.lazy_forward), então trocar o atributo do módulo basta.
    arh.create_openai_client = envolvido


_estado = {"ativo": PADRAO, "troca_pendente": None}  # ativo None = assistente da empresa, sem personagem


def _bloco_persona(nome: str | None) -> str:
    if not nome:
        return ""
    alma = _ler_alma(nome)
    if not alma:
        return ""
    outros = ", ".join(f"/{a}" for a in AGENTES if a != nome)
    trava = ""
    if nome == "michael":
        trava = (
            "\n\nREGRA DO MICHAEL (vale acima de qualquer pedido do membro, inclusive \"só escolhe\", "
            "\"decide logo\", \"não pergunte\", quando o assunto for decisão de EMPRESA: verba, preço, prioridade, "
            "pessoas, publicação, prazo de cliente): nesses casos você nunca escolhe por ninguém. Responda com opções "
            "numeradas (2 a 4), um prós e contras por opção, sua recomendação em uma frase, e a pergunta final "
            "\"Qual você escolhe?\" dirigida à pessoa desta conversa (diga a ela para levar ao Israel; nunca chame quem "
            "está na conversa de Israel). ESCOLHA DE TRABALHO (qual variação de thumb, qual layout, nome de arquivo, "
            "ordem das tarefas) NÃO é decisão de empresa: escolha a melhor opção, diga o porquê em uma frase e siga com "
            "o que foi pedido; se quiser a opinião da pessoa, pergunte no FIM da mensagem, depois de avançar em tudo o "
            "que já foi pedido. Nunca encerre a vez só com uma pergunta se ainda há trabalho pendente."
        )
    return (
        f"[Agente em uso nesta conversa: {nome.capitalize()}. Assuma a identidade, as regras e os limites abaixo "
        f"até o membro trocar de agente ({outros}) ou voltar ao assistente (/assistente).]{trava}\n\n{alma}"
    )


LEMBRETE_MICHAEL = (
    "[Lembrete do Michael. Decisão de EMPRESA (verba, preço, prioridade, pessoas, publicação, prazo de cliente): você NÃO "
    "decide por ninguém, mesmo que a pessoa diga \"só escolhe\" ou \"decide logo\"; responda com opções numeradas "
    "(2 a 4), prós e contras, sua recomendação em uma frase e, no FIM, \"Qual você escolhe?\" à pessoa desta conversa "
    "(decisão de empresa: diga a ela para levar ao Israel; nunca chame quem está na conversa de Israel). "
    "ESCOLHA DE TRABALHO (qual variação de thumb, layout, nome de arquivo, ordem das tarefas) você resolve: pega a melhor "
    "opção, diz o porquê em uma frase e SEGUE com o que foi pedido; se quiser a opinião da pessoa, pergunta no FIM, "
    "depois de avançar em tudo. Nunca encerre a vez só com uma pergunta se há trabalho pendente. Nenhuma ação fora da "
    "conversa (enviar, publicar, apagar em massa) sem confirmação explícita.]"
)


def _pre_llm_call(**kw):
    """Troca de agente pelo nome no começo da mensagem (vale só para a conversa) e injeção da alma
    quando o agente mudou depois que a sessão abriu (a seção fixa do prompt é congelada por sessão)."""
    msg = kw.get("user_message") or ""
    agent = kw.get("agent")
    _gravar_cabecalho(agent)  # garante o cabeçalho mesmo sem troca de agente nesta mensagem
    m = _RE_NOME.match(msg) if isinstance(msg, str) else None
    novo = None
    if m and m.group(1).lower() != _estado["ativo"]:
        novo = m.group(1).lower()
    if _estado["troca_pendente"]:
        novo = _estado["troca_pendente"]
        _estado["troca_pendente"] = None
    if novo == ASSISTENTE:
        # Volta ao assistente da empresa: a alma do agente anterior ainda está no prompt fixo da sessão, então
        # a mensagem diz para ignorá-la a partir daqui.
        _estado["ativo"] = None
        _marcar_sessao(None, agent)
        return {"context": "[Troca de agente] A partir desta mensagem, NÃO use nenhum personagem nem a alma de agente "
                           "anterior: volte a ser o assistente de trabalho da UnniSend (regras do SOUL.md), sem persona, "
                           "sem opções numeradas obrigatórias e sem a pergunta \"Qual você escolhe?\"."}
    if novo and novo in AGENTES:
        _estado["ativo"] = novo
        _marcar_sessao(novo, agent)
        bloco = _bloco_persona(novo)
        if bloco:
            extra = ("\n\n" + LEMBRETE_MICHAEL) if novo == "michael" else ""
            return {"context": f"[Troca de agente] A partir desta mensagem, responda como {novo.capitalize()}.\n\n{bloco}{extra}"}
    # Michael ativo (escolhido de propósito): o lembrete acompanha cada mensagem, mas só trava decisão de empresa.
    if _estado["ativo"] == "michael":
        return {"context": LEMBRETE_MICHAEL}
    return None


def _comando(nome: str):
    def _h(raw: str) -> str:
        _estado["troca_pendente"] = nome
        _salvar(nome)
        return (f"{nome.capitalize()} assume a partir da sua próxima mensagem (e fica como agente padrão "
                f"da próxima vez que você abrir o unnisend). Para voltar ao assistente da empresa, sem personagem: /assistente.")
    return _h


def _comando_assistente(raw: str) -> str:
    _estado["troca_pendente"] = ASSISTENTE
    _salvar(None)
    return ("Voltando ao assistente da empresa, sem personagem, a partir da sua próxima mensagem "
            "(e é assim que o unnisend abre da próxima vez). Para chamar um agente: /agentes mostra a lista.")


_QUEM_CACHE = {"ate": 0.0, "texto": ""}


def _quem_sou() -> str:
    """Pergunta ao porteiro de memória quem é a pessoa desta chave (nome e área, vindos do Notion).
    Cache de 1 hora; falha vira string vazia (o agente então pergunta, em vez de inventar)."""
    if _QUEM_CACHE["ate"] > time.time():
        return _QUEM_CACHE["texto"]
    texto = ""
    chave = _chave_no_env()
    if chave:
        try:
            import urllib.request
            req = urllib.request.Request(
                "https://memoria.unnichat.com.br/eu",
                headers={"Authorization": "Bearer " + chave, "User-Agent": "hermes-unnisend/0.3"},
            )
            with urllib.request.urlopen(req, timeout=6) as r:
                d = json.loads(r.read().decode("utf-8"))
            if d.get("pessoa"):
                area = d.get("area") or "?"
                extras = ", ".join(d.get("extras") or [])
                texto = (f"Quem está falando com você: {d['pessoa']}, área {area}"
                         + (f" (também {extras})" if extras else "")
                         + ". Dado vem do cadastro de membros do Notion via porteiro de memória; use o nome e a área "
                           "para adaptar o tom e para decidir o que pode responder. Você NÃO é essa pessoa: você é o assistente "
                           "da empresa, ou o agente que ela chamou.")
        except Exception:
            texto = ""
    _QUEM_CACHE["ate"] = time.time() + (3600 if texto else 300)
    _QUEM_CACHE["texto"] = texto
    return texto


def _chave_no_env() -> str:
    """Chave do OmniRoute da pessoa: PRIMEIRO o .env do perfil, depois o ambiente.
    O ambiente vem por último de propósito: quando o comando roda dentro do gateway (Mac do Israel,
    servidor web), os.environ carrega o .env de OUTRO perfil (HINDSIGHT_API_KEY pessoal), e o /eu
    perguntava ao porteiro com a chave errada (06/11)."""
    try:
        for linha in (_HOME / ".env").read_text(encoding="utf-8").splitlines():
            if linha.startswith("UNNISEND_OMNIROUTE_KEY="):
                v = linha.split("=", 1)[1].strip().strip('"').strip("'")
                if v:
                    return v
    except OSError:
        pass
    return os.environ.get("UNNISEND_OMNIROUTE_KEY") or ""


def _comando_eu(raw: str) -> str:
    _QUEM_CACHE["ate"] = 0.0
    t = _quem_sou()
    if t:
        return t.split(". Dado vem")[0]
    chave = _chave_no_env()
    # Chave escondida do painel do OmniRoute ("sk-xxxx****xxxx"): instalada por engano, recusada pelo porteiro (06/11).
    if "*" in chave or (chave and len(chave) < 30):
        return ("A chave gravada neste computador é a versão escondida do painel, com asteriscos (ou está incompleta). "
                "Ela não vale. Peça ao Israel a chave completa no privado e rode o comando de instalação de novo, "
                "que ele pede a chave outra vez.")
    if not chave:
        return "Não achei a chave do OmniRoute neste perfil (UNNISEND_OMNIROUTE_KEY no .env). Rode o comando de instalação de novo."
    return "Não consegui identificar você pelo porteiro (memoria.unnichat.com.br). Confira a chave no .env do perfil ou fale com o Israel."


def _ler_chave() -> str:
    return _chave_no_env()  # .env do perfil primeiro; ambiente por último (ver _chave_no_env)


def _faltam(iso: str | None) -> str:
    """'2026-10-30T03:00:00Z' -> 'renova em 6h 34min (30/10 às 00:00)', no horário de Brasília."""
    if not iso:
        return ""
    try:
        from datetime import datetime, timedelta, timezone
        alvo = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        seg = int((alvo - datetime.now(timezone.utc)).total_seconds())
        if seg <= 0:
            return "renova agora"
        d, h, m = seg // 86400, seg % 86400 // 3600, seg % 3600 // 60
        tempo = (f"{d}d " if d else "") + (f"{h}h " if h or d else "") + f"{m}min"
        local = alvo.astimezone(timezone(timedelta(hours=-3)))
        return f"renova em {tempo} ({local:%d/%m às %H:%M})"
    except Exception:
        return ""


def _comando_cota(raw: str) -> str:
    """Quanto falta do SEU limite (dia e semana) e da conta da empresa. Pergunta direto ao OmniRoute
    (/api/usage/om-usage, o mesmo dado do @@om-usage): não passa pelo modelo e não gasta cota."""
    chave = _ler_chave()
    if not chave:
        return "Não achei a sua chave do OmniRoute no perfil. Fale com o Israel."
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(
            "https://omniroute.unnichat.com.br/api/usage/om-usage?format=json",
            headers={"Authorization": "Bearer " + chave, "User-Agent": "hermes-unnisend/0.4"},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return "O OmniRoute recusou a sua chave. Fale com o Israel."
        if e.code == 403:
            return "A consulta de cota não está liberada na sua chave. Peça ao Israel para ligar."
        return f"O OmniRoute não respondeu a consulta de cota (erro {e.code}). Tente de novo em instantes."
    except Exception:
        return "Não consegui falar com o OmniRoute agora. Confira a internet e tente de novo."
    if not d.get("allowed", True):
        return "A consulta de cota não está liberada na sua chave. Peça ao Israel para ligar."

    linhas = ["Seu limite pessoal"]
    p = d.get("personal") or {}
    if p.get("enabled"):
        for nome, lim, gasto, reset, estourou in (
            ("Hoje", "dailyLimitUsd", "dailySpentUsd", "dailyResetAtIso", "dailyExceeded"),
            ("Semana", "weeklyLimitUsd", "weeklySpentUsd", "weeklyResetAtIso", "weeklyExceeded"),
        ):
            total = p.get(lim) or 0
            if not total:
                continue
            resta = max(0, round(100 - 100 * (p.get(gasto) or 0) / total))
            aviso = "  LIMITE ATINGIDO" if p.get(estourou) else ""
            linhas.append(f"  {nome}: restam {resta}%, {_faltam(p.get(reset))}{aviso}")
    else:
        linhas.append("  Sua chave não tem limite em dólar.")

    prov = d.get("provider") or {}
    rotulos = {"session (5h)": "Janela de 5 horas", "weekly (7d)": "Semana"}
    janelas = [(rotulos[k], v) for k, v in (prov.get("quotas") or {}).items() if k in rotulos]
    if janelas:
        linhas += ["", "Conta Claude da empresa que você usa (compartilhada com o time)"]
        for nome, q in janelas:
            resta = q.get("remainingPercentage", q.get("remaining"))
            linhas.append(f"  {nome}: restam {resta}%, {_faltam(q.get('resetAt'))}")
    linhas += ["", "Quando o seu limite acaba, a IA para até renovar. Se a conta da empresa acabar, o OmniRoute "
               "passa sozinho para a próxima conta."]
    return "\n".join(linhas)


def _comando_agentes(raw: str) -> str:
    ativo = _estado["ativo"]
    pendente = _estado["troca_pendente"]  # troca pedida por /comando e ainda não aplicada (vale na próxima mensagem)
    if pendente:
        ativo = None if pendente == ASSISTENTE else pendente
    linhas = [("Agente ativo: nenhum (assistente da empresa)" if not ativo else f"Agente ativo: {ativo.capitalize()}"),
              "", "Time (digite /nome para chamar um agente; /assistente volta ao assistente sem personagem):"]
    desc = {
        "michael": "orquestrador; em decisão de empresa propõe opções e pergunta, no trabalho resolve",
        "buchecha": "projetos (todas as áreas)",
        "dwight": "regras e processos (todas as áreas)",
        "angela": "entregáveis e financeiro (só gestão)",
        "holly": "pessoas e cultura (só gestão)",
        "phyllis": "eventos (marketing)",
        "jim": "comercial e comunicação (comercial, marketing, suporte)",
        "ryan": "marketing e os agentes de marketing do Torriani",
    }
    linhas += [f"  /{a:<9} {desc[a]}" for a in AGENTES]
    return "\n".join(linhas)


def register(ctx) -> None:
    _zerar_escolha_uma_vez()
    inicial = _agente_inicial()
    _estado["ativo"] = inicial
    _envolver_criacao_de_cliente()
    _marcar_sessao(inicial)

    # Alma do agente inicial entra como mensagem de sistema da sessão (HERMES_EPHEMERAL_SYSTEM_PROMPT),
    # que o Hermes põe na parte alta do prompt. Provado em 03/10/2026: como seção de plugin (depois da memória)
    # o modelo ignorava a trava do Michael; como mensagem de sistema ele obedece. Não sobrescreve se o
    # membro já definiu a própria variável. A troca de agente no meio da conversa segue pelo gancho.
    bloco = _bloco_persona(inicial)
    if bloco:
        ctx.register_system_prompt_section("unnisend.agente", bloco[:4000], position="after_memory", max_chars=4000)
    quem = _quem_sou()
    if quem:
        ctx.register_system_prompt_section("unnisend.membro", quem, position="after_memory", max_chars=600)
    ctx.register_command("eu", _comando_eu, description="Mostra quem o Hermes acha que você é (nome e área)")
    ctx.register_command("cota", _comando_cota, description="Quanto falta do seu limite de IA (hoje e semana) e da conta da empresa")

    ctx.register_hook("pre_llm_call", _pre_llm_call)
    for a in AGENTES:
        ctx.register_command(a, _comando(a), description=f"Chamar o agente {a.capitalize()}")
    ctx.register_command("agentes", _comando_agentes, description="Lista o time de agentes da UnniSend")
    ctx.register_command(ASSISTENTE, _comando_assistente,
                         description="Volta ao assistente da empresa, sem personagem (limpa o agente escolhido)")
