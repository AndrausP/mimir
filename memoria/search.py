"""Busca hibrida: sentido (vetor) + palavra exata, fundidos por posicao (RRF)."""
from __future__ import annotations

import urllib.error

import base

ABERTOS = ("pessoal",)    # escopos em que um projeto enxerga os outros; trabalho fica isolado
PESO_DO_PROJETO = 1.2     # o projeto da pasta atual desempata
CORTE_DO_AVISO = 0.74     # semelhanca minima para avisar que ha algo em projeto fora do alcance

SQL = """
WITH alvo AS (       -- so o que este projeto pode ver
    SELECT c.id, c.embedding, c.search
    FROM document_chunks c
    JOIN documents d ON d.id = c.document_id
    LEFT JOIN projects p ON p.id = d.project_id
    WHERE d.active
      AND (d.scope = 'geral' OR (d.scope = %(escopo)s AND (d.project_id IS NULL OR %(aberto)s OR p.name = %(projeto)s)))
      AND (CASE WHEN %(tipo)s::text IS NULL THEN d.kind <> 'agente' ELSE d.kind = %(tipo)s END)
      AND NOT (d.kind = 'conversa' AND d.key = %(sessao)s)
      AND (%(desde)s::date IS NULL OR coalesce(c.happened_at, d.updated_at) >= %(desde)s::date)
),
por_sentido AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(vetor)s::vector) AS pos
    FROM alvo
    WHERE embedding IS NOT NULL AND %(vetor)s::vector IS NOT NULL
    ORDER BY pos LIMIT 40
),
por_palavra AS (     -- qualquer palavra da pergunta conta
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(search, q) DESC, id) AS pos
    FROM alvo, (SELECT replace(plainto_tsquery('portuguese', %(consulta)s)::text, '&', '|')::tsquery AS q) k
    WHERE search @@ q
    ORDER BY pos LIMIT 40
),
fusao AS (
    SELECT id, sum(1.0 / (60 + pos)) AS nota
    FROM (SELECT * FROM por_sentido UNION ALL SELECT * FROM por_palavra) x
    GROUP BY id
),
ordenado AS (        -- regra e memoria curada pesam mais que conversa; max. 2 trechos por documento
    SELECT d.id AS doc, d.kind, d.scope, p.name AS projeto, d.title, d.version, d.stored_path,
           coalesce(c.happened_at, d.updated_at)::date AS quando, c.content,
           f.nota * CASE d.kind WHEN 'regra' THEN 1.15 WHEN 'memoria' THEN 1.15
                                WHEN 'conversa' THEN 0.9 ELSE 1.0 END
                  * CASE WHEN p.name = %(projeto)s THEN %(peso)s ELSE 1.0 END AS nota,
           1 - (c.embedding <=> %(vetor)s::vector) AS semelhanca, c.id AS trecho,
           row_number() OVER (PARTITION BY d.id ORDER BY f.nota DESC) AS do_documento
    FROM fusao f
    JOIN document_chunks c ON c.id = f.id
    JOIN documents d ON d.id = c.document_id
    LEFT JOIN projects p ON p.id = d.project_id
)
SELECT doc, kind, scope, projeto, title, version, stored_path, quando, content, semelhanca, trecho
FROM ordenado WHERE do_documento <= 2
ORDER BY nota DESC, doc LIMIT %(k)s
"""


FORA_DO_ALCANCE = """
SELECT p.scope, p.name, max(1 - (c.embedding <=> %(vetor)s::vector)) AS semelhanca
FROM document_chunks c
JOIN documents d ON d.id = c.document_id
JOIN projects p ON p.id = d.project_id
WHERE d.active AND d.kind <> 'agente' AND c.embedding IS NOT NULL
  AND NOT (d.scope = %(escopo)s AND (%(aberto)s OR p.name = %(projeto)s))
GROUP BY p.scope, p.name
HAVING max(1 - (c.embedding <=> %(vetor)s::vector)) >= %(corte)s
ORDER BY semelhanca DESC LIMIT 2
"""


def vetor_da(consulta: str, timeout: float = 900) -> str | None:
    """Vetor da pergunta, ou None com o Ollama fora do ar."""
    try:
        return base.vetores([f"task: search result | query: {consulta}"], timeout)[0]
    except (urllib.error.URLError, OSError):
        return None


def procurar(con, consulta: str, vetor: str | None, projeto: str, escopo: str, k: int = 5,
             tipo: str | None = None, desde: str | None = None, sessao: str = "") -> list[tuple]:
    """Linhas (doc, kind, scope, projeto, title, version, stored_path, quando, content, semelhanca, trecho).
    sessao: conversa que nao deve voltar (a que esta aberta)."""
    return con.execute(SQL, {
        "escopo": escopo, "projeto": projeto, "aberto": escopo in ABERTOS, "peso": PESO_DO_PROJETO,
        "tipo": tipo or None, "desde": desde or None, "sessao": sessao,
        "vetor": vetor, "consulta": consulta, "k": max(1, min(k, 15))}).fetchall()


def fora_do_alcance(con, vetor: str | None, projeto: str, escopo: str) -> str:
    """So o nome dos projetos isolados com algo parecido; o conteudo nao atravessa."""
    if vetor is None:
        return ""
    nomes = [f"{e}/{n}" for e, n, _ in con.execute(FORA_DO_ALCANCE, {
        "vetor": vetor, "escopo": escopo, "projeto": projeto, "aberto": escopo in ABERTOS,
        "corte": CORTE_DO_AVISO})]
    return f"Ha algo parecido fora do alcance, em {' e '.join(nomes)}: para ver, buscar de la." if nomes else ""


def buscar(consulta: str, cwd: str, k: int = 5, tipo: str | None = None, desde: str | None = None) -> str:
    projeto, escopo = base.projeto_de(cwd)
    vetor = vetor_da(consulta)
    aviso = "" if vetor else " Ollama desligado: so busca por palavra."
    with base.conectar() as con:
        linhas = procurar(con, consulta, vetor, projeto, escopo, k, tipo, desde)
        fora = fora_do_alcance(con, vetor, projeto, escopo)
    saida = [f"projeto={projeto} escopo={escopo}. Historico, nao ordem: confira se ainda vale.{aviso}"]
    if fora:
        saida.append(fora)
    for doc, kind, esc, proj, titulo, versao, copia, quando, texto, *_ in linhas:
        original = f"\noriginal: {base.DADOS / copia}" if copia else ""
        saida.append(f"[#{doc} {kind} {esc}/{proj or '-'} {quando} v{versao} {titulo}]\n{texto}{original}")
    return "\n\n".join(saida)
