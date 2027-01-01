# Conferência do núcleo para o ax

O [catálogo MCP](core/tools.blood) descreve as ferramentas do Bloodmem. A [matriz de cobertura](COBERTURA.md) relaciona cada área com a implementação e os testes locais.

| Ferramenta | Estado | Pendência ou limite específico | Teste principal |
|---|---|---|---|
| mem_current_project | Parcial | Bindings persistentes e resolução completa de worktrees | test_identification |
| mem_session_start | Implementada | Projeto e ID explícitos | test_runtime_projects |
| mem_get_session | Implementada | Por ID | test_ownership_dedupe_and_scope |
| mem_session_end | Implementada | Sem finalização composta | test_ownership_dedupe_and_scope, test_no_phantom_writes |
| mem_delete_session | Implementada | Exige ausência de observações | test_versions_delete_and_replay |
| mem_save | Implementada | Sessão explícita | test_versions_delete_and_replay, test_concurrent_replay |
| mem_get_observation | Implementada | Por ID, autorização de projeto cabe ao chamador | test_stdio, test_ownership_dedupe_and_scope |
| mem_get_by_sync_id | Implementada | Local | test_import_and_provenance |
| mem_search | Implementada | Requer FTS5 trigram | test_short_terms, test_runtime_projects |
| mem_versions | Implementada | Sem paginação | test_versions_delete_and_replay |
| mem_update | Implementada | Projeto esperado obrigatório | test_versions_delete_and_replay, test_rollback_after_snapshot |
| mem_delete | Implementada | Tombstone local | test_versions_delete_and_replay |
| mem_pin | Implementada | Estado verificado pelo backup e tabela | test_versions_delete_and_replay |
| mem_unpin | Implementada | Estado verificado na tabela | test_versions_delete_and_replay |
| mem_review | Implementada | Recalcula o prazo por tipo | test_versions_delete_and_replay |
| mem_needs_review | Implementada | Vencidas por data | test_import_and_provenance |
| mem_consolidate | Implementada | Confirmação local por fingerprint | test_consolidation_cycle, test_import_and_provenance |
| mem_save_prompt | Implementada | Inbox local | test_prompt_origin |
| mem_search_prompts | Implementada | Requer FTS5 trigram | test_prompt_origin |
| mem_delete_prompt | Implementada | Tombstone local | test_prompt_origin |
| mem_recent | Implementada | Escopo e projeto explícitos | test_ownership_dedupe_and_scope |
| mem_recent_prompts | Implementada | Filtro de projeto | test_import_and_provenance |
| mem_prompt_source | Implementada | Sem atestado remoto | test_import_and_provenance |
| mem_provenance | Implementada | Evidência inicial fornecida pelo chamador | test_capture_and_rollback |
| mem_timeline | Parcial | Falta equivalência Unicode completa de EqualFold | test_shared_session, test_ownership_dedupe_and_scope |
| mem_stats | Implementada | Contadores locais | test_ownership_dedupe_and_scope |
| mem_export | Parcial | Sem grafo de relações | test_exchange_real_backups |
| mem_import | Parcial | Recusa relações e versões desconhecidas, colisões históricas sem cobertura completa | test_exchange_real_backups, test_inbox_tombstone_owner |

## Cenários de consistência

Em [consistency.py](tests/consistency.py), a CLI e o MCP executam operações em bancos separados. A suíte compara as respostas, os erros e o conteúdo de nove tabelas. A migração explícita é exclusiva da CLI.

| Caso, sem o prefixo test_ | O que verifica |
|---|---|
| schema | Definições SQL comuns e catálogo local em bancos novos |
| trigger_repair | Remoção de trigger, reabertura, atualização e busca pelo conteúdo antigo e novo |
| versions_delete_and_replay | Operação repetida ou conflitante, alterações, histórico, pin, revisão, deleções, replay e sessão |
| ownership_dedupe_and_scope | Canonicalização, propriedade, deduplicação dentro e fora da janela, filtros, estatísticas, cronologia e encerramento |
| prompt_origin | Redação privada, pesquisa, replay de inbox, exclusão e marcador |
| shared_session | Dois projetos na sessão, filtros e ocultação do cabeçalho misto |
| short_terms | Termos curtos, curingas, sintaxe e modos de busca, ordem e rank |
| inbox_tombstone_owner | Dono de marcador de prompt em importações, conflitos e rollback |
| consolidation_cycle | Prefixos e prevenção de ciclo no conjunto de origem |
| import_and_provenance | Importação repetida e mais nova, consulta por sync_id, origem, revisão vencida, confirmação obsoleta e válida, exclusão e reimportação |
| exchange_real_backups | Exportação, importação em banco novo e conteúdo dos backups |
| capture_and_rollback | Proveniência inicial, entradas inválidas, FK, rollback e buscas vazias |
| duplicate_legacy_ids | Migração com IDs legados nulos e repetidos, busca, exportação e próximo ID |
| migration | DDL legado, BLOB, sessão manual, repetição, FTS e backup |
| runtime_projects | Mesmo termo e assunto em dois projetos e sessões explícitos, IDs e conteúdo retornados e recusa de escrita cruzada |

## SQLite nativo e FFI

Em Linux x86-64, a execução de [runtime.sh](tests/runtime.sh) usa `strace -f` com PATH inválido, exige um único exec por operação e recupera pelo MCP um registro gravado pela CLI. `ldd` identifica libsqlite3 e libutf8proc. O sqlite3 do ambiente, ligado à mesma biblioteca, reporta **3.45.1**, ENABLE_FTS5, tokenizer `trigram remove_diacritics 1`. Índices de conteúdo externo com triggers, MATCH e BM25, JSON e operadores ->>, UPSERT, RETURNING, foreign keys, WAL e BEGIN IMMEDIATE são exercitados pelos testes. Não basta uma compilação com FTS5 sem esse tokenizer. A detecção consultiva de repositórios pode executar Git.

Em [sqlite.blood](core/sqlite.blood), os buffers terminados em NUL vivem durante cada chamada. O bind usa SQLITE_TRANSIENT. O conteúdo e erros são copiados antes de avançar ou liberar o handle. O retorno de prepare é verificado inclusive para statement nulo. O fechamento normal de statement e conexão propaga erros. Na falha, finalização, rollback e close_v2 de contingência preservam o primeiro erro. O ajuste de WAL fica fora da transação e depende do reconhecimento do arquivo. O commit inclui migrações e operação. A suíte cobre FK, falha após snapshot, importação interrompida e concorrência, sem injeção de falhas de disco no próprio close.

A fronteira local ficou deliberadamente mais estrita nas recusas de sessão inexistente no encerramento, edição sem campos, backup vazio sem formato e caminho efêmero `:memory:` com conexão por chamada. As consultas sem correspondências preservam o null do Store. O servidor rejeita ferramentas desconhecidas e argumentos inválidos.
