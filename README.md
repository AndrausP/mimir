# Mimir

Memória local de longo prazo para o Claude Code: um RAG com busca híbrida em Postgres (pgvector), exposto como
servidor MCP. Também guarda a config global do Claude.

- **Busca híbrida:** vetor + palavra, fundidos por posição (RRF), com peso por tipo de documento.
- **Local:** embeddings pelo Ollama e banco em Docker, só em `127.0.0.1`. O trecho encontrado entra no contexto
  do Claude, que é um serviço externo.
- **Isolamento:** cada projeto só enxerga o que é dele, do escopo dele e do geral.
- **Versões:** documento alterado vira versão nova; trecho igual reaproveita o vetor.
- **Filtro de segredos:** senha, token, string de conexão, CPF, CNPJ e e-mail saem do texto antes de ir ao banco.

Stack: Python, PostgreSQL 17 + pgvector, Ollama, MCP, Docker, pytest.

## Pastas

| Pasta | O que tem |
|---|---|
| `memoria/` | código (`mimir.py`, `base.py`, `ingest.py`, `search.py`, `schema.sql`) e testes |
| `dados/documentos/<escopo>/<projeto>/` | originais enviados com `guardar`, cada versão com o hash no nome |
| `dados/backup/` | dump semanal do banco (ficam os 4 últimos) |
| `dados/resumos/` | resumos semanais antigos e os pedidos com `resumir` |
| `claude/` | cópia da config global (`mimir.ps1 coletar`) |
| `arquivo/` | config antiga e sobras da limpeza |

`dados/`, `arquivo/`, `claude/`, `db.senha` e `trabalho.json` ficam fora do git. Originais em `dados/documentos` são cópias
exatas, sem remoção de segredos; o texto que vai para o banco passa pelo filtro.

## Banco

| Tabela | Conteúdo |
|---|---|
| `projects` | projeto e escopo (trabalho ou pessoal) |
| `documents` | um item: regra, memória, resumo, agente, conversa ou arquivo; versão, ativo, hash, caminho do original |
| `document_chunks` | trechos de até ~1500 caracteres, com vetor e índice de palavras |
| `memories` | memórias curtas: tipo e quem substituiu |
| `messages` | texto integral das conversas (sem saída de ferramenta nem imagem) |
| `ingested_files` | o que já foi lido, para pular arquivo sem mudança |

Arquivos (`rules/`, memória automática) são a fonte da verdade e o banco os espelha. **Conversas, memórias
do `gravar` e versões antigas só existem no banco:** o backup é obrigatório.

## Busca

Híbrida: os 40 mais próximos pelo sentido e os 40 melhores por palavra, fundidos pela posição (RRF).
Vê o geral, o escopo atual e o projeto da pasta atual. Regra e memória pesam mais que conversa; no máximo
2 trechos por documento. Memória de agente só aparece com `tipo=agente`, em projeto de trabalho.
Sem índice aproximado: varredura exata (6 ms com 1.758 trechos).

## Atualização

| Situação | O que acontece |
|---|---|
| Arquivo igual | nada |
| Regra, memória ou documento mudou | versão nova; a antiga fica inativa; trecho igual não recalcula vetor |
| Conversa continuou | o mesmo documento é atualizado |
| Arquivo de regra ou memória apagado | sai da busca; o registro fica |
| Transcrição apagada pelo Claude Code (30 dias) | a conversa fica |
| Item errado | `esquecer(id)` tira da busca |
| Troca do modelo de embedding | os vetores são recalculados |

Para atualizar um documento, mande de novo com o mesmo nome de arquivo.

## Uso

- MCP `mimir`: `buscar`, `gravar`, `guardar`, `esquecer`, `reindexar`.
- Hook `SessionStart` (`mimir.py despertar`, antes `hook`): em segundo plano sobe o Ollama e o Docker Desktop com o
  banco `mimir-db` (se estiverem parados), captura conversas, espelha arquivos, calcula vetores e faz o backup
  semanal. Log em `memoria/rotina.log`. O `conectar()` também sobe o banco se alguém consultar antes da rotina
  terminar (espera até ~2,5 min e então dá erro claro). Nada é desligado no fim da sessão. `MIMIR_SEM_DESPERTAR=1`
  desliga a subida automática. Sem Ollama o texto entra e o vetor fica pendente.
- Resumo por modelo local é opcional (`mimir.py resumir`, usa `llama3.1:8b`, cerca de 6 GB de memória).

| Ação | Comando (nesta pasta, com `memoria\.venv\Scripts\python memoria\mimir.py`) |
|---|---|
| Atualizar agora | `indexar` |
| Contagens e tamanho | `status` |
| Guardar documento | `guardar caminho` |
| Backup agora | `backup` |

Banco: `docker compose up -d`. Testes (banco separado `mimir_teste`):
`cd memoria; .venv\Scripts\python -m pytest -q test_mimir.py`.

## Do zero

1. Instalar Docker, Ollama, Python e Claude Code; `ollama pull embeddinggemma-2:270m`.
2. Criar `db.senha` com uma senha qualquer, em uma linha.
3. `python -m venv memoria\.venv` e instalar `memoria\requirements.txt` (mais `pypdf`, se for guardar PDF).
4. `docker compose up -d` e `claude mcp add mimir -s user -- <python da .venv> <mimir.py> mcp`.

Pasta dentro de `source\repos` conta como trabalho. Para marcar outras, criar `trabalho.json`:

```json
{ "remotos": ["minha-empresa"], "grupos": ["nome-de-projeto"] }
```

## Outro PC

1. Copiar esta pasta para `Desktop\mimir` (leva `dados/`, `db.senha` e `trabalho.json`).
2. Instalar Docker, Ollama, Python, Git e Claude Code; `ollama pull embeddinggemma-2:270m`.
3. `mimir.ps1 instalar`; apagar `memoria\.venv`; `python -m venv memoria\.venv`; instalar
   `memoria\requirements.txt`.
4. `docker compose up -d` e restaurar o dump mais novo:
   `cmd /c "docker exec -i mimir-db pg_restore -U mimir -d mimir --clean --if-exists --no-owner < dados\backup\ARQUIVO.dump"`
5. `claude mcp add mimir -s user -- <python da .venv> <mimir.py> mcp`.

Restauração testada nesta máquina, em banco separado. Instalação em outro PC não foi testada.
