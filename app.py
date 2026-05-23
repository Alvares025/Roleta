#!/usr/bin/env python3
"""
Sistema de Sorteio com Roleta
Backend Flask + PostgreSQL (produção) / SQLite (desenvolvimento local)
Suporta 1000+ usuários simultâneos com connection pool
"""

from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from functools import wraps
from datetime import datetime
from contextlib import contextmanager
import os, random, re

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "troque-esta-chave-em-producao")

# ─── Configurações ────────────────────────────────────────────────────────────

ADMIN_SENHA   = os.environ.get("ADMIN_SENHA", "admin123")
ROLETA_TOKEN  = os.environ.get("ROLETA_TOKEN", "sorteio-2026-x7k")
DATABASE_URL = os.environ.get("DATABASE_URL", "")

PREMIOS = [
    "Premio 01", "Premio 02", "Premio 03", "Premio 04",
    "Premio 05", "Premio 06", "Premio 07",
]

# ─── Banco de dados ───────────────────────────────────────────────────────────

USE_POSTGRES = bool(DATABASE_URL)

if USE_POSTGRES:
    from psycopg2 import pool as pg_pool
    import psycopg2.extras

    _dsn  = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    _pool = pg_pool.ThreadedConnectionPool(minconn=2, maxconn=20, dsn=_dsn)

    @contextmanager
    def get_db():
        conn = _pool.getconn()
        conn.autocommit = False
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            _pool.putconn(conn)

    def _exec(conn, sql, params=()):
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql, params)
        return cur

    PH = "%s"

else:
    import sqlite3
    DB_PATH = os.path.join(os.path.dirname(__file__), "sorteio.db")

    @contextmanager
    def get_db():
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _exec(conn, sql, params=()):
        return conn.execute(sql, params)

    PH = "?"


def init_db():
    with get_db() as conn:
        _exec(conn, f"""
            CREATE TABLE IF NOT EXISTS clientes (
                id        {'SERIAL' if USE_POSTGRES else 'INTEGER'} PRIMARY KEY {'AUTOINCREMENT' if not USE_POSTGRES else ''},
                nome      TEXT NOT NULL,
                telefone  TEXT NOT NULL,
                criado_em TEXT NOT NULL
            )
        """)
        _exec(conn, f"""
        CREATE TABLE IF NOT EXISTS sorteados (
        id          {'SERIAL' if USE_POSTGRES else 'INTEGER'} PRIMARY KEY {'AUTOINCREMENT' if not USE_POSTGRES else ''},
        nome        TEXT NOT NULL,
        telefone    TEXT NOT NULL,
        premio      TEXT NOT NULL,
        sorteado_em TEXT NOT NULL
        )
        """)
        if USE_POSTGRES:
            _exec(conn, "CREATE INDEX IF NOT EXISTS idx_nome ON clientes (LOWER(nome))")
            _exec(conn, "CREATE INDEX IF NOT EXISTS idx_tel  ON clientes (telefone)")


def limpar_telefone(tel: str) -> str:
    """Remove tudo que não for dígito."""
    return re.sub(r"\D", "", tel)


# ─── Auth admin ───────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated


# ─── Rotas públicas ───────────────────────────────────────────────────────────

@app.route("/", methods=["GET", "POST"])
def cadastro():
    mensagem = None
    erro     = None
    form     = {}

    if request.method == "POST":
        nome     = request.form.get("nome", "").strip()
        telefone = limpar_telefone(request.form.get("telefone", ""))
        form     = {"nome": nome, "telefone": request.form.get("telefone", "")}

        # Validações
        if not nome:
            erro = "Por favor, informe seu nome completo."
        elif len(nome) < 3:
            erro = "Nome muito curto."
        elif len(nome) > 80:
            erro = "Nome muito longo (máximo 80 caracteres)."
        elif not telefone:
            erro = "Por favor, informe seu número de telefone."
        elif len(telefone) < 10:
            erro = "Telefone inválido. Informe com DDD (ex: 11 91234-5678)."
        elif len(telefone) > 13:
            erro = "Telefone inválido."
        else:
            try:
                with get_db() as conn:
                    # Verifica duplicata por nome OU telefone
                    existe_nome = _exec(
                        conn,
                        f"SELECT id FROM clientes WHERE LOWER(nome) = LOWER({PH})",
                        (nome,)
                    ).fetchone()

                    existe_tel = _exec(
                        conn,
                        f"SELECT id FROM clientes WHERE telefone = {PH}",
                        (telefone,)
                    ).fetchone()

                    if existe_nome:
                        erro = "Este nome já está cadastrado!"
                    elif existe_tel:
                        erro = "Este telefone já está cadastrado!"
                    else:
                        _exec(
                            conn,
                            f"INSERT INTO clientes (nome, telefone, criado_em) VALUES ({PH}, {PH}, {PH})",
                            (nome, telefone, datetime.now().strftime("%d/%m/%Y %H:%M"))
                        )
                        mensagem = f"✅ {nome}, você está inscrito no sorteio! Boa sorte!"
                        form = {}
            except Exception as e:
                erro = "Erro ao salvar. Tente novamente."
                app.logger.error(f"Erro cadastro: {e}")

    return render_template("cadastro.html", mensagem=mensagem, erro=erro, form=form)


# ─── Rotas admin ──────────────────────────────────────────────────────────────

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    erro = None
    if request.method == "POST":
        if request.form.get("senha") == ADMIN_SENHA:
            session["admin"] = True
            return redirect(url_for("admin_painel"))
        erro = "Senha incorreta."
    return render_template("admin_login.html", erro=erro)

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("admin_login"))

@app.route("/admin")
@login_required
def admin_painel():
    with get_db() as conn:
        clientes = _exec(
            conn, "SELECT * FROM clientes ORDER BY criado_em DESC"
        ).fetchall()
    roleta_url = url_for("roleta", token=ROLETA_TOKEN, _external=True)
    with get_db() as conn:
        sorteados = _exec(conn, "SELECT * FROM sorteados ORDER BY sorteado_em ASC").fetchall()
    return render_template("admin.html", clientes=clientes, total=len(clientes), roleta_url=roleta_url, sorteados=sorteados)

@app.route("/admin/remover/<int:id>", methods=["POST"])
@login_required
def admin_remover(id):
    with get_db() as conn:
        _exec(conn, f"DELETE FROM clientes WHERE id = {PH}", (id,))
    return redirect(url_for("admin_painel"))

@app.route("/admin/limpar", methods=["POST"])
@login_required
def admin_limpar():
    with get_db() as conn:
        _exec(conn, "DELETE FROM clientes")
        _exec(conn, "DELETE FROM sorteados")
    return redirect(url_for("admin_painel"))

@app.route("/admin/limpar-sorteados", methods=["POST"])
@login_required
def admin_limpar_sorteados():
    with get_db() as conn:
        _exec(conn, "DELETE FROM sorteados")
    return redirect(url_for("admin_painel"))


# ─── API para a Roleta ────────────────────────────────────────────────────────

@app.route("/api/clientes")
def api_clientes():
    with get_db() as conn:
        rows = _exec(conn, "SELECT nome FROM clientes").fetchall()
    nomes = [r["nome"] for r in rows]
    random.shuffle(nomes)
    return jsonify({"clientes": nomes, "premios": PREMIOS})



@app.route("/api/registrar-sorteado", methods=["POST"])
def api_registrar_sorteado():
    data     = request.get_json(silent=True) or {}
    nome     = data.get("nome", "").strip()
    premio   = data.get("premio", "").strip()
    if not nome or not premio:
        return jsonify({"erro": "nome e premio obrigatorios"}), 400
    with get_db() as conn:
        cliente = _exec(conn, f"SELECT telefone FROM clientes WHERE LOWER(nome) = LOWER({PH})", (nome,)).fetchone()
        telefone = cliente["telefone"] if cliente else "N/A"
        _exec(conn,
            f"INSERT INTO sorteados (nome, telefone, premio, sorteado_em) VALUES ({PH},{PH},{PH},{PH})",
            (nome, telefone, premio, datetime.now().strftime("%d/%m/%Y %H:%M"))
        )
    return jsonify({"ok": True})


@app.route("/api/sorteados")
def api_sorteados():
    with get_db() as conn:
        rows = _exec(conn, "SELECT * FROM sorteados ORDER BY sorteado_em ASC").fetchall()
    return jsonify([dict(r) for r in rows])

# ─── Roleta ───────────────────────────────────────────────────────────────────

@app.route("/painel/<token>")
def roleta(token):
    if token != ROLETA_TOKEN:
        return "Página não encontrada", 404
    return render_template("roleta.html")


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    print(f"[DB] Modo: {'PostgreSQL' if USE_POSTGRES else 'SQLite (local)'}")
    app.run(debug=not USE_POSTGRES, port=5000)
