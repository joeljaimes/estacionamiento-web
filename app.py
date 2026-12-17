import streamlit as st
import libsql_experimental as libsql
import pandas as pd
import requests, base64, io
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

st.set_page_config(page_title="Gestion de Estacionamiento ERP", page_icon="▪", layout="wide", initial_sidebar_state="expanded")

BANCOS_VENEZUELA = [
    "0102 - BANCO DE VENEZUELA", "0104 - BANCO VENEZOLANO DE CREDITO", "0105 - BANCO MERCANTIL",
    "0108 - BANCO PROVINCIAL", "0114 - BANCO DEL CARIBE (BANCARIBE)", "0115 - BANCO EXTERIOR",
    "0128 - BANCO CARONI", "0134 - BANESCO BANCO UNIVERSAL", "0137 - BANCO SOFITASA",
    "0138 - BANCO PLAZA", "0146 - BANGENTE", "0151 - BANCO FONDO COMUN (BFC)",
    "0156 - 100% BANCO", "0157 - DELSUR BANCO UNIVERSAL", "0163 - BANCO DEL TESORO",
    "0166 - BANCO AGRICOLA DE VENEZUELA", "0168 - BANCRECER", "0169 - MI BANCO",
    "0171 - BANCO ACTIVO", "0172 - BANCAMIGA BANCO MICROFINANCIERO", "0173 - BANCO INTERNACIONAL DE DESARROLLO",
    "0174 - BANPLUS", "0175 - BANCO BICENTENARIO DEL PUEBLO", "0177 - BANCO DE LA FUERZA ARMADA NACIONAL BOLIVARIANA (BANFANB)",
    "0191 - BANCO NACIONAL DE CREDITO (BNC)"
]
TIPOS_VEHICULO = ["Carro", "Moto"]

class TursoRow(dict):
    def __init__(self, cols, vals):
        super().__init__(zip(cols, vals))
        self._vals = tuple(vals)
    def __getitem__(self, k):
        return self._vals[k] if isinstance(k, int) else super().__getitem__(k)

class TursoCursorWrapper:
    def __init__(self, cur): self._cur = cur
    def execute(self, sql, params=()):
        self._cur.execute(sql, tuple(params)) if params else self._cur.execute(sql)
        return self
    def fetchone(self):
        r = self._cur.fetchone()
        return TursoRow([d[0] for d in self._cur.description], r) if r else None
    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows: return []
        cols = [d[0] for d in self._cur.description]
        return [TursoRow(cols, r) for r in rows]
    @property
    def description(self): return self._cur.description

class TursoConnectionWrapper:
    def __init__(self, conn): self._conn = conn
    def cursor(self): return TursoCursorWrapper(self._conn.cursor())
    def execute(self, sql, params=()): return self.cursor().execute(sql, params)
    def commit(self): self._conn.commit()
    def close(self):
        try: self._conn.close()
        except Exception: pass

def get_conn():
    return TursoConnectionWrapper(libsql.connect(database=st.secrets["TURSO_DATABASE_URL"].strip(), auth_token=st.secrets["TURSO_AUTH_TOKEN"].strip()))

def leer_df(sql, conn, params=()):
    cur = conn.execute(sql, params)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description] if cur.description else []
    return pd.DataFrame([dict(r) for r in rows], columns=cols) if rows else pd.DataFrame(columns=cols)

@st.cache_resource
def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS configuracion (
        id INTEGER PRIMARY KEY, nombre_empresa TEXT DEFAULT 'Administradora Estacionamiento C.A.',
        rif TEXT DEFAULT 'J-00000000-0', direccion TEXT DEFAULT 'Caracas, Venezuela', telefono TEXT DEFAULT '0212-0000000',
        color_primario TEXT DEFAULT '#1E3A8A', color_secundario TEXT DEFAULT '#2563EB', logo_base64 TEXT DEFAULT '',
        admin_pass TEXT DEFAULT 'admin123', banco_receptor TEXT DEFAULT '0102 - BANCO DE VENEZUELA',
        cuenta_receptora TEXT DEFAULT '0102-0000-00-0000000000', pago_movil_tel TEXT DEFAULT '0414-0000000',
        pago_movil_ci TEXT DEFAULT 'J-00000000-0', resend_api_key TEXT DEFAULT '', resend_remitente TEXT DEFAULT 'onboarding@resend.dev',
        resend_reply_to TEXT DEFAULT '', dominio_verificado INTEGER DEFAULT 0, tasa_bcv REAL DEFAULT 1.0, fecha_tasa_bcv TEXT DEFAULT '')""")
    cur.execute("""CREATE TABLE IF NOT EXISTS historial_tasas (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, tasa REAL NOT NULL, fuente TEXT DEFAULT 'BCV')""")
    cur.execute("""CREATE TABLE IF NOT EXISTS usuarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT, puesto TEXT UNIQUE NOT NULL, tipo_vehiculo TEXT DEFAULT 'Carro',
        nombre TEXT NOT NULL, cedula TEXT DEFAULT '', telefono TEXT DEFAULT '', email TEXT DEFAULT '',
        banco TEXT DEFAULT '', cuenta TEXT DEFAULT '', clave TEXT DEFAULT '1234',
        deuda_inicial REAL DEFAULT 0.0, deuda_inicial_usd REAL DEFAULT 0.0, saldo REAL DEFAULT 0.0, saldo_usd REAL DEFAULT 0.0, activo INTEGER DEFAULT 1)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS mensualidades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, usuario_id INTEGER, puesto TEXT, periodo TEXT NOT NULL,
        monto REAL NOT NULL, monto_usd REAL DEFAULT 0.0, tasa_aplicada REAL DEFAULT 1.0,
        descripcion TEXT DEFAULT 'Cuota Mensual Estacionamiento', fecha_emision TEXT, pagado INTEGER DEFAULT 0)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS pagos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, usuario_id INTEGER, puesto TEXT, fecha_pago TEXT NOT NULL, periodo TEXT NOT NULL,
        monto REAL NOT NULL, monto_usd REAL DEFAULT 0.0, tasa_aplicada REAL DEFAULT 1.0, moneda TEXT DEFAULT 'BS',
        metodo TEXT DEFAULT 'Transferencia', banco_origen TEXT DEFAULT '', referencia TEXT NOT NULL, comprobante_url TEXT DEFAULT '',
        estado TEXT DEFAULT 'Pendiente', motivo_rechazo TEXT DEFAULT '', fecha_revision TEXT DEFAULT '', numero_recibo TEXT DEFAULT '')""")

    migraciones = {
        "configuracion": {"resend_reply_to": "TEXT DEFAULT ''", "dominio_verificado": "INTEGER DEFAULT 0", "tasa_bcv": "REAL DEFAULT 1.0", "fecha_tasa_bcv": "TEXT DEFAULT ''"},
        "usuarios": {"tipo_vehiculo": "TEXT DEFAULT 'Carro'", "deuda_inicial": "REAL DEFAULT 0.0", "deuda_inicial_usd": "REAL DEFAULT 0.0", "saldo_usd": "REAL DEFAULT 0.0"},
        "mensualidades": {"monto_usd": "REAL DEFAULT 0.0", "tasa_aplicada": "REAL DEFAULT 1.0"},
        "pagos": {"monto_usd": "REAL DEFAULT 0.0", "tasa_aplicada": "REAL DEFAULT 1.0", "moneda": "TEXT DEFAULT 'BS'", "comprobante_url": "TEXT DEFAULT ''"}
    }
    for tabla, cols in migraciones.items():
        cur.execute(f"PRAGMA table_info({tabla})")
        existentes = [r["name"] for r in cur.fetchall()]
        for col, cdef in cols.items():
            if col not in existentes:
                cur.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} {cdef}")

    if not cur.execute("SELECT id FROM configuracion LIMIT 1").fetchone():
        cur.execute("INSERT INTO configuracion (id) VALUES (1)")
    cur.execute("UPDATE usuarios SET tipo_vehiculo = 'Carro' WHERE tipo_vehiculo IS NULL OR tipo_vehiculo = ''")

    for idx in [
        "CREATE INDEX IF NOT EXISTS idx_usr_puesto ON usuarios(puesto)",
        "CREATE INDEX IF NOT EXISTS idx_usr_tipo ON usuarios(tipo_vehiculo)",
        "CREATE INDEX IF NOT EXISTS idx_men_usr ON mensualidades(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_men_per ON mensualidades(periodo)",
        "CREATE INDEX IF NOT EXISTS idx_pag_usr ON pagos(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_pag_est ON pagos(estado)",
        "CREATE INDEX IF NOT EXISTS idx_pag_per ON pagos(periodo)",
        "CREATE INDEX IF NOT EXISTS idx_pag_ref ON pagos(referencia)"
    ]:
        cur.execute(idx)
    conn.commit()
    conn.close()
    return True

@st.cache_data(ttl=120)
def get_config():
    conn = get_conn()
    r = conn.execute("SELECT * FROM configuracion LIMIT 1").fetchone()
    conn.close()
    return dict(r) if r else {}

def consultar_tasa_bcv_online():
    for url in ["https://dolarapi.com", "https://pydolarve.org"]:
        try:
            resp = requests.get(url, timeout=8)
            if resp.status_code == 200:
                d = resp.json()
                if isinstance(d, dict):
                    if d.get("promedio"): return True, float(d["promedio"]), "DolarAPI (BCV)"
                    if "monitors" in d and "usd" in d["monitors"]: return True, float(d["monitors"]["usd"]["price"]), "PyDolarVE (BCV)"
        except Exception: continue
    return False, 0.0, "No se pudo conectar al servicio BCV"

def guardar_tasa_bcv(nueva_tasa, fuente="Manual"):
    conn = get_conn()
    fh = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn.execute("UPDATE configuracion SET tasa_bcv = ?, fecha_tasa_bcv = ?", (float(nueva_tasa), fh))
    conn.execute("INSERT INTO historial_tasas (fecha, tasa, fuente) VALUES (?, ?, ?)", (fh, float(nueva_tasa), fuente))
    conn.commit()
    conn.close()
    get_config.clear()

def recalcular_saldo_usuario(uid):
    conn = get_conn()
    cur = conn.cursor()
    u = cur.execute("SELECT deuda_inicial, deuda_inicial_usd FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if u:
        c = cur.execute("SELECT COALESCE(SUM(monto),0) AS tbs, COALESCE(SUM(monto_usd),0) AS tusd FROM mensualidades WHERE usuario_id = ?", (uid,)).fetchone()
        a = cur.execute("SELECT COALESCE(SUM(monto),0) AS pbs, COALESCE(SUM(monto_usd),0) AS pusd FROM pagos WHERE usuario_id = ? AND estado = 'Aprobado'", (uid,)).fetchone()
        s_bs = round(float(u["deuda_inicial"] or 0) + float(c["tbs"]) - float(a["pbs"]), 2)
        s_usd = round(float(u["deuda_inicial_usd"] or 0) + float(c["tusd"]) - float(a["pusd"]), 2)
        cur.execute("UPDATE usuarios SET saldo = ?, saldo_usd = ? WHERE id = ?", (s_bs, s_usd, uid))
        conn.commit()
    conn.close()

def generar_recibo_pdf(p, u, cfg):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    try: c.setFillColor(colors.HexColor(cfg.get("color_primario") or "#1E3A8A"))
    except Exception: c.setFillColor(colors.darkblue)
    c.rect(40, h - 110, w - 80, 70, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(55, h - 68, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)