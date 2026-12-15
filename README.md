# QueryDeck

Um cliente SQL agradável para usar direto no terminal, inclusive depois de entrar
em outro servidor por SSH. Ele nasce com uma regra simples: conexões são somente
leitura por padrão.

## Primeiros passos

Requer Python 3.10 ou mais recente.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[all]'
```

Abra um banco SQLite:

```bash
querydeck sqlite:///caminho/para/banco.db
```

PostgreSQL:

```bash
querydeck 'postgresql+psycopg://usuario:senha@servidor:5432/banco'
```

MySQL/MariaDB:

```bash
querydeck 'mysql+pymysql://usuario:senha@servidor:3306/banco'
```

Como o cliente `mysql`, o QueryDeck traz todas as linhas do resultado; elas aparecem na
tabela em lotes, sem travar a tela. Use `--limit N` para limitar.

Também é possível omitir a URL. Nesse caso o QueryDeck abre uma tela de conexão.
Use `--allow-write` somente quando quiser liberar comandos de alteração.

## Atalhos

| Atalho | Ação |
| --- | --- |
| `F5` ou `Ctrl+J` | executar a consulta ou seleção atual |
| `Enter` ou duplo clique | abrir a ficha da linha (`campo: valor`) |
| `↑`/`↓` na ficha | linha anterior/próxima |
| digitar na ficha | filtrar campos pelo nome (ex.: `tel`) |
| `Esc` na ficha | limpar o filtro; de novo, fechar |
| `Ctrl+F` | buscar uma coluna no banco inteiro por nome, `tabela.coluna` ou comentário (ex.: `venc`); Enter mostra a coluna no catálogo |
| `Ctrl+G` | ir para uma coluna do resultado atual, pelo nome |
| `Ctrl+B` | mostrar o catálogo e ir para o filtro de tabelas; dentro do catálogo, ocultá-lo |
| digitar no filtro do catálogo | mostrar só as tabelas com esse trecho no nome (`Esc` limpa, `Enter` vai para a primeira) |
| clique ou `Espaço` numa tabela do catálogo | expandir/recolher as colunas |
| `Enter` ou duplo clique numa tabela do catálogo | abrir a janela de colunas (tipo, nulo, chave, padrão, referência, comentário) |
| `Ctrl+T` | nova aba de consulta (cada aba tem seu editor e seu resultado) |
| `Ctrl+W` | fechar a aba atual (a última não fecha) |
| `Alt+←` / `Alt+→` | aba anterior / próxima (ou clique no nome da aba) |
| `Ctrl+R` | histórico de consultas (Enter ou duplo clique leva a consulta para o editor) |
| `Ctrl+E` | exportar o resultado (CSV, JSON, linha atual, evidência em Markdown); na ficha, exporta a linha mostrada |
| `Ctrl+L` | focar no editor |
| `Ctrl+Q` | sair |

A busca de colunas (`Ctrl+F`) lê só a estrutura do banco (nomes, tipos e comentários das
colunas), nunca os dados, numa única consulta na primeira vez; depois a busca é feita na
memória. O filtro do catálogo e o `Ctrl+G` não consultam o banco.

## Exportação

`Ctrl+E` abre o menu (setas e Enter, ou o número da opção):

1. CSV para Excel em português: `;` entre campos, vírgula decimal e BOM UTF-8;
2. CSV padrão: `,` entre campos e ponto decimal;
3. JSON: uma lista de objetos `{"coluna": valor}` (colunas repetidas viram `id`, `id_2`…);
4. linha atual em JSON (na ficha da linha, `Ctrl+E` exporta direto a linha mostrada);
5. evidência em Markdown: consulta, banco (sem a senha), data e hora, número de linhas, tempo
   e a tabela do resultado (até 50 linhas), pronta para colar num card ou PR.

Exporta o resultado já carregado, sem executar a consulta de novo. `NULL` vira campo vazio
no CSV, `null` no JSON e `NULL` no Markdown.

Os arquivos vão para `~/querydeck-exports/` (ou para a pasta de `--export-dir`), com data e
hora no nome, sem sobrescrever exportações anteriores e legíveis só pelo seu usuário. Com
`sudo`, vão para a pasta do usuário que chamou o `sudo` e ficam no nome dele.

## Histórico

As últimas 100 consultas executadas (com sucesso ou com erro) ficam em
`~/.local/share/querydeck/history.json`, legível apenas pelo seu usuário. Repetir uma
consulta no mesmo banco a move para o topo em vez de duplicá-la. Ao rodar com `sudo`,
o histórico fica na pasta do root (`/root/.local/share/querydeck/`).

## Segurança

- `SELECT`, `WITH`, `EXPLAIN`, `SHOW`, `DESCRIBE`, `PRAGMA` e consultas similares
  são aceitas no modo padrão.
- `INSERT`, `UPDATE`, `DELETE`, DDL e comandos administrativos são bloqueados.
- No modo padrão nada é gravado: toda transação é desfeita ao terminar, mesmo que um
  comando passe pelo filtro acima.
- Com `--allow-write`, cada comando é gravado (`COMMIT`) assim que termina, e a tela
  mostra quantas linhas foram afetadas. Não há como desfazer depois.
- Senhas nunca aparecem na barra de status.
- Para produção, prefira um usuário do banco que já tenha permissão apenas de leitura.

