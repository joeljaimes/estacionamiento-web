streamlit
pandas
requests
reportlab
openpyxl
libsql-experimental
Usa el código con precaución.

Archivo 2: app.py

1. En tu repositorio, haz clic en Add file -> Create new file.
2. En el nombre del archivo escribe exactamente: app.py
3. Copia y pega todo el código siguiente (ya viene adaptado para conectarse automáticamente a Turso en la nube y también seguir funcionando si algún día lo abres en Windows):
python
import streamlit as st
import sqlite3
import pandas as pd
import requests
import base64
import io
import os
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

try:
    import libsql_experimental as libsql
except ImportError:
    libsql = None

# ==============================================================================
# CONFIGURACION DE PAGINA (ESTETICA CORPORATIVA)
# ==============================================================================
st.set_page_config(
    page_title="Gestion de Estacionamiento ERP",
    page_icon="▪",
    layout="wide",
    initial_sidebar_state="expanded"
)

DB_PATH = "estacionamiento.db"

BANCOS_VENEZUELA = [
    "0102 - BANCO DE VENEZUELA",
    "0104 - BANCO VENEZOLANO DE CREDITO",
    "0105 - BANCO MERCANTIL",
    "0108 - BANCO PROVINCIAL",
    "0114 - BANCO DEL CARIBE (BANCARIBE)",
    "0115 - BANCO EXTERIOR",
    "0128 - BANCO CARONI",
    "0134 - BANESCO BANCO UNIVERSAL",
    "0137 - BANCO SOFITASA",
    "0138 - BANCO PLAZA",
    "0146 - BANGENTE",
    "0151 - BANCO FONDO COMUN (BFC)",
    "0156 - 100% BANCO",
    "0157 - DELSUR BANCO UNIVERSAL",
    "0163 - BANCO DEL TESORO",
    "0166 - BANCO AGRICOLA DE VENEZUELA",
    "0168 - BANCRECER",
    "0169 - MI BANCO",
    "0171 - BANCO ACTIVO",
    "0172 - BANCAMIGA BANCO MICROFINANCIERO",
    "0173 - BANCO INTERNACIONAL DE DESARROLLO",
    "0174 - BANPLUS",
    "0175 - BANCO BICENTENARIO DEL PUEBLO",
    "0177 - BANCO DE LA FUERZA ARMADA NACIONAL BOLIVARIANA (BANFANB)",
    "0191 - BANCO NACIONAL DE CREDITO (BNC)"
]

# ==============================================================================
# CONEXION HIBRIDA (TURSO EN LA NUBE O SQLITE LOCAL)
# ==============================================================================
class DictCursorWrapper:
    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, params=()):
        if params:
            self._cursor.execute(sql, tuple(params))
        else:
            self._cursor.execute(sql)
        return self

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        if isinstance(row, sqlite3.Row) or isinstance(row, dict):
            return row
        cols = [d[0] for d in self._cursor.description]
        return dict(zip(cols, row))

    def fetchall(self):
        rows = self._cursor.fetchall()
        if not rows:
            return []
        if isinstance(rows[0], sqlite3.Row) or isinstance(rows[0], dict):
            return rows
        cols = [d[0] for d in self._cursor.description]
        return [dict(zip(cols, r)) for r in rows]

class CloudDBWrapper:
    def __init__(self, raw_conn, is_turso=False):
        self._conn = raw_conn
        self._is_turso = is_turso

    def cursor(self):
        return DictCursorWrapper(self._conn.cursor())

    def execute(self, sql, params=()):
        cur = self.cursor()
        return cur.execute(sql, params)

    def commit(self):
        self._conn.commit()
        if self._is_turso and hasattr(self._conn, "sync"):
            try:
                self._conn.sync()
            except Exception:
                pass

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass

def get_conn():
    turso_url = ""
    turso_token = ""
    try:
        turso_url = st.secrets.get("TURSO_URL", "")
        turso_token = st.secrets.get("TURSO_TOKEN", "")
    except Exception:
        turso_url = os.environ.get("TURSO_URL", "")
        turso_token = os.environ.get("TURSO_TOKEN", "")

    if turso_url and turso_token and libsql is not None:
        raw = libsql.connect("local_replica.db", sync_url=turso_url, auth_token=turso_token)
        try:
            raw.sync()
        except Exception:
            pass
        return CloudDBWrapper(raw, is_turso=True)

    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return CloudDBWrapper(conn, is_turso=False)

def query_to_df(sql, params=()):
    conn = get_conn()
    cur = conn.execute(sql, params)
    rows = cur.fetchall()
    conn.close()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([dict(r) for r in rows])

# ==============================================================================
# BASE DE DATOS Y MIGRACION AUTOMATICA
# ==============================================================================
@st.cache_resource
def init_db():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS configuracion (
            id INTEGER PRIMARY KEY,
            nombre_empresa TEXT DEFAULT 'Administradora Estacionamiento C.A.',
            rif TEXT DEFAULT 'J-00000000-0',
            direccion TEXT DEFAULT 'Caracas, Venezuela',
            telefono TEXT DEFAULT '0212-0000000',
            color_primario TEXT DEFAULT '#1E3A8A',
            color_secundario TEXT DEFAULT '#2563EB',
            logo_base64 TEXT DEFAULT '',
            admin_pass TEXT DEFAULT 'admin123',
            banco_receptor TEXT DEFAULT '0102 - BANCO DE VENEZUELA',
            cuenta_receptora TEXT DEFAULT '0102-0000-00-0000000000',
            pago_movil_tel TEXT DEFAULT '0414-0000000',
            pago_movil_ci TEXT DEFAULT 'J-00000000-0',
            resend_api_key TEXT DEFAULT '',
            resend_remitente TEXT DEFAULT 'onboarding@resend.dev',
            resend_reply_to TEXT DEFAULT '',
            dominio_verificado INTEGER DEFAULT 0,
            tasa_bcv REAL DEFAULT 1.0,
            fecha_tasa_bcv TEXT DEFAULT ''
        )
    """)

    cur.execute("PRAGMA table_info(configuracion)")
    cols_cfg = [row["name"] for row in cur.fetchall()]
    nuevas_cols_cfg = {
        "nombre_empresa": "TEXT DEFAULT 'Administradora Estacionamiento C.A.'",
        "rif": "TEXT DEFAULT 'J-00000000-0'",
        "direccion": "TEXT DEFAULT 'Caracas, Venezuela'",
        "telefono": "TEXT DEFAULT '0212-0000000'",
        "color_primario": "TEXT DEFAULT '#1E3A8A'",
        "color_secundario": "TEXT DEFAULT '#2563EB'",
        "logo_base64": "TEXT DEFAULT ''",
        "admin_pass": "TEXT DEFAULT 'admin123'",
        "banco_receptor": "TEXT DEFAULT '0102 - BANCO DE VENEZUELA'",
        "cuenta_receptora": "TEXT DEFAULT '0102-0000-00-0000000000'",
        "pago_movil_tel": "TEXT DEFAULT '0414-0000000'",
        "pago_movil_ci": "TEXT DEFAULT 'J-00000000-0'",
        "resend_api_key": "TEXT DEFAULT ''",
        "resend_remitente": "TEXT DEFAULT 'onboarding@resend.dev'",
        "resend_reply_to": "TEXT DEFAULT ''",
        "dominio_verificado": "INTEGER DEFAULT 0",
        "tasa_bcv": "REAL DEFAULT 1.0",
        "fecha_tasa_bcv": "TEXT DEFAULT ''"
    }
    for col, col_def in nuevas_cols_cfg.items():
        if col not in cols_cfg:
            cur.execute(f"ALTER TABLE configuracion ADD COLUMN {col} {col_def}")

    row_cfg = cur.execute("SELECT id FROM configuracion LIMIT 1").fetchone()
    if row_cfg is None:
        cur.execute("INSERT INTO configuracion (id) VALUES (1)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS historial_tasas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,
            tasa REAL NOT NULL,
            fuente TEXT DEFAULT 'BCV'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            puesto TEXT UNIQUE NOT NULL,
            nombre TEXT NOT NULL,
            cedula TEXT DEFAULT '',
            telefono TEXT DEFAULT '',
            email TEXT DEFAULT '',
            banco TEXT DEFAULT '',
            cuenta TEXT DEFAULT '',
            clave TEXT DEFAULT '1234',
            deuda_inicial REAL DEFAULT 0.0,
            deuda_inicial_usd REAL DEFAULT 0.0,
            saldo REAL DEFAULT 0.0,
            saldo_usd REAL DEFAULT 0.0,
            activo INTEGER DEFAULT 1
        )
    """)

    cur.execute("PRAGMA table_info(usuarios)")
    cols_usr = [row["name"] for row in cur.fetchall()]
    nuevas_cols_usr = {
        "cedula": "TEXT DEFAULT ''",
        "telefono": "TEXT DEFAULT ''",
        "email": "TEXT DEFAULT ''",
        "banco": "TEXT DEFAULT ''",
        "cuenta": "TEXT DEFAULT ''",
        "clave": "TEXT DEFAULT '1234'",
        "deuda_inicial": "REAL DEFAULT 0.0",
        "deuda_inicial_usd": "REAL DEFAULT 0.0",
        "saldo": "REAL DEFAULT 0.0",
        "saldo_usd": "REAL DEFAULT 0.0",
        "activo": "INTEGER DEFAULT 1"
    }
    for col, col_def in nuevas_cols_usr.items():
        if col not in cols_usr:
            cur.execute(f"ALTER TABLE usuarios ADD COLUMN {col} {col_def}")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS mensualidades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER,
            puesto TEXT,
            periodo TEXT NOT NULL,
            monto REAL NOT NULL,
            monto_usd REAL DEFAULT 0.0,
            tasa_aplicada REAL DEFAULT 1.0,
            descripcion TEXT DEFAULT 'Cuota Mensual Estacionamiento',
            fecha_emision TEXT,
            pagado INTEGER DEFAULT 0
        )
    """)

    cur.execute("PRAGMA table_info(mensualidades)")
    cols_men = [row["name"] for row in cur.fetchall()]
    nuevas_cols_men = {
        "usuario_id": "INTEGER",
        "puesto": "TEXT DEFAULT ''",
        "monto_usd": "REAL DEFAULT 0.0",
        "tasa_aplicada": "REAL DEFAULT 1.0",
        "descripcion": "TEXT DEFAULT 'Cuota Mensual Estacionamiento'",
        "fecha_emision": "TEXT DEFAULT ''",
        "pagado": "INTEGER DEFAULT 0"
    }
    for col, col_def in nuevas_cols_men.items():
        if col not in cols_men:
            cur.execute(f"ALTER TABLE mensualidades ADD COLUMN {col} {col_def}")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS pagos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER,
