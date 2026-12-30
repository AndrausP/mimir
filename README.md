# Mimir

Memória local de longo prazo para o Claude Code: um RAG com embeddings e busca híbrida em Postgres (pgvector),
exposto como servidor MCP, com evals que medem a busca e orientam a manutenção. Também guarda a config global
do Claude.

- **Busca híbrida:** vetor + palavra, fundidos por posição (RRF), com peso por tipo de documento.
- **Local:** embeddings pelo Ollama e banco em Docker, só em `127.0.0.1`. O trecho encontrado entra no contexto
  do Claude, que é um serviço externo.
- **Lembrete automático:** um hook busca a cada mensagem e só entrega o que passa do corte de semelhança.
- **Evals:** `avaliar.py` mede acerto@5, MRR@5 e ruído com a mesma prova antes e depois de cada mudança.
- **Isolamento:** projetos pessoais se enxergam; projeto de trabalho só vê o que é dele, do escopo dele e do geral.
- **Versões:** documento alterado vira versão nova; trecho igual reaproveita o vetor.
- **Filtro de segredos:** senha, token, string de conexão, CPF, CNPJ e e-mail saem do texto antes de ir ao banco.

Stack: Python, PostgreSQL 17 + pgvector, Ollama, MCP, Docker, pytest.

## Evals

`python avaliar.py`, dentro de `memoria/`, só lê o banco. Um modelo local (`gemma3:1b`) escreve uma pergunta para
cada trecho sorteado; a busca acerta quando devolve aquele trecho entre os 5 primeiros. As perguntas ficam em
`dados/avaliacao/`, fora do git, e são reaproveitadas para comparar versões.

Resultado de 2026-12-29: 120 perguntas, 14 projetos, acerto@5 com margem de 95% e MRR@5.

| Busca | Do próprio projeto | De outro projeto |
|---|---|---|
| isolada por projeto (antes) | 57% ±9 / 0,37 | 0% / 0,00 |
| aberta, sem peso | 44% ±9 / 0,28 | 44% ±9 / 0,28 |
| **aberta, com peso 1,2 (atual)** | **52% ±9 / 0,37** | **43% ±9 / 0,25** |
| aberta, só vetor | 36% ±9 / 0,19 | 36% ±9 / 0,19 |
| aberta, só palavra | 28% ±8 / 0,14 | 28% ±8 / 0,14 |

Corte de semelhança do lembrete, com as mesmas 120 perguntas e mais 20 sem resposta no banco:

| Corte | Trouxe o trecho certo | Trouxe algo | Ruído em pergunta sem resposta |
|---|---|---|---|
| 0,64 | 38% | 100% | 30% |
| 0,68 | 35% | 96% | 0% |
| **0,70 (primeira mensagem)** | 31% | 89% | 0% |
| **0,74 (seguintes)** | 18% | 39% | 0% |

Limites da prova:

- As perguntas são sintéticas, e várias saem vagas. O número serve para comparar versões, não como nota absoluta.
- O peso e os cortes foram escolhidos nesta mesma prova, sem um conjunto separado para confirmar.
- As 20 perguntas sem resposta são de temas distantes. Mensagem vaga do dia a dia ainda pode trazer algo irrelevante.

## Caso de manutenção: a memória que não lembrava

Manutenção de um sistema com IA integrada, do defeito à nova medição:

1. **Defeito:** o assistente disse que um trabalho anterior não existia, mas ele estava no banco.
2. **Causa:** a busca filtrava pelo projeto da pasta atual, e o registro estava em outro. Além disso, nada obrigava
   o modelo a buscar: ele usava a ferramenta em menos da metade das sessões.
3. **Medição antes:** perguntando de outro projeto, 0% de acerto. É o esperado, porque o filtro impedia.
4. **Conserto:** projetos pessoais passaram a se enxergar, com peso maior para o atual. Trabalho continua isolado:
   de fora, aparece só o nome do projeto, nunca o conteúdo. A busca virou hook e não depende da decisão do modelo.
5. **Medição depois:** de outro projeto, de 0% para 43%. No próprio projeto, de 57% para 52%, queda dentro da margem.
6. **Regressão:** testes cobrem isolamento, repetição, corte e serviço fora do ar.

## Pastas

| Pasta | O que tem |
|---|---|
| `memoria/` | código (`mimir.py`, `base.py`, `ingest.py`, `search.py`, `lembrar.py`, `servicos.py`, `schema.sql`), evals (`avaliar.py`) e testes |
| `dados/documentos/<escopo>/<projeto>/` | originais enviados com `guardar`, cada versão com o hash no nome |
| `dados/avaliacao/` | perguntas dos evals |
| `dados/lembrados/` | trechos que o lembrete já entregou em cada conversa (some após 30 dias) |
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
No escopo pessoal vê todos os projetos, e o da pasta atual pesa mais; no trabalho, só o projeto da pasta atual. O geral
aparece sempre. Regra e memória pesam mais que conversa; no máximo
2 trechos por documento. Memória de agente só aparece com `tipo=agente`, em projeto de trabalho.
Sem índice aproximado: varredura exata. Busca completa, com o vetor da pergunta: cerca de 100 ms.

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
- Hook `UserPromptSubmit` (`mimir.py lembrar`): busca a cada mensagem e entrega até 3 trechos ainda não entregues
  naquela conversa. O corte é menor na primeira mensagem. Mensagem sem assunto ("sim", "pode fazer") não busca.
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
5. Em `~/.claude/settings.json`, ligar os hooks `SessionStart` (`mimir.py despertar`) e `UserPromptSubmit`
   (`mimir.py lembrar`).
6. Para os evals: `ollama pull gemma3:1b`.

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
