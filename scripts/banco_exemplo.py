"""Gera um banco SQLite de exemplo, com dados fictícios, para testar o QueryDeck.

Uso:
    python scripts/banco_exemplo.py                          # cria exemplo.db na pasta atual
    python scripts/banco_exemplo.py teste.db --clientes 5000
    python scripts/banco_exemplo.py exemplo.db --substituir  # apaga e recria

Depois:
    querydeck sqlite:///exemplo.db

O banco imita um sistema de loja: clientes (tabela larga, com 34 colunas),
categorias, produtos, pedidos, itens, pagamentos parcelados, logs e uma view.
Tem de propósito o que costuma atrapalhar: muitas colunas, NULL e texto vazio,
textos longos com quebras de linha, JSON guardado como texto, valores decimais
e relações sem chave estrangeira declarada (como em bancos legados).

Os dados são inventados e sempre os mesmos (semente fixa). Os CPFs têm dígitos
verificadores propositalmente inválidos e os e-mails usam o domínio reservado
example.com, para nada coincidir com pessoas reais.

Usa só a biblioteca padrão do Python.
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = 20261215
TODAY = datetime(2026, 12, 15, 18, 0, 0)

SCHEMA = """
CREATE TABLE clientes (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    nome_social TEXT,
    cpf TEXT NOT NULL UNIQUE,
    rg TEXT,
    data_nascimento DATE,
    sexo TEXT,
    estado_civil TEXT,
    profissao TEXT,
    renda_mensal DECIMAL(12, 2),
    email TEXT,
    email_secundario TEXT,
    telefone TEXT,
    celular TEXT,
    whatsapp INTEGER NOT NULL DEFAULT 0,
    cep TEXT,
    logradouro TEXT,
    numero TEXT,
    complemento TEXT,
    bairro TEXT,
    cidade TEXT,
    uf TEXT,
    limite_credito DECIMAL(12, 2) NOT NULL DEFAULT 0,
    score INTEGER,
    origem_cadastro TEXT,
    aceita_marketing INTEGER NOT NULL DEFAULT 0,
    preferencias TEXT,          -- JSON
    observacoes TEXT,
    ativo INTEGER NOT NULL DEFAULT 1,
    bloqueado_em DATETIME,
    motivo_bloqueio TEXT,
    criado_em DATETIME NOT NULL,
    atualizado_em DATETIME,
    excluido_em DATETIME
);
CREATE INDEX clientes_nome ON clientes (nome);
CREATE INDEX clientes_cidade_uf ON clientes (cidade, uf);

-- Sem chave estrangeira declarada para a categoria pai, como em bancos legados.
CREATE TABLE categorias (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    categoria_pai_id INTEGER
);

CREATE TABLE produtos (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL,
    descricao TEXT,
    categoria_id INTEGER REFERENCES categorias (id),
    preco DECIMAL(10, 2) NOT NULL,
    custo DECIMAL(10, 2),
    estoque INTEGER NOT NULL DEFAULT 0,
    peso_kg DECIMAL(8, 3),
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em DATETIME NOT NULL
);

-- cliente_id sem chave estrangeira declarada (de propósito).
CREATE TABLE pedidos (
    id INTEGER PRIMARY KEY,
    cliente_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    data_pedido DATETIME NOT NULL,
    data_vencimento DATE,
    data_pagamento DATETIME,
    valor_produtos DECIMAL(12, 2) NOT NULL,
    desconto DECIMAL(12, 2) NOT NULL DEFAULT 0,
    frete DECIMAL(12, 2) NOT NULL DEFAULT 0,
    valor_total DECIMAL(12, 2) NOT NULL,
    forma_pagamento TEXT,
    parcelas INTEGER NOT NULL DEFAULT 1,
    cupom TEXT,
    endereco_entrega TEXT,
    observacao TEXT,
    criado_em DATETIME NOT NULL,
    atualizado_em DATETIME
);
CREATE INDEX pedidos_cliente ON pedidos (cliente_id);
CREATE INDEX pedidos_status_data ON pedidos (status, data_pedido);

CREATE TABLE itens_pedido (
    id INTEGER PRIMARY KEY,
    pedido_id INTEGER NOT NULL REFERENCES pedidos (id),
    produto_id INTEGER NOT NULL REFERENCES produtos (id),
    quantidade INTEGER NOT NULL,
    preco_unitario DECIMAL(10, 2) NOT NULL,
    desconto DECIMAL(10, 2) NOT NULL DEFAULT 0
);
CREATE INDEX itens_pedido_pedido ON itens_pedido (pedido_id);

CREATE TABLE pagamentos (
    id INTEGER PRIMARY KEY,
    pedido_id INTEGER NOT NULL,
    parcela INTEGER NOT NULL,
    valor DECIMAL(12, 2) NOT NULL,
    vencimento DATE NOT NULL,
    pago_em DATETIME,
    metodo TEXT NOT NULL,
    status TEXT NOT NULL,
    resposta_gateway TEXT       -- JSON
);
CREATE INDEX pagamentos_pedido ON pagamentos (pedido_id);
CREATE INDEX pagamentos_status_vencimento ON pagamentos (status, vencimento);

CREATE TABLE logs_sistema (
    id INTEGER PRIMARY KEY,
    nivel TEXT NOT NULL,
    origem TEXT NOT NULL,
    mensagem TEXT NOT NULL,
    contexto TEXT,              -- JSON
    criado_em DATETIME NOT NULL
);
CREATE INDEX logs_sistema_criado_em ON logs_sistema (criado_em);

CREATE VIEW vw_pedidos_resumo AS
SELECT
    p.id AS pedido_id,
    c.id AS cliente_id,
    c.nome AS cliente,
    c.cidade,
    c.uf,
    p.status,
    p.data_pedido,
    p.valor_total,
    (SELECT count(*) FROM itens_pedido i WHERE i.pedido_id = p.id) AS itens
FROM pedidos p
JOIN clientes c ON c.id = p.cliente_id;
"""

FIRST_NAMES = [
    "Ana", "Bruno", "Carla", "Daniel", "Eduarda", "Felipe", "Gabriela", "Henrique", "Isabela", "João",
    "Karina", "Lucas", "Mariana", "Nicolas", "Olívia", "Paulo", "Quésia", "Rafael", "Sofia", "Tiago",
    "Úrsula", "Vinícius", "Wesley", "Ximena", "Yasmin", "Zeca", "Letícia", "Matheus", "Beatriz", "Caio",
]
LAST_NAMES = [
    "Silva", "Souza", "Oliveira", "Santos", "Lima", "Pereira", "Costa", "Rodrigues", "Almeida", "Nascimento",
    "Araújo", "Ribeiro", "Carvalho", "Gomes", "Martins", "Rocha", "Barbosa", "Melo", "Cardoso", "Teixeira",
    "Moreira", "Correia", "Mendes", "Freitas", "Vieira", "Monteiro", "Castro", "Campos", "Duarte", "Pinto",
]
CITIES = [
    ("São Paulo", "SP"), ("Campinas", "SP"), ("Rio de Janeiro", "RJ"), ("Niterói", "RJ"),
    ("Belo Horizonte", "MG"), ("Uberlândia", "MG"), ("Curitiba", "PR"), ("Londrina", "PR"),
    ("Porto Alegre", "RS"), ("Florianópolis", "SC"), ("Salvador", "BA"), ("Recife", "PE"),
    ("Fortaleza", "CE"), ("Goiânia", "GO"), ("Brasília", "DF"), ("Manaus", "AM"), ("Belém", "PA"),
]
STREETS = [
    "Rua das Flores", "Avenida Brasil", "Rua Sete de Setembro", "Rua XV de Novembro", "Avenida Paulista",
    "Rua do Comércio", "Travessa da Paz", "Alameda Santos", "Rua Bela Vista", "Avenida Getúlio Vargas",
]
DISTRICTS = ["Centro", "Jardim América", "Vila Nova", "Boa Vista", "Santa Cruz", "Liberdade", "Bela Vista"]
JOBS = [
    "Analista de sistemas", "Professora", "Enfermeiro", "Autônomo", "Engenheira civil", "Vendedor",
    "Motorista", "Advogada", "Estudante", "Aposentado", "Designer", "Contadora", None,
]
ORIGINS = ["site", "aplicativo", "loja física", "indicação", "telemarketing", "importação"]
CATEGORIES = [
    ("Eletrônicos", None), ("Celulares", 1), ("Notebooks", 1), ("Acessórios", 1),
    ("Casa", None), ("Cozinha", 5), ("Decoração", 5), ("Moda", None), ("Calçados", 8),
    ("Livros", None), ("Esporte", None), ("Brinquedos", None),
]
PRODUCT_WORDS = ["Pro", "Max", "Lite", "Plus", "Básico", "Premium", "Compacto", "Turbo", "Clássico", "Eco"]
ORDER_STATUSES = [("entregue", 40), ("pago", 15), ("enviado", 10), ("aberto", 15), ("cancelado", 10), ("atrasado", 10)]
PAYMENT_METHODS = ["cartão de crédito", "boleto", "pix", "cartão de débito"]
LOG_SOURCES = ["api", "fila-pagamentos", "importador", "agendador", "painel"]


def fake_cpf(rng: random.Random, used: set[str]) -> str:
    """CPF formatado com dígitos verificadores errados de propósito (nunca é um CPF real)."""
    while True:
        digits = [rng.randint(0, 9) for _ in range(9)]
        first = (sum(d * w for d, w in zip(digits, range(10, 1, -1))) * 10 % 11) % 10
        second = (sum(d * w for d, w in zip(digits + [first], range(11, 1, -1))) * 10 % 11) % 10
        digits += [(first + 1) % 10, second]  # o primeiro verificador nunca confere
        text = "".join(map(str, digits))
        formatted = f"{text[:3]}.{text[3:6]}.{text[6:9]}-{text[9:]}"
        if formatted not in used:
            used.add(formatted)
            return formatted


def without_accents(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def phone(rng: random.Random, mobile: bool) -> str:
    ddd = rng.choice([11, 19, 21, 31, 41, 47, 48, 51, 61, 62, 71, 81, 85, 92])
    if mobile:
        return f"({ddd}) 9{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}"
    return f"({ddd}) {rng.randint(2000, 5999)}-{rng.randint(1000, 9999)}"


def moment(rng: random.Random, start: datetime, end: datetime) -> datetime:
    return start + timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))


def stamp(value: datetime | None) -> str | None:
    return None if value is None else value.strftime("%Y-%m-%d %H:%M:%S")


def day(value: date | datetime | None) -> str | None:
    return None if value is None else value.strftime("%Y-%m-%d")


def maybe(rng: random.Random, chance: float, value):
    """value com a probabilidade dada, senão NULL."""
    return value if rng.random() < chance else None


def make_customers(rng: random.Random, count: int) -> list[tuple]:
    used_cpfs: set[str] = set()
    rows = []
    for customer_id in range(1, count + 1):
        first, last, last2 = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES), rng.choice(LAST_NAMES)
        name = f"{first} {last} {last2}"
        login = without_accents(f"{first}.{last2}{customer_id}").lower()
        city, uf = rng.choice(CITIES)
        created = moment(rng, datetime(2019, 1, 1), TODAY - timedelta(days=30))
        updated = maybe(rng, 0.6, moment(rng, created, TODAY))
        blocked = rng.random() < 0.05
        deleted = maybe(rng, 0.03, stamp(moment(rng, created, TODAY)))
        preferences = maybe(
            rng,
            0.7,
            json.dumps(
                {
                    "canal": rng.choice(["email", "sms", "whatsapp"]),
                    "newsletter": rng.random() < 0.5,
                    "categorias": rng.sample([c for c, _ in CATEGORIES], k=rng.randint(0, 3)),
                    "horario_contato": rng.choice(["manhã", "tarde", "noite", None]),
                },
                ensure_ascii=False,
            ),
        )
        notes = None
        roll = rng.random()
        if roll < 0.1:
            notes = ""  # texto vazio, diferente de NULL
        elif roll < 0.3:
            notes = (
                f"Cliente entrou em contato em {created:%d/%m/%Y} pedindo revisão do cadastro.\n"
                "Informou mudança de endereço e novo telefone.\n"
                + "Observação registrada pelo atendimento. " * rng.randint(1, 8)
            ).strip()
        rows.append(
            (
                customer_id,
                name,
                maybe(rng, 0.03, f"{rng.choice(FIRST_NAMES)} {last}"),
                fake_cpf(rng, used_cpfs),
                maybe(rng, 0.6, f"{rng.randint(10, 99)}.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(0, 9)}"),
                maybe(rng, 0.9, day(moment(rng, datetime(1950, 1, 1), datetime(2006, 12, 31)))),
                maybe(rng, 0.8, rng.choice(["F", "M", "O"])),
                maybe(rng, 0.7, rng.choice(["solteiro(a)", "casado(a)", "divorciado(a)", "viúvo(a)"])),
                rng.choice(JOBS),
                maybe(rng, 0.75, round(rng.uniform(1412, 25000), 2)),
                f"{login}@example.com",
                maybe(rng, 0.2, f"{login}.alt@example.com"),
                maybe(rng, 0.4, phone(rng, mobile=False)),
                maybe(rng, 0.95, phone(rng, mobile=True)),
                int(rng.random() < 0.7),
                f"{rng.randint(10000, 99999)}-{rng.randint(100, 999)}",
                rng.choice(STREETS),
                str(rng.randint(1, 4000)),
                maybe(rng, 0.35, rng.choice(["Apto 12", "Casa 2", "Bloco B, apto 304", "Fundos", "Sala 5"])),
                rng.choice(DISTRICTS),
                city,
                uf,
                round(rng.choice([0, 500, 1000, 2500, 5000, 10000]) * rng.uniform(0.8, 1.2), 2),
                maybe(rng, 0.85, rng.randint(0, 1000)),
                rng.choice(ORIGINS),
                int(rng.random() < 0.4),
                preferences,
                notes,
                0 if blocked or deleted else 1,
                stamp(moment(rng, created, TODAY)) if blocked else None,
                rng.choice(["inadimplência", "suspeita de fraude", "solicitação do cliente"]) if blocked else None,
                stamp(created),
                stamp(updated),
                deleted,
            )
        )
    return rows


def make_categories() -> list[tuple]:
    return [(index, name, parent) for index, (name, parent) in enumerate(CATEGORIES, start=1)]


def make_products(rng: random.Random, count: int = 200) -> list[tuple]:
    rows = []
    for product_id in range(1, count + 1):
        category_id = rng.randint(1, len(CATEGORIES))
        category = CATEGORIES[category_id - 1][0]
        price = round(rng.uniform(9.9, 4999.9), 2)
        description = maybe(
            rng,
            0.85,
            f"{category} de ótima qualidade. "
            + "Produto com garantia de 12 meses, entrega para todo o Brasil e troca facilitada. "
            * rng.randint(1, 4),
        )
        rows.append(
            (
                product_id,
                f"SKU-{product_id:05d}",
                f"{category} {rng.choice(PRODUCT_WORDS)} {rng.randint(100, 999)}",
                description,
                category_id,
                price,
                maybe(rng, 0.8, round(price * rng.uniform(0.4, 0.8), 2)),
                rng.randint(0, 500),
                maybe(rng, 0.9, round(rng.uniform(0.05, 30), 3)),
                int(rng.random() < 0.92),
                stamp(moment(rng, datetime(2019, 1, 1), TODAY - timedelta(days=60))),
            )
        )
    return rows


def make_orders(rng: random.Random, customers: list[tuple], products: list[tuple]):
    orders, items, payments = [], [], []
    statuses = [status for status, _ in ORDER_STATUSES]
    weights = [weight for _, weight in ORDER_STATUSES]
    item_id = payment_id = order_id = 0
    for customer in customers:
        customer_id, created = customer[0], datetime.fromisoformat(customer[31])
        address = f"{customer[16]}, {customer[17]} - {customer[19]}, {customer[20]}/{customer[21]}"
        for _ in range(rng.choice([0, 1, 2, 3, 4, 5, 6, 8])):
            order_id += 1
            status = rng.choices(statuses, weights)[0]
            ordered = moment(rng, created, TODAY)
            due = (ordered + timedelta(days=rng.choice([3, 7, 10, 30]))).date()
            paid = None if status in {"aberto", "cancelado", "atrasado"} else moment(rng, ordered, ordered + timedelta(days=5))

            subtotal = 0.0
            for product in rng.sample(products, k=rng.randint(1, 5)):
                item_id += 1
                quantity = rng.choice([1, 1, 1, 2, 3])
                discount = round(product[5] * quantity * rng.choice([0, 0, 0, 0.05, 0.1]), 2)
                subtotal += product[5] * quantity - discount
                items.append((item_id, order_id, product[0], quantity, product[5], discount))
            subtotal = round(subtotal, 2)
            discount = round(subtotal * rng.choice([0, 0, 0, 0.05, 0.1, 0.15]), 2)
            freight = rng.choice([0.0, 0.0, 12.9, 19.9, 29.9, 49.9])
            total = round(subtotal - discount + freight, 2)
            method = rng.choice(PAYMENT_METHODS)
            installments = rng.choice([1, 2, 3, 6, 10, 12]) if method == "cartão de crédito" else 1

            orders.append(
                (
                    order_id,
                    customer_id,
                    status,
                    stamp(ordered),
                    day(due),
                    stamp(paid),
                    subtotal,
                    discount,
                    freight,
                    total,
                    method,
                    installments,
                    maybe(rng, 0.15, rng.choice(["BEMVINDO10", "NATAL15", "FRETEGRATIS", "VOLTA5"])),
                    address,
                    maybe(rng, 0.1, rng.choice(["Deixar com o porteiro.", "Entregar após as 18h.", "Presente: não enviar nota."])),
                    stamp(ordered),
                    maybe(rng, 0.7, stamp(moment(rng, ordered, TODAY))),
                )
            )

            value = round(total / installments, 2)
            for number in range(1, installments + 1):
                payment_id += 1
                due_installment = due + timedelta(days=30 * (number - 1))
                if status == "cancelado":
                    payment_status, paid_at = "cancelado", None
                elif paid is not None and (number == 1 or due_installment <= TODAY.date()):
                    payment_status, paid_at = "pago", stamp(paid + timedelta(days=30 * (number - 1)))
                elif due_installment < TODAY.date():
                    payment_status, paid_at = "vencido", None
                else:
                    payment_status, paid_at = "pendente", None
                gateway = None
                if method != "boleto":
                    gateway = json.dumps(
                        {
                            "transacao": f"tx_{order_id:06d}_{number:02d}",
                            "aprovado": payment_status == "pago",
                            "codigo": rng.choice(["00", "00", "00", "05", "51"]),
                            "bandeira": rng.choice(["visa", "master", "elo", None]) if "cartão" in method else None,
                        }
                    )
                payments.append(
                    (payment_id, order_id, number, value, day(due_installment), paid_at, method, payment_status, gateway)
                )
    return orders, items, payments


def make_logs(rng: random.Random, count: int) -> list[tuple]:
    rows = []
    for log_id in range(1, count + 1):
        level = rng.choices(["INFO", "WARNING", "ERROR", "DEBUG"], [60, 20, 10, 10])[0]
        source = rng.choice(LOG_SOURCES)
        if level == "ERROR":
            message = (
                f"Falha ao processar o pedido {rng.randint(1, 9999)}: tempo de resposta esgotado.\n"
                "Traceback (most recent call last):\n"
                '  File "app/servicos/pagamentos.py", line 214, in processar\n'
                "    resposta = cliente.enviar(requisicao)\n"
                "TimeoutError: o gateway não respondeu em 30 segundos"
            )
        else:
            message = rng.choice(
                [
                    "Rotina concluída.",
                    f"{rng.randint(1, 500)} registros importados.",
                    "Fila de pagamentos vazia.",
                    "Usuário autenticado no painel.",
                    "Cache renovado.",
                ]
            )
        context = maybe(
            rng,
            0.6,
            json.dumps({"usuario_id": rng.randint(1, 50), "ip": f"10.0.{rng.randint(0, 255)}.{rng.randint(1, 254)}", "duracao_ms": rng.randint(1, 30000)}),
        )
        rows.append((log_id, level, source, message, context, stamp(moment(rng, datetime(2026, 1, 1), TODAY))))
    return rows


def insert(connection: sqlite3.Connection, table: str, rows: list[tuple]) -> None:
    if rows:
        marks = ", ".join("?" * len(rows[0]))
        connection.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gera um banco SQLite de exemplo para testar o QueryDeck.")
    parser.add_argument("arquivo", nargs="?", default="exemplo.db", help="arquivo a criar (padrão: exemplo.db)")
    parser.add_argument("--clientes", type=int, default=2000, help="quantidade de clientes (padrão: 2000)")
    parser.add_argument("--substituir", action="store_true", help="apaga o arquivo se ele já existir")
    args = parser.parse_args(argv)

    path = Path(args.arquivo)
    if path.exists():
        if not args.substituir:
            print(f"{path} já existe. Use --substituir para recriá-lo.", file=sys.stderr)
            return 1
        path.unlink()

    rng = random.Random(SEED)
    customers = make_customers(rng, args.clientes)
    categories = make_categories()
    products = make_products(rng)
    orders, items, payments = make_orders(rng, customers, products)
    logs = make_logs(rng, max(1000, args.clientes))

    connection = sqlite3.connect(path)
    try:
        connection.executescript(SCHEMA)
        for table, rows in [
            ("clientes", customers),
            ("categorias", categories),
            ("produtos", products),
            ("pedidos", orders),
            ("itens_pedido", items),
            ("pagamentos", payments),
            ("logs_sistema", logs),
        ]:
            insert(connection, table, rows)
            print(f"{table:<14} {len(rows):>7} linhas")
        connection.commit()
    finally:
        connection.close()

    print(f"\nBanco criado: {path.resolve()}")
    print(f"Abra com: querydeck sqlite:///{path.resolve().as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
