"""Roda num banco separado (mimir_teste), nunca no de verdade."""
import json
import os

import pytest

os.environ["MIMIR_DB"] = "mimir_teste"

import base  # noqa: E402
import ingest  # noqa: E402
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
