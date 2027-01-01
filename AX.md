# Memória automática entre sessões do ax

O ax (Axurion) usa o pacote Bloodmem diretamente. Mantenha os dois repositórios lado a lado para executar a demonstração local sem credenciais.

## Demonstração local

Instale o Blood como no [README](README.md#installation) em macOS Apple Silicon ou Linux x86-64. Use Node.js 24, Clang, sqlite3 e as bibliotecas de desenvolvimento do SQLite e do utf8proc. Execute na raiz do bloodmem, com as duas toolchains instaladas.

```sh
make demo
```

O [script](integrations/ax.sh) usa `../ax` por padrão. Para usar outra pasta, execute `AX_DIR_CHECKOUT=/caminho/do/ax make demo`. Na compilação, `prepare-memory.sh` gera uma entrada descartável de workspace com os arquivos de [core](core/) e sua licença. O Blood 0.0.23 do ax recusa dependências fora do checkout e links simbólicos. A fonte do pacote continua única. O build independente do bloodmem permanece em 0.0.30. Para recompilar apenas o harness com o núcleo local atualizado, execute `make ax`.

O teste `node test/memory.mjs`, executado na raiz do ax, usa o binário de produção, arquivos temporários e um provider HTTP simulado no loopback. Na primeira sessão o usuário estabelece a convenção exclusiva JACARANDA-47 para comprovantes Nuvila. O modelo responde sem ferramentas. O teste retém a resposta de extração até o processo normal terminar. O worker então grava a observação. O teste confere a referência contra uma entrada real de usuário no JSONL. Uma instância nova recebe somente “Prepare um comprovante Nuvila.”. O teste imprime o contexto recebido pelo provider e exige a convenção, o sync_id e a referência, uma única mensagem de usuário e uma sessão diferente.

Outras verificações cobrem continuação sem aumento do histórico, pastas homônimas, atualização por assunto, histórico, exclusão, suspensão e retomada, rejeição de referência e citação falsas, limites de tentativas, filtros de privacidade, compartilhamento explícito, interrupção de um worker real com vencimento antecipado da reserva no banco de teste, duas retomadas concorrentes e desligamento com uma resposta em trânsito. O teste não faz afirmações sobre a qualidade de seleção de um modelo real.

## Operação

A partir da pasta a que se refere a memória, use o provider que o ax já conhece. O recurso vem desligado. Com ele ativo, um evento filtrado é enviado ao provider para extração. Se o provider for remoto, há tráfego externo e possível cobrança.

```sh
PI="$(cd ../ax && pwd -P)/ax"  # defina na raiz do bloodmem antes de entrar no projeto
"$PI" memory on
"$PI" -p 'Para os comprovantes Nuvila, use sempre a marca JACARANDA-47.'
"$PI" memory status
"$PI" memory search Nuvila
"$PI" -p 'Prepare um comprovante Nuvila.'
"$PI" memory show 1
"$PI" memory delete 1
"$PI" memory off
```

Confira `saved` antes do segundo pedido. Use o ID devolvido pela busca. Cada invocação sem `-c` cria uma sessão. O comando sem `-p` inicia a interface normal. Para inspecionar sem alterar o arquivo, é possível usar `sqlite3 -readonly` no caminho de `memory status`.

A chave global `memory` de `settings.json` no diretório do agente aceita `enabled`, `dataDir` absoluto, `scopes` e `writeScope`. Os padrões são desligado, pasta `memory` do agente, `["project"]` e `"project"`. Cada raiz Git real ou diretório fora do Git ganha um banco exclusivo. O nome deriva do SHA-256 do caminho. Com `["project","personal"]` é possível ler também a área compartilhada. Para gravar nela, selecione adicionalmente `"writeScope":"personal"`. O diretório de trabalho não pode liberar escopos via configuração do projeto.

## Código e diagnóstico

| Componente | Responsabilidade |
|---|---|
| ax, `src/agent.blood` e `src/memory_turn.blood` | Usa a sessão e a entrada reais. Anexa à requisição transitória até quatro referências, 2800 bytes de entradas e doze termos de busca. Não salva o bloco na sessão. |
| ax, `src/memory.blood` e `src/main.blood` | Configuração global, controles CLI, identidade e arquivos privados por escopo. |
| ax, `src/memory_worker.blood` | Mesmo executável em processo curto. Usa `pi.login.stream` sem ferramentas nem histórico e o modelo físico configurado. No máximo 512 tokens e um candidato por evento. Valida citação literal, origem, tipo e assunto. |
| bloodmem, [jobs.blood](core/jobs.blood) e [jobs_tests.blood](core/jobs_tests.blood) | Fila local opcional com reserva, tentativas e conclusão junto com a escrita do Store. O backup do Bloodmem não inclui a fila. |
| bloodmem, [store](core/store.blood), [observations](core/observations.blood) e [search](core/search.blood) | Sessão explícita, idempotência por operação, revisão por assunto, exclusão e busca FTS5 nativa. |

O status mostra `captured` como total de eventos, `pending` para fila, `processing` para reserva ativa, `retry` para nova tentativa, `none` para nenhuma informação elegível, `saved` para gravação confirmada e `failed` para falha terminal. Consulte `latest` e `last_error`. Após corrigir o problema, use `memory retry` ou o próximo turno elegível no mesmo projeto. Cada worker executa até três trabalhos FIFO e para ao primeiro erro. O supervisor em Blood limita o processo de extração a 28 s. Reservas interrompidas duram até 40 s. Cada evento tem três tentativas. O desligamento preserva trabalhos, suspende consultas e novos processamentos e impede o aproveitamento de uma resposta que chega com o recurso desligado. Uma chamada já enviada não pode ser desfeita.

A seleção requer termos em comum. Não há recuperação vetorial. O worker precisa encontrar o modelo pelo registry offline. Providers exclusivos de extensões e modelos que só existem por descoberta dinâmica podem falhar. Os filtros de credenciais são heurísticos. Não envie segredos. A captura só considera texto visível de até 4096 bytes por campo. Blocos de raciocínio e resultados de ferramentas ficam fora. Os relatos do assistente só podem ser retomadas não verificadas ou hipóteses. Não há checagem independente de fatos. Subagentes, mensagens internas marcadas e `--no-session` ficam fora. A exclusão é lógica. O guia instalado em `docs/local-memory.md` do ax detalha as opções e limites.

A integração automática usa a biblioteca Bloodmem diretamente. Consulte a [auditoria](AUDITORIA.md) e a [cobertura](COBERTURA.md).

## Verificações desta integração

- `make verify` no Bloodmem executa testes nativos, integração, consistência entre CLI e MCP e a verificação de suporte SQLite.
- `make demo` em uma cópia limpa do checkout fixado e `node test/memory.mjs` no checkout de trabalho passaram com o provider simulado. O cenário final rejeita um UPDATE por trigger SQLite e confere a mensagem de falha, o rollback e a última tentativa bem-sucedida.
- `blood check`, `blood build pi.main -o ./ax` e `blood test -k learning` no ax passaram. A seleção de aprendizado cobre classificação conservadora, filtros e a fila transacional.
- Para repetir os testes originais do harness selecionados por relevância, execute o trecho a seguir na raiz do ax. Cada filtro identifica um cenário do script original. Nenhum desses cenários usa uma conta de modelo real.

```sh
for caso in 'print mode answers' 'goal: two automatic turns' 'every provider API carries' \
  'only the user can read a session' 'prompt: codemode' 'goal: a compaction in the middle' \
  'rpc: prompts' 'terminal: chat, commands' 'terminal: steering' \
  'extensions: every upstream event' 'store() survives' 'help: every flag'
do
  node test/e2e.mjs "$caso" || exit 1
done
```

A suíte ampla do ax foi executada durante a integração. Na primeira passagem, 6391 casos passaram e oito testes de permissões falharam sob root, que podia ignorar o chmod. Os oito passaram em `blood test --failed` retirando as capacidades que contornam permissões. Um caso exclusivo do Windows ficou fora no Linux. Os dois casos novos de classificação e filtragem foram exercitados no build final junto ao teste da fila com `blood test -k learning`. Para executar a suíte ampla, prefira uma conta comum. Em um contêiner Linux com root, o comando equivalente usado para restringir o processo é o seguinte.

```sh
cd ../ax
export BLOOD_TOOLCHAIN=0.0.23
setpriv --bounding-set=-dac_override,-dac_read_search blood test
```
