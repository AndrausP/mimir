"""Avaliacao (evals) da busca e do lembrete automatico. So le o banco.

  python avaliar.py [--n 80] [--novas]

Um modelo local le trechos sorteados e escreve uma pergunta para cada um; a busca acerta quando devolve
aquele trecho entre os 5 primeiros. As perguntas ficam em dados/avaliacao (fora do git) e sao reaproveitadas,
para comparar antes e depois de uma mudanca com a mesma prova.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time

import base
import lembrar
import search

GERADOR = "gemma3:1b"
K = 5
# nada disso esta na memoria: se o lembrete entregar algo aqui, e ruido
SEM_RESPOSTA = (
    "qual a capital da Mongólia e quantos habitantes ela tem", "como se faz pão de queijo sem polvilho azedo",
    "quem ganhou a copa do mundo de 1970", "qual a distância da Terra até a Lua em quilômetros",
    "me explica a fotossíntese das plantas aquáticas", "quais os sintomas de falta de vitamina D",
    "como trocar o pneu furado de uma bicicleta", "qual o melhor mês para plantar tomate",
    "resumo da revolução francesa em três parágrafos", "como tirar mancha de vinho de roupa branca",
    "quantas cordas tem um violoncelo e qual a afinação", "receita de bolo de cenoura com cobertura",
    "por que o céu fica vermelho no fim da tarde", "quais são os planetas anões do sistema solar",
    "como funciona a declaração de imposto na Alemanha", "qual a diferença entre crocodilo e jacaré",
    "dicas para dormir melhor em voo longo", "quem pintou o teto da capela sistina",
    "como calcular a área de um trapézio", "que raça de cachorro combina com apartamento pequeno",
)


def pergunta_para(trecho: str) -> str | None:
    pedido = (f"Texto:\n{trecho[:1200]}\n\nEscreva UMA pergunta curta em portugues (no maximo 15 palavras) sobre um fato "
              "especifico desse texto, como alguem que procura esse texto sem lembrar dele. Responda so com a pergunta.")
    r = base.ollama("/api/generate", {"model": GERADOR, "prompt": pedido, "stream": False,
                                      "options": {"temperature": 0, "num_predict": 60}})["response"]
    r = r.strip().split("\n")[0].strip(' "*')
    return r if 12 <= len(r) <= 160 and r.endswith("?") else None


def montar_prova(con, n: int) -> list[dict]:
    linhas = con.execute(
        """SELECT c.id, p.name, c.content FROM document_chunks c
           JOIN documents d ON d.id = c.document_id JOIN projects p ON p.id = d.project_id
           WHERE d.active AND d.scope = 'pessoal' AND d.kind NOT IN ('agente', 'regra')
             AND length(c.content) >= 500 AND c.embedding IS NOT NULL ORDER BY c.id""").fetchall()
    random.Random(11).shuffle(linhas)
    prova = []
    for ident, projeto, texto in linhas:
        if len(prova) >= n:
            break
        if pergunta := pergunta_para(texto):
            prova.append({"pergunta": pergunta, "trecho": ident, "projeto": projeto})
    return prova


def margem(taxa: float, n: int) -> float:
    return 1.96 * math.sqrt(taxa * (1 - taxa) / n) if n else 0.0


def vizinho(con, projeto: str) -> str:
    """O maior projeto que nao e o dono do trecho: o caso dificil, com muito texto proprio disputando a vaga."""
    return con.execute("""SELECT p.name FROM projects p JOIN documents d ON d.project_id = p.id
                          JOIN document_chunks c ON c.document_id = d.id
                          WHERE d.active AND p.scope = 'pessoal' AND d.kind <> 'agente' AND p.name <> %s
                          GROUP BY p.name ORDER BY count(*) DESC, p.name LIMIT 1""", (projeto,)).fetchone()[0]


def medir(con, prova: list[dict], vets: list[str], de_outro: bool, metodo: str, abertos: tuple[str, ...],
          peso: float) -> tuple[float, float]:
    """(acerto@5, MRR@5) perguntando do proprio projeto ou de outro, que tambem tem memoria."""
    antes = search.ABERTOS, search.PESO_DO_PROJETO
    search.ABERTOS, search.PESO_DO_PROJETO = abertos, peso
    try:
        acertos, mrr = 0, 0.0
        for item, vetor in zip(prova, vets):
            projeto = item["vizinho"] if de_outro else item["projeto"]
            linhas = search.procurar(con, "" if metodo == "vetor" else item["pergunta"],
                                     None if metodo == "palavra" else vetor, projeto, "pessoal", K)
            ordem = [r[10] for r in linhas]
            if item["trecho"] in ordem:
                acertos += 1
                mrr += 1 / (ordem.index(item["trecho"]) + 1)
        return acertos / len(prova), mrr / len(prova)
    finally:
        search.ABERTOS, search.PESO_DO_PROJETO = antes


def medir_lembrete(con, prova: list[dict], vets: list[str], ruido: list[str], corte: float) -> tuple[float, float, float]:
    """(entregou o trecho certo, entregou qualquer coisa, entregou algo em pergunta sem resposta)."""
    def entregues(texto, vetor):
        linhas = search.procurar(con, texto, vetor, "outra-pasta", "pessoal", 10)
        return [r[10] for r in lembrar.escolher(linhas, corte, set())]
    certos = [entregues(i["pergunta"], v) for i, v in zip(prova, vets)]
    falsos = [entregues(t, v) for t, v in zip(SEM_RESPOSTA, ruido)]
    return (sum(i["trecho"] in e for i, e in zip(prova, certos)) / len(prova),
            sum(bool(e) for e in certos) / len(prova), sum(bool(e) for e in falsos) / len(falsos))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=80)
    p.add_argument("--novas", action="store_true", help="refaz as perguntas")
    a = p.parse_args()
    arq = base.DADOS / "avaliacao" / "perguntas.json"
    with base.conectar() as con:
        if a.novas or not arq.is_file():
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.write_text(json.dumps(montar_prova(con, a.n), ensure_ascii=False, indent=1), encoding="utf-8")
        vivos = {i for (i,) in con.execute("SELECT c.id FROM document_chunks c JOIN documents d ON d.id = c.document_id "
                                           "WHERE d.active")}
        prova = [i for i in json.loads(arq.read_text(encoding="utf-8")) if i["trecho"] in vivos]
        if not prova:
            raise SystemExit("sem perguntas: indexe algo antes ou use --novas")
        for i in prova:
            i["vizinho"] = vizinho(con, i["projeto"])
        vets = [search.vetor_da(i["pergunta"]) for i in prova]
        ruido = [search.vetor_da(t) for t in SEM_RESPOSTA]
        if None in vets or None in ruido:
            raise SystemExit("Ollama fora do ar")
        print(f"{len(prova)} perguntas, {len({i['projeto'] for i in prova})} projetos. acerto@{K} (margem 95%) e MRR@{K}\n")
        print("| Busca | Do proprio projeto | De outro projeto |\n|---|---|---|")
        for nome, metodo, abertos, peso in (
                ("isolada por projeto", "hibrido", (), 1.0), ("aberta, sem peso", "hibrido", ("pessoal",), 1.0),
                ("aberta, com peso (atual)", "hibrido", search.ABERTOS, search.PESO_DO_PROJETO),
                ("aberta, so vetor", "vetor", ("pessoal",), 1.0), ("aberta, so palavra", "palavra", ("pessoal",), 1.0)):
            celulas = []
            for de_outro in (False, True):
                taxa, mrr = medir(con, prova, vets, de_outro, metodo, abertos, peso)
                celulas.append(f"{taxa:.0%} ±{margem(taxa, len(prova)) * 100:.0f} / {mrr:.2f}")
            print(f"| {nome} | {' | '.join(celulas)} |")
        print("\n| Corte do lembrete | Trouxe o trecho certo | Trouxe algo | Ruido em pergunta sem resposta |\n|---|---|---|---|")
        for corte in (0.60, 0.64, 0.68, 0.70, 0.72, 0.74, 0.76, 0.78, 0.80):
            print(f"| {corte:.2f} | " + " | ".join(f"{v:.0%}" for v in medir_lembrete(con, prova, vets, ruido, corte)) + " |")
        inicio = time.perf_counter()
        for i in prova[:20]:
            search.procurar(con, i["pergunta"], search.vetor_da(i["pergunta"]), "outra-pasta", "pessoal", K)
        print(f"\nbusca completa: {(time.perf_counter() - inicio) / min(20, len(prova)) * 1000:.0f} ms em media")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
