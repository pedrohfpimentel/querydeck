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

### Conectar

Sem argumentos, o QueryDeck pergunta no terminal, antes de abrir a interface:

```text
$ querydeck
Usuário: root
Banco: loja
Servidor [localhost]:          (Enter aceita localhost; aceita também servidor:porta)
Senha:                         (não aparece enquanto digita; vazia = sem senha)
Conectando a root@localhost/loja…
```

Usuário e banco são obrigatórios. Se algo já foi informado nos argumentos, ele pergunta só
o que falta. MySQL/MariaDB também aceita os argumentos do cliente `mysql`:

| Cliente `mysql` | QueryDeck |
| --- | --- |
| `mysql -u usuario -p banco` | `querydeck -u usuario -p banco` (pede só a senha) |
| `mysql banco` | `querydeck banco` (usuário do sistema, sem senha, via socket local) |
| `mysql -h servidor -P 3307 -u usuario -p banco` | `querydeck -h servidor -P 3307 -u usuario -p banco` |

Outros bancos, por URL:

```bash
querydeck sqlite:///caminho/para/banco.db
querydeck 'postgresql+psycopg://usuario:senha@servidor:5432/banco'
```

A conexão é testada antes de abrir a interface: senha errada ou servidor fora do ar
aparecem ali mesmo no terminal, como no `mysql`. `Ctrl+C` durante as perguntas cancela.

Como o cliente `mysql`, o QueryDeck traz todas as linhas do resultado; elas aparecem na
tabela em lotes, sem travar a tela. Use `--limit N` para limitar.
Use `--allow-write` somente quando quiser liberar comandos de alteração.

### Banco de exemplo para testes

Sem nenhum banco à mão, gere um SQLite com dados fictícios (loja com clientes, pedidos,
pagamentos, logs e uma view; tabelas largas, `NULL`, textos longos, JSON e valores
decimais):

```bash
python scripts/banco_exemplo.py               # cria exemplo.db na pasta atual
querydeck sqlite:///exemplo.db
```

Use `--clientes N` para mudar o tamanho e `--substituir` para recriar. Para SQLite o script
usa só a biblioteca padrão do Python, e os arquivos `.db` ficam fora do Git.

O mesmo banco pode ser criado num MySQL/MariaDB de testes (com comentários nas colunas e
chaves estrangeiras declaradas em parte das tabelas):

```bash
python scripts/banco_exemplo.py --mysql --porta 3307 --usuario root   # -p para pedir a senha
querydeck -u root -h localhost -P 3307 loja
```

## Atalhos

O rodapé mostra só Executar, Exportar, Ver comandos e Sair. `F1` ou `Ctrl+O` abre a lista
com todos os atalhos, com filtro (no GNOME Terminal o `F1` abre a ajuda do próprio
terminal; use `Ctrl+O`).

| Atalho | Ação |
| --- | --- |
| `F1` ou `Ctrl+O` | ver todos os comandos |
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

No modo padrão (somente leitura) há três barreiras:

1. **Filtro do QueryDeck**, que lê a consulta inteira (ignorando textos entre aspas e
   comentários):
   - aceita `SELECT`, `WITH`, `EXPLAIN`, `SHOW`, `DESCRIBE`, `PRAGMA` de leitura e
     consultas similares, uma por vez;
   - bloqueia `INSERT`/`UPDATE`/`DELETE`/`MERGE` em qualquer ponto (inclusive dentro de
     `WITH` ou de `EXPLAIN ANALYZE`), `SELECT … INTO` (tabela, `OUTFILE`, variável),
     travas de linha (`FOR UPDATE`, `FOR SHARE`, `LOCK IN SHARE MODE`), funções de efeito
     imediato (`pg_terminate_backend`, `set_config`, `nextval`…) e `PRAGMA` que altera o
     banco.
2. **Somente leitura no próprio servidor**, ativado em cada conexão
   (`SET SESSION TRANSACTION READ ONLY` no MySQL/MariaDB,
   `default_transaction_read_only` no PostgreSQL, `PRAGMA query_only` no SQLite). Se o
   servidor não aceitar, a barra de status mostra "sem proteção do servidor".
3. **Nada recebe `COMMIT`**: toda transação é desfeita ao terminar.

O modo somente leitura do servidor impede alterações de dados, mas não funções de efeito
imediato; por isso o filtro continua sendo a primeira barreira.
- Senhas nunca aparecem na barra de status.
- Para produção, prefira um usuário do banco que já tenha permissão apenas de leitura.

## Alterações (`--allow-write`)

Com `--allow-write`, comandos de alteração são liberados, mas nada é gravado sem você ver
e decidir:

1. **Prévia.** Ao executar um `UPDATE` ou `DELETE`, o QueryDeck monta um `SELECT` com o
   mesmo `WHERE` e mostra **quantas e quais linhas** serão afetadas. No `UPDATE`, cada
   linha começa com as colunas alteradas em "(atual)" e "(novo)". Sem `WHERE`, o aviso é
   em vermelho: todas as linhas da tabela. `Enter` executa; `Esc` cancela.
2. **Transação aberta.** O comando roda sem `COMMIT`. Escolha `C` (COMMIT, grava),
   `D` (ROLLBACK, desfaz) ou `Esc` para conferir antes com um `SELECT` na mesma aba, que
   já enxerga a alteração. A barra de status mostra "TRANSAÇÃO ABERTA" e `F8` volta à
   escolha. Vários comandos na mesma aba entram na mesma transação.
3. **Fechar a aba ou sair sem decidir desfaz** as alterações pendentes.

Limites:

- A prévia existe só para a forma simples: uma tabela (com ou sem apelido), `SET`,
  `WHERE`, `ORDER BY` e `LIMIT`. Com `JOIN`, várias tabelas, `INSERT` e outros, o
  QueryDeck não adivinha: avisa que não há prévia e pede confirmação, e o comando roda
  na transação do mesmo jeito.
- `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `RENAME`, `GRANT` e `REVOKE` gravam na hora no
  MySQL/MariaDB (COMMIT implícito, inclusive do que estiver pendente) e não têm
  ROLLBACK; a janela avisa antes.
- No MySQL, um `SET a = a + 1, b = a` usa o valor novo de `a` em `b`; a prévia mostra
  cada expressão com os valores atuais.
- Enquanto a transação está aberta, as linhas alteradas ficam travadas para outros
  usuários: decida logo, principalmente em produção.

