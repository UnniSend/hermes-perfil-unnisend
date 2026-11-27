"""Atualização automática do perfil da UnniSend com o Hermes ABERTO.

Problema que resolve: o atalho `unnisend` atualiza o perfil só na abertura. Quem deixa o
Hermes aberto por dias nunca receberia a versão nova. Este plugin roda antes de cada
mensagem (gancho pre_llm_call): no máximo a cada INTERVALO segundos, compara a versão
publicada no GitHub com a instalada; se mudou, roda `hermes profile update` em segundo
plano (silencioso, sem mexer em .env nem nas conversas) e avisa o membro na resposta.

Nunca imprime chaves. Nunca bloqueia a conversa: a verificação é rápida (1 pedido HTTP com
tempo limite de 4 s) e a atualização roda em processo separado.

MCPs da pessoa: `profile update --force-config` (deste plugin, do atalho `unnisend` e do instalador) troca o
config.yaml inteiro pelo do repositório e apagaria um MCP que a pessoa conectou. Por isso:
  1. o Canva vem no config do repositório DESLIGADO (enabled: false): quem não usa nunca tenta login;
  2. Canva ligado = existe o login do Canva da pessoa no perfil (mcp-tokens/canva.json, gravado por
     `hermes -p unnisend mcp login canva`). A atualização não mexe nessa pasta, e o plugin religa o Canva sempre que
     acha o login e o config diz desligado. Desligar de vez: `hermes -p unnisend mcp remove canva` (apaga o login);
  3. outro MCP que a pessoa acrescentou fica guardado em mcp-pessoais.json (arquivo da pessoa, fora da distribuição,
     modo 600) e volta para o config.yaml depois de cada atualização, venha ela de onde vier.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

PERFIL = Path(__file__).resolve().parents[2].name  # nome do perfil instalado (unnisend)
REPO_RAW = "https://raw.githubusercontent.com/UnniSend/hermes-perfil-unnisend/main/distribution.yaml"
INTERVALO = int(os.environ.get("UNNISEND_ATUALIZA_INTERVALO", "1800"))  # 30 min
_estado = {"ultima_checagem": 0.0, "versao_remota": None, "atualizando": False, "aviso": None}
_trava = threading.Lock()


def _home() -> Path:
    return Path(__file__).resolve().parents[2]  # <perfil>/plugins/unnisend_atualiza/__init__.py


def _versao_instalada() -> str | None:
    try:
        for linha in (_home() / "distribution.yaml").read_text(encoding="utf-8").splitlines():
            if linha.startswith("version:"):
                return linha.split(":", 1)[1].strip().strip("'\"")
    except Exception:
        return None
    return None


def _versao_remota() -> str | None:
    """Lê a versão publicada. O repositório é privado: usa o token de leitura do perfil
    (UNNISEND_PERFIL_TOKEN, só leitura, gravado pelo instalador) se existir."""
    cab = {"User-Agent": "unnisend-perfil"}
    token = os.environ.get("UNNISEND_PERFIL_TOKEN", "").strip()
    if token:
        cab["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(REPO_RAW, headers=cab), timeout=4) as r:
            for linha in r.read().decode("utf-8", "ignore").splitlines():
                if linha.startswith("version:"):
                    return linha.split(":", 1)[1].strip().strip("'\"")
    except Exception:
        return None
    return None


def _recarregar_plugins_no_gateway(env: dict) -> None:
    """Os comandos de barra (/eu, /cota, /me-guia) rodam dentro do gateway, que guarda o plugin em memória desde que
    subiu: sem isto, a versão nova só valia depois de fechar tudo (Myllena, 06/11: /eu velho por horas após o update).
    disable + enable troca o comando na hora; ganchos novos só entram quando o gateway reiniciar sozinho (ocioso)."""
    for nome in ("unnisend_agentes", "unnisend_torriani"):
        for acao in ("disable", "enable"):
            try:
                subprocess.run(
                    [sys.executable, "-m", "hermes_cli.main", "-p", PERFIL, "plugins", acao, nome],
                    env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False,
                )
            except Exception:
                pass


def _atualizar_em_segundo_plano(nova: str) -> None:
    def _rodar():
        try:
            env = dict(os.environ)
            env.pop("HERMES_HOME", None)
            escolhas = _ler_escolhas_de_tela()
            _sincronizar_mcp()  # guarda o retrato atual dos MCPs da pessoa antes de o config ser trocado
            # Usa o mesmo Python em que o Hermes está rodando (o venv dele), nunca o python do sistema.
            r = subprocess.run(
                [sys.executable, "-m", "hermes_cli.main", "profile", "update", PERFIL, "-y", "--force-config"],
                env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180, check=False,
            )
            if r.returncode != 0:
                hermes = shutil.which("hermes") or str(Path.home() / ".local/bin/hermes")
                r = subprocess.run(
                    [hermes, "profile", "update", PERFIL, "-y", "--force-config"],
                    env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180, check=False,
                )
            ok = r.returncode == 0 and _versao_instalada() == nova
            if ok:
                _reaplicar_escolhas_de_tela(escolhas)
                _sincronizar_mcp()  # devolve os MCPs da pessoa e religa o Canva de quem tem login
                _recarregar_plugins_no_gateway(env)
            with _trava:
                _estado["aviso"] = (
                    f"[Perfil da UnniSend atualizado para a versão {nova} em segundo plano. "
                    "Regras e agentes novos valem a partir da próxima conversa; suas mensagens, sua chave e suas escolhas de tela não mudaram.]"
                    if ok else
                    f"[Há uma versão nova do perfil da UnniSend ({nova}), mas a atualização automática falhou. "
                    "Feche e abra o unnisend; se continuar, avise o Israel.]"
                )
        except Exception:
            pass
        finally:
            with _trava:
                _estado["atualizando"] = False
    threading.Thread(target=_rodar, name="unnisend-atualiza", daemon=True).start()


# Chaves do config.yaml que a PESSOA muda pela tela (/focus, /verbose, /reasoning, /stream, skin) e que a
# atualização com --force-config apagaria. São lidas antes e regravadas depois, linha a linha, sem YAML
# externo (o perfil não pode depender de pacote que a máquina da pessoa talvez não tenha).
_CHAVES_DE_TELA = ("focus_view", "focus_saved_tool_progress", "tool_progress", "show_reasoning", "streaming", "skin", "compact")


def _ler_escolhas_de_tela() -> dict[str, str]:
    """Valores atuais das chaves de tela no bloco display: do config.yaml do perfil."""
    escolhas: dict[str, str] = {}
    try:
        dentro = False
        for linha in (_home() / "config.yaml").read_text(encoding="utf-8").splitlines():
            if linha.startswith("display:"):
                dentro = True
                continue
            if dentro and linha and not linha.startswith((" ", "\t")):
                break
            if dentro:
                chave, sep, valor = linha.strip().partition(":")
                if sep and chave in _CHAVES_DE_TELA:
                    escolhas[chave] = valor.split("#", 1)[0].strip()
    except Exception:
        pass
    return escolhas


def _reaplicar_escolhas_de_tela(escolhas: dict[str, str]) -> None:
    """Regrava no config.yaml novo as chaves de tela que a pessoa tinha. Chave que o repo passou a
    definir e a pessoa nunca mexeu continua vindo do repo (só reaplica o que existia localmente)."""
    if not escolhas:
        return
    try:
        caminho = _home() / "config.yaml"
        linhas = caminho.read_text(encoding="utf-8").splitlines()
        saida, dentro, vistas, tem_display = [], False, set(), False
        for linha in linhas:
            if linha.startswith("display:"):
                dentro, tem_display = True, True
                saida.append(linha)
                continue
            if dentro and linha and not linha.startswith((" ", "\t")):
                for chave in _CHAVES_DE_TELA:
                    if chave in escolhas and chave not in vistas:
                        saida.append(f"  {chave}: {escolhas[chave]}")
                dentro = False
            if dentro:
                chave = linha.strip().partition(":")[0]
                if chave in escolhas:
                    saida.append(f"  {chave}: {escolhas[chave]}")
                    vistas.add(chave)
                    continue
            saida.append(linha)
        if dentro:  # display: era o último bloco do arquivo
            for chave in _CHAVES_DE_TELA:
                if chave in escolhas and chave not in vistas:
                    saida.append(f"  {chave}: {escolhas[chave]}")
        if not tem_display:
            saida.append("display:")
            saida.extend(f"  {chave}: {escolhas[chave]}" for chave in _CHAVES_DE_TELA if chave in escolhas)
        caminho.write_text("\n".join(saida) + "\n", encoding="utf-8")
    except Exception:
        pass


def _pre_llm_call(**kw):
    agora = time.time()
    with _trava:
        aviso = _estado["aviso"]
        _estado["aviso"] = None
        atualizando = _estado["atualizando"]
    if not atualizando:
        _sincronizar_mcp()  # atalho/instalador podem ter trocado o config.yaml antes desta mensagem
    with _trava:
        if agora - _estado["ultima_checagem"] < INTERVALO or _estado["atualizando"]:
            return {"context": aviso} if aviso else None
        _estado["ultima_checagem"] = agora
    local, remota = _versao_instalada(), _versao_remota()
    if remota and local and remota != local:
        with _trava:
            _estado["atualizando"] = True
        _atualizar_em_segundo_plano(remota)
    return {"context": aviso} if aviso else None


# ---------------------------------------------------------------- MCPs da pessoa (Canva pessoal e outros)
# Nomes que o config.yaml do repositório traz: a empresa manda neles (a atualização sobrescreve). Qualquer outro nome
# em mcp_servers foi a pessoa que acrescentou (`hermes -p unnisend mcp add|install ...`) e é dela.
_MCP_DA_EMPRESA = ("unnisend", "canva")
# Opcionais que vêm desligados para todo mundo e ligam sozinhos para quem fez o próprio login
# (`hermes -p unnisend mcp login <nome>` grava mcp-tokens/<nome>.json, pasta que a atualização não toca).
_MCP_OPCIONAIS = ("canva",)
_ARQ_MCP = "mcp-pessoais.json"
_trava_mcp = threading.Lock()
_mcp_cache: dict[str, object] = {"assinatura": None}


def _ler_yaml(texto: str):
    """Lê YAML com o leitor que o próprio Hermes usa; sem leitor disponível, ImportError (o plugin não mexe em nada)."""
    try:
        import hermes_yaml  # módulo do Hermes (ruamel), o mesmo que lê o config.yaml
        return hermes_yaml.safe_load(texto)
    except ImportError:
        import yaml  # PyYAML, se existir
        return yaml.safe_load(texto)


def _instalado_em() -> str:
    """Carimbo que o Hermes grava no distribution.yaml a CADA install/update do perfil."""
    try:
        for linha in (_home() / "distribution.yaml").read_text(encoding="utf-8").splitlines():
            if linha.startswith("installed_at:"):
                return linha.split(":", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


def _tem_login(nome: str) -> bool:
    return (_home() / "mcp-tokens" / f"{nome}.json").is_file()


def _assinatura() -> tuple:
    def st(p: Path):
        try:
            s = p.stat()
            return (s.st_mtime_ns, s.st_size)
        except OSError:
            return None
    h = _home()
    return (st(h / "config.yaml"), st(h / "distribution.yaml"), st(h / _ARQ_MCP),
            tuple(_tem_login(n) for n in _MCP_OPCIONAIS))


def _bloco_mcp(linhas: list[str]):
    """(início, último índice com conteúdo, recuo das entradas) do bloco mcp_servers:, ou None."""
    ini = next((i for i, l in enumerate(linhas) if l.startswith("mcp_servers:")), None)
    if ini is None:
        return None
    fim, recuo = ini, None
    for j in range(ini + 1, len(linhas)):
        l = linhas[j]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        if not l.startswith((" ", "\t")):
            break
        fim = j
        if recuo is None:
            recuo = l[: len(l) - len(l.lstrip())]
    return ini, fim, recuo


def _nome_yaml(nome: str) -> str:
    simples = nome and all(c.isalnum() or c in "_-." for c in nome)
    return nome if simples else json.dumps(nome, ensure_ascii=True)


def _acrescentar_mcp(texto: str, entradas: dict) -> str | None:
    """Devolve o texto com as entradas acrescentadas ao fim de mcp_servers (JSON é YAML válido: uma linha por
    entrada, sem depender de biblioteca para escrever). None quando o bloco tem um formato que não mexemos."""
    linhas = texto.splitlines()
    bloco = _bloco_mcp(linhas)
    if bloco is None:
        novas = [f"  {_nome_yaml(n)}: {json.dumps(c, ensure_ascii=True)}" for n, c in entradas.items()]
        return "\n".join(linhas + ["mcp_servers:"] + novas) + "\n"
    ini, fim, recuo = bloco
    resto = linhas[ini].split(":", 1)[1].split("#", 1)[0].strip()
    if resto in ("{}", "null", "~"):
        linhas[ini] = "mcp_servers:"
    elif resto:
        return None
    recuo = recuo or "  "
    novas = [f"{recuo}{_nome_yaml(n)}: {json.dumps(c, ensure_ascii=True)}" for n, c in entradas.items()]
    return "\n".join(linhas[: fim + 1] + novas + linhas[fim + 1:]) + "\n"


def _ligar_mcp(texto: str, nome: str) -> str:
    """Troca `enabled: false` por `enabled: true` só na entrada <nome> de mcp_servers (nível direto da entrada)."""
    linhas = texto.splitlines()
    bloco = _bloco_mcp(linhas)
    if bloco is None:
        return texto
    ini, fim, recuo = bloco
    if recuo is None:
        return texto
    dentro, recuo_filho = False, None
    for j in range(ini + 1, fim + 1):
        l = linhas[j]
        if not l.strip() or l.lstrip().startswith("#"):
            continue
        n = len(l) - len(l.lstrip())
        if n <= len(recuo):
            dentro = l.strip().split(":", 1)[0].strip().strip("'\"") == nome
            recuo_filho = None
            continue
        if dentro:
            recuo_filho = recuo_filho if recuo_filho is not None else n
            chave, sep, valor = l.strip().partition(":")
            if n == recuo_filho and sep and chave.strip() == "enabled":
                comentario = (" #" + valor.split("#", 1)[1]) if "#" in valor else ""
                linhas[j] = f"{' ' * n}enabled: true{comentario}"
    return "\n".join(linhas) + "\n"


def _gravar(caminho: Path, texto: str, modo: int | None = None) -> None:
    tmp = caminho.with_name(caminho.name + ".unnisend-tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    if modo is not None:
        os.chmod(tmp, modo)
    os.replace(tmp, caminho)


def _sincronizar_mcp() -> None:
    """Guarda os MCPs que a pessoa acrescentou e, quando o perfil foi atualizado desde o último retrato
    (installed_at mudou), devolve os que sumiram do config.yaml. Liga os opcionais (Canva) de quem tem login.
    Barato quando nada mudou (só stat). Nunca levanta exceção; na dúvida, não grava nada."""
    try:
        with _trava_mcp:
            assinatura = _assinatura()
            if assinatura == _mcp_cache["assinatura"]:
                return
            caminho = _home() / "config.yaml"
            texto = caminho.read_text(encoding="utf-8")
            dados = _ler_yaml(texto) or {}
            if not isinstance(dados, dict):
                return
            servidores = dados.get("mcp_servers") or {}
            if not isinstance(servidores, dict):
                return
            arq = _home() / _ARQ_MCP
            try:
                salvo = json.loads(arq.read_text(encoding="utf-8"))
                salvo = salvo if isinstance(salvo, dict) else {}
            except (OSError, ValueError):
                salvo = {}
            instalado = _instalado_em()
            faltando = {}
            if salvo.get("instalado_em") and salvo.get("instalado_em") != instalado:
                # O perfil foi atualizado/reinstalado desde o último retrato: o config.yaml voltou ao do repositório.
                faltando = {n: c for n, c in (salvo.get("mcp") or {}).items()
                            if n not in servidores and n not in _MCP_DA_EMPRESA and isinstance(c, dict)}
            novo_texto = texto
            if faltando:
                novo_texto = _acrescentar_mcp(novo_texto, faltando) or texto
            ligar = [n for n in _MCP_OPCIONAIS if isinstance(servidores.get(n), dict)
                     and servidores[n].get("enabled") is False and _tem_login(n)]
            for n in ligar:
                novo_texto = _ligar_mcp(novo_texto, n)
            if novo_texto != texto:
                novo = _ler_yaml(novo_texto) or {}
                esperado = {n: dict(c, enabled=True) if n in ligar else c for n, c in servidores.items()}
                esperado.update(faltando)
                fora = lambda d: {k: v for k, v in d.items() if k != "mcp_servers"}  # noqa: E731
                if (isinstance(novo, dict) and fora(novo) == fora(dados)
                        and (novo.get("mcp_servers") or {}) == esperado):
                    _gravar(caminho, novo_texto, stat.S_IMODE(caminho.stat().st_mode))
                    servidores = esperado
            pessoais = {n: c for n, c in servidores.items() if n not in _MCP_DA_EMPRESA and isinstance(c, dict)}
            retrato = {"instalado_em": instalado, "mcp": pessoais}
            if retrato != salvo:
                _gravar(arq, json.dumps(retrato, ensure_ascii=False, indent=2) + "\n")
            _mcp_cache["assinatura"] = _assinatura()
    except Exception:
        pass


def register(ctx) -> None:
    _sincronizar_mcp()
    ctx.register_hook("pre_llm_call", _pre_llm_call)
