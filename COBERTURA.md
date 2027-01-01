# Cobertura do Bloodmem

Execute `make verify` para validar o núcleo local, a CLI e o servidor MCP. Os testes usam bancos temporários.

| Implementação em Blood | Evidência e alcance |
|---|---|
| [sqlite](core/sqlite.blood), [schema](core/schema.blood) | `test_schema` compara os catálogos SQLite criados pela CLI e pelo MCP e verifica WAL e a versão do esquema. |
| [schema](core/schema.blood) | `test_migration` verifica conversão de BLOB em texto, migração repetida e FTS. `test_duplicate_legacy_ids` usa IDs repetidos. `test_refuse_unrelated_future_and_broken_migration` verifica os bytes após recusas. |
| [schema](core/schema.blood), [prova sql.sqlite](tests/probe/main.blood) | `test_trigger_repair`, teste Blood de diacríticos. Se faltar uma definição ou o DDL divergir, o Bloodmem recria os dois índices e seus triggers na transação. Não faz diagnóstico de corrupção física. |
| [store](core/store.blood) | `test_ownership_dedupe_and_scope`, `test_shared_session`, `test_versions_delete_and_replay`. Herança do projeto, modos shared e project_owned, sessão encerrada, bloqueio da exclusão com observações inclusive ocultas. |
| [project](core/project.blood), [text](core/text.blood) | `test_identification`, `test_ownership_dedupe_and_scope` e testes Blood. NFC, minúsculas, hífens e sublinhados, nome explícito, BLOODMEM_PROJECT, config, origin, raiz Git, filho único e nome da pasta. Sem gravar bindings Git. A detecção é consultiva. A abertura de sessão pede o projeto. |
| [text](core/text.blood), [observations](core/observations.blood) | `test_prompt_origin`, `test_utf8_and_validation`, `test_ownership_dedupe_and_scope`. Blocos privados aninhados, limite de 50.000 bytes, SHA-256 do conteúdo normalizado, janela de 15 minutos, contadores iniciados em 1 e datas de revisão por tipo. |
| [observations](core/observations.blood), [store](core/store.blood) | `test_concurrent_replay`, `test_versions_delete_and_replay`, teste Blood de assunto. A operação repetida precede a resolução de sessão. O assunto precede a deduplicação. Projeto, escopo e org separam assuntos. O fingerprint v1 exclui org. |
| [observations](core/observations.blood), [history](core/history.blood) | `test_versions_delete_and_replay`, `test_rollback_after_snapshot`. Substituição literal, edição de metadados, revisão, fixação, histórico antes da alteração, exclusão lógica e definitiva com marcador local. Não há paginação do histórico. |
| [store](core/store.blood), [history](core/history.blood), [backup](core/backup.blood) | `test_prompt_origin`, `test_inbox_tombstone_owner`, `test_import_and_provenance`. Identidade de inbox por sessão, replay, identidade de origem local e marcador de exclusão. Sem atestado remoto. |
| [project](core/project.blood) | `test_capture_and_rollback`. Evidência opcional project_provenance capturada na inserção inicial. Repetir ou atualizar não substitui a origem. |
| [search](core/search.blood) | `test_short_terms`, `test_shared_session`, `test_ownership_dedupe_and_scope`. BM25 ponderado, bônus de fixação, recência e estabilidade, desempate por sync_id, assunto direto, modos all/any e padrão, termos curtos e curingas escapados. Filtros de tipo, projeto, escopo e org. Limite padrão 10 e máximo 20 para observações. |
| [history](core/history.blood), [store](core/store.blood) | `test_shared_session`, `test_ownership_dedupe_and_scope`, `test_import_and_provenance`. A cronologia filtrada oculta o cabeçalho de uma sessão mista. |
| [consolidate](core/consolidate.blood), [backup](core/backup.blood) | `test_consolidation_cycle` verifica ciclos e prefixos de referências. `test_import_and_provenance` compara o SHA-256 consolidate:v2 com IDs e datas fixos, recusa confirmação obsoleta, confirma e verifica consolidated_from e superseded_by_sync_id. Sem fila de sync. |
| [backup](core/backup.blood) | `test_exchange_real_backups`, `test_import_and_provenance`, `test_capture_and_rollback`. Lê formato sem versão, 0.1.0 e 0.2.0. Escreve 0.2.0. Preserva sync_id, atribui IDs locais, atualiza pelo timestamp e recusa relações não vazias. |
| [catálogo](core/tools.blood), [stdio](cli/mcp.blood), [CLI](cli/main.blood) | `test_stdio` executa initialize, notificações, ping, descoberta, chamadas, erros e reabertura pela CLI. O protocolo é testado como cliente local. |

## SQLite

A prova separada usa os pacotes da tag [Blood v0.0.30](https://github.com/anomalyco/blood/tree/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/pkg/sql/sqlite) fixados em [package.lock](tests/probe/package.lock). O DDL comum, ALTER, índice e filtro parametrizado passam no sql.sqlite em memória. O CREATE VIRTUAL TABLE de observações retorna `Error.Usage`. A consulta MATCH/BM25 feita após a recusa também retorna `Error.Usage`. Essa segunda falha não isola BM25, pois a tabela não chegou a existir. O produto usa a mesma API SQLite nativa em todas as operações. A busca usa LIKE para termos curtos. Falhas ao criar FTS5 interrompem a abertura.

## Limites atuais

- O Bloodmem usa um banco próprio. A migração explícita deve ser executada em uma cópia descartável.
- O código FFI foi validado em Linux x86-64, com ponteiros de 64 bits. SQLite e Unicode podem variar entre sistemas. Os carimbos fracionários do SQLite têm precisão de milissegundos. A comparação de snapshots importados aceita nanossegundos dentro do intervalo de std.time.Timestamp. Texto com NUL é recusado nos parâmetros SQL. A chave de assunto é cortada em um limite UTF-8 válido de até 120 bytes.
- A detecção cobre casos locais comuns. Faltam os bindings privados persistentes, histórico de renomes, recuperação de projeto ambíguo, política especial para HOME e a reprodução integral do resolver de worktrees. A cronologia usa lowercase e trim.
- O servidor oferece ferramentas de armazenamento explícitas e usa os resultados estruturados do Store. O contrato de argumentos está em tools/list. Alguns nomes e formatos são próprios do Bloodmem, como mem_versions e mem_provenance. mem_review marca uma observação e mem_needs_review lista as vencidas. Não inclui seleção automática de sessão, perfis, textos de apresentação, paginação MCP, orçamentos de contexto, mem_context, finalização composta, resumos automáticos, sugestão de assunto, captura passiva e julgamento de relações.
- Os registros do backup são confiados como snapshots, sem sanitização retroativa. Não estão cobertas todas as colisões de identidade em backups históricos, todas as mensagens de erro de drivers ou os limites de memória para exportações grandes. A suíte cobre falhas transacionais e concorrência de replay, sem simular perda física de energia.

## Periféricos fora desta etapa

| Área | Estado |
|---|---|
| Dashboard, TUI, servidor HTTP, daemon e diagnóstico administrativo | Fora do escopo |
| Plugins, hooks, integrações de IDE, Obsidian e hosts específicos | Fora do escopo |
| Cloud, enrollment, inbox remoto, replicação, sync de chunks, conflitos e atestados | Fora do escopo. Os marcadores locais não fazem replicação. |
| Embeddings, ferramentas LLM e grafo de relações | Sem processamento ou importação de relações. As colunas de embedding do DDL foram preservadas. |

## Extensão do ax

A [integração com ax](AX.md) usa a biblioteca diretamente. A fila `local_learning` fica fora do backup e tem [testes próprios](core/jobs_tests.blood).
