"""Caminhos, identificacao de projeto, limpeza de texto, Ollama e banco."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados"
CLAUDE = Path.home() / ".claude"
OLLAMA = "http://127.0.0.1:11434"
MODELO = "embeddinggemma-2:270m"
ESCOPOS = ("geral", "trabalho", "pessoal")


def _marcas_do_trabalho() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(remotos, grupos) que identificam projeto de trabalho; trabalho.json e local e opcional."""
    arq = RAIZ / "trabalho.json"
    marcas = json.loads(arq.read_text(encoding="utf-8")) if arq.is_file() else {}
    return tuple(tuple(m.lower() for m in marcas.get(k, [])) for k in ("remotos", "grupos"))


REMOTOS, GRUPOS = _marcas_do_trabalho()


# ---------- projeto ----------

def classificar(cwd: str, remoto: str) -> tuple[str, str]:
    """(projeto, escopo). Na duvida com cara de empresa, e trabalho."""
    caminho = cwd.replace("\\", "/").rstrip("/").lower()
    trabalho = (any(r in remoto.lower() for r in REMOTOS) or "source/repos" in caminho
                or "source-repos" in caminho or any(g in caminho for g in GRUPOS))
    if remoto:
        nome = remoto.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    elif m := (re.search(r"/source/repos/([^/]+)", caminho)
               or re.search(r"/(?:desktop|downloads)/([^/]+)", caminho)):
        nome = m[1]
    else:
        nome = next((g for g in GRUPOS if g in caminho), caminho.rsplit("/", 1)[-1])
    if nome.endswith(":") or not nome:  # sessao aberta na raiz do disco
        nome = "raiz"
    return nome.lower(), "trabalho" if trabalho else "pessoal"


_remotos: dict[str, str] = {}


def remoto_de(pasta: str) -> str:
    if pasta not in _remotos:
        try:
            r = subprocess.run(["git", "-C", pasta, "remote", "get-url", "origin"],
                               capture_output=True, text=True, timeout=10,
                               stdin=subprocess.DEVNULL)
            _remotos[pasta] = r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            _remotos[pasta] = ""
    return _remotos[pasta]


def projeto_de(cwd: str) -> tuple[str, str]:
    remoto = remoto_de(cwd)
    if not remoto:
        # pasta do grupo ou worktree apagado: vale o remoto, se o grupo so tiver um
        m = re.search(r"(?i)^(.*/source/repos/[^/]+)", cwd.replace("\\", "/"))
        if m and Path(m[1]).is_dir():
            unicos = {remoto_de(str(d)) for d in Path(m[1]).iterdir() if (d / ".git").exists()}
            if len(unicos) == 1:
                remoto = unicos.pop()
    return classificar(cwd, remoto)


def cwd_da_pasta(pasta: Path) -> str:
    """Pasta real de um diretorio de ~/.claude/projects (o nome troca tudo por '-')."""
    for arq in pasta.glob("*.jsonl"):
        with arq.open(encoding="utf-8", errors="replace") as f:
            for linha in f:
                if '"cwd"' in linha:
                    try:
                        return json.loads(linha)["cwd"]
                    except (ValueError, KeyError):
                        continue
    casa = Path.home()
    candidatos = [casa / "Desktop"]
    for raiz in (casa / "Desktop", casa / "source" / "repos"):
        candidatos += [raiz, *raiz.glob("*"), *raiz.glob("*/*")]
    for c in candidatos:
        if c.is_dir() and re.sub(r"[^A-Za-z0-9]", "-", str(c)).lower() == pasta.name.lower():
            return str(c)
    # pasta que nao existe mais: fica com o que vem depois de Desktop/Downloads
    nome = pasta.name.replace("-source-repos-", "/source/repos/")
    return re.split(r"(?i)-(?:desktop|downloads|-claude)-", nome)[-1]


# ---------- texto ----------

SEGREDOS = [
    (re.compile(r"(?i)\b(password|passwd|pwd|senha|secret|token|api[_-]?key|client[_-]?secret)\b"
                r"([\"']?\s*[=:]\s*[\"']?)[^\s\"';,]+"), r"\1\2[removido]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}"), "Bearer [removido]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "[removido]"),
    (re.compile(r"\b(?:[A-Za-z0-9]+_)?(sk|ghp|gho|github_pat|xox[bp]|ATBB|ATATT)[-_][A-Za-z0-9_\-=]{16,}"), "[removido]"),
    # codigo solto (recuperacao, licenca): 20+ maiusculas e numeros misturados
    (re.compile(r"\b(?=[A-Z]*\d)(?=(?:\d*[A-Z]){4})(?=(?:[A-Z]*\d){3})[A-Z0-9]{20,}\b"), "[codigo removido]"),
    (re.compile(r"(?i)\b(mongodb(\+srv)?|postgres(ql)?|redis|amqp)://[^\s\"']+"), "[conexao removida]"),
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "[cpf]"),
    (re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b"), "[cnpj]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[email]"),
]

# blocos que o Claude Code injeta; o resto entre < > e conteudo e fica
BLOCOS_DO_SISTEMA = re.compile(
    r"(?s)<(system-reminder|command-name|command-message|command-args|local-command-stdout|"
    r"local-command-caveat|task-notification|bash-stdout|bash-stderr)\b[^>]*>.*?</\1>")


def limpar(texto: str) -> str:
    for padrao, troca in SEGREDOS:
        texto = padrao.sub(troca, texto)
    return texto.replace("\x00", "")


def texto_da_conversa(texto: str) -> str:
    texto = BLOCOS_DO_SISTEMA.sub("", texto)
    texto = re.sub(r"</?pasted_content[^>]*>", "", texto)
    return limpar(texto).strip()


def pedacos(texto: str, limite: int = 1500) -> list[str]:
    """Quebra em titulos e paragrafos, juntando ate o limite."""
    saida, atual = [], ""
    for bloco in re.split(r"\n\s*\n|\n(?=#{1,3} )", texto):
        bloco = bloco.strip()
        if not bloco:
            continue
        while len(bloco) > limite:
            corte = bloco.rfind("\n", 0, limite)
            corte = corte if corte > limite // 2 else limite
            if atual:
                saida.append(atual)
                atual = ""
            saida.append(bloco[:corte].strip())
            bloco = bloco[corte:].strip()
        if atual and (len(atual) + len(bloco) > limite or bloco.startswith("#")):
            saida.append(atual)
            atual = ""
        atual = f"{atual}\n\n{bloco}" if atual else bloco
    if atual:
        saida.append(atual)
    return saida


# ---------- Ollama ----------

def ollama(rota: str, corpo: dict, timeout: int = 900) -> dict:
    pedido = urllib.request.Request(OLLAMA + rota, json.dumps(corpo).encode(),
                                    {"Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
        return json.load(resposta)


def vetores(textos: list[str], timeout: float = 900) -> list[str]:
    r = ollama("/api/embed", {"model": MODELO, "input": textos}, timeout)
    return ["[" + ",".join(map(str, v)) + "]" for v in r["embeddings"]]


# ---------- banco ----------

def senha() -> str:
    return (RAIZ / "db.senha").read_text().strip()


def conectar():
    import psycopg

    import servicos

    if not os.environ.get("MIMIR_SEM_DESPERTAR"):  # porta aberta: volta na hora; fechada: sobe o Docker
        servicos.garantir_banco()
    con = psycopg.connect(host="127.0.0.1", port=5434, user="mimir",
                          dbname=os.environ.get("MIMIR_DB", "mimir"),
                          password=senha(), connect_timeout=5, autocommit=True)
    # so na primeira vez: DDL a cada conexao trava quem esta escrevendo
    if not con.execute("SELECT to_regclass('ingested_files')").fetchone()[0]:
        con.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
    return con


def projeto_id(con, escopo: str, projeto: str | None, caminho: str | None = None) -> int | None:
    if not projeto or escopo == "geral":
        return None
    return con.execute(
        """INSERT INTO projects (scope, name, path) VALUES (%s, %s, %s)
           ON CONFLICT (scope, name) DO UPDATE SET path = coalesce(projects.path, excluded.path)
           RETURNING id""", (escopo, projeto, caminho)).fetchone()[0]
