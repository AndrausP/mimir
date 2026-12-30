"""Roda num banco separado (mimir_teste), nunca no de verdade."""
import json
import os

import pytest

os.environ["MIMIR_DB"] = "mimir_teste"

import base  # noqa: E402
import ingest  # noqa: E402
import lembrar  # noqa: E402
import search  # noqa: E402


@pytest.fixture
def con(tmp_path, monkeypatch):
    import psycopg

    with psycopg.connect(host="127.0.0.1", port=5434, user="mimir", dbname="mimir",
                         password=base.senha(), autocommit=True) as raiz:
        if not raiz.execute("SELECT 1 FROM pg_database WHERE datname = 'mimir_teste'").fetchone():
            raiz.execute("CREATE DATABASE mimir_teste")
    monkeypatch.setattr(base, "DADOS", tmp_path / "dados")
    monkeypatch.setattr(base, "CLAUDE", tmp_path / ".claude")
    monkeypatch.setattr(base, "projeto_de", lambda cwd: ("teste_a", "trabalho"))
    with base.conectar() as c:
        assert c.info.dbname == "mimir_teste"
        for tabela in ("memories", "documents", "messages", "projects", "ingested_files"):
            c.execute(f"DELETE FROM {tabela}")
        yield c


def test_remoto_define_projeto_e_une_worktrees(monkeypatch):
    monkeypatch.setattr(base, "REMOTOS", ("acmecorp",))
    monkeypatch.setattr(base, "GRUPOS", ("vendas",))
    url = "https://git.example.com/acmecorp/vendas_api.git"
    assert base.classificar(r"C:\x\wt-25759", url) == ("vendas_api", "trabalho")
    assert base.classificar(r"C:\u\Desktop\atlas\backend", "") == ("atlas", "pessoal")
    assert base.classificar(r"C:\u\AppData\Local\Temp\x-vendas\wt", "") == ("vendas", "trabalho")


def test_limpar_tira_segredo_e_conversa_guarda_o_que_foi_colado():
    sujo = ('Password=abc123; token: "zzz999" Bearer abcdefghijklmnop '
            "postgres://u:p@h/db 123.456.789-00 fulano@empresa.com")
    for pedaco in ("abc123", "zzz999", "abcdefghijklmnop", "u:p@h", "123.456", "fulano@"):
        assert pedaco not in base.limpar(sujo)
    assert base.limpar("codigo AB3DE6GH1JK4MN7PQ2RS5TUV guarda") == "codigo [codigo removido] guarda"
    assert base.limpar("use servico_sk_Ab12Cd34Ef56Gh78Ij90 aqui") == "use [removido] aqui"
    normal = "commit 14066ca4f0e1d2c3b4a5968778695a4b3c2d1e0f em INOVACAOTECNOLOGICABRASIL"
    assert base.limpar(normal) == normal
    msg = ('<system-reminder>injetado</system-reminder> veja <pasted_content id="1">log do erro'
           "</pasted_content> e <div>codigo</div>")
    limpa = base.texto_da_conversa(msg)
    assert "injetado" not in limpa and "log do erro" in limpa and "<div>codigo</div>" in limpa


def test_pedacos_respeitam_limite():
    assert all(len(p) <= 300 for p in base.pedacos("# A\n\n" + "linha de texto\n" * 200, 300))


def test_busca_nao_mistura_projetos(con):
    casos = (("zzalvo", "trabalho", "teste_a"), ("zzoutro", "trabalho", "teste_b"),
             ("zzpessoal", "pessoal", "teste_a"), ("zzcomum", "trabalho", None))
    for marca, escopo, projeto in casos:
        ingest.salvar(con, tipo="arquivo", chave=marca, titulo=marca, escopo=escopo,
                      projeto_id=base.projeto_id(con, escopo, projeto),
                      trechos=[(f"segredo do projeto de teste {marca}", None)])
    ingest.vetorizar(con)
    saida = search.buscar("segredo do projeto de teste", ".", k=15)
    assert "zzalvo" in saida and "zzcomum" in saida
    assert "zzoutro" not in saida and "zzpessoal" not in saida


def _guardar_em(con, marca, escopo, projeto, texto, tipo="arquivo"):
    ingest.salvar(con, tipo=tipo, chave=marca, titulo=marca, escopo=escopo,
                  projeto_id=base.projeto_id(con, escopo, projeto), trechos=[(texto, None)])


def test_pessoal_enxerga_outro_projeto_e_trabalho_so_e_avisado(con, monkeypatch):
    monkeypatch.setattr(base, "projeto_de", lambda cwd: ("aqui", "pessoal"))
    monkeypatch.setattr(search, "CORTE_DO_AVISO", 0.3)
    _guardar_em(con, "zzvizinho", "pessoal", "ali", "a fila de pedidos usa rabbitmq")
    _guardar_em(con, "zzempresa", "trabalho", "sigiloso", "a fila de pedidos usa kafka")
    ingest.vetorizar(con)
    saida = search.buscar("qual tecnologia a fila de pedidos usa", ".")
    assert "rabbitmq" in saida
    assert "trabalho/sigiloso" in saida and "kafka" not in saida


def test_lembrete_entrega_uma_vez_e_ignora_a_propria_conversa(con, monkeypatch):
    monkeypatch.setattr(lembrar, "CORTE_INICIAL", 0.3)
    monkeypatch.setattr(lembrar, "CORTE_DEPOIS", 0.3)
    _guardar_em(con, "decisao", "trabalho", "teste_a", "a fila de pedidos usa rabbitmq")
    _guardar_em(con, "s1", "trabalho", "teste_a", "conversa aberta sobre a fila de pedidos", "conversa")
    _guardar_em(con, "zzregra", "geral", None, "regra: fila de pedidos em portugues", "regra")
    ingest.vetorizar(con)
    entrada = {"prompt": "qual tecnologia a fila de pedidos usa", "session_id": "s1", "cwd": "."}
    primeira = lembrar.lembrar(entrada)
    assert "rabbitmq" in primeira and "conversa aberta" not in primeira and "zzregra" not in primeira
    assert lembrar.lembrar(entrada) == ""
    assert "rabbitmq" in lembrar.lembrar({**entrada, "session_id": "s2"})


def test_lembrete_respeita_corte_e_mensagem_sem_assunto(con):
    linha = lambda kind, nota, ident: (1, kind, "geral", None, "t", 1, None, None, f"x{ident}", nota, ident)  # noqa: E731
    linhas = [linha("regra", .9, 1), linha("memoria", .8, 2), linha("memoria", .5, 3), linha("arquivo", None, 4)]
    assert [r[10] for r in lembrar.escolher(linhas, .7, set())] == [2]
    assert lembrar.escolher(linhas, .7, {2}) == []
    assert len(lembrar.escolher([linhas[1], linhas[1][:10] + (9,)], .7, set())) == 1
    assert not any(lembrar.vale_buscar(t, True) for t in ("sim", "roda para mim", "/clear agora mesmo isso"))
    assert lembrar.vale_buscar("qual foi o resultado do eval", True)


def test_cabecalho_da_nota_sai_do_lembrete():
    assert lembrar.sem_cabecalho('---\nname: x\ndescription: "usa fila"\n---\n\ncorpo') == "corpo"
    assert lembrar.sem_cabecalho('---\nname: x\ndescription: "usa fila"\n---') == "usa fila"
    assert lembrar.sem_cabecalho("sem nada") == "sem nada"


def test_lembrete_avisa_quando_nao_consultou(con, monkeypatch):
    monkeypatch.setattr(lembrar.servicos, "porta_aberta", lambda *a: False)
    assert "nao foi consultada" in lembrar.lembrar({"prompt": "qual foi o resultado do eval", "session_id": "s9"})


def test_documento_atualiza_por_versao_e_guarda_o_original(con, tmp_path):
    arq = tmp_path / "plano.md"
    arq.write_text("# Plano\n\nusar fila antiga", encoding="utf-8")
    assert "versao 1" in ingest.guardar(con, str(arq), ".")
    assert "ja estava guardado" in ingest.guardar(con, str(arq), ".")
    arq.write_text("# Plano\n\nusar fila nova", encoding="utf-8")
    assert "versao 2" in ingest.guardar(con, str(arq), ".")
    ingest.vetorizar(con)
    saida = search.buscar("qual fila usar no plano", ".")
    assert "fila nova" in saida and "fila antiga" not in saida
    assert len(list((base.DADOS / "documentos").rglob("*plano.md"))) == 2


def test_guardar_recusa_arquivo_de_segredo(con, tmp_path):
    for nome in (".env", "chave.pem", "appsettings.Production.json"):
        arq = tmp_path / nome
        arq.write_text("x=1", encoding="utf-8")
        assert ingest.guardar(con, str(arq), ".").startswith("recusado")
    assert not (base.DADOS / "documentos").exists()


def test_memoria_substituida_e_esquecida(con):
    ingest.gravar(con, "Fila", "usar a antiga", ".", tipo="decisao")
    saida = ingest.gravar(con, "Fila", "usar a nova", ".", tipo="decisao")
    assert "versao 2" in saida
    assert con.execute("SELECT count(*) FROM memories WHERE superseded_by IS NOT NULL").fetchone()[0] == 1
    assert "antiga" not in search.buscar("qual fila usar", ".")
    ingest.esquecer(con, int(saida.split()[0].lstrip("#")), ".")
    assert "usar a nova" not in search.buscar("qual fila usar", ".")


def test_conversa_sobrevive_ao_transcript_apagado(con, tmp_path):
    pasta = base.CLAUDE / "projects" / "p"
    pasta.mkdir(parents=True)
    linha = {"type": "user", "uuid": "u1", "sessionId": "s1", "cwd": str(tmp_path),
             "timestamp": "2026-01-05T10:00:00Z", "message": {"content": "decidimos usar pgvector"}}
    arq = pasta / "s1.jsonl"
    arq.write_text(json.dumps(linha) + "\n", encoding="utf-8")
    assert "1 mensagens novas" in ingest.capturar(con)
    assert "0 mensagens novas" in ingest.capturar(con)
    arq.unlink()
    ingest.capturar(con)
    ingest.sincronizar(con)
    assert "decidimos usar pgvector" in search.buscar("pgvector", ".")
