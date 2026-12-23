import streamlit as st
try:
    import libsql_experimental as libsql
except ImportError:
    import sqlite3
    class _LocalLibsql:
        @staticmethod
        def connect(database="", auth_token=""):
            return sqlite3.connect("local_estacionamiento.db", check_same_thread=False)
    libsql = _LocalLibsql()
import pandas as pd
import requests
import base64
import hashlib
import hmac
import os
import io
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

st.set_page_config(
    page_title="Gestion de Estacionamiento ERP",
    page_icon="🅿️",
    layout="wide",
    initial_sidebar_state="expanded"
)
st.markdown("""
<style>
header[data-testid="stHeader"] { background: transparent !important; pointer-events: none !important; }
button[data-testid="stExpandSidebarButton"], button[kind="headerNoPadding"], div[data-testid="stSidebarCollapsedControl"] button {
    pointer-events: auto !important;
    visibility: visible !important;
    display: flex !important;
    background-color: #0F4C81 !important;
    color: #FFFFFF !important;
    border-radius: 6px !important;
    margin: 6px !important;
}
#MainMenu, footer,
div[data-testid="stToolbar"],
div[data-testid="stDecoration"],
div[data-testid="stStatusWidget"],
.stAppDeployButton,
.viewerBadge_container__r5tak,
.viewerBadge_link__qRIco,
div[class*="viewerBadge"],
button[title="Manage app"],
a[href*="share.streamlit.io"],
iframe[title="streamlit_app_badge"],
div[class*="manageApp"],
div[class*="ManageApp"],
button[class*="manageApp"],
button[data-testid="manage-app-button"],
div[data-testid="stBottomBlockContainer"] + div,
.stApp > div:last-child > div[style*="fixed"] {
    display: none !important;
    visibility: hidden !important;
    opacity: 0 !important;
    height: 0 !important;
    pointer-events: none !important;
}
</style>
""", unsafe_allow_html=True)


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

TIPOS_VEHICULO = ["Carro", "Moto"]
SUBTIPOS_VEHICULO = ["", "Sedan", "Camioneta", "Deportivo", "Hatchback / Compacto", "Pick-Up", "Moto Paseo / Scooter", "Moto Deportiva / Alta Cilindrada"]
CATEGORIAS_GASTO = ["Vigilancia y Seguridad","Limpieza y Mantenimiento","Servicios Publicos (Luz/Agua/Internet)","Reparaciones e Infraestructura","Administracion y Papeleria","Impuestos y Comisiones Bancarias","Otros Egresos"]
METODOS_PAGO = ["Transferencia", "Pago Movil", "Efectivo USD", "Efectivo Bs.", "Zelle"]
def formatear_puesto_vehiculo(puesto_raw, tipo_vehiculo):
    p = str(puesto_raw or "").strip().upper()
    if str(tipo_vehiculo).strip().capitalize() == "Moto":
        digits = "".join(ch for ch in p if ch.isdigit())
        if digits:
            num = int(digits)
            if 1 <= num <= 50:
                return f"M-{num:02d}"
        return p if p.startswith("M-") else f"M-{p}"
    return p

def fmt_fecha(val):
    if not val: return ""
    s = str(val).strip()
    if s.endswith(".0"): s = s[:-2]
    if len(s) == 8 and s.isdigit():
        try:
            dt = datetime.strptime(s, "%d%m%Y")
            return dt.strftime("%d/%m/%Y")
        except Exception:
            try:
                dt = datetime.strptime(s, "%Y%m%d")
                return dt.strftime("%d/%m/%Y")
            except Exception: pass
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            dt = datetime.strptime(s[:16] if ":" in s else s[:10], fmt)
            return dt.strftime("%d/%m/%Y %H:%M") if ":" in fmt else dt.strftime("%d/%m/%Y")
        except Exception: continue
    return s
def fmt_periodo(val):
    if not val: return ""
    s = str(val).strip()
    return f"{s[5:7]}/{s[0:4]}" if len(s) == 7 and s[4] == "-" else s
def parse_periodo_mm_aaaa(per):
    try:
        m, y = map(int, fmt_periodo(per).split("/"))
        if 1 <= m <= 12 and 2000 <= y <= 2100: return m, y
    except Exception: pass
    return None, None


class TursoRow(dict):
    def __init__(self, columns, values):
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


class TursoCursorWrapper:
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
        cols = [d[0] for d in self._cursor.description] if self._cursor.description else []
        return TursoRow(cols, row)

    def fetchall(self):
        rows = self._cursor.fetchall()
        if not rows:
            return []
        cols = [d[0] for d in self._cursor.description] if self._cursor.description else []
        return [TursoRow(cols, r) for r in rows]

    @property
    def description(self):
        return self._cursor.description


class TursoConnectionWrapper:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return TursoCursorWrapper(self._conn.cursor())

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def commit(self):
        self._conn.commit()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass


def get_mandante_activo():
    if not st.session_state.get("dev_auth", False):
        st.session_state.mandante = "PRD"
        return "PRD"
    return st.session_state.get("mandante", "PRD")

@st.cache_resource
def _raw_turso_conn(mandante="PRD"):
    try:
        if mandante == "DEV" and "TURSO_DEV_URL" in st.secrets and "TURSO_DEV_TOKEN" in st.secrets:
            url = st.secrets["TURSO_DEV_URL"].strip()
            token = st.secrets["TURSO_DEV_TOKEN"].strip()
        else:
            url = st.secrets["TURSO_DATABASE_URL"].strip()
            token = st.secrets["TURSO_AUTH_TOKEN"].strip()
    except Exception:
        url, token = "local_estacionamiento.db", "" 
    return libsql.connect(database=url, auth_token=token)

class NoCloseConn(TursoConnectionWrapper):
    def close(self):
        pass

def get_conn():
    m = get_mandante_activo()
    try:
        c = _raw_turso_conn(m)
        c.execute("SELECT 1")
        return NoCloseConn(c)
    except Exception:
        _raw_turso_conn.clear()
        return NoCloseConn(_raw_turso_conn(m))


def leer_df(sql, conn, params=()):
    cur = conn.execute(sql, params)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description] if cur.description else []
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame([dict(r) for r in rows], columns=cols)


def hash_clave(clave_plana):
    s = str(clave_plana or "").strip()
    if s.startswith("pbkdf2$"):
        return s
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", s.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return f"pbkdf2${salt}${dk}"

def verificar_clave(clave_ingresada, clave_guardada):
    ing = str(clave_ingresada or "").strip()
    grd = str(clave_guardada or "").strip()
    if not grd:
        return False
    if grd.startswith("pbkdf2$"):
        try:
            _, salt, dk_orig = grd.split("$", 2)
            dk_test = hashlib.pbkdf2_hmac("sha256", ing.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
            return hmac.compare_digest(dk_orig, dk_test)
        except Exception:
            return False
    return hmac.compare_digest(ing, grd)


def _secreto_licencia():
    try:
        s = str(st.secrets.get("DEV_MASTER_PASS", "")).strip()
        if s:
            return s
    except Exception:
        pass
    return "LICENCIA_MAESTRA_ERP_2026"

def generar_token_licencia(fecha_vence_iso, rif_empresa=""):
    f_clean = str(fecha_vence_iso or "").strip()[:10]
    r_clean = str(rif_empresa or "").strip().upper()
    raw = f"{f_clean}|{r_clean}"
    firma = hmac.new(_secreto_licencia().encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()[:12].upper()
    return f"{f_clean}:{firma}"

def validar_token_licencia(token_ingresado, rif_empresa=""):
    try:
        tok = str(token_ingresado or "").strip().upper()
        if ":" not in tok:
            return False, "", "Formato de codigo invalido."
        f_part, firma_part = tok.split(":", 1)
        dt_v = datetime.strptime(f_part, "%Y-%m-%d").date()
        esperado = generar_token_licencia(f_part, rif_empresa)
        if hmac.compare_digest(tok, esperado):
            return True, dt_v.strftime("%Y-%m-%d"), "Codigo valido."
        return False, "", "El codigo de activacion no corresponde a esta empresa o fue alterado."
    except Exception:
        return False, "", "Fecha o codigo de licencia invalido."

def evaluar_estado_licencia(cfg_dict):
    f_str = str(cfg_dict.get("licencia_vence") or "").strip()
    if not f_str:
        try:
            f_str = str(st.secrets.get("LICENCIA_VENCE", "")).strip()
        except Exception:
            f_str = ""
    if not f_str:
        return {"estado": "Activa", "dias_atraso": 0, "vence": "Sin limite"}
    try:
        dt_vence = datetime.strptime(f_str[:10], "%Y-%m-%d").date()
    except Exception:
        return {"estado": "Activa", "dias_atraso": 0, "vence": f_str}

    hoy = datetime.now().date()
    if hoy <= dt_vence:
        return {"estado": "Activa", "dias_atraso": 0, "vence": dt_vence.strftime("%d/%m/%Y")}
    dias_mora = (hoy - dt_vence).days
    if dias_mora <= 60:
        return {"estado": "Gracia", "dias_atraso": dias_mora, "vence": dt_vence.strftime("%d/%m/%Y")}
    return {"estado": "Suspendida", "dias_atraso": dias_mora, "vence": dt_vence.strftime("%d/%m/%Y")}

@st.cache_resource
def init_db(mandante='PRD'):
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
            tipo_vehiculo TEXT DEFAULT 'Carro',
            subtipo_vehiculo TEXT DEFAULT '',
            marca_vehiculo TEXT DEFAULT '',
            modelo_vehiculo TEXT DEFAULT '',
            placa_vehiculo TEXT DEFAULT '',
            nombre TEXT NOT NULL,
            edificio TEXT DEFAULT '',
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
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pagos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER,
            puesto TEXT,
            fecha_pago TEXT NOT NULL,
            periodo TEXT NOT NULL,
            monto REAL NOT NULL,
            monto_usd REAL DEFAULT 0.0,
            tasa_aplicada REAL DEFAULT 1.0,
            moneda TEXT DEFAULT 'BS',
            metodo TEXT DEFAULT 'Transferencia',
            banco_origen TEXT DEFAULT '',
            referencia TEXT NOT NULL,
            comprobante_url TEXT DEFAULT '',
            estado TEXT DEFAULT 'Pendiente',
            motivo_rechazo TEXT DEFAULT '',
            fecha_revision TEXT DEFAULT '',
            numero_recibo TEXT DEFAULT ''
        )
    """)

    cur.execute("""CREATE TABLE IF NOT EXISTS empleados (id INTEGER PRIMARY KEY AUTOINCREMENT, cedula TEXT UNIQUE NOT NULL, nombre TEXT NOT NULL, cargo TEXT DEFAULT 'Vigilante', fecha_ingreso TEXT NOT NULL, banco TEXT DEFAULT '', cuenta TEXT DEFAULT '', sueldo_base_usd REAL DEFAULT 0.0, bono_usd REAL DEFAULT 0.0, cestaticket_usd REAL DEFAULT 40.0, activo INTEGER DEFAULT 1)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS recibos_nomina (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, periodo TEXT NOT NULL, fecha_emision TEXT NOT NULL, tasa_bcv REAL DEFAULT 1.0, sueldo_bs REAL DEFAULT 0.0, bono_bs REAL DEFAULT 0.0, cestaticket_bs REAL DEFAULT 0.0, deducciones_bs REAL DEFAULT 0.0, neto_bs REAL DEFAULT 0.0, neto_usd REAL DEFAULT 0.0, tipo_pago TEXT DEFAULT 'Nomina Regular')""")
    cur.execute("""CREATE TABLE IF NOT EXISTS gastos (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, periodo TEXT NOT NULL, categoria TEXT DEFAULT 'Otros Egresos', descripcion TEXT NOT NULL, proveedor TEXT DEFAULT '', metodo_pago TEXT DEFAULT 'Transferencia', banco_origen TEXT DEFAULT '', referencia TEXT DEFAULT '', moneda TEXT DEFAULT 'BS', monto REAL NOT NULL, monto_usd REAL DEFAULT 0.0, tasa_aplicada REAL DEFAULT 1.0)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS vacaciones_liquidadas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, anio_servicio INTEGER, dias_disfrute INTEGER, dias_bono INTEGER, fecha_inicio TEXT, fecha_regreso TEXT, fecha_emision TEXT, tasa_bcv REAL DEFAULT 1.0, monto_vac_bs REAL DEFAULT 0.0, monto_bono_bs REAL DEFAULT 0.0, total_bs REAL DEFAULT 0.0, total_usd REAL DEFAULT 0.0)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS feriados_rrhh (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT UNIQUE NOT NULL, descripcion TEXT DEFAULT 'Feriado Nacional')""")
    cur.execute("""CREATE TABLE IF NOT EXISTS prestaciones_liquidadas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, fecha_ingreso TEXT, fecha_egreso TEXT, motivo_egreso TEXT DEFAULT 'Renuncia / Terminacion', antiguedad_txt TEXT, dias_garantia INTEGER DEFAULT 0, monto_garantia_bs REAL DEFAULT 0.0, monto_retroactivo_bs REAL DEFAULT 0.0, metodo_aplicado TEXT, total_bs REAL DEFAULT 0.0, total_usd REAL DEFAULT 0.0, tasa_bcv REAL DEFAULT 1.0)""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS movimientos_bancarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,
            periodo TEXT NOT NULL,
            banco TEXT DEFAULT '',
            tipo TEXT DEFAULT 'Credito',
            referencia TEXT DEFAULT '',
            descripcion TEXT DEFAULT '',
            monto_bs REAL DEFAULT 0.0,
            monto_usd REAL DEFAULT 0.0,
            tasa_aplicada REAL DEFAULT 1.0,
            conciliado INTEGER DEFAULT 0,
            pago_id INTEGER DEFAULT NULL,
            gasto_id INTEGER DEFAULT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_mb_per ON movimientos_bancarios(periodo)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_mb_ref ON movimientos_bancarios(referencia)")
    migraciones = {
        "configuracion": {
            "resend_reply_to": "TEXT DEFAULT ''",
            "dominio_verificado": "INTEGER DEFAULT 0",
            "tasa_bcv": "REAL DEFAULT 1.0",
            "fecha_tasa_bcv": "TEXT DEFAULT ''",
            "tarifa_carro_usd": "REAL DEFAULT 10.0",
            "tarifa_moto_usd": "REAL DEFAULT 5.0",
            "licencia_vence": "TEXT DEFAULT ''"
        },
        "usuarios": {
            "tipo_vehiculo": "TEXT DEFAULT 'Carro'",
            "edificio": "TEXT DEFAULT ''",
            "subtipo_vehiculo": "TEXT DEFAULT ''",
            "marca_vehiculo": "TEXT DEFAULT ''",
            "modelo_vehiculo": "TEXT DEFAULT ''",
            "placa_vehiculo": "TEXT DEFAULT ''",
            "deuda_inicial": "REAL DEFAULT 0.0",
            "deuda_inicial_usd": "REAL DEFAULT 0.0",
            "saldo_usd": "REAL DEFAULT 0.0"
        },
        "mensualidades": {
            "monto_usd": "REAL DEFAULT 0.0",
            "tasa_aplicada": "REAL DEFAULT 1.0"
        },
        "pagos": {
            "monto_usd": "REAL DEFAULT 0.0",
            "tasa_aplicada": "REAL DEFAULT 1.0",
            "moneda": "TEXT DEFAULT 'BS'",
            "comprobante_url": "TEXT DEFAULT ''"
        }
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
    for _tp in ("mensualidades", "pagos", "gastos"):
        for _fp in cur.execute(f"SELECT id, periodo FROM {_tp} WHERE periodo LIKE '____-__'").fetchall():
            cur.execute(f"UPDATE {_tp} SET periodo = ? WHERE id = ?", (fmt_periodo(_fp["periodo"]), _fp["id"]))
    cfg_p = cur.execute("SELECT id, admin_pass FROM configuracion LIMIT 1").fetchone()
    if cfg_p and cfg_p["admin_pass"] and not str(cfg_p["admin_pass"]).startswith("pbkdf2$"):
        cur.execute("UPDATE configuracion SET admin_pass = ? WHERE id = ?", (hash_clave(cfg_p["admin_pass"]), cfg_p["id"]))
    for u_p in cur.execute("SELECT id, clave FROM usuarios").fetchall():
        cl_u_raw = str(u_p["clave"] or "1234")
        if not cl_u_raw.startswith("pbkdf2$"):
            cur.execute("UPDATE usuarios SET clave = ? WHERE id = ?", (hash_clave(cl_u_raw), u_p["id"]))

    for idx in [
        "CREATE INDEX IF NOT EXISTS idx_usr_puesto ON usuarios(puesto)",
        "CREATE INDEX IF NOT EXISTS idx_usr_cedula ON usuarios(cedula)",
        "CREATE INDEX IF NOT EXISTS idx_usr_tipo ON usuarios(tipo_vehiculo)",
        "CREATE INDEX IF NOT EXISTS idx_men_usr ON mensualidades(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_men_per ON mensualidades(periodo)",
        "CREATE INDEX IF NOT EXISTS idx_pag_usr ON pagos(usuario_id)",
        "CREATE INDEX IF NOT EXISTS idx_pag_est ON pagos(estado)",
        "CREATE INDEX IF NOT EXISTS idx_pag_per ON pagos(periodo)",
        "CREATE INDEX IF NOT EXISTS idx_pag_ref ON pagos(referencia)"
    ]:
        cur.execute(idx)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_gas_per ON gastos(periodo)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_gas_cat ON gastos(categoria)")
    cur.execute("""
        DELETE FROM gastos
        WHERE id NOT IN (
            SELECT MIN(id)
            FROM gastos
            GROUP BY fecha, periodo, categoria, descripcion, proveedor, metodo_pago, referencia, monto
        )
    """)
    conn.commit()
    conn.close()
    return True

@st.cache_data(ttl=60, show_spinner=False)
def cached_query(sql, params=(), _mandante=None):
    conn = get_conn()
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()
    return rows

def limpiar_caches():
    cached_query.clear()
    get_config.clear()


@st.cache_data(ttl=120)
def get_config(_mandante=None):
    conn = get_conn()
    r = conn.execute("SELECT * FROM configuracion LIMIT 1").fetchone()
    conn.close()
    return dict(r) if r else {}


def consultar_tasa_bcv_online():
    urls = [
        "https://ve.dolarapi.com/v1/dolares/oficial",
        "https://pydolarve.org/api/v1/dollar?page=bcv"
    ]
    for url in urls:
        try:
            resp = requests.get(url, timeout=8)
            if resp.status_code == 200:
                d = resp.json()
                if isinstance(d, dict):
                    if d.get("promedio"):
                        return True, float(d["promedio"]), "DolarAPI (BCV)"
                    if "monitors" in d and "usd" in d["monitors"]:
                        return True, float(d["monitors"]["usd"]["price"]), "PyDolarVE (BCV)"
        except Exception:
            continue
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
    rc = cur.execute("SELECT tasa_bcv FROM configuracion LIMIT 1").fetchone()
    tasa = float(rc["tasa_bcv"] or 1.0) if rc else 1.0
    u = cur.execute("SELECT deuda_inicial, deuda_inicial_usd FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if u:
        c = cur.execute("SELECT COALESCE(SUM(monto),0) AS tbs, COALESCE(SUM(monto_usd),0) AS tusd FROM mensualidades WHERE usuario_id = ?", (uid,)).fetchone()
        a = cur.execute("SELECT COALESCE(SUM(monto),0) AS pbs, COALESCE(SUM(monto_usd),0) AS pusd FROM pagos WHERE usuario_id = ? AND estado = 'Aprobado'", (uid,)).fetchone()
        s_usd = round(float(u["deuda_inicial_usd"] or 0) + float(c["tusd"]) - float(a["pusd"]), 2)
        if abs(s_usd) <= 0.02:
            s_usd = 0.0
            s_bs = 0.0
        else:
            s_bs = round(s_usd * tasa, 2)
        cur.execute("UPDATE usuarios SET saldo = ?, saldo_usd = ? WHERE id = ?", (s_bs, s_usd, uid))
        conn.commit()
    conn.close()


def generar_cobranza_admin_pdf(df_ver, tot_puestos, tot_carros, tot_motos, tot_ini_usd, tot_bs, tot_usd, cfg):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    tasa_bcv = float(cfg.get("tasa_bcv") or 1.0)
    tasa_rel = round(tot_bs / tot_usd, 2) if tot_usd > 0 else tasa_bcv
    try:
        c.setFillColor(colors.HexColor(cfg.get("color_primario") or "#1E3A8A"))
    except Exception:
        c.setFillColor(colors.darkblue)
    c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)
    c.drawString(55, h - 81, f"RIF: {cfg.get('rif', '')} | {cfg.get('direccion', '')}")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 55, h - 68, "ESTADO DE CUENTA GENERAL Y MOROSIDAD")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 55, h - 84, f"Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    c.setFillColor(colors.black)
    y = h - 126
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(50, y, f"Puestos: {tot_puestos} ({tot_carros} Carros / {tot_motos} Motos)")
    c.drawRightString(w - 50, y, f"Por Cobrar: Bs. {tot_bs:,.2f}  |  $ {tot_usd:,.2f} USD")
    y -= 14
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y, f"Tasa BCV Vigente: Bs. {tasa_bcv:,.2f} / USD")
    c.drawRightString(w - 50, y, f"Relacion Total Bs./USD: Bs. {tasa_rel:,.2f} / USD")
    c.setFillColor(colors.black)
    c.line(50, y - 6, w - 50, y - 6)
    y -= 20
    def _cab(py):
        c.setFont("Helvetica-Bold", 8)
        c.drawString(50, py, "Puesto")
        c.drawString(90, py, "Vehic.")
        c.drawString(128, py, "Usuario")
        c.drawString(245, py, "Cedula")
        c.drawString(305, py, "Telefono")
        c.drawRightString(415, py, "Deuda Ini $")
        c.drawRightString(495, py, "Saldo Bs.")
        c.drawRightString(w - 50, py, "Saldo USD")
        c.line(50, py - 4, w - 50, py - 4)
        return py - 15
    y = _cab(y)
    c.setFont("Helvetica", 8)
    for _, r in df_ver.iterrows():
        if y < 65:
            c.showPage()
            y = _cab(h - 50)
            c.setFont("Helvetica", 8)
        c.drawString(50, y, str(r.get("Puesto", ""))[:8])
        c.drawString(90, y, str(r.get("Vehiculo", ""))[:8])
        c.drawString(128, y, str(r.get("Usuario", ""))[:20])
        c.drawString(245, y, str(r.get("Cedula", ""))[:12])
        c.drawString(305, y, str(r.get("Telefono", ""))[:14])
        c.drawRightString(415, y, f"$ {float(r.get('Deuda Ini USD', 0)):,.2f}")
        c.drawRightString(495, y, f"{float(r.get('Saldo Bs.', 0)):,.2f}")
        c.drawRightString(w - 50, y, f"$ {float(r.get('Saldo USD', 0)):,.2f}")
        y -= 13
    if y < 120:
        c.showPage()
        y = h - 55
    c.line(50, y + 4, w - 50, y + 4)
    y -= 10
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(50, y, f"TOTAL GENERAL ({tot_puestos} puestos)")
    c.drawRightString(415, y, f"$ {tot_ini_usd:,.2f}")
    c.drawRightString(495, y, f"{tot_bs:,.2f}")
    c.drawRightString(w - 50, y, f"$ {tot_usd:,.2f}")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        fch_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        sello_raw = f"COB|{fch_em}|{tot_puestos}|{tot_bs:.2f}|{tot_usd:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = f"REPORTE OFICIAL COBRANZA\nEMPRESA: {cfg.get('nombre_empresa', '')}\nFECHA: {fch_em}\nPUESTOS: {tot_puestos} ({tot_carros}C/{tot_motos}M)\nTOTAL BS: {tot_bs:,.2f} | USD: {tot_usd:,.2f}\nTASA BCV: {tasa_bcv:,.2f} | SELLO: {sello_hash}"
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(78, 78, transform=[78.0 / qw, 0, 0, 78.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 130, y - 92)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 102, f"Sello Digital: {sello_hash}")
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, y - 35, f"Emitido el {fch_em} | Tasa BCV: Bs. {tasa_bcv:,.2f}")
        c.setFont("Helvetica", 7.5)
        c.drawString(50, y - 48, "Escanee el codigo QR para verificar la autenticidad y totales de este reporte.")
    except Exception:
        c.setFont("Helvetica-Oblique", 8)
        c.setFillColor(colors.dimgray)
        c.drawString(50, 35, f"Emitido el {datetime.now().strftime('%d/%m/%Y %H:%M')} | Tasa BCV: Bs. {tasa_bcv:,.2f}")
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()

def generar_relacion_deudas_pdf(df_deudas, tot_puestos, tot_carros, tot_motos, tot_bs, tot_usd, cfg):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    tasa_bcv = float(cfg.get("tasa_bcv") or 1.0)
    tasa_rel = round(tot_bs / tot_usd, 2) if tot_usd > 0 else tasa_bcv
    try:
        c.setFillColor(colors.HexColor(cfg.get("color_primario") or "#1E3A8A"))
    except Exception:
        c.setFillColor(colors.darkblue)
    c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)
    c.drawString(55, h - 81, f"RIF: {cfg.get('rif', '')} | {cfg.get('direccion', '')}")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 55, h - 68, "RELACION GENERAL DE DEUDAS")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 55, h - 84, f"Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    c.setFillColor(colors.black)
    y = h - 126
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(50, y, f"Puestos: {tot_puestos} ({tot_carros} Carros / {tot_motos} Motos)")
    c.drawRightString(w - 50, y, f"Deuda Total: Bs. {tot_bs:,.2f}  |  $ {tot_usd:,.2f} USD")
    y -= 14
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y, f"Tasa BCV Vigente: Bs. {tasa_bcv:,.2f} / USD")
    c.drawRightString(w - 50, y, f"Relacion Total Bs./USD: Bs. {tasa_rel:,.2f} / USD")
    c.setFillColor(colors.black)
    c.line(50, y - 6, w - 50, y - 6)
    y -= 20
    def _cab_u(py):
        c.setFont("Helvetica-Bold", 8)
        c.drawString(50, py, "Puesto")
        c.drawString(92, py, "Vehic.")
        c.drawString(132, py, "Usuario")
        c.drawRightString(295, py, "Meses")
        c.drawRightString(362, py, "Deuda Ini $")
        c.drawRightString(425, py, "Tasa Bs.")
        c.drawRightString(502, py, "Saldo Bs.")
        c.drawRightString(w - 50, py, "Saldo USD")
        c.line(50, py - 4, w - 50, py - 4)
        return py - 15
    y = _cab_u(y)
    c.setFont("Helvetica", 8)
    for _, r in df_deudas.iterrows():
        if y < 65:
            c.showPage()
            y = _cab_u(h - 50)
            c.setFont("Helvetica", 8)
        c.drawString(50, y, str(r.get("Puesto", ""))[:8])
        c.drawString(92, y, str(r.get("Vehiculo", ""))[:8])
        c.drawString(132, y, str(r.get("Usuario", ""))[:22])
        c.drawRightString(295, y, str(r.get("Meses Vencidos", 0)))
        c.drawRightString(362, y, f"$ {float(r.get('Deuda Inicial (USD)', 0)):,.2f}")
        c.drawRightString(425, y, f"{float(r.get('Tasa BCV (Bs.)', tasa_bcv)):,.2f}")
        c.drawRightString(502, y, f"{float(r.get('Saldo Pendiente (Bs.)', 0)):,.2f}")
        c.drawRightString(w - 50, y, f"$ {float(r.get('Saldo Pendiente (USD)', 0)):,.2f}")
        y -= 13
    if y < 120:
        c.showPage()
        y = h - 55
    c.line(50, y + 4, w - 50, y + 4)
    y -= 10
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(50, y, f"TOTAL GENERAL ({tot_puestos} puestos)")
    c.drawRightString(502, y, f"{tot_bs:,.2f}")
    c.drawRightString(w - 50, y, f"$ {tot_usd:,.2f}")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        fch_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        sello_raw = f"DEU|{fch_em}|{tot_puestos}|{tot_bs:.2f}|{tot_usd:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = f"RELACION GENERAL DE DEUDAS\nEMPRESA: {cfg.get('nombre_empresa', '')}\nFECHA: {fch_em}\nPUESTOS: {tot_puestos} ({tot_carros}C/{tot_motos}M)\nTOTAL BS: {tot_bs:,.2f} | USD: {tot_usd:,.2f}\nTASA BCV: {tasa_bcv:,.2f} | SELLO: {sello_hash}"
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(78, 78, transform=[78.0 / qw, 0, 0, 78.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 130, y - 92)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 102, f"Sello Digital: {sello_hash}")
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, y - 35, f"Emitido el {fch_em} | Tasa BCV: Bs. {tasa_bcv:,.2f} | Relacion Total Bs./USD: Bs. {tasa_rel:,.2f}")
        c.setFont("Helvetica", 7.5)
        c.drawString(50, y - 48, "Escanee el codigo QR para verificar la autenticidad y totales de este reporte.")
    except Exception:
        c.setFont("Helvetica-Oblique", 8)
        c.setFillColor(colors.dimgray)
        c.drawString(50, 35, f"Emitido el {datetime.now().strftime('%d/%m/%Y %H:%M')} | Tasa BCV: Bs. {tasa_bcv:,.2f}")
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()

def generar_calcomanias_qr_pdf(lista_usuarios, logo_b64=""):
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.graphics import renderPDF
    from reportlab.lib.utils import ImageReader
    from PIL import Image, ImageChops

    logo_reader = None
    logo_draw_w, logo_draw_h = 0.0, 0.0
    if logo_b64:
        try:
            raw_img = Image.open(io.BytesIO(base64.b64decode(logo_b64))).convert("RGBA")
            fondo = Image.new("RGBA", raw_img.size, (255, 255, 255, 255))
            comp = Image.alpha_composite(fondo, raw_img).convert("RGB")
            # Recorta automaticamente solo la parte superior (el escudo) dejando fuera el texto inferior
            w_img, h_img = comp.size
            escudo_crop = comp.crop((0, 0, w_img, int(h_img * 0.65)))
            bg = Image.new("RGB", escudo_crop.size, (255, 255, 255))
            diff = ImageChops.difference(escudo_crop, bg)
            bbox = diff.getbbox()
            if bbox:
                escudo_crop = escudo_crop.crop(bbox)
            img_buf = io.BytesIO()
            escudo_crop.save(img_buf, format="PNG")
            img_buf.seek(0)
            logo_reader = ImageReader(img_buf)
            logo_draw_h = 34.0
            logo_draw_w = logo_draw_h * (escudo_crop.width / float(max(escudo_crop.height, 1)))
            if logo_draw_w > 55.0:
                logo_draw_w = 55.0
                logo_draw_h = logo_draw_w * (escudo_crop.height / float(max(escudo_crop.width, 1)))
        except Exception:
            logo_reader = None

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter

    cols, rows = 2, 3
    card_w, card_h = 230, 212
    margin_x = (w - (cols * card_w + 36)) / 2.0
    margin_y = 44

    for idx, u in enumerate(lista_usuarios):
        pos_en_pag = idx % (cols * rows)
        if idx > 0 and pos_en_pag == 0:
            c.showPage()

        col_i = pos_en_pag % cols
        row_i = pos_en_pag // cols

        x = margin_x + col_i * (card_w + 36)
        y = h - margin_y - (row_i + 1) * card_h - row_i * 15

        puesto_fmt = str(u.get("puesto") or "").strip().upper()
        if puesto_fmt.isdigit():
            puesto_fmt = puesto_fmt.zfill(3)
        placa = str(u.get("placa_vehiculo") or "SIN PLACA").strip().upper()
        nombre = str(u.get("nombre") or "").strip().upper()

        c.setStrokeColor(colors.gray)
        c.setDash(3, 3)
        c.rect(x, y, card_w, card_h, fill=0, stroke=1)
        c.setDash()

        if logo_reader:
            c.drawImage(
                logo_reader,
                x + (card_w - logo_draw_w) / 2.0,
                y + card_h - logo_draw_h - 8,
                width=logo_draw_w,
                height=logo_draw_h,
                preserveAspectRatio=True,
                mask="auto"
            )
            y_texto = y + card_h - logo_draw_h - 27
            qr_size = 132.0
        else:
            y_texto = y + card_h - 28
            qr_size = 152.0

        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 16 if logo_reader else 18)
        c.drawCentredString(x + card_w / 2.0, y_texto, f"PUESTO {puesto_fmt}")

        qr_contenido = (
            f"PUESTO: {puesto_fmt}\n"
            f"PLACA: {placa}\n"
            f"USUARIO: {nombre}"
        )
        qr_w = qr.QrCodeWidget(qr_contenido)
        b = qr_w.getBounds()
        qw, qh = b[2] - b[0], b[3] - b[1]
        d = Drawing(qr_size, qr_size, transform=[qr_size / qw, 0, 0, qr_size / qh, 0, 0])
        d.add(qr_w)
        renderPDF.draw(d, c, x + (card_w - qr_size) / 2.0, y + 10)

    c.save()
    buf.seek(0)
    return buf.getvalue()

def generar_estado_resultado_pdf(etiqueta_per, t_ing_bs, t_ing_usd, t_egr_bs, t_egr_usd, ing_df, egr_df, cfg, s_ini_bs=None, s_ini_usd=None):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    try:
        c.setFillColor(colors.HexColor(cfg.get("color_primario") or "#1E3A8A"))
    except Exception:
        c.setFillColor(colors.darkblue)
    c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)
    c.drawString(55, h - 81, f"RIF: {cfg.get('rif', '')} | {cfg.get('direccion', '')}")
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 55, h - 68, "RELACION CONTABLE INGRESOS Y EGRESOS")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 55, h - 84, etiqueta_per)
    c.setFillColor(colors.black)
    y = h - 135
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "1. RESUMEN CONTABLE CONSOLIDADO")
    c.line(50, y - 4, w - 50, y - 4)
    y -= 24
    res_bs, res_usd = round(t_ing_bs - t_egr_bs, 2), round(t_ing_usd - t_egr_usd, 2)
    filas = []
    if s_ini_bs is not None and s_ini_usd is not None:
        filas.append(("SALDO ANTERIOR (MES PREVIO)", f"Bs. {float(s_ini_bs):,.2f}", f"$ {float(s_ini_usd):,.2f}"))
    filas.extend([
        ("(+) TOTAL INGRESOS DEL PERIODO", f"Bs. {t_ing_bs:,.2f}", f"$ {t_ing_usd:,.2f}"),
        ("(-) TOTAL EGRESOS DEL PERIODO", f"Bs. -{t_egr_bs:,.2f}", f"$ -{t_egr_usd:,.2f}"),
        ("(=) RESULTADO NETO DEL PERIODO", f"Bs. {res_bs:,.2f}", f"$ {res_usd:,.2f}")
    ])
    if s_ini_bs is not None and s_ini_usd is not None:
        s_fin_bs = round(float(s_ini_bs) + res_bs, 2)
        s_fin_usd = round(float(s_ini_usd) + res_usd, 2)
        filas.append(("(=) SALDO FINAL ACUMULADO", f"Bs. {s_fin_bs:,.2f}", f"$ {s_fin_usd:,.2f}"))
    for idx_f, (lbl, vbs, vusd) in enumerate(filas):
        es_dest = ("RESULTADO NETO" in lbl or "SALDO FINAL" in lbl or "SALDO ANTERIOR" in lbl)
        c.setFont("Helvetica-Bold" if es_dest else "Helvetica", 10)
        c.drawString(55, y, lbl)
        c.drawRightString(w - 165, y, vbs)
        c.drawRightString(w - 55, y, vusd)
        y -= 20
    y -= 14
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "2. DETALLE DE INGRESOS COBRADOS")
    c.line(50, y - 4, w - 50, y - 4)
    y -= 18
    c.setFont("Helvetica-Bold", 8)
    c.drawString(50, y, "Fecha")
    c.drawString(105, y, "Puesto / Usuario")
    c.drawString(265, y, "Metodo / Ref.")
    c.drawRightString(w - 115, y, "Monto Bs.")
    c.drawRightString(w - 50, y, "Monto USD")
    y -= 14
    c.setFont("Helvetica", 8)
    if ing_df is not None and not ing_df.empty:
        for _, r in ing_df.iterrows():
            if y < 65:
                c.showPage()
                y = h - 55
                c.setFont("Helvetica", 8)
            c.drawString(50, y, fmt_fecha(r.get("fecha_pago", ""))[:10])
            c.drawString(105, y, f"{r.get('puesto', '')} - {str(r.get('propietario', ''))}"[:30])
            c.drawString(265, y, f"{r.get('metodo', '')} ({r.get('referencia', '')})"[:24])
            c.drawRightString(w - 115, y, f"{float(r.get('monto', 0)):,.2f}")
            c.drawRightString(w - 50, y, f"$ {float(r.get('monto_usd', 0)):,.2f}")
            y -= 13
    else:
        c.drawString(55, y, "Sin ingresos aprobados en este periodo.")
        y -= 14
    y -= 14
    if y < 95:
        c.showPage()
        y = h - 55
    c.setFont("Helvetica-Bold", 11)
    c.line(50, y + 6, w - 50, y + 6)
    y -= 6
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(50, y, f"TOTAL INGRESOS ({len(ing_df)} movs)")
    c.drawRightString(495, y, f"{float(t_ing_bs):,.2f}")
    c.drawRightString(w - 50, y, f"$ {float(t_ing_usd):,.2f}")
    y -= 26

    c.drawString(50, y, "3. DETALLE DE EGRESOS / GASTOS PAGADOS")
    c.line(50, y - 4, w - 50, y - 4)
    y -= 18
    c.setFont("Helvetica-Bold", 8)
    c.drawString(50, y, "Fecha")
    c.drawString(105, y, "Categoria")
    c.drawString(235, y, "Descripcion / Pago")
    c.drawRightString(w - 115, y, "Monto Bs.")
    c.drawRightString(w - 50, y, "Monto USD")
    y -= 14
    c.setFont("Helvetica", 8)
    if egr_df is not None and not egr_df.empty:
        for _, r in egr_df.iterrows():
            if y < 65:
                c.showPage()
                y = h - 55
                c.setFont("Helvetica", 8)
            c.drawString(50, y, fmt_fecha(r.get("fecha", ""))[:10])
            c.drawString(105, y, str(r.get("categoria", ""))[:22])
            c.drawString(235, y, f"{str(r.get('descripcion', ''))[:24]} ({r.get('metodo_pago', '')})")
            c.drawRightString(w - 115, y, f"{float(r.get('monto', 0)):,.2f}")
            c.drawRightString(w - 50, y, f"$ {float(r.get('monto_usd', 0)):,.2f}")
            y -= 13
    else:
        c.drawString(55, y, "Sin egresos registrados en este periodo.")
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.dimgray)
    c.drawString(50, 38, f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')} | Tasa BCV: Bs. {float(cfg.get('tasa_bcv') or 1.0):,.2f}")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        fch_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        _q_ib = round(float(t_ing_bs or 0), 2)
        _q_iu = round(float(t_ing_usd or 0), 2)
        if _q_ib == 0.0 and ing_df is not None and not ing_df.empty:
            for _c in ("Monto Bs.", "monto", "monto_bs"):
                if _c in ing_df.columns:
                    _q_ib = round(float(pd.to_numeric(ing_df[_c], errors="coerce").fillna(0).sum()), 2)
                    break
        if _q_iu == 0.0 and ing_df is not None and not ing_df.empty:
            for _c in ("Monto USD", "monto_usd", "usd"):
                if _c in ing_df.columns:
                    _q_iu = round(float(pd.to_numeric(ing_df[_c], errors="coerce").fillna(0).sum()), 2)
                    break
        _q_eb = round(float(_sum_eb), 2)
        _q_eu = round(float(_sum_eu), 2)
        _q_nb = round(_q_ib - _q_eb, 2)
        _q_nu = round(_q_iu - _q_eu, 2)
        sello_raw = f"ER|{fch_em}|{_q_iu:.2f}|{_q_eu:.2f}|{_q_nu:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = (
            f"RELACION CONTABLE INGRESOS Y EGRESOS\n"
            f"EMPRESA: {cfg.get('nombre_empresa', '')}\n"
            f"PERIODO: {etiqueta_per}\n"
            f"FECHA: {fch_em}\n"
            f"INGRESOS: Bs. {_q_ib:,.2f} | $ {_q_iu:,.2f}\n"
            f"EGRESOS: Bs. {_q_eb:,.2f} | $ {_q_eu:,.2f}\n"
            f"RESULTADO NETO: Bs. {_q_nb:,.2f} | $ {_q_nu:,.2f}\n"
            f"SELLO: {sello_hash}"
        )
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(78, 78, transform=[78.0 / qw, 0, 0, 78.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 130, y - 78)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 88, f"Sello Digital: {sello_hash}")
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, y - 28, f"Emitido el {fch_em} | Sello criptografico de verificacion contable.")
        c.setFont("Helvetica", 7.5)
        c.drawString(50, y - 41, "Escanee el codigo QR para verificar la autenticidad y totales de este reporte.")
    except Exception:
        pass
    if y < 110:
        c.showPage()
        y = h - 55
        fch_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        t_ing_bs = float(ing_df["Monto (Bs.)"].sum()) if ing_df is not None and not ing_df.empty and "Monto (Bs.)" in ing_df.columns else 0.0
        t_ing_usd = float(ing_df["Monto (USD)"].sum()) if ing_df is not None and not ing_df.empty and "Monto (USD)" in ing_df.columns else 0.0
        t_egr_bs = float(egr_df["Monto (Bs.)"].sum()) if egr_df is not None and not egr_df.empty and "Monto (Bs.)" in egr_df.columns else 0.0
        t_egr_usd = float(egr_df["Monto (USD)"].sum()) if egr_df is not None and not egr_df.empty and "Monto (USD)" in egr_df.columns else 0.0
        neto_bs = t_ing_bs - t_egr_bs
        neto_usd = t_ing_usd - t_egr_usd
        sello_raw = f"ER|{fch_em}|{t_ing_usd:.2f}|{t_egr_usd:.2f}|{neto_usd:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = (
            f"ESTADO DE RESULTADO\n"
            f"EMPRESA: {cfg.get('nombre_empresa', '')}\n"
            f"FECHA: {fch_em}\n"
            f"INGRESOS: Bs.{t_ing_bs:,.2f} (${t_ing_usd:,.2f})\n"
            f"EGRESOS: Bs.{t_egr_bs:,.2f} (${t_egr_usd:,.2f})\n"
            f"NETO: Bs.{neto_bs:,.2f} (${neto_usd:,.2f})\n"
            f"SELLO: {sello_hash}"
        )
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(76, 76, transform=[76.0 / qw, 0, 0, 76.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 128, y - 88)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.setFont("Helvetica-Oblique", 7.5)
        c.drawString(50, y - 42, f"Emitido el {fch_em} | Sello criptografico de verificacion contable.")
    c.line(50, y + 6, w - 50, y + 6)
    y -= 6
    _sum_eb = 0.0
    _sum_eu = 0.0
    if egr_df is not None and not egr_df.empty:
        for _cb in ("Monto Bs.", "monto", "monto_bs"):
            if _cb in egr_df.columns:
                _sum_eb = round(float(pd.to_numeric(egr_df[_cb], errors="coerce").fillna(0).sum()), 2)
                break
        for _cu in ("Monto USD", "monto_usd", "usd"):
            if _cu in egr_df.columns:
                _sum_eu = round(float(pd.to_numeric(egr_df[_cu], errors="coerce").fillna(0).sum()), 2)
                break
    if _sum_eb == 0.0 and t_egr_bs:
        _sum_eb = round(abs(_sum_eb), 2)
    if _sum_eu == 0.0 and t_egr_usd:
        _sum_eu = round(abs(_sum_eu), 2)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(50, y, f"TOTAL EGRESOS ({len(egr_df)} movs)")
    c.drawRightString(495, y, f"{_sum_eb:,.2f}")
    c.drawRightString(w - 50, y, f"$ {_sum_eu:,.2f}")
    y -= 20

    if y < 110:
        c.showPage()
        y = h - 55

    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        fch_em = datetime.now().strftime("%d/%m/%Y %H:%M")
        _q_ib = round(float(t_ing_bs or 0), 2)
        _q_iu = round(float(t_ing_usd or 0), 2)
        if _q_ib == 0.0 and ing_df is not None and not ing_df.empty:
            for _c in ("Monto Bs.", "monto", "monto_bs"):
                if _c in ing_df.columns:
                    _q_ib = round(float(pd.to_numeric(ing_df[_c], errors="coerce").fillna(0).sum()), 2)
                    break
        if _q_iu == 0.0 and ing_df is not None and not ing_df.empty:
            for _c in ("Monto USD", "monto_usd", "usd"):
                if _c in ing_df.columns:
                    _q_iu = round(float(pd.to_numeric(ing_df[_c], errors="coerce").fillna(0).sum()), 2)
                    break
        _q_eb = round(float(_sum_eb), 2)
        _q_eu = round(float(_sum_eu), 2)
        _q_nb = round(_q_ib - _q_eb, 2)
        _q_nu = round(_q_iu - _q_eu, 2)
        sello_raw = f"ER|{fch_em}|{_q_iu:.2f}|{_q_eu:.2f}|{_q_nu:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = (
            f"RELACION CONTABLE INGRESOS Y EGRESOS\n"
            f"EMPRESA: {cfg.get('nombre_empresa', '')}\n"
            f"PERIODO: {etiqueta_per}\n"
            f"FECHA: {fch_em}\n"
            f"INGRESOS: Bs. {_q_ib:,.2f} | $ {_q_iu:,.2f}\n"
            f"EGRESOS: Bs. {_q_eb:,.2f} | $ {_q_eu:,.2f}\n"
            f"RESULTADO NETO: Bs. {_q_nb:,.2f} | $ {_q_nu:,.2f}\n"
            f"SELLO: {sello_hash}"
        )
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(78, 78, transform=[78.0 / qw, 0, 0, 78.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 130, y - 78)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 88, f"Sello Digital: {sello_hash}")
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(50, y - 28, f"Emitido el {fch_em} | Sello criptografico de verificacion contable.")
        c.setFont("Helvetica", 7.5)
        c.drawString(50, y - 41, "Escanee el codigo QR para verificar la autenticidad y totales de este reporte.")
    except Exception:
        pass

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()

def render_estado_resultado_ui(cfg, key_pref="usr"):
    st.markdown("#### Relacion Contable de Ingresos y Egresos")
    df_ing = pd.DataFrame(cached_query(_mandante=get_mandante_activo(), sql="SELECT p.fecha_pago, p.periodo, p.puesto, COALESCE(u.nombre,'') AS propietario, p.metodo, p.referencia, p.numero_recibo, p.monto, p.monto_usd FROM pagos p LEFT JOIN usuarios u ON p.usuario_id=u.id WHERE p.estado='Aprobado' ORDER BY p.id DESC"))
    df_egr = pd.DataFrame(cached_query(_mandante=get_mandante_activo(), sql="SELECT fecha, periodo, categoria, descripcion, proveedor, metodo_pago, referencia, monto, monto_usd FROM gastos ORDER BY id DESC"))
    for df_tmp in (df_ing, df_egr):
        if not df_tmp.empty:
            df_tmp["periodo_norm"] = df_tmp["periodo"].apply(fmt_periodo)
            parsed = df_tmp["periodo_norm"].apply(parse_periodo_mm_aaaa)
            df_tmp["mes"] = [x[0] for x in parsed]
            df_tmp["anio"] = [x[1] for x in parsed]
    anios = sorted(list({datetime.now().year} | {int(a) for a in (df_ing["anio"].dropna().tolist() if not df_ing.empty else []) + (df_egr["anio"].dropna().tolist() if not df_egr.empty else [])}), reverse=True)
    fc1, fc2, fc3 = st.columns(3)
    vista = fc1.selectbox("Periodo Contable", ["Mensual", "Trimestral", "Anual"], key=f"er_v_{key_pref}")
    anio_s = fc2.selectbox("Año", anios, key=f"er_a_{key_pref}")
    if vista == "Mensual":
        mes_s = fc3.selectbox("Mes", list(range(1, 13)), index=datetime.now().month - 1, format_func=lambda m: f"{m:02d}/{anio_s}", key=f"er_m_{key_pref}")
        meses_f, etiqueta_per = [mes_s], f"Mensual - {mes_s:02d}/{anio_s}"
    elif vista == "Trimestral":
        trims = {"T1 (Ene-Mar)": list(range(1, 4)), "T2 (Abr-Jun)": list(range(4, 7)), "T3 (Jul-Sep)": list(range(7, 10)), "T4 (Oct-Dic)": list(range(10, 13))}
        t_sel = fc3.selectbox("Trimestre", list(trims.keys()), key=f"er_t_{key_pref}")
        meses_f, etiqueta_per = trims[t_sel], f"Trimestral - {t_sel} {anio_s}"
    else:
        meses_f, etiqueta_per = list(range(1, 13)), f"Anual - {anio_s}"
    ing_f = df_ing[(df_ing["anio"] == anio_s) & (df_ing["mes"].isin(meses_f))].copy() if not df_ing.empty else pd.DataFrame()
    egr_f = df_egr[(df_egr["anio"] == anio_s) & (df_egr["mes"].isin(meses_f))].copy() if not df_egr.empty else pd.DataFrame()
    t_ing_bs = round(float(ing_f["monto"].sum()), 2) if not ing_f.empty else 0.0
    t_ing_usd = round(float(ing_f["monto_usd"].sum()), 2) if not ing_f.empty else 0.0
    t_egr_bs = round(float(egr_f["monto"].sum()), 2) if not egr_f.empty else 0.0
    t_egr_usd = round(float(egr_f["monto_usd"].sum()), 2) if not egr_f.empty else 0.0
    res_bs, res_usd = round(t_ing_bs - t_egr_bs, 2), round(t_ing_usd - t_egr_usd, 2)
    s_ini_bs, s_ini_usd = None, None
    if vista == "Mensual":
        ym_sel = int(anio_s) * 100 + int(mes_s)
        ing_prev = df_ing[df_ing["anio"].notna() & df_ing["mes"].notna() & ((df_ing["anio"] * 100 + df_ing["mes"]) < ym_sel)] if not df_ing.empty else pd.DataFrame()
        egr_prev = df_egr[df_egr["anio"].notna() & df_egr["mes"].notna() & ((df_egr["anio"] * 100 + df_egr["mes"]) < ym_sel)] if not df_egr.empty else pd.DataFrame()
        prev_i_bs = float(ing_prev["monto"].sum()) if not ing_prev.empty else 0.0
        prev_i_usd = float(ing_prev["monto_usd"].sum()) if not ing_prev.empty else 0.0
        prev_e_bs = float(egr_prev["monto"].sum()) if not egr_prev.empty else 0.0
        prev_e_usd = float(egr_prev["monto_usd"].sum()) if not egr_prev.empty else 0.0
        s_ini_bs = round(prev_i_bs - prev_e_bs, 2)
        s_ini_usd = round(prev_i_usd - prev_e_usd, 2)
        s_fin_bs = round(s_ini_bs + res_bs, 2)
        s_fin_usd = round(s_ini_usd + res_usd, 2)
        r0, r1, r2, r3, r4 = st.columns(5)
        r0.metric("Saldo Mes Anterior", f"$ {s_ini_usd:,.2f}", f"Bs. {s_ini_bs:,.2f}")
        r1.metric("Ingresos del Mes", f"$ {t_ing_usd:,.2f}", f"Bs. {t_ing_bs:,.2f}")
        r2.metric("Egresos del Mes", f"$ {t_egr_usd:,.2f}", f"Bs. {t_egr_bs:,.2f}")
        r3.metric("Resultado del Mes", f"$ {res_usd:,.2f}", f"Bs. {res_bs:,.2f}")
        r4.metric("Saldo Final Acumulado", f"$ {s_fin_usd:,.2f}", f"Bs. {s_fin_bs:,.2f}")
        filas_er = [
            {"Partida": "SALDO ANTERIOR (MES PREVIO)", "Movs": len(ing_prev) + len(egr_prev), "Total Bs.": s_ini_bs, "Total USD": s_ini_usd},
            {"Partida": "(+) INGRESOS DEL PERIODO", "Movs": len(ing_f), "Total Bs.": t_ing_bs, "Total USD": t_ing_usd},
            {"Partida": "(-) EGRESOS DEL PERIODO", "Movs": len(egr_f), "Total Bs.": -t_egr_bs, "Total USD": -t_egr_usd},
            {"Partida": "(=) RESULTADO NETO DEL MES", "Movs": len(ing_f) + len(egr_f), "Total Bs.": res_bs, "Total USD": res_usd},
            {"Partida": "(=) SALDO FINAL ACUMULADO", "Movs": len(ing_prev) + len(egr_prev) + len(ing_f) + len(egr_f), "Total Bs.": s_fin_bs, "Total USD": s_fin_usd}
        ]
    else:
        r1, r2, r3 = st.columns(3)
        r1.metric("Total Ingresos", f"$ {t_ing_usd:,.2f}", f"Bs. {t_ing_bs:,.2f}")
        r2.metric("Total Egresos", f"$ {t_egr_usd:,.2f}", f"Bs. {t_egr_bs:,.2f}")
        r3.metric("Resultado Neto", f"$ {res_usd:,.2f}", f"Bs. {res_bs:,.2f}")
        filas_er = [
            {"Partida": "(+) INGRESOS DEL PERIODO", "Movs": len(ing_f), "Total Bs.": t_ing_bs, "Total USD": t_ing_usd},
            {"Partida": "(-) EGRESOS DEL PERIODO", "Movs": len(egr_f), "Total Bs.": -t_egr_bs, "Total USD": -t_egr_usd},
            {"Partida": "(=) RESULTADO NETO", "Movs": len(ing_f) + len(egr_f), "Total Bs.": res_bs, "Total USD": res_usd}
        ]
    df_er = pd.DataFrame(filas_er)
    st.dataframe(df_er.style.apply(lambda r: ["font-weight: bold; background-color: #f0f4f8" if any(k in str(v).upper() for k in ("SALDO ANTERIOR", "INGRESOS DEL PERIODO", "EGRESOS DEL PERIODO", "RESULTADO NETO", "SALDO FINAL", "TOTAL")) else "" for v in r], axis=1).format({col: "{:,.2f}" for col in df_er.select_dtypes(include="number").columns if "Mov" not in col}), use_container_width=True, hide_index=True)
    st.subheader(f"Detalle de Ingresos — Total: Bs. {t_ing_bs:,.2f} ($ {t_ing_usd:,.2f})")
    if not ing_f.empty:
        ing_f["fecha_fmt"] = ing_f["fecha_pago"].apply(fmt_fecha)
        df_ing_show = ing_f[["fecha_fmt", "periodo_norm", "puesto", "propietario", "metodo", "referencia", "numero_recibo", "monto", "monto_usd"]].copy()
        df_ing_show.columns = ["Fecha", "Periodo", "Puesto", "Usuario", "Metodo", "Referencia", "Recibo", "Monto Bs.", "Monto USD"]
        tot_i = pd.DataFrame([{"Fecha": "", "Periodo": "", "Puesto": "", "Usuario": "TOTAL INGRESOS", "Metodo": "", "Referencia": "", "Recibo": f"{len(ing_f)} movs", "Monto Bs.": t_ing_bs, "Monto USD": t_ing_usd}])
        st.dataframe(pd.concat([df_ing_show, tot_i], ignore_index=True).style.apply(lambda r: ["font-weight: bold; background-color: #f0f4f8" if any("TOTAL" in str(v).upper() for v in r) else "" for _ in r], axis=1).format({col: "{:,.2f}" for col in ["Monto Bs.", "Monto USD"] if col in pd.concat([df_ing_show, tot_i], ignore_index=True).columns}), use_container_width=True, hide_index=True)
    else:
        df_ing_show = pd.DataFrame()
        st.info("Sin ingresos en este periodo.")
    st.subheader(f"Detalle de Egresos — Total: Bs. {t_egr_bs:,.2f} ($ {t_egr_usd:,.2f})")
    if not egr_f.empty:
        egr_f["fecha_fmt"] = egr_f["fecha"].apply(fmt_fecha)
        df_egr_show = egr_f[["fecha_fmt", "periodo_norm", "categoria", "descripcion", "proveedor", "metodo_pago", "referencia", "monto", "monto_usd"]].copy()
        df_egr_show.columns = ["Fecha", "Periodo", "Categoria", "Concepto", "Proveedor", "Forma Pago", "Referencia", "Monto Bs.", "Monto USD"]
        tot_e = pd.DataFrame([{"Fecha": "", "Periodo": "", "Categoria": "", "Concepto": "TOTAL EGRESOS", "Proveedor": "", "Forma Pago": "", "Referencia": f"{len(egr_f)} movs", "Monto Bs.": t_egr_bs, "Monto USD": t_egr_usd}])
        st.dataframe(pd.concat([df_egr_show, tot_e], ignore_index=True).style.apply(lambda r: ["font-weight: bold; background-color: #f0f4f8" if any("TOTAL" in str(v).upper() for v in r) else "" for _ in r], axis=1).format({col: "{:,.2f}" for col in ["Monto Bs.", "Monto USD"] if col in pd.concat([df_egr_show, tot_e], ignore_index=True).columns}), use_container_width=True, hide_index=True)
    else:
        df_egr_show = pd.DataFrame()
        st.info("Sin egresos en este periodo.")
    dl1, dl2 = st.columns(2)
    dl1.download_button("Descargar Relacion Contable (PDF)", generar_estado_resultado_pdf(etiqueta_per, t_ing_bs, t_ing_usd, t_egr_bs, t_egr_usd, ing_f, egr_f, cfg, s_ini_bs, s_ini_usd), f"Relacion_Contable_{anio_s}_{key_pref}.pdf", "application/pdf", key=f"dl_pdf_er_{key_pref}")
    buf_xl = io.BytesIO()
    with pd.ExcelWriter(buf_xl, engine="openpyxl") as w:
        df_er.to_excel(w, index=False, sheet_name="Resumen")
        if not df_ing_show.empty: df_ing_show.to_excel(w, index=False, sheet_name="Ingresos")
        if not df_egr_show.empty: df_egr_show.to_excel(w, index=False, sheet_name="Egresos")
    dl2.download_button("Descargar Relacion Contable (Excel)", buf_xl.getvalue(), f"Relacion_Contable_{anio_s}_{key_pref}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"dl_xl_er_{key_pref}")

def comprimir_comprobante(uploaded_file):
    if not uploaded_file:
        return ""
    try:
        from PIL import Image
        img = Image.open(uploaded_file).convert("L")
        w, h = img.size
        if w > 700:
            nh = int(h * (700 / float(w)))
            img = img.resize((700, nh))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=45, optimize=True)
        return "IMG_B64:" + base64.b64encode(buf.getvalue()).decode("utf-8")
    except Exception:
        return ""

def generar_recibo_pdf(p, u, cfg):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    try:
        c.setFillColor(colors.HexColor(cfg.get("color_primario") or "#1E3A8A"))
    except Exception:
        c.setFillColor(colors.darkblue)

    c.rect(40, h - 110, w - 80, 70, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(55, h - 68, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)
    c.drawString(55, h - 84, f"RIF: {cfg.get('rif', '')} | Tel: {cfg.get('telefono', '')}")
    c.drawString(55, h - 98, f"Direccion: {cfg.get('direccion', '')}")

    rec_num = p.get("numero_recibo") or f"REC-{p.get('id', 0):05d}"
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(w - 55, h - 72, "COMPROBANTE DE PAGO")
    c.setFont("Helvetica", 10)
    c.drawRightString(w - 55, h - 90, f"Nro: {rec_num}")

    c.setFillColor(colors.black)
    y = h - 145
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "DATOS DEL USUARIO / PUESTO")
    c.line(50, y - 4, w - 50, y - 4)
    y -= 24
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Nombre: {u.get('nombre', '')}")
    c.drawRightString(w - 50, y, f"Puesto: {u.get('puesto', '')} ({u.get('tipo_vehiculo') or 'Carro'})")
    y -= 18
    c.drawString(50, y, f"Cedula / RIF: {u.get('cedula', '')}")
    c.drawRightString(w - 50, y, f"Telefono: {u.get('telefono', '')}")
    y -= 18
    c.drawString(50, y, f"Correo: {u.get('email', '')}")

    y -= 35
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "DETALLE DE LA TRANSACCION")
    c.line(50, y - 4, w - 50, y - 4)
    y -= 24
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Periodo: {p.get('periodo', '')}")
    c.drawRightString(w - 50, y, f"Fecha Pago: {p.get('fecha_pago', '')}")
    y -= 18
    c.drawString(50, y, f"Metodo: {p.get('metodo', '')}")
    c.drawRightString(w - 50, y, f"Referencia: {p.get('referencia', '')}")
    y -= 18
    c.drawString(50, y, f"Banco Origen: {p.get('banco_origen', '')}")
    c.drawRightString(w - 50, y, f"Tasa BCV: Bs. {float(p.get('tasa_aplicada', 1.0)):,.2f}")

    y -= 32
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(50, y - 14, w - 100, 34, fill=1, stroke=1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(62, y, f"MONTO PAGADO: Bs. {float(p.get('monto', 0)):,.2f}   |   Equivalente: $ {float(p.get('monto_usd', 0)):,.2f} USD")

    y -= 35
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        sello_raw = f"{rec_num}|{u.get('puesto','')}|{p.get('referencia','')}|{float(p.get('monto_usd',0)):.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass","erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = (
            f"RECIBO OFICIAL: {rec_num}\n"
            f"EMPRESA: {cfg.get('nombre_empresa','')}\n"
            f"PUESTO: {u.get('puesto','')} - {u.get('nombre','')}\n"
            f"PERIODO: {fmt_periodo(p.get('periodo',''))}\n"
            f"REF: {p.get('referencia','')} | MONTO: Bs.{float(p.get('monto',0)):,.2f} ($ {float(p.get('monto_usd',0)):,.2f})\n"
            f"ESTADO: APROBADO | SELLO: {sello_hash}"
        )
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr_dim = qr_widget.getBounds()
        qw, qh = b_qr_dim[2] - b_qr_dim[0], b_qr_dim[3] - b_qr_dim[1]
        d_qr = Drawing(85, 85, transform=[85.0 / qw, 0, 0, 85.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 135, y - 65)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 92, y - 75, f"Sello Digital: {sello_hash}")
    except Exception:
        pass

    y -= 20
    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y, f"Constancia oficial de pago aprobada. Emitido el {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    c.setFont("Helvetica", 8)
    c.drawString(50, y - 14, "Escanee el codigo QR para verificar la autenticidad y datos de este comprobante.")
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


def calcular_beneficios_lottt(f_ing_s, s_bs, b_bs):
    hoy = datetime.now().date()
    try: f_ing = datetime.strptime(str(f_ing_s).strip()[:10], "%d/%m/%Y").date()
    except Exception: f_ing = hoy
    d_tot = max((hoy - f_ing).days, 0)
    anios, meses, dias, trim = d_tot // 365, (d_tot % 365) // 30, (d_tot % 365) % 30, d_tot // 90
    snd = (float(s_bs) + float(b_bs)) / 30.0
    dbv = min(15 + max(anios - 1, 0), 30) if anios >= 1 else 15
    sid = snd * (1.0 + (15.0 / 360.0) + (dbv / 360.0))
    dg = (trim * 15) + (max(anios - 1, 0) * 2)
    pg, pr = round(dg * sid, 2), round(((anios + (1 if meses >= 6 else 0)) * 30) * sid, 2)
    dv = min(15 + max(anios - 1, 0), 30) if anios >= 1 else 0
    mv, mbv = round(dv * snd, 2), round((dbv if anios >= 1 else 0) * snd, 2)
    return {"anios": anios, "meses": meses, "dias": dias, "dg": dg, "pg": pg, "pr": pr, "dv": dv, "dbv": dbv if anios >= 1 else 0, "mv": mv, "mbv": mbv, "tv": round(mv + mbv, 2)}

def generar_recibo_nomina_pdf(rec, cfg):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    c.setFillColor(colors.HexColor("#1E3A8A"))
    c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 55, h - 68, "RECIBO DE NOMINA")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 55, h - 84, f"Periodo: {rec.get('periodo', '')} | Nro: NOM-{rec.get('id', 0):04d}")
    c.setFillColor(colors.black)
    y = h - 135
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, f"Trabajador: {rec.get('nombre', '')} | CI: {rec.get('cedula', '')} | Cargo: {rec.get('cargo', '')}")
    y -= 25
    c.setFont("Helvetica", 9.5)
    for lbl, val in [("Sueldo Base", rec.get("sueldo_bs", 0)), ("Bonificacion", rec.get("bono_bs", 0)), ("Cestaticket (No Salarial)", rec.get("cestaticket_bs", 0)), ("(-) Deducciones IVSS/FAOV/RPE", -float(rec.get("deducciones_bs", 0)))]:
        if float(val) != 0:
            c.drawString(50, y, lbl)
            c.drawRightString(w - 50, y, f"Bs. {float(val):,.2f}")
            y -= 16
    y -= 12
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, f"NETO A PAGAR: Bs. {float(rec.get('neto_bs', 0)):,.2f} ($ {float(rec.get('neto_usd', 0)):,.2f} USD)")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        sello_raw = f"NOM-{rec.get('id', 0):04d}|{rec.get('cedula', '')}|{rec.get('periodo', '')}|{float(rec.get('neto_usd', 0)):.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass", "erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = (
            f"RECIBO DE NOMINA: NOM-{rec.get('id', 0):04d}\n"
            f"EMPRESA: {cfg.get('nombre_empresa', '')}\n"
            f"TRABAJADOR: {rec.get('nombre', '')} ({rec.get('cedula', '')})\n"
            f"PERIODO: {rec.get('periodo', '')} | {rec.get('tipo_pago', '')}\n"
            f"NETO: Bs.{float(rec.get('neto_bs', 0)):,.2f} ($ {float(rec.get('neto_usd', 0)):,.2f})\n"
            f"SELLO: {sello_hash}"
        )
        qr_widget = qr.QrCodeWidget(qr_texto)
        b_qr = qr_widget.getBounds()
        qw, qh = b_qr[2] - b_qr[0], b_qr[3] - b_qr[1]
        d_qr = Drawing(82, 82, transform=[82.0 / qw, 0, 0, 82.0 / qh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, w - 132, y - 95)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 105, f"Sello Digital: {sello_hash}")
    except Exception:
        pass
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y - 45, f"Emitido el {datetime.now().strftime('%d/%m/%Y %H:%M')} | Escanee el QR para verificar.")
    c.showPage(); c.save(); buf.seek(0)
    return buf.getvalue()

def obtener_feriados_set():
    conn = get_conn()
    conn.execute("""CREATE TABLE IF NOT EXISTS feriados_rrhh (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT UNIQUE NOT NULL, descripcion TEXT DEFAULT 'Feriado Nacional')""")
    if conn.execute("SELECT COUNT(*) FROM feriados_rrhh").fetchone()[0] == 0:
        a = datetime.now().year
        fijos = [("01/01","Ano Nuevo"),("19/04","Declaracion Independencia"),("01/05","Dia del Trabajador"),("24/06","Batalla de Carabobo"),("05/07","Dia de la Independencia"),("24/07","Natalicio del Libertador"),("12/10","Resistencia Indigena"),("24/12","Vispera de Navidad"),("25/12","Navidad"),("31/12","Fin de Ano")]
        for yr in (a, a + 1):
            for dm, dsc in fijos:
                conn.execute("INSERT OR IGNORE INTO feriados_rrhh (fecha, descripcion) VALUES (?, ?)", (f"{dm}/{yr}", dsc))
    conn.commit()
    res = {str(r[0]).strip() for r in conn.execute("SELECT fecha FROM feriados_rrhh").fetchall()}
    conn.close()
    return res

def calcular_fechas_vacaciones(f_ini_dt, d_hab):
    from datetime import timedelta
    fer = obtener_feriados_set()
    d_hab = max(int(d_hab or 15), 1)
    ok = lambda d: d.weekday() < 5 and d.strftime("%d/%m/%Y") not in fer
    c = f_ini_dt
    while not ok(c): c += timedelta(days=1)
    fi, cnt = c, 1
    while cnt < d_hab:
        c += timedelta(days=1)
        if ok(c): cnt += 1
    fr = c + timedelta(days=1)
    while not ok(fr): fr += timedelta(days=1)
    return fi, fr

def generar_recibo_vacaciones_pdf(emp, calc, tbcv, cfg, f_ini="", f_reg="", nro=None):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    c.setFillColor(colors.HexColor("#1E3A8A"))
    c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 55, h - 68, "LIQUIDACION DE VACACIONES (LOTTT)" if nro else "RECIBO DE VACACIONES (LOTTT)")
    c.setFont("Helvetica", 9)
    sub = f"Nro: VAC-{int(nro):04d} | " if nro else ""
    c.drawRightString(w - 55, h - 84, f"{sub}Fecha: {datetime.now().strftime('%d/%m/%Y')} | Tasa BCV: Bs. {tbcv:,.2f}")
    c.setFillColor(colors.black)
    y = h - 135
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, f"Trabajador: {emp.get('nombre','')} | CI: {emp.get('cedula','')} | Cargo: {emp.get('cargo','')}")
    y -= 18
    c.setFont("Helvetica", 9.5)
    c.drawString(50, y, f"Fecha Ingreso: {emp.get('fecha_ingreso','')} | Antiguedad: {calc['anios']} anos, {calc['meses']} meses, {calc['dias']} dias")
    if f_ini and f_reg:
        y -= 18
        c.setFont("Helvetica-Bold", 9.5)
        c.setFillColor(colors.HexColor("#0854A0"))
        c.drawString(50, y, f"Inicio de Disfrute: {f_ini}   |   Fecha de Regreso / Reintegro: {f_reg}")
        c.setFillColor(colors.black)
    y -= 28
    tot_usd = round(calc["tv"] / tbcv, 2) if tbcv > 0 else 0.0
    c.setFont("Helvetica", 9.5)
    for lbl, val in [(f"Disfrute de Vacaciones Art. 190 LOTTT ({calc['dv']} dias habiles)", calc["mv"]), (f"Bono Vacacional Art. 192 LOTTT ({calc['dbv']} dias)", calc["mbv"])]:
        c.drawString(50, y, lbl)
        c.drawRightString(w - 50, y, f"Bs. {float(val):,.2f}")
        y -= 18
    y -= 12
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, f"TOTAL VACACIONES Y BONO: Bs. {calc['tv']:,.2f} ($ {tot_usd:,.2f} USD)")
    y -= 50
    c.line(60, y, 230, y)
    c.line(w - 230, y, w - 60, y)
    c.setFont("Helvetica", 8.5)
    c.drawCentredString(145, y - 13, "Administracion")
    c.drawCentredString(w - 145, y - 13, f"Recibi Conforme: {emp.get('cedula','')}")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        sello_raw = f"VAC|{emp.get('cedula','')}|{calc['anios']}A|{f_ini}|{f_reg}|{tot_usd:.2f}"
        sello_hash = hmac.new(str(cfg.get("admin_pass","erp")).encode("utf-8"), sello_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qr_texto = f"LIQUIDACION VACACIONES LOTTT\nEMPRESA: {cfg.get('nombre_empresa','')}\nTRABAJADOR: {emp.get('nombre','')} ({emp.get('cedula','')})\nDISFRUTE: {f_ini} AL {f_reg}\nTOTAL: Bs.{calc['tv']:,.2f} ($ {tot_usd:,.2f})\nSELLO: {sello_hash}"
        qw_obj = qr.QrCodeWidget(qr_texto)
        bq = qw_obj.getBounds()
        d_qr = Drawing(82, 82, transform=[82.0/(bq[2]-bq[0]), 0, 0, 82.0/(bq[3]-bq[1]), 0, 0])
        d_qr.add(qw_obj)
        renderPDF.draw(d_qr, c, w - 132, y - 105)
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(colors.dimgray)
        c.drawCentredString(w - 91, y - 115, f"Sello Digital: {sello_hash}")
    except Exception:
        pass
    c.showPage(); c.save(); buf.seek(0)
    return buf.getvalue()

def generar_recibo_prestaciones_pdf(liq, cfg):
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=letter); w, h = letter
    c.setFillColor(colors.HexColor("#1E3A8A")); c.rect(40, h - 105, w - 80, 65, fill=1, stroke=0)
    c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 14)
    c.drawString(55, h - 65, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica-Bold", 10.5); c.drawRightString(w - 55, h - 68, "LIQUIDACION PRESTACIONES SOCIALES (ART. 142 LOTTT)")
    c.setFont("Helvetica", 9); tbcv = float(liq.get("tasa_bcv") or 1.0)
    c.drawRightString(w - 55, h - 84, f"Nro: PRES-{int(liq.get('id',0)):04d} | Fecha: {datetime.now().strftime('%d/%m/%Y')} | Tasa: Bs. {tbcv:,.2f}")
    c.setFillColor(colors.black); y = h - 135; c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, f"Trabajador: {liq.get('nombre','')} | CI: {liq.get('cedula','')} | Cargo: {liq.get('cargo','')}")
    y -= 18; c.setFont("Helvetica", 9.5)
    c.drawString(50, y, f"Ingreso: {liq.get('fecha_ingreso','')} | Egreso: {liq.get('fecha_egreso','')} | Antiguedad: {liq.get('antiguedad_txt','')}")
    y -= 18; c.drawString(50, y, f"Motivo: {liq.get('motivo_egreso','')}"); y -= 28
    for lbl, val in [(f"1. Garantia Prestaciones ({liq.get('dias_garantia',0)} dias)", liq.get("monto_garantia_bs",0)), ("2. Retroactivo Art. 142 Lit. c) (30d/ano)", liq.get("monto_retroactivo_bs",0))]:
        c.drawString(50, y, lbl); c.drawRightString(w - 50, y, f"Bs. {float(val):,.2f}"); y -= 18
    y -= 8; c.setFont("Helvetica-Bold", 9.5); c.setFillColor(colors.HexColor("#0854A0"))
    c.drawString(50, y, f"Criterio Aplicado: {liq.get('metodo_aplicado','')}"); c.setFillColor(colors.black); y -= 24
    c.setFont("Helvetica-Bold", 11); c.drawString(50, y, f"NETO PRESTACIONES A PAGAR: Bs. {float(liq.get('total_bs',0)):,.2f} ($ {float(liq.get('total_usd',0)):,.2f} USD)")
    y -= 55; c.line(60, y, 230, y); c.line(w - 230, y, w - 60, y); c.setFont("Helvetica", 8.5)
    c.drawCentredString(145, y - 13, "Administracion"); c.drawCentredString(w - 145, y - 13, f"Finiquito Conforme: {liq.get('cedula','')}")
    try:
        from reportlab.graphics.barcode import qr
        from reportlab.graphics.shapes import Drawing
        from reportlab.graphics import renderPDF
        sr = f"PRES-{int(liq.get('id',0)):04d}|{liq.get('cedula','')}|{float(liq.get('total_usd',0)):.2f}"
        sh = hmac.new(str(cfg.get("admin_pass","erp")).encode("utf-8"), sr.encode("utf-8"), hashlib.sha256).hexdigest()[:10].upper()
        qw = qr.QrCodeWidget(f"FINIQUITO LOTTT\nNRO: PRES-{int(liq.get('id',0)):04d}\nTRABAJADOR: {liq.get('nombre','')} ({liq.get('cedula','')})\nTOTAL: Bs.{float(liq.get('total_bs',0)):,.2f}\nSELLO: {sh}")
        bq = qw.getBounds(); dq = Drawing(82, 82, transform=[82.0/(bq[2]-bq[0]),0,0,82.0/(bq[3]-bq[1]),0,0]); dq.add(qw)
        renderPDF.draw(dq, c, w - 132, y - 105); c.setFont("Helvetica-Bold", 7); c.setFillColor(colors.dimgray); c.drawCentredString(w - 91, y - 115, f"Sello Digital: {sh}")
    except Exception: pass
    c.showPage(); c.save(); buf.seek(0)
    return buf.getvalue()

def _enviar_via_gmail_api(dest, asunto, html, pdf_bytes=None, pdf_nom="recibo.pdf"):
    try:
        g_user = str(st.secrets.get("GMAIL_USER", "")).strip()
        g_cid = str(st.secrets.get("GMAIL_CLIENT_ID", "")).strip()
        g_csec = str(st.secrets.get("GMAIL_CLIENT_SECRET", "")).strip()
        g_ref = str(st.secrets.get("GMAIL_REFRESH_TOKEN", "")).strip()
    except Exception:
        return None, ""

    if not (g_user and g_cid and g_csec and g_ref):
        return None, ""

    try:
        tok_url = "https://" + "oauth2.googleapis" + ".com/token"
        tok_resp = requests.post(
            tok_url,
            data={
                "client_id": g_cid,
                "client_secret": g_csec,
                "refresh_token": g_ref,
                "grant_type": "refresh_token",
            },
            timeout=15,
        )
        if tok_resp.status_code != 200:
            return False, f"Error token Gmail ({tok_resp.status_code}): {tok_resp.text}"
        access_token = tok_resp.json().get("access_token")

        msg = MIMEMultipart()
        msg["From"] = f"Administracion Estacionamiento <{g_user}>"
        msg["To"] = dest.strip()
        msg["Subject"] = asunto
        msg.attach(MIMEText(html, "html", "utf-8"))

        if pdf_bytes:
            part = MIMEBase("application", "pdf")
            part.set_payload(pdf_bytes)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{pdf_nom}"')
            msg.attach(part)

        raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        send_url = "https://" + "gmail.googleapis" + ".com/gmail/v1/users/me/messages/send"
        send_resp = requests.post(
            send_url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"raw": raw_b64},
            timeout=15,
        )
        if send_resp.status_code in (200, 201):
            return True, "Correo enviado via Gmail API."
        return False, f"Error Gmail API ({send_resp.status_code}): {send_resp.text}"
    except Exception as e:
        return False, f"Error conexion Gmail API: {e}"

def enviar_correo(dest, asunto, html, cfg, pdf_bytes=None, pdf_nom="recibo.pdf"):
    if not dest or "@" not in dest:
        return False, "Usuario sin correo valido."

    ok_g, msg_g = _enviar_via_gmail_api(dest, asunto, html, pdf_bytes, pdf_nom)
    if ok_g is True:
        return True, msg_g
    if msg_g:
        return False, msg_g

    key = (cfg.get("resend_api_key") or "").strip()
    if not key:
        return False, "Sin Gmail API ni API Key Resend configurada."

    payload = {
        "from": (cfg.get("resend_remitente") or "onboarding@resend.dev").strip(),
        "to": [dest.strip()],
        "subject": asunto,
        "html": html
    }
    rep = (cfg.get("resend_reply_to") or "").strip()
    if rep and "@" in rep:
        payload["reply_to"] = rep
    if pdf_bytes:
        payload["attachments"] = [{
            "filename": pdf_nom,
            "content": base64.b64encode(pdf_bytes).decode("utf-8")
        }]

    try:
        r_url = "https://" + "api.resend" + ".com/emails"
        r = requests.post(
            r_url,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
            timeout=15
        )
        if r.status_code in (200, 201):
            return True, "Correo enviado (Resend)."
        return False, f"Error ({r.status_code}): {r.text}"
    except Exception as e:
        return False, f"Error conexion: {e}"



def aprobar_pago(pid, cfg):
    conn = get_conn()
    cur = conn.cursor()
    p = cur.execute("SELECT * FROM pagos WHERE id = ?", (pid,)).fetchone()
    if not p:
        conn.close()
        return False, "Pago no encontrado."
    u = cur.execute("SELECT * FROM usuarios WHERE id = ?", (p["usuario_id"],)).fetchone()
    if not u:
        conn.close()
        return False, "Usuario no encontrado."

    rec = p["numero_recibo"] or f"REC-{pid:05d}"
    cur.execute(
        "UPDATE pagos SET estado='Aprobado', motivo_rechazo='', fecha_revision=?, numero_recibo=?, comprobante_url='' WHERE id=?",
        (datetime.now().strftime("%Y-%m-%d %H:%M"), rec, pid)
    )
    cur.execute(
        "UPDATE mensualidades SET pagado=1 WHERE usuario_id=? AND periodo=?",
        (u["id"], p["periodo"])
    )
    ref_dig = "".join(ch for ch in str(p["referencia"] or "") if ch.isdigit())
    if len(ref_dig) >= 4:
        mb_hit = cur.execute(
            "SELECT id FROM movimientos_bancarios WHERE tipo='Credito' AND conciliado=0 AND (referencia LIKE ? OR ? LIKE '%' || referencia || '%') ORDER BY ABS(monto_bs - ?) ASC LIMIT 1",
            (f"%{ref_dig}%", ref_dig, float(p["monto"] or 0))
        ).fetchone()
        if mb_hit:
            cur.execute("UPDATE movimientos_bancarios SET conciliado=1, pago_id=? WHERE id=?", (pid, mb_hit["id"]))
    conn.commit()
    p_d = dict(cur.execute("SELECT * FROM pagos WHERE id=?", (pid,)).fetchone())
    u_d = dict(u)
    conn.close()

    recalcular_saldo_usuario(u_d["id"])
    pdf = generar_recibo_pdf(p_d, u_d, cfg)
    html = (
        f"<p>Estimado(a) <strong>{u_d['nombre']}</strong> (Puesto <strong>{u_d['puesto']}</strong>),</p>"
        f"<p>Su pago del periodo <strong>{p_d['periodo']}</strong> por Bs. {float(p_d['monto']):,.2f} "
        f"($ {float(p_d['monto_usd']):,.2f}) fue <strong>APROBADO</strong>. Recibo: {rec}.</p>"
    )
    _, msg = enviar_correo(u_d.get("email", ""), f"Recibo Aprobado - {rec} ({p_d['periodo']})", html, cfg, pdf, f"{rec}.pdf")
    return True, f"Aprobado ({rec}). {msg}"


def rechazar_pago(pid, motivo, cfg):
    conn = get_conn()
    cur = conn.cursor()
    p = cur.execute("SELECT * FROM pagos WHERE id=?", (pid,)).fetchone()
    if not p:
        conn.close()
        return False, "Pago no encontrado."
    u = cur.execute("SELECT * FROM usuarios WHERE id=?", (p["usuario_id"],)).fetchone()
    cur.execute(
        "UPDATE pagos SET estado='Rechazado', motivo_rechazo=?, fecha_revision=?, comprobante_url='' WHERE id=?",
        (motivo, datetime.now().strftime("%Y-%m-%d %H:%M"), pid)
    )
    conn.commit()
    p_d = dict(cur.execute("SELECT * FROM pagos WHERE id=?", (pid,)).fetchone())
    u_d = dict(u) if u else {}
    conn.close()

    if u_d:
        recalcular_saldo_usuario(u_d["id"])
        html = (
            f"<p>Estimado(a) <strong>{u_d['nombre']}</strong> (Puesto <strong>{u_d['puesto']}</strong>),</p>"
            f"<p>Su reporte de pago Ref. <strong>{p_d['referencia']}</strong> fue <strong>RECHAZADO</strong>. "
            f"Motivo: {motivo}.</p>"
        )
        _, msg = enviar_correo(u_d.get("email", ""), f"Pago Rechazado - Ref. {p_d['referencia']}", html, cfg)
        return True, f"Rechazado. {msg}"
    return True, "Rechazado."


init_db(get_mandante_activo())
cfg = get_config(_mandante=get_mandante_activo())
c_prim = cfg.get("color_primario") or "#1E3A8A"
c_sec = cfg.get("color_secundario") or "#2563EB"

st.markdown(f"""
<style>
/* Estilo Corporativo SAP Fiori / ERP */
.stApp {{
    background-color: #F5F6F7;
    color: #32363A;
    font-family: "72", "Segoe UI", Arial, sans-serif;
}}
section[data-testid="stSidebar"] {{
    background-color: #FFFFFF;
    border-right: 1px solid #D9D9D9;
}}
.header-corp {{
    background: linear-gradient(90deg, #0854A0 0%, #0A6ED1 100%);
    padding: 16px 24px;
    border-radius: 4px;
    border-bottom: 3px solid #003B73;
    color: white;
    margin-bottom: 18px;
    box-shadow: 0 2px 6px rgba(0,0,0,0.08);
}}
.header-corp h1 {{
    margin: 0;
    font-size: 1.45rem;
    font-weight: 600;
    color: white;
    letter-spacing: 0.2px;
}}
.header-corp p {{
    margin: 4px 0 0 0;
    font-size: 0.88rem;
    opacity: 0.95;
}}
div[data-testid="stMetric"] {{
    background-color: #FFFFFF;
    border: 1px solid #D9D9D9;
    border-top: 3px solid #0A6ED1;
    border-radius: 4px;
    padding: 12px 16px;
    box-shadow: 0 1px 3px rgba(0,0,0,0.05);
}}
div[data-testid="stMetricLabel"] {{
    color: #515559;
    font-weight: 600;
    font-size: 0.82rem;
    text-transform: uppercase;
}}
div[data-testid="stMetricValue"] {{
    color: #0854A0;
    font-weight: 700;
}}
.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button {{
    background-color: #0A6ED1 !important;
    color: #FFFFFF !important;
    border: 1px solid #0854A0 !important;
    border-radius: 4px !important;
    font-weight: 600 !important;
}}
.stButton > button[kind="primary"]:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
    background-color: #0854A0 !important;
}}
.stButton > button:not([kind="primary"]) {{
    background-color: #FFFFFF;
    color: #0A6ED1;
    border: 1px solid #0A6ED1;
    border-radius: 4px;
}}
div[data-testid="stForm"], div[data-testid="stExpander"] {{
    background-color: #FFFFFF;
    border: 1px solid #D9D9D9;
    border-radius: 4px;
}}
/* Ocultar acciones internas de Streamlit conservando boton lateral en movil */
[data-testid="stToolbarActions"], [data-testid="stMainMenu"], [data-testid="stDecoration"], [data-testid="stStatusWidget"], 
#MainMenu, footer {{
    display: none !important;
    visibility: hidden !important;
}}
header[data-testid="stHeader"] {{
    background: transparent !important;
}}
</style>
""", unsafe_allow_html=True)

col_l, col_t = st.columns([1, 6])
with col_l:
    if cfg.get("logo_base64"):
        try:
            st.image(base64.b64decode(cfg["logo_base64"]), width=95)
        except Exception:
            pass
with col_t:
    st.markdown(f"""
    <div class="header-corp" style="{ 'background: linear-gradient(90deg, #B45309 0%, #D97706 100%); border-bottom: 3px solid #78350F;' if st.session_state.get('dev_auth') and get_mandante_activo() == 'DEV' else '' }">
        <h1>{cfg.get('nombre_empresa', 'Administradora Estacionamiento C.A.')} {'[MANDANTE: DEV]' if st.session_state.get('dev_auth') and get_mandante_activo() == 'DEV' else ''}</h1>
        <p>{f"Mandante: <strong>{get_mandante_activo()}</strong> | " if st.session_state.get('dev_auth') else ""}RIF: {cfg.get('rif', '')} | Tasa BCV: <strong>Bs. {float(cfg.get('tasa_bcv') or 1.0):,.2f} / USD</strong> ({cfg.get('fecha_tasa_bcv') or 'Sin actualizar'})</p>
    </div>
    """, unsafe_allow_html=True)

st.session_state.setdefault("rol", None)
st.session_state.setdefault("usuario_actual", None)

with st.sidebar:
    st.subheader("Acceso al Sistema")
    st.session_state.setdefault("dev_auth", False)
    if str(st.query_params.get("dev", "")).strip() == "1" and not st.session_state.dev_auth:
        dev_in = st.text_input("Credencial Tecnica", type="password", key="inp_dev_gate")
        if st.button("Validar Acceso Tecnico", use_container_width=True):
            dev_sec = str(st.secrets.get("DEV_MASTER_PASS", "")).strip()
            if dev_sec and hmac.compare_digest(dev_in.strip(), dev_sec):
                st.session_state.dev_auth = True
                st.rerun()
            else:
                st.error("Credencial invalida.")
    if st.session_state.dev_auth and "TURSO_DEV_URL" in st.secrets and "TURSO_DEV_TOKEN" in st.secrets:
        m_act = get_mandante_activo()
        nuevo_m = st.selectbox("Mandante Activo", ["PRD", "DEV"], index=0 if m_act == "PRD" else 1)
        if nuevo_m != m_act:
            st.session_state.mandante = nuevo_m
            st.session_state.rol = None
            st.session_state.usuario_actual = None
            limpiar_caches()
            st.rerun()
    if st.session_state.rol is None:
        es_ruta_admin = "gerencia" in st.query_params or str(st.query_params.get("modo", "")).strip().lower() == "gerencia"
        if not es_ruta_admin:
            st.caption("Portal de Usuarios")
            p_in = st.text_input("Numero de Puesto (Carro: 1-208 | Moto: M-01 a M-50)").strip().upper()
            cl_in = st.text_input("Clave de Acceso", type="password")
            if st.button("Ingresar", use_container_width=True, type="primary"):
                conn = get_conn()
                u_c = conn.execute("SELECT * FROM usuarios WHERE UPPER(puesto)=? AND activo=1", (p_in,)).fetchone()
                conn.close()
                u = u_c if (u_c and verificar_clave(cl_in, u_c["clave"])) else None
                if u:
                    st.session_state.rol = "usuario"
                    st.session_state.usuario_actual = u["id"]
                    st.rerun()
                else:
                    st.error("Puesto o clave incorrectos.")
        else:
            st.warning("Acceso Administrativo")
            ap_in = st.text_input("Clave Administrador", type="password")
            if st.button("Ingresar como Administrador", use_container_width=True, type="primary"):
                if verificar_clave(ap_in, cfg.get("admin_pass", "admin123")):
                    st.session_state.rol = "admin"
                    st.rerun()
                else:
                    st.error("Clave incorrecta.")
            if st.button("Volver a Portal Usuarios", use_container_width=True):
                st.query_params.clear()
                st.rerun()
    else:
        st.success(f"Sesion: {st.session_state.rol.upper()}")
        if st.button("Cerrar Sesion", use_container_width=True):
            st.session_state.rol = None
            st.session_state.usuario_actual = None
            st.session_state.dev_auth = False
            st.session_state.mandante = "PRD"
            limpiar_caches(); st.rerun()

if st.session_state.rol is None:
    _qp = st.query_params
    _es_ger = str(_qp.get("gerencia", "")).strip() == "1"
    _es_dev = str(_qp.get("dev", "")).strip() == "1"
    if not _es_ger and not _es_dev:
        with st.form("form_mov_usr"):
            st.markdown("#### Ingreso de Usuario (Puestos Fijos)")
            p_mov = st.text_input("Numero de Puesto o Cedula", placeholder="Ej: 97, 097 o M-01").strip().upper()
            k_mov = st.text_input("Clave de Acceso", type="password")
            if st.form_submit_button("Entrar a Mi Cuenta", type="primary", use_container_width=True):
                p_norm = p_mov.zfill(3) if p_mov.isdigit() else p_mov
                conn_m = get_conn()
                um = conn_m.execute(
                    "SELECT * FROM usuarios WHERE (UPPER(puesto) = ? OR UPPER(puesto) = ? OR UPPER(cedula) = ?) AND activo = 1",
                    (p_mov, p_norm, p_mov)
                ).fetchone()
                conn_m.close()
                if um and verificar_clave(k_mov, um["clave"]):
                    st.session_state.rol = "usuario"
                    st.session_state.usuario_actual = um["id"]
                    st.rerun()
                else:
                    st.error("Puesto o clave incorrecta.")
    elif _es_dev:
        with st.form("form_mov_dev_adm"):
            st.markdown("#### Acceso Tecnico Desarrollador (Soporte y Licencias)")
            dev_mov = st.text_input("Credencial Tecnica Maestra", type="password")
            if st.form_submit_button("Ingresar como Desarrollador", type="primary", use_container_width=True):
                master_ok = False
                try:
                    m_sec = str(st.secrets.get("DEV_MASTER_PASS", "")).strip()
                    master_ok = bool(m_sec) and hmac.compare_digest(dev_mov.strip(), m_sec)
                except Exception:
                    master_ok = False
                if master_ok:
                    st.session_state.dev_auth = True
                    st.session_state.rol = "admin"
                    st.rerun()
                else:
                    st.error("Credencial tecnica incorrecta.")
    elif _es_ger:
        with st.form("form_mov_adm"):
            st.markdown("#### Acceso Administrativo (Gerencia)")
            ap_mov = st.text_input("Clave de Administrador", type="password")
            if st.form_submit_button("Ingresar como Administrador", type="primary", use_container_width=True):
                if verificar_clave(ap_mov, cfg.get("admin_pass", "admin123")):
                    st.session_state.rol = "admin"
                    st.rerun()
                else:
                    st.error("Clave de administrador incorrecta.")
    c1, c2 = st.columns(2)
    c1.subheader("Datos Bancarios")
    c1.write(f"**Banco:** {cfg.get('banco_receptor', '')}")
    c1.write(f"**Cuenta:** {cfg.get('cuenta_receptora', '')}")
    c2.subheader("Pago Movil")
    c2.write(f"**Telefono:** {cfg.get('pago_movil_tel', '')}")
    c2.write(f"**RIF / CI:** {cfg.get('pago_movil_ci', '')}")

elif st.session_state.rol == "usuario":
    conn = get_conn()
    u_row = conn.execute("SELECT * FROM usuarios WHERE id=?", (st.session_state.usuario_actual,)).fetchone()
    conn.close()
    if not u_row:
        st.session_state.rol = None
        limpiar_caches(); st.rerun()
    usr = dict(u_row)

    sec_u = st.selectbox("Menu Usuario", ["Estado de Cuenta", "Reportar Pago", "Pagos y Recibos", "Relacion de Deudas (Todos los Puestos)", "Estado de Resultado", "Mis Datos"])
    if sec_u not in ("Relacion de Deudas (Todos los Puestos)", "Estado de Resultado"):
        st.subheader(f"¡Hola, {usr['nombre']}! — Puesto {usr['puesto']} ({usr.get('tipo_vehiculo') or 'Carro'})")
    if st.button("Cerrar Sesion", key="btn_cerrar_top_u"):
        st.session_state.rol = None
        st.session_state.usuario_actual = None
        st.rerun()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Deuda Inicial (Bs.)", f"Bs. {float(usr.get('deuda_inicial', 0)):,.2f}")
        c2.metric("Deuda Inicial (USD)", f"$ {float(usr.get('deuda_inicial_usd', 0)):,.2f}")
        c3.metric("Saldo Pendiente (Bs.)", f"Bs. {float(usr.get('saldo', 0)):,.2f}")
        c4.metric("Saldo Pendiente (USD)", f"$ {float(usr.get('saldo_usd', 0)):,.2f}")
    

    if sec_u == "Estado de Cuenta":
        conn = get_conn()
        df_m = leer_df(
            "SELECT periodo AS Periodo, descripcion AS Concepto, monto AS 'Monto Bs.', monto_usd AS 'Monto USD', "
            "tasa_aplicada AS 'Tasa BCV', fecha_emision AS Emision, "
            "CASE WHEN pagado=1 THEN 'Pagado' ELSE 'Pendiente' END AS Estado "
            "FROM mensualidades WHERE usuario_id=? ORDER BY id DESC LIMIT 60",
            conn,
            (usr["id"],)
        )
        conn.close()
        if not df_m.empty:
            st.dataframe(df_m, use_container_width=True, hide_index=True)
        else:
            st.info("Sin mensualidades registradas.")

    elif sec_u == "Reportar Pago":
        st.caption(f"Receptor: {cfg.get('banco_receptor')} | {cfg.get('cuenta_receptora')} | PM: {cfg.get('pago_movil_tel')} ({cfg.get('pago_movil_ci')})")
        with st.form("f_rep_pago", clear_on_submit=True):
            ca, cb = st.columns(2)
            per_p = ca.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"))
            mon_p = ca.selectbox("Moneda", ["BS", "USD"])
            mto_p = ca.number_input("Monto Pagado", min_value=0.01, step=1.0, format="%.2f")
            met_p = cb.selectbox("Metodo", METODOS_PAGO)
            bco_p = cb.selectbox("Banco Origen", BANCOS_VENEZUELA)
            ref_p = cb.text_input("Numero de Referencia").strip()
            cc, cd = st.columns(2)
            fch_p = cc.date_input("Fecha Operacion", value=datetime.now(), format="DD/MM/YYYY")
            foto_p = cd.file_uploader("Foto del Comprobante (Opcional - JPG/PNG)", type=["jpg", "jpeg", "png"])
            if st.form_submit_button("Enviar Reporte", type="primary"):
                if not ref_p or not per_p:
                    st.error("Indique periodo y referencia.")
                else:
                    tasa = float(cfg.get("tasa_bcv") or 1.0)
                    if mon_p == "BS":
                        m_bs = round(mto_p, 2)
                        m_usd = round(mto_p / tasa, 2) if tasa > 0 else 0.0
                    else:
                        m_usd = round(mto_p, 2)
                        m_bs = round(mto_p * tasa, 2)
                    img_comp = comprimir_comprobante(foto_p)
                    conn = get_conn()
                    conn.execute(
                        "INSERT INTO pagos (usuario_id, puesto, fecha_pago, periodo, monto, monto_usd, tasa_aplicada, moneda, metodo, banco_origen, referencia, comprobante_url, estado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'Pendiente')",
                        (usr["id"], usr["puesto"], fch_p.strftime("%d/%m/%Y"), fmt_periodo(per_p), m_bs, m_usd, tasa, mon_p, met_p, bco_p, ref_p, img_comp)
                    )
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.success("Reporte enviado para su correspondiente aprobacion administrativa.")

    elif sec_u == "Pagos y Recibos":
        conn = get_conn()
        pags = conn.execute("SELECT * FROM pagos WHERE usuario_id=? ORDER BY id DESC LIMIT 60", (usr["id"],)).fetchall()
        conn.close()
        if not pags:
            st.info("No hay pagos registrados.")
        for p in pags:
            pd_r = dict(p)
            with st.container(border=True):
                ci, ca = st.columns([4, 1])
                ci.write(f"**Periodo:** {pd_r['periodo']} | **Fecha:** {pd_r['fecha_pago']} | **Ref:** {pd_r['referencia']} | **Monto:** Bs. {float(pd_r['monto']):,.2f} ($ {float(pd_r['monto_usd']):,.2f})")
                if pd_r.get("comprobante_url"):
                    if str(pd_r["comprobante_url"]).startswith("IMG_B64:"):
                        with ci.expander("Ver Comprobante Enviado"):
                            st.image(base64.b64decode(pd_r["comprobante_url"][8:]), width=300)
                    else:
                        ci.markdown(f"[Ver Comprobante]({pd_r['comprobante_url']})")
                if pd_r["estado"] == "Aprobado":
                    ci.success(f"APROBADO — {pd_r.get('numero_recibo', '')}")
                    ca.download_button(
                        "Descargar PDF",
                        generar_recibo_pdf(pd_r, usr, cfg),
                        f"{pd_r.get('numero_recibo') or 'Recibo'}.pdf",
                        "application/pdf",
                        key=f"pdf_{pd_r['id']}"
                    )
                elif pd_r["estado"] == "Rechazado":
                    ci.error(f"RECHAZADO — {pd_r.get('motivo_rechazo', '')}")
                else:
                    ci.warning("PENDIENTE DE REVISION")

    elif sec_u == "Relacion de Deudas (Todos los Puestos)":
        st.markdown("#### Relacion General de Deudas — Todos los Puestos (Carros y Motos)")
        tasa_bcv_act = float(cfg.get("tasa_bcv") or 1.0)
        lista_todos = cached_query(
            _mandante=get_mandante_activo(),
            sql="""
                SELECT u.id, u.puesto, COALESCE(u.tipo_vehiculo,'Carro') AS tv, u.nombre,
                       u.deuda_inicial_usd, u.saldo, u.saldo_usd,
                       COALESCE(m.meses_pend, 0) AS meses_pend
                FROM usuarios u
                LEFT JOIN (
                    SELECT usuario_id, COUNT(*) AS meses_pend
                    FROM mensualidades
                    WHERE pagado = 0
                    GROUP BY usuario_id
                ) m ON u.id = m.usuario_id
                WHERE u.activo = 1
            """
        )
        if lista_todos:
            def _clave_orden_puesto(item):
                es_moto = 1 if str(item.get("tv", "Carro")).strip().capitalize() == "Moto" else 0
                p_str = str(item.get("puesto", "")).strip().upper()
                digs = "".join(ch for ch in p_str if ch.isdigit())
                num = int(digs) if digs else 999999
                return (es_moto, num, p_str)

            lista_todos = sorted(lista_todos, key=_clave_orden_puesto)

            tot_puestos = len(lista_todos)
            tot_carros = sum(1 for x in lista_todos if x["tv"] == "Carro")
            tot_motos = sum(1 for x in lista_todos if x["tv"] == "Moto")
            tot_deuda_bs = sum(float(x["saldo"] or 0) for x in lista_todos)
            tot_deuda_usd = sum(float(x["saldo_usd"] or 0) for x in lista_todos)
            tasa_rel_tot = round(tot_deuda_bs / tot_deuda_usd, 2) if tot_deuda_usd > 0 else tasa_bcv_act

            d1, d2, d3, d4 = st.columns(4)
            d1.metric("Puestos Activos", f"{tot_puestos} ({tot_carros} Carros / {tot_motos} Motos)")
            d2.metric("Deuda Total (Bs.)", f"Bs. {tot_deuda_bs:,.2f}")
            d3.metric("Deuda Total (USD)", f"$ {tot_deuda_usd:,.2f}")
            d4.metric("Relacion Tasa Bs./USD", f"Bs. {tasa_rel_tot:,.2f}", f"BCV: Bs. {tasa_bcv_act:,.2f}")

    
            if st.session_state.get("dev_auth", False):
                fc1, fc2, fc3, fc4 = st.columns([2, 1, 1, 1])
                busq_p = fc1.text_input("Buscar por puesto o usuario", key="usr_busq_deuda").strip().lower()
                filtro_tv = fc2.selectbox("Tipo de Vehiculo", ["Todos", "Carro", "Moto"], key="usr_tv_deuda")
                solo_pend = fc3.checkbox("Solo con deuda (> $0)", value=False, key="usr_solo_deuda")
                ocultar_nom = fc4.checkbox("Ocultar nombres", value=True, key="usr_priv_deuda")
            else:
                fc1, fc2, fc3 = st.columns([2, 1, 1])
                busq_p = fc1.text_input("Buscar por puesto o usuario", key="usr_busq_deuda").strip().lower()
                filtro_tv = fc2.selectbox("Tipo de Vehiculo", ["Todos", "Carro", "Moto"], key="usr_tv_deuda")
                solo_pend = fc3.checkbox("Solo con deuda (> $0)", value=False, key="usr_solo_deuda")
                ocultar_nom = True

            filas_deuda = []
            for x in lista_todos:
                if filtro_tv != "Todos" and x["tv"] != filtro_tv:
                    continue
                if solo_pend and float(x["saldo_usd"] or 0) <= 0:
                    continue
                nom_mostrar = x["nombre"] if (not ocultar_nom or x["id"] == usr["id"]) else "Reservado"
                if busq_p and busq_p not in str(x["puesto"]).lower() and busq_p not in str(nom_mostrar).lower():
                    continue
                s_bs_item = round(float(x["saldo"] or 0), 2)
                s_usd_item = round(float(x["saldo_usd"] or 0), 2)
                tasa_item = round(s_bs_item / s_usd_item, 2) if s_usd_item > 0 else tasa_bcv_act
                _p_usr_fmt = str(x["puesto"]).strip()
                if _p_usr_fmt.isdigit():
                    _p_usr_fmt = _p_usr_fmt.zfill(3)
                filas_deuda.append({
                    "Puesto": _p_usr_fmt,
                    "Vehiculo": x["tv"],
                    "Usuario": nom_mostrar,
                    "Meses Vencidos": int(x.get("meses_pend") or 0),
                    "Deuda Inicial (USD)": round(float(x["deuda_inicial_usd"] or 0), 2),
                    "Tasa BCV (Bs.)": tasa_item,
                    "Saldo Pendiente (Bs.)": s_bs_item,
                    "Saldo Pendiente (USD)": s_usd_item,
                    "Estatus": "Solvente" if s_usd_item <= 0 else "Pendiente"
                })

            df_todos = pd.DataFrame(filas_deuda)
            if not df_todos.empty:
                sum_bs_usr = round(float(df_todos["Saldo Pendiente (Bs.)"].sum()), 2)
                sum_usd_usr = round(float(df_todos["Saldo Pendiente (USD)"].sum()), 2)
                tasa_tot_usr = round(sum_bs_usr / sum_usd_usr, 2) if sum_usd_usr > 0 else tasa_bcv_act
                fila_tot_usr = pd.DataFrame([{"Puesto": "TOTAL", "Vehiculo": f"{len(df_todos)} puestos", "Usuario": "TOTAL GENERAL", "Meses Vencidos": int(df_todos["Meses Vencidos"].sum()), "Deuda Inicial (USD)": round(float(df_todos["Deuda Inicial (USD)"].sum()), 2), "Tasa BCV (Bs.)": tasa_tot_usr, "Saldo Pendiente (Bs.)": sum_bs_usr, "Saldo Pendiente (USD)": sum_usd_usr, "Estatus": ""}])
                df_todos_tot = pd.concat([df_todos, fila_tot_usr], ignore_index=True)
                styler_usr = df_todos_tot.style.apply(lambda r: ["font-weight: bold; background-color: #f0f4f8" if r["Puesto"] == "TOTAL" else "" for _ in r], axis=1).format({"Deuda Inicial (USD)": "{:,.2f}", "Tasa BCV (Bs.)": "{:,.2f}", "Saldo Pendiente (Bs.)": "{:,.2f}", "Saldo Pendiente (USD)": "{:,.2f}"})
                st.dataframe(styler_usr, use_container_width=True, hide_index=True)
                dl_d1, dl_d2 = st.columns(2)
                pdf_deudas_bytes = generar_relacion_deudas_pdf(
                    df_todos,
                    len(df_todos),
                    int((df_todos["Vehiculo"] == "Carro").sum()),
                    int((df_todos["Vehiculo"] == "Moto").sum()),
                    round(float(df_todos["Saldo Pendiente (Bs.)"].sum()), 2),
                    round(float(df_todos["Saldo Pendiente (USD)"].sum()), 2),
                    cfg
                )
                dl_d1.download_button(
                    "Descargar Relacion de Deudas (PDF)",
                    pdf_deudas_bytes,
                    f"Relacion_Deudas_Puestos_{datetime.now().strftime('%Y%m%d')}.pdf",
                    "application/pdf",
                    key="dl_usr_deudas_pdf"
                )
                buf_deudas = io.BytesIO()
                with pd.ExcelWriter(buf_deudas, engine="openpyxl") as writer:
                    df_todos_tot.to_excel(writer, index=False, sheet_name="Relacion_Deudas")
                dl_d2.download_button(
                    "Descargar Relacion de Deudas (Excel)",
                    buf_deudas.getvalue(),
                    f"Relacion_Deudas_Puestos_{datetime.now().strftime('%Y%m%d')}.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key="dl_usr_deudas_xl"
                )
            else:
                st.info("No hay puestos que coincidan con los filtros seleccionados.")
        else:
            st.info("No hay puestos registrados en el sistema.")
    elif sec_u == "Estado de Resultado":
        render_estado_resultado_ui(cfg, key_pref="usr")

    elif sec_u == "Mis Datos":
        with st.form("f_perf"):
            md1, md2 = st.columns(2)
            em_u = md1.text_input("Correo", value=usr.get("email", ""))
            tl_u = md2.text_input("Telefono", value=usr.get("telefono", ""))
            mv1, mv2, mv3, mv4 = st.columns(4)
            mc_u = mv1.text_input("Marca Vehiculo", value=usr.get("marca_vehiculo") or "").strip().upper()
            mo_u = mv2.text_input("Modelo Vehiculo", value=usr.get("modelo_vehiculo") or "").strip().upper()
            sb_u = mv3.selectbox("Sub-clasificacion", SUBTIPOS_VEHICULO, index=SUBTIPOS_VEHICULO.index(usr.get("subtipo_vehiculo") or "") if (usr.get("subtipo_vehiculo") or "") in SUBTIPOS_VEHICULO else 0)
            pl_u = mv4.text_input("Placa / Nro. Vehiculo", value=usr.get("placa_vehiculo") or "").strip().upper()
            ed_u = st.text_input("Nro. de Edificio / Torre", value=usr.get("edificio") or "").strip().upper()
            md3, md4 = st.columns(2)
            bco_act = usr.get("banco", "")
            idx_bco_u = BANCOS_VENEZUELA.index(bco_act) if bco_act in BANCOS_VENEZUELA else 0
            bc_u = md4.selectbox("Nombre del Banco", [""] + BANCOS_VENEZUELA, index=(idx_bco_u + 1) if bco_act in BANCOS_VENEZUELA else 0)
            cta_u = st.text_input("Nro. de Cuenta Bancaria", value=usr.get("cuenta", "")).strip()
            cl_u = st.text_input("Nueva Clave (dejar vacio para conservar actual)", value="", type="password")
            if st.form_submit_button("Guardar", type="primary"):
                conn = get_conn()
                conn.execute("UPDATE usuarios SET email=?, telefono=?, edificio=?, marca_vehiculo=?, modelo_vehiculo=?, subtipo_vehiculo=?, placa_vehiculo=?, banco=?, cuenta=?, clave=? WHERE id=?", (em_u.strip(), tl_u.strip(), ed_u, mc_u, mo_u, sb_u, pl_u, bc_u, cta_u, hash_clave(cl_u) if cl_u.strip() else usr.get("clave"), usr["id"]))
                conn.commit(); conn.close(); limpiar_caches(); st.success("Datos actualizados.")

elif st.session_state.rol == "admin":
    if st.session_state.get("dev_auth", False):
        c_m1, c_m2 = st.columns([2, 1])
        m_actual = st.session_state.get("mandante", "PRD")
        nuevo_m = c_m1.selectbox("Mandante Activo (Entorno)", ["PRD", "DEV"], index=0 if m_actual == "PRD" else 1, key="sel_mandante_top")
        if nuevo_m != m_actual:
            st.session_state.mandante = nuevo_m
            limpiar_caches()
            st.rerun()
        if c_m2.button("Cerrar Sesion", key="btn_cerrar_top_a", use_container_width=True):
            st.session_state.rol = None
            st.session_state.dev_auth = False
            st.rerun()
    elif st.button("Cerrar Sesion", key="btn_cerrar_top_a"):
        st.session_state.rol = None
        st.rerun()
    info_lic = evaluar_estado_licencia(cfg)
    lic_suspendida = (info_lic["estado"] == "Suspendida")

    if info_lic["estado"] == "Gracia":
        st.warning(
            f"⚠️ **Aviso de Licencia Administrativa:** Su suscripcion vencio el **{info_lic['vence']}** "
            f"({info_lic['dias_atraso']} dias de atraso). Dispone de hasta 60 dias antes de pasar a Modo Solo Visualizacion."
        )
    elif lic_suspendida:
        st.error(
            f"🔒 **SERVICIO EN MODO SOLO VISUALIZACION (Licencia Vencida: {info_lic['vence']} — {info_lic['dias_atraso']} dias de atraso):** "
            "Sus datos estan resguardados e intactos, pero las operaciones de aprobacion de cobranza, registro/edicion de gastos "
            "y modificaciones estan suspendidas hasta regularizar el pago."
        )
        with st.container(border=True):
            st.markdown("##### Activar Licencia de Uso")
            ca1, ca2 = st.columns([3, 1])
            cod_act_in = ca1.text_input(
                "Ingrese el Codigo de Licencia de Activacion entregado por soporte:",
                placeholder="Ej: 2027-03-20:A1B2C3D4E5F6",
                key="inp_tok_lic_top"
            )
            if ca2.button("Activar Licencia", type="primary", use_container_width=True, key="btn_act_lic_top"):
                ok_l, n_fecha, msg_l = validar_token_licencia(cod_act_in, cfg.get("rif", ""))
                if ok_l:
                    conn = get_conn()
                    conn.execute("UPDATE configuracion SET licencia_vence = ?", (n_fecha,))
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.success(f"Licencia activada exitosamente hasta el {fmt_fecha(n_fecha)}.")
                    st.rerun()
                else:
                    st.error(msg_l)

        st.markdown("""
        <style>
        .stMainBlockContainer div[data-testid="stFormSubmitButton"] > button,
        .stMainBlockContainer div[data-testid="stButton"] > button {
            pointer-events: none !important;
            opacity: 0.42 !important;
            filter: grayscale(80%) !important;
        }
        .stMainBlockContainer div[class*="btn_act_lic"] div[data-testid="stButton"] > button,
        .stMainBlockContainer div[data-testid="stDownloadButton"] > button {
            pointer-events: auto !important;
            opacity: 1 !important;
            filter: none !important;
            background-color: #1D4ED8 !important;
            color: #FFFFFF !important;
            border-color: #1D4ED8 !important;
        }
        </style>
        """, unsafe_allow_html=True)

    sec_a = st.selectbox("Modulos Administracion", ["Resumen y Reportes","Tasa BCV","Tarifas Carros y Motos","Puestos y Usuarios","Facturacion y Deudas","Validacion de Pagos","Gastos y Egresos","Nomina y RRHH","Estado de Resultado","Conciliacion Bancaria","Configuracion"])

    if sec_a == "Resumen y Reportes":
        res_u_list = cached_query(_mandante=get_mandante_activo(), sql="SELECT puesto, COALESCE(tipo_vehiculo,'Carro') AS tv, nombre, cedula, telefono, email, deuda_inicial_usd, saldo, saldo_usd FROM usuarios WHERE activo=1 ORDER BY saldo_usd DESC, puesto ASC")
        pp = cached_query(_mandante=get_mandante_activo(), sql="SELECT COUNT(*) AS c FROM pagos WHERE estado='Pendiente'")[0]["c"]
        cnt_u = len(res_u_list)
        cc = sum(1 for x in res_u_list if x["tv"] == "Carro")
        cm = sum(1 for x in res_u_list if x["tv"] == "Moto")
        sbs_tot = sum(float(x["saldo"] or 0) for x in res_u_list)
        susd_tot = sum(float(x["saldo_usd"] or 0) for x in res_u_list)
        _tb_rep = float(cfg.get("tasa_bcv") or 1.0)
        df_moro = pd.DataFrame([{
            "Puesto": x["puesto"],
            "Vehiculo": x["tv"],
            "Usuario": x["nombre"],
            "Cedula": x["cedula"],
            "Telefono": x["telefono"],
            "Correo": x["email"],
            "Deuda Ini USD": round(float(x["deuda_inicial_usd"] or 0), 2),
            "Saldo Bs.": round(float(x["saldo"] or 0), 2) if (float(x["saldo"] or 0) != 0 or float(x["saldo_usd"] or 0) == 0) else round(float(x["saldo_usd"] or 0) * _tb_rep, 2),
            "Saldo USD": round(float(x["saldo_usd"] or 0), 2)
        } for x in res_u_list])


        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Puestos Activos", f"{cnt_u} ({cc} Carros / {cm} Motos)")
        m2.metric("Por Cobrar (Bs.)", f"Bs. {sbs_tot:,.2f}")
        m3.metric("Por Cobrar (USD)", f"$ {susd_tot:,.2f}")
        m4.metric("Pagos Pendientes", pp)

        st.markdown("#### Estado de Cuenta General y Morosidad")
        if not df_moro.empty:
            ac1, ac2, ac3 = st.columns([1.2, 1, 1.3])
            solo_moro = ac1.checkbox("Mostrar solo puestos con saldo pendiente (> $0)")
            ocultar_nom_adm = ac2.checkbox("Ocultar nombres", value=False, key="adm_priv_deuda")
            orden_adm = ac3.selectbox("Ordenar por", ["Puesto (Ascendente)", "Puesto (Descendente)", "Saldo USD (Mayor a menor)", "Saldo USD (Menor a mayor)"], key="adm_ord_deuda")
            df_ver = df_moro[df_moro["Saldo USD"] > 0].copy() if solo_moro else df_moro.copy()
            if not df_ver.empty:
                def _key_puesto_adm(row):
                    es_m = 1 if str(row["Vehiculo"]).strip() == "Moto" else 0
                    digs = "".join(ch for ch in str(row["Puesto"]) if ch.isdigit())
                    num = int(digs) if digs else 999999
                    return (es_m, num, str(row["Puesto"]))
                if orden_adm == "Puesto (Ascendente)":
                    df_ver = df_ver.iloc[sorted(range(len(df_ver)), key=lambda i: _key_puesto_adm(df_ver.iloc[i]))].reset_index(drop=True)
                elif orden_adm == "Puesto (Descendente)":
                    df_ver = df_ver.iloc[sorted(range(len(df_ver)), key=lambda i: _key_puesto_adm(df_ver.iloc[i]), reverse=True)].reset_index(drop=True)
                elif orden_adm == "Saldo USD (Mayor a menor)":
                    df_ver = df_ver.sort_values(by=["Saldo USD", "Puesto"], ascending=[False, True]).reset_index(drop=True)
                elif orden_adm == "Saldo USD (Menor a mayor)":
                    df_ver = df_ver.sort_values(by=["Saldo USD", "Puesto"], ascending=[True, True]).reset_index(drop=True)
                df_ver["Puesto"] = df_ver["Puesto"].apply(lambda val: str(val).strip().zfill(3) if str(val).strip().isdigit() else str(val).strip())
            if ocultar_nom_adm:
                df_ver["Usuario"] = "Reservado"
            tot_ini_usd = round(float(df_ver["Deuda Ini USD"].sum()), 2) if not df_ver.empty else 0.0
            tot_ver_bs = round(float(df_ver["Saldo Bs."].sum()), 2) if not df_ver.empty else 0.0
            tot_ver_usd = round(float(df_ver["Saldo USD"].sum()), 2) if not df_ver.empty else 0.0
            fila_tot = pd.DataFrame([{"Puesto": "TOTAL", "Vehiculo": f"{len(df_ver)} puestos", "Usuario": "TOTAL GENERAL", "Cedula": "", "Telefono": "", "Correo": "", "Deuda Ini USD": tot_ini_usd, "Saldo Bs.": tot_ver_bs, "Saldo USD": tot_ver_usd}])
            df_ver_tot = pd.concat([df_ver, fila_tot], ignore_index=True)
            st.dataframe(df_ver_tot, use_container_width=True, hide_index=True)

            buf_xl = io.BytesIO()
            with pd.ExcelWriter(buf_xl, engine="openpyxl") as writer:
                df_ver_tot.to_excel(writer, index=False, sheet_name="Cobranza")
            if st.button("Sincronizar Todos los Saldos con Tasa BCV Actual"):
                tasa_sync = float(cfg.get("tasa_bcv") or 1.0)
                _raw_turso_conn.clear()
                conn = get_conn()
                cur = conn.cursor()
                all_u = cur.execute("SELECT id, puesto, COALESCE(CAST(deuda_inicial_usd AS REAL), 0) AS dini_u, COALESCE(CAST(saldo_usd AS REAL), 0) AS susd_act FROM usuarios").fetchall()
                for u_row_s in all_u:
                    uid_x = u_row_s["id"]
                    dini_u = round(float(u_row_s["dini_u"] or 0), 2)
                    dini_b = round(dini_u * tasa_sync, 2)
                    c_u = cur.execute("SELECT COALESCE(SUM(CAST(monto_usd AS REAL)), 0) AS tusd FROM mensualidades WHERE usuario_id = ?", (uid_x,)).fetchone()
                    a_u = cur.execute("SELECT COALESCE(SUM(CAST(monto_usd AS REAL)), 0) AS pusd FROM pagos WHERE usuario_id = ? AND estado = 'Aprobado'", (uid_x,)).fetchone()
                    s_usd_n = round(dini_u + float(c_u["tusd"] or 0) - float(a_u["pusd"] or 0), 2)
                    if abs(s_usd_n) <= 0.02:
                        s_usd_n = 0.0
                        s_bs_n = 0.0
                    else:
                        s_bs_n = round(s_usd_n * tasa_sync, 2)
                    cur.execute("UPDATE usuarios SET deuda_inicial = ?, deuda_inicial_usd = ?, saldo = ?, saldo_usd = ? WHERE id = ?", (dini_b, dini_u, s_bs_n, s_usd_n, uid_x))
                conn.commit()
                _raw_turso_conn.clear()
                limpiar_caches()
                st.success(f"Sincronizados {len(all_u)} puestos a tasa Bs. {tasa_sync:,.2f} / USD.")
                st.rerun()

            dl_a1, dl_a2 = st.columns(2)
            pdf_adm_bytes = generar_cobranza_admin_pdf(df_ver, len(df_ver), int((df_ver["Vehiculo"] == "Carro").sum()) if not df_ver.empty else 0, int((df_ver["Vehiculo"] == "Moto").sum()) if not df_ver.empty else 0, tot_ini_usd, tot_ver_bs, tot_ver_usd, cfg)
            dl_a1.download_button("Descargar Reporte en PDF (.pdf)", pdf_adm_bytes, f"Reporte_Cobranza_{datetime.now().strftime('%Y%m%d')}.pdf", "application/pdf", key="dl_adm_cobranza_pdf")
            dl_a2.download_button("Descargar Reporte en Excel (.xlsx)", buf_xl.getvalue(), f"Reporte_Cobranza_{datetime.now().strftime('%Y%m%d')}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="dl_adm_cobranza_xl")

        st.divider()
        st.subheader("Recordatorios de Cobranza por Correo Electronico")
        morosos_mail = [x for x in res_u_list if float(x.get("saldo_usd") or 0) > 0 and x.get("email") and "@" in str(x.get("email"))]
        st.caption(f"Puestos con saldo pendiente y correo valido: **{len(morosos_mail)}**")
        if morosos_mail:
            rc1, rc2 = st.columns([2, 1])
            ops_m = {"TODOS LOS PUESTOS MOROSOS": None}
            for m in morosos_mail:
                ops_m[f"Puesto {m['puesto']} - {m['nombre']} ($ {float(m['saldo_usd']):,.2f} | {m['email']})"] = m
            dest_sel = rc1.selectbox("Destinatario", list(ops_m.keys()))
            if rc2.button("Enviar Recordatorio de Pago", type="primary", use_container_width=True):
                lista_envio = morosos_mail if ops_m[dest_sel] is None else [ops_m[dest_sel]]
                env_ok, env_err = 0, 0
                for item in lista_envio:
                    html_rec = (
                        f"<p>Estimado(a) <strong>{item['nombre']}</strong> (Puesto <strong>{item['puesto']}</strong>),</p>"
                        f"<p>Le recordamos que presenta un saldo pendiente de pago por <strong>$ {float(item['saldo_usd']):,.2f} USD</strong> "
                        f"(equivalente a <strong>Bs. {float(item['saldo']):,.2f}</strong> a tasa BCV vigente).</p>"
                        f"<p><strong>Datos para realizar su pago:</strong><br>"
                        f"Banco: {cfg.get('banco_receptor', '')}<br>"
                        f"Cuenta: {cfg.get('cuenta_receptora', '')}<br>"
                        f"Pago Movil: {cfg.get('pago_movil_tel', '')} | RIF/CI: {cfg.get('pago_movil_ci', '')}</p>"
                        f"<p>Una vez realizado, por favor reporte su referencia en el portal del estacionamiento.</p>"
                    )
                    ok_e, _ = enviar_correo(item["email"], f"Aviso de Cobranza - Puesto {item['puesto']}", html_rec, cfg)
                    if ok_e:
                        env_ok += 1
                    else:
                        env_err += 1
                if env_ok > 0:
                    st.success(f"Recordatorios enviados: {env_ok} exitosos ({env_err} fallidos).")
                else:
                    st.error("No se pudo enviar ningun correo. Verifique su API Key de Resend en Configuracion.")

    elif sec_a == "Tasa BCV":
        c1, c2 = st.columns(2)
        with c1:
            st.info(f"Tasa actual: **Bs. {float(cfg.get('tasa_bcv', 1.0)):,.2f}** ({cfg.get('fecha_tasa_bcv', 'N/A')})")
            if st.button("Consultar Tasa BCV en Linea"):
                ok, tw, fw = consultar_tasa_bcv_online()
                if ok and tw > 0:
                    guardar_tasa_bcv(tw, fw)
                    st.success(f"Actualizada ({fw}): Bs. {tw:,.2f}")
                    limpiar_caches(); st.rerun()
                else:
                    st.error(fw)
        with c2:
            with st.form("f_tasa"):
                tm = st.number_input("Tasa Manual (Bs.)", min_value=0.01, value=float(cfg.get("tasa_bcv") or 1.0), format="%.2f")
                if st.form_submit_button("Guardar Tasa"):
                    guardar_tasa_bcv(tm, "Manual")
                    st.success("Tasa guardada.")
                    limpiar_caches(); st.rerun()

        conn = get_conn()
        dft = leer_df("SELECT fecha AS Fecha, tasa AS 'Tasa Bs.', fuente AS Fuente FROM historial_tasas ORDER BY id DESC LIMIT 20", conn)
        conn.close()
        if not dft.empty:
            st.dataframe(dft, use_container_width=True, hide_index=True)

    elif sec_a == "Tarifas Carros y Motos":
        st.subheader("Configuracion de Tarifas Vigentes (Carros y Motos)")
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        t_carro_act = float(cfg.get("tarifa_carro_usd") or 10.0)
        t_moto_act = float(cfg.get("tarifa_moto_usd") or 5.0)

        m1, m2 = st.columns(2)
        m1.metric("Tarifa Vigente CARRO (USD)", f"$ {t_carro_act:,.2f}", f"Bs. {t_carro_act * tbcv:,.2f} (Tasa BCV)")
        m2.metric("Tarifa Vigente MOTO (USD)", f"$ {t_moto_act:,.2f}", f"Bs. {t_moto_act * tbcv:,.2f} (Tasa BCV)")

        with st.form("f_tarifas_vigentes"):
            st.markdown("#### Actualizar Tarifas Mensuales Base (USD)")
            tc1, tc2 = st.columns(2)
            n_t_carro = tc1.number_input("Nueva Tarifa Mensual CARRO (USD)", min_value=0.01, value=t_carro_act, step=0.5, format="%.2f")
            n_t_moto = tc2.number_input("Nueva Tarifa Mensual MOTO (USD)", min_value=0.01, value=t_moto_act, step=0.5, format="%.2f")
            st.caption(f"Equivalente estimado a tasa BCV actual (Bs. {tbcv:,.2f}): Carro = Bs. {n_t_carro * tbcv:,.2f} | Moto = Bs. {n_t_moto * tbcv:,.2f}")
            if st.form_submit_button("Guardar Tarifas Vigentes", type="primary"):
                conn = get_conn()
                conn.execute("UPDATE configuracion SET tarifa_carro_usd = ?, tarifa_moto_usd = ?", (round(n_t_carro, 2), round(n_t_moto, 2)))
                conn.commit()
                conn.close()
                limpiar_caches()
                st.success("Tarifas actualizadas. Se usaran automaticamente en la facturacion masiva y manual.")
                st.rerun()

    elif sec_a == "Puestos y Usuarios":
        with st.expander("1. Registrar Nuevo Puesto Individual"):
            with st.form("f_nusr"):
                c1, c2, c3, c4 = st.columns(4)
                pn = c1.text_input("Puesto").strip().upper()
                tvn = c2.selectbox("Vehiculo", TIPOS_VEHICULO)
                subn = c3.selectbox("Sub-clasificacion", SUBTIPOS_VEHICULO)
                nn = c4.text_input("Nombre").strip()
                cv1, cv2, cv3 = st.columns(3)
                marcan = cv1.text_input("Marca (Ej: Toyota, Ford)").strip().upper()
                modelon = cv2.text_input("Modelo (Ej: Corolla, Explorer)").strip().upper()
                pln = cv3.text_input("Placa / Nro. Vehiculo o Moto").strip().upper()
                c5, c6, c7, c8, c8b = st.columns(5)
                edn = c5.text_input("Nro. Edificio").strip().upper()
                cn = c6.text_input("Cedula / RIF").strip()
                tn = c7.text_input("Telefono").strip()
                en = c8.text_input("Correo").strip()
                cln = c8b.text_input("Clave", value="1234").strip()
                cb1, cb2 = st.columns(2)
                bcon = cb1.selectbox("Nombre del Banco", [""] + BANCOS_VENEZUELA)
                ctan = cb2.text_input("Nro. de Cuenta Bancaria").strip()
                c9, c10 = st.columns(2)
                dbs = c9.number_input("Deuda Inicial (Bs.)", min_value=0.0, format="%.2f")
                dusd = c10.number_input("Deuda Inicial (USD)", min_value=0.0, format="%.2f")
                if st.form_submit_button("Guardar Puesto"):
                    if not pn or not nn: st.error("Puesto y Nombre obligatorios.")
                    else:
                        pn_fmt = formatear_puesto_vehiculo(pn, tvn)
                        try:
                            conn = get_conn()
                            conn.execute("INSERT INTO usuarios (puesto,tipo_vehiculo,subtipo_vehiculo,marca_vehiculo,modelo_vehiculo,placa_vehiculo,nombre,edificio,cedula,telefono,email,banco,cuenta,clave,deuda_inicial,deuda_inicial_usd,saldo,saldo_usd) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pn_fmt, tvn, subn, marcan, modelon, pln, nn, edn, cn, tn, en, bcon, ctan, hash_clave(cln or "1234"), dbs, dusd, dbs, dusd))
                            conn.commit(); conn.close(); st.success(f"Puesto {pn_fmt} creado."); limpiar_caches(); st.rerun()
                        except Exception: st.error("Ese puesto ya existe.")
        with st.expander("2. Generar Correlativo de Puestos de Moto (M-01 al M-50)"):
            st.caption("Crea automaticamente los puestos de moto con identificador M-01 hasta M-50 sin afectar los puestos de carros (1 al 208).")
            gm1, gm2, gm3 = st.columns(3)
            m_desde = gm1.number_input("Desde Nro", min_value=1, max_value=50, value=1, step=1)
            m_hasta = gm2.number_input("Hasta Nro", min_value=1, max_value=50, value=50, step=1)
            m_pref_nom = gm3.text_input("Nombre Base Usuario", value="Usuario Moto")
            if st.button("Generar Puestos de Moto (M-01..M-50)", type="primary"):
                if m_desde > m_hasta:
                    st.error("El numero inicial no puede ser mayor al final.")
                else:
                    conn = get_conn()
                    cur = conn.cursor()
                    creados, omitidos = 0, 0
                    clave_def = hash_clave("1234")
                    for i in range(int(m_desde), int(m_hasta) + 1):
                        cod_m = f"M-{i:02d}"
                        try:
                            cur.execute(
                                "INSERT INTO usuarios (puesto,tipo_vehiculo,nombre,clave,deuda_inicial,deuda_inicial_usd,saldo,saldo_usd,activo) VALUES (?,?,?,?,0,0,0,0,1)",
                                (cod_m, "Moto", f"{m_pref_nom.strip()} {i:02d}", clave_def)
                            )
                            creados += 1
                        except Exception:
                            omitidos += 1
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.success(f"Correlativo generado: {creados} puestos de moto creados ({omitidos} ya existian).")
                    st.rerun()

        with st.expander("3. Carga Masiva de Puestos desde Excel / CSV"):
            st.caption("Columnas: puesto, tipo_vehiculo, subtipo_vehiculo, marca_vehiculo, modelo_vehiculo, placa_vehiculo, nombre, edificio, cedula, telefono, email, banco, cuenta, deuda_inicial_usd, deuda_inicial")
            plantilla = pd.DataFrame([{"puesto": "30", "tipo_vehiculo": "Carro", "subtipo_vehiculo": "Sedan", "marca_vehiculo": "TOYOTA", "modelo_vehiculo": "COROLLA", "placa_vehiculo": "AB123CD", "nombre": "Juan Perez", "edificio": "EDF-1", "cedula": "V-12345678", "telefono": "0414-0000000", "email": "correo@ejemplo.com", "banco": "0102 - BANCO DE VENEZUELA", "cuenta": "01020000000000000000", "deuda_inicial_usd": 0.0, "deuda_inicial": 0.0}])
            b_pl = io.BytesIO()
            with pd.ExcelWriter(b_pl, engine="openpyxl") as w: plantilla.to_excel(w, index=False)
            st.download_button("Descargar Plantilla Excel", b_pl.getvalue(), "Plantilla_Puestos.xlsx")
            up_u = st.file_uploader("Subir archivo de puestos (.xlsx o .csv)", type=["xlsx", "csv"], key="up_usr_xl")
            act_exist = st.checkbox("Actualizar datos y deuda si el puesto ya existe", value=True, key="chk_upd_xl")
            if up_u and st.button("Importar Puestos", type="primary"):
                df_up = pd.read_csv(up_u) if up_u.name.lower().endswith(".csv") else pd.read_excel(up_u)
                df_up.columns = [str(c).strip().lower() for c in df_up.columns]
                tasa_imp = float(cfg.get("tasa_bcv") or 1.0)
                conn = get_conn(); cur = conn.cursor(); ins, upd, om = 0, 0, 0; cdef = hash_clave("1234")
                for _, r in df_up.iterrows():
                    raw_p = "" if pd.isna(r.get("puesto")) else str(r.get("puesto")).strip().upper()
                    if raw_p.endswith(".0"): raw_p = raw_p[:-2]
                    nom = "" if pd.isna(r.get("nombre")) else str(r.get("nombre")).strip()
                    if not raw_p or not nom: continue
                    raw_tv = "" if pd.isna(r.get("tipo_vehiculo")) else str(r.get("tipo_vehiculo")).strip().capitalize()
                    tv = raw_tv if raw_tv in TIPOS_VEHICULO else "Carro"
                    pst = formatear_puesto_vehiculo(raw_p, tv)
                    sub_xl = "" if pd.isna(r.get("subtipo_vehiculo")) else str(r.get("subtipo_vehiculo")).strip()
                    mrc_xl = "" if pd.isna(r.get("marca_vehiculo")) else str(r.get("marca_vehiculo")).strip().upper()
                    mod_xl = "" if pd.isna(r.get("modelo_vehiculo")) else str(r.get("modelo_vehiculo")).strip().upper()
                    plc = "" if pd.isna(r.get("placa_vehiculo")) else str(r.get("placa_vehiculo")).strip().upper()
                    ed_xl = "" if pd.isna(r.get("edificio")) else str(r.get("edificio")).strip().upper()
                    if ed_xl.endswith(".0"): ed_xl = ed_xl[:-2]
                    ced = "" if pd.isna(r.get("cedula")) else str(r.get("cedula")).strip()
                    tel = "" if pd.isna(r.get("telefono")) else str(r.get("telefono")).strip()
                    eml = "" if pd.isna(r.get("email")) else str(r.get("email")).strip()
                    bco_xl = "" if pd.isna(r.get("banco")) else str(r.get("banco")).strip()
                    cta_xl = "" if pd.isna(r.get("cuenta")) else str(r.get("cuenta")).strip()
                    if cta_xl.endswith(".0"): cta_xl = cta_xl[:-2]
                    vu = pd.to_numeric(r.get("deuda_inicial_usd"), errors="coerce"); vb = pd.to_numeric(r.get("deuda_inicial"), errors="coerce")
                    d_usd = round(float(0.0 if pd.isna(vu) else vu), 2); d_bs = round(float(0.0 if pd.isna(vb) else vb), 2)
                    if d_usd > 0 and d_bs == 0.0: d_bs = round(d_usd * tasa_imp, 2)
                    elif d_bs > 0 and d_usd == 0.0 and tasa_imp > 0: d_usd = round(d_bs / tasa_imp, 2)
                    ex_r = cur.execute("SELECT id FROM usuarios WHERE UPPER(puesto)=?", (pst,)).fetchone()
                    if ex_r and act_exist:
                        cur.execute("UPDATE usuarios SET tipo_vehiculo=?, subtipo_vehiculo=?, marca_vehiculo=?, modelo_vehiculo=?, placa_vehiculo=?, nombre=?, edificio=?, cedula=?, telefono=?, email=?, banco=?, cuenta=?, deuda_inicial=?, deuda_inicial_usd=?, activo=1 WHERE id=?", (tv, sub_xl, mrc_xl, mod_xl, plc, nom, ed_xl, ced, tel, eml, bco_xl, cta_xl, d_bs, d_usd, ex_r["id"]))
                        conn.commit(); recalcular_saldo_usuario(ex_r["id"]); upd += 1
                    elif ex_r: om += 1
                    else:
                        cur.execute("INSERT INTO usuarios (puesto,tipo_vehiculo,subtipo_vehiculo,marca_vehiculo,modelo_vehiculo,placa_vehiculo,nombre,edificio,cedula,telefono,email,banco,cuenta,clave,deuda_inicial,deuda_inicial_usd,saldo,saldo_usd,activo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)", (pst, tv, sub_xl, mrc_xl, mod_xl, plc, nom, ed_xl, ced, tel, eml, bco_xl, cta_xl, cdef, d_bs, d_usd, d_bs, d_usd))
                        ins += 1
                conn.commit(); conn.close(); limpiar_caches()
                st.success(f"Importacion lista: {ins} nuevos, {upd} actualizados, {om} omitidos."); st.rerun()
        with st.expander("4. Eliminar Puestos por Lotes (Seleccion Multiple)"):
            st.warning("Atencion: Esta accion eliminara los puestos seleccionados junto con sus mensualidades y pagos asociados.")
            conn = get_conn()
            u_lote_raw = [dict(r) for r in conn.execute("SELECT id, puesto, COALESCE(tipo_vehiculo,'Carro') AS tv, nombre FROM usuarios ORDER BY puesto ASC").fetchall()]
            conn.close()
            if u_lote_raw:
                filtro_lote = st.radio(
                    "Filtro rapido de lista",
                    ["Todos", "Solo Motos (M-01..M-50)", "Solo Carros", "Solo Motos sin asignar ('Usuario Moto')"],
                    horizontal=True
                )
                if filtro_lote == "Solo Motos (M-01..M-50)":
                    u_lote_f = [u for u in u_lote_raw if u["tv"] == "Moto"]
                elif filtro_lote == "Solo Carros":
                    u_lote_f = [u for u in u_lote_raw if u["tv"] == "Carro"]
                elif filtro_lote == "Solo Motos sin asignar ('Usuario Moto')":
                    u_lote_f = [u for u in u_lote_raw if u["tv"] == "Moto" and str(u["nombre"]).startswith("Usuario Moto")]
                else:
                    u_lote_f = u_lote_raw

                ops_lote = {f"{u['puesto']} ({u['tv']}) - {u['nombre']}": u["id"] for u in u_lote_f}
                sel_all_lote = st.checkbox(f"Seleccionar todos los de esta lista ({len(ops_lote)} puestos)")
                seleccionados = st.multiselect(
                    "Puestos a eliminar",
                    options=list(ops_lote.keys()),
                    default=list(ops_lote.keys()) if sel_all_lote else []
                )
                if seleccionados:
                    chk_conf_lote = st.checkbox(f"Confirmo que deseo eliminar permanentemente {len(seleccionados)} puesto(s)")
                    if st.button(f"Eliminar {len(seleccionados)} Puesto(s) Seleccionados", type="primary", disabled=not chk_conf_lote):
                        ids_del = [ops_lote[k] for k in seleccionados]
                        conn = get_conn()
                        for uid_d in ids_del:
                            conn.execute("DELETE FROM mensualidades WHERE usuario_id=?", (uid_d,))
                            conn.execute("DELETE FROM pagos WHERE usuario_id=?", (uid_d,))
                            conn.execute("DELETE FROM usuarios WHERE id=?", (uid_d,))
                        conn.commit()
                        conn.close()
                        limpiar_caches()
                        st.success(f"Se eliminaron {len(ids_del)} puesto(s) correctamente.")
                        st.rerun()

        if st.session_state.get("dev_auth", False):
            with st.expander("5. Generador de Codigos QR para Ventanilla (Exclusivo Desarrollador)", expanded=False):
                st.caption("Imprime etiquetas discretas (solo Nro. de Puesto visible). Al escanear el QR muestra Puesto, Placa y Usuario.")
                u_qr_all = cached_query(
                    _mandante=get_mandante_activo(),
                    sql="SELECT id, puesto, COALESCE(tipo_vehiculo,'Carro') AS tipo_vehiculo, placa_vehiculo, nombre FROM usuarios WHERE activo=1 ORDER BY puesto ASC"
                )
                if u_qr_all:
                    def _ord_qr(item):
                        es_m = 1 if str(item.get("tipo_vehiculo", "Carro")).strip() == "Moto" else 0
                        digs = "".join(ch for ch in str(item.get("puesto", "")) if ch.isdigit())
                        return (es_m, int(digs) if digs else 999999, str(item.get("puesto", "")))

                    u_qr_all = sorted(u_qr_all, key=_ord_qr)
                    q1, q2, q3 = st.columns([1.1, 1.5, 1.2])
                    filtro_tv_qr = q1.selectbox("Filtrar por Vehiculo", ["Todos", "Carro", "Moto"], key="dev_qr_tv")
                    u_qr_filt = [u for u in u_qr_all if filtro_tv_qr == "Todos" or u["tipo_vehiculo"] == filtro_tv_qr]

                    ops_qr = {
                        f"{(str(u['puesto']).strip().zfill(3) if str(u['puesto']).strip().isdigit() else u['puesto'])} | Placa: {u.get('placa_vehiculo') or 'S/P'} | {u['nombre']}": u
                        for u in u_qr_filt
                    }
                    keys_qr = list(ops_qr.keys())

                    lotes_qr = {"Manual / Todos": []}
                    for i in range(0, len(keys_qr), 6):
                        grupo = keys_qr[i:i+6]
                        p_ini = grupo[0].split(" | ")[0]
                        p_fin = grupo[-1].split(" | ")[0]
                        lotes_qr[f"Hoja {(i//6)+1} (Puestos {p_ini} al {p_fin})"] = grupo

                    lote_sel = q2.selectbox("Seleccionar lote de 6 (1 hoja)", list(lotes_qr.keys()), key="dev_qr_lote")
                    sel_todos_qr = q3.checkbox(f"Todos ({len(keys_qr)})", value=False, key="dev_qr_all_chk")

                    def_qr = keys_qr if sel_todos_qr else lotes_qr.get(lote_sel, [])
                    sel_qr_keys = st.multiselect(
                        "Seleccione los puestos a imprimir",
                        options=keys_qr,
                        default=def_qr,
                        key=f"dev_qr_ms_{filtro_tv_qr}_{lote_sel}_{sel_todos_qr}"
                    )

                    if sel_qr_keys:
                        lista_sel_qr = [ops_qr[k] for k in sel_qr_keys]
                        st.info(f"Listo para descargar **{len(lista_sel_qr)}** codigo(s) QR (6 etiquetas por hoja carta).")
                        pdf_qr_bytes = generar_calcomanias_qr_pdf(lista_sel_qr, cfg.get("logo_base64", ""))
                        st.download_button(
                            label=f"Descargar Codigos QR en PDF ({len(lista_sel_qr)} puestos)",
                            data=pdf_qr_bytes,
                            file_name=f"QR_Ventanilla_{datetime.now().strftime('%Y%m%d_%H%M')}.pdf",
                            mime="application/pdf",
                            type="primary",
                            key="btn_dl_qr_veh"
                        )
                else:
                    st.info("No hay puestos activos registrados.")

        fc1, fc2, fc3 = st.columns([2, 1, 1.2])
        bq = fc1.text_input("Buscar puesto, nombre o cedula").strip().lower()
        ft = fc2.selectbox("Filtrar Vehiculo", ["Todos", "Carro", "Moto"])
        ord_u = fc3.selectbox("Ordenar por", ["Puesto (Ascendente)", "Puesto (Descendente)", "Nombre (A-Z)", "Saldo USD (Mayor a menor)"], key="adm_ord_usr_master")

        ulista = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM usuarios ORDER BY puesto ASC")

        if ulista:
            def _key_u_master(item):
                es_m = 1 if str(item.get("tipo_vehiculo", "Carro")).strip() == "Moto" else 0
                p_raw = str(item.get("puesto", "")).strip()
                digs = "".join(ch for ch in p_raw if ch.isdigit())
                num = int(digs) if digs else 999999
                return (es_m, num, p_raw)

            for u in ulista:
                u["tipo_vehiculo"] = u.get("tipo_vehiculo") or "Carro"
                u["subtipo_vehiculo"] = u.get("subtipo_vehiculo") or ""
                u["marca_vehiculo"] = u.get("marca_vehiculo") or ""
                u["modelo_vehiculo"] = u.get("modelo_vehiculo") or ""
                u["placa_vehiculo"] = u.get("placa_vehiculo") or ""
                u["edificio"] = u.get("edificio") or ""
                u["banco"] = u.get("banco") or ""
                u["cuenta"] = u.get("cuenta") or ""

            if ord_u == "Puesto (Ascendente)":
                ulista = sorted(ulista, key=_key_u_master)
            elif ord_u == "Puesto (Descendente)":
                ulista = sorted(ulista, key=_key_u_master, reverse=True)
            elif ord_u == "Nombre (A-Z)":
                ulista = sorted(ulista, key=lambda x: str(x.get("nombre", "")).lower())
            elif ord_u == "Saldo USD (Mayor a menor)":
                ulista = sorted(ulista, key=lambda x: float(x.get("saldo_usd") or 0), reverse=True)

            filt = [u for u in ulista if (ft == "Todos" or u["tipo_vehiculo"] == ft) and (not bq or bq in u["puesto"].lower() or bq in u["nombre"].lower() or bq in str(u.get("cedula", "")).lower() or bq in str(u.get("placa_vehiculo", "")).lower() or bq in str(u.get("marca_vehiculo", "")).lower() or bq in str(u.get("modelo_vehiculo", "")).lower() or bq in str(u.get("subtipo_vehiculo", "")).lower() or bq in str(u.get("edificio", "")).lower())]
            if filt:
                df_u_show = pd.DataFrame(filt).copy()
                df_u_show["puesto"] = df_u_show["puesto"].apply(lambda v: str(v).strip().zfill(3) if str(v).strip().isdigit() else str(v).strip())
                cols_u = ["puesto", "tipo_vehiculo", "subtipo_vehiculo", "marca_vehiculo", "modelo_vehiculo", "placa_vehiculo", "nombre", "edificio", "cedula", "telefono", "email", "banco", "cuenta", "deuda_inicial", "deuda_inicial_usd", "saldo", "saldo_usd"]
                st.dataframe(df_u_show[cols_u], use_container_width=True, hide_index=True)
            ops = {f"{(str(u['puesto']).strip().zfill(3) if str(u['puesto']).strip().isdigit() else u['puesto'])} ({u['tipo_vehiculo']}) - {u['nombre']}": u for u in ulista}
            ued = ops[st.selectbox("Editar Puesto", list(ops.keys()))]
            col_ed_form, col_del_u = st.columns([3, 1])
            with col_ed_form:
                with st.form("f_ed_u"):
                    e0, e1, e2, e2b = st.columns([1, 2, 1, 1])
                    epst = e0.text_input("Puesto", value=ued["puesto"]).strip().upper()
                    enom = e1.text_input("Nombre", value=ued["nombre"])
                    etv = e2.selectbox("Vehiculo", TIPOS_VEHICULO, index=TIPOS_VEHICULO.index(ued["tipo_vehiculo"]))
                    esub = e2b.selectbox("Sub-clasificacion", SUBTIPOS_VEHICULO, index=SUBTIPOS_VEHICULO.index(ued.get("subtipo_vehiculo") or "") if (ued.get("subtipo_vehiculo") or "") in SUBTIPOS_VEHICULO else 0)
                    ev1, ev2, ev3 = st.columns(3)
                    emarca = ev1.text_input("Marca", value=ued.get("marca_vehiculo", "")).strip().upper()
                    emodelo = ev2.text_input("Modelo", value=ued.get("modelo_vehiculo", "")).strip().upper()
                    eplc = ev3.text_input("Placa / Nro. Vehiculo o Moto", value=ued.get("placa_vehiculo", "")).strip().upper()
                    e2e, e3, e4, e5 = st.columns(4)
                    eedif = e2e.text_input("Nro. Edificio", value=ued.get("edificio", "")).strip().upper()
                    eced = e3.text_input("Cedula", value=ued.get("cedula", ""))
                    etel = e4.text_input("Telefono", value=ued.get("telefono", ""))
                    eem = e5.text_input("Correo", value=ued.get("email", ""))
                    eb1, eb2 = st.columns(2)
                    bco_ed_act = ued.get("banco", "")
                    idx_bco_ed = BANCOS_VENEZUELA.index(bco_ed_act) if bco_ed_act in BANCOS_VENEZUELA else 0
                    ebco = eb1.selectbox("Nombre del Banco", [""] + BANCOS_VENEZUELA, index=(idx_bco_ed + 1) if bco_ed_act in BANCOS_VENEZUELA else 0)
                    ecta = eb2.text_input("Nro. de Cuenta Bancaria", value=ued.get("cuenta", "")).strip()
                    e6, e7 = st.columns(2)
                    edbs = e6.number_input("Deuda Ini (Bs.)", value=float(ued.get("deuda_inicial") or 0.0), format="%.2f")
                    edusd = e7.number_input("Deuda Ini (USD)", value=float(ued.get("deuda_inicial_usd") or 0.0), format="%.2f")
                    nclave_u = st.text_input("Restablecer Clave Usuario (dejar vacio para conservar actual)", value="", type="password")
                    if st.form_submit_button("Actualizar Puesto", type="primary"):
                        epst_final = formatear_puesto_vehiculo(epst, etv)
                        if not epst_final or not enom.strip(): st.error("El numero de puesto y el nombre son obligatorios.")
                        else:
                            conn = get_conn()
                            existe_p = conn.execute("SELECT id FROM usuarios WHERE UPPER(puesto)=? AND id<>?", (epst_final, ued["id"])).fetchone()
                            if existe_p: conn.close(); st.error(f"Ya existe otro registro con el puesto {epst_final}.")
                            else:
                                if nclave_u.strip():
                                    conn.execute("UPDATE usuarios SET puesto=?, nombre=?, tipo_vehiculo=?, subtipo_vehiculo=?, marca_vehiculo=?, modelo_vehiculo=?, placa_vehiculo=?, edificio=?, cedula=?, telefono=?, email=?, banco=?, cuenta=?, deuda_inicial=?, deuda_inicial_usd=?, clave=? WHERE id=?", (epst_final, enom.strip(), etv, esub, emarca, emodelo, eplc, eedif, eced.strip(), etel.strip(), eem.strip(), ebco, ecta, edbs, edusd, hash_clave(nclave_u), ued["id"]))
                                else:
                                    conn.execute("UPDATE usuarios SET puesto=?, nombre=?, tipo_vehiculo=?, subtipo_vehiculo=?, marca_vehiculo=?, modelo_vehiculo=?, placa_vehiculo=?, edificio=?, cedula=?, telefono=?, email=?, banco=?, cuenta=?, deuda_inicial=?, deuda_inicial_usd=? WHERE id=?", (epst_final, enom.strip(), etv, esub, emarca, emodelo, eplc, eedif, eced.strip(), etel.strip(), eem.strip(), ebco, ecta, edbs, edusd, ued["id"]))
                                conn.execute("UPDATE mensualidades SET puesto=? WHERE usuario_id=?", (epst_final, ued["id"]))
                                conn.execute("UPDATE pagos SET puesto=? WHERE usuario_id=?", (epst_final, ued["id"]))
                                conn.commit(); conn.close(); recalcular_saldo_usuario(ued["id"]); limpiar_caches(); st.success(f"Puesto {epst_final} actualizado."); st.rerun()
            with col_del_u:
                st.write("**Eliminar Puesto**")
                st.caption(f"Elimina el puesto **{ued['puesto']}** ({ued['nombre']}) y sus movimientos asociados.")
                chk_del_u = st.checkbox("Confirmar eliminacion", key=f"chk_del_u_{ued['id']}")
                if st.button("Eliminar Puesto", disabled=not chk_del_u, use_container_width=True):
                    conn = get_conn()
                    conn.execute("DELETE FROM mensualidades WHERE usuario_id=?", (ued["id"],))
                    conn.execute("DELETE FROM pagos WHERE usuario_id=?", (ued["id"],))
                    conn.execute("DELETE FROM usuarios WHERE id=?", (ued["id"],))
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.warning(f"Puesto {ued['puesto']} eliminado.")
                    st.rerun()

    elif sec_a == "Facturacion y Deudas":
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        st.caption(f"Tasa BCV activa: Bs. {tbcv:,.2f} / USD")
        with st.form("f_fac"):
            c1, c2 = st.columns(2)
            per_f = fmt_periodo(c1.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y")).strip())
            mon_f = c2.selectbox("Moneda Base", ["USD", "BS"])
            c3, c4 = st.columns(2)
            t_c_def = float(cfg.get("tarifa_carro_usd") or 10.0)
            val_c = t_c_def if mon_f == "USD" else round(t_c_def * tbcv, 2)
            mc_f = c3.number_input("Tarifa Mensual CARRO", min_value=0.01, value=val_c, format="%.2f")
            t_m_def = float(cfg.get("tarifa_moto_usd") or 5.0)
            val_m = t_m_def if mon_f == "USD" else round(t_m_def * tbcv, 2)
            mm_f = c4.number_input("Tarifa Mensual MOTO", min_value=0.01, value=val_m, format="%.2f")
            dsc_f = st.text_input("Concepto", value="Cuota Mensual de Estacionamiento")

            if st.form_submit_button("Generar Facturacion Masiva"):
                if not per_f:
                    st.error("Indique periodo.")
                else:
                    conn = get_conn()
                    cur = conn.cursor()
                    uact = cur.execute("SELECT id, puesto, COALESCE(tipo_vehiculo,'Carro') AS tv FROM usuarios WHERE activo=1").fetchall()
                    ex = {r["usuario_id"] for r in cur.execute("SELECT usuario_id FROM mensualidades WHERE periodo=?", (per_f,)).fetchall()}

                    if mon_f == "USD":
                        c_usd = round(mc_f, 2)
                        c_bs = round(mc_f * tbcv, 2)
                        m_usd = round(mm_f, 2)
                        m_bs = round(mm_f * tbcv, 2)
                    else:
                        c_bs = round(mc_f, 2)
                        c_usd = round(mc_f / tbcv, 2) if tbcv > 0 else 0.0
                        m_bs = round(mm_f, 2)
                        m_usd = round(mm_f / tbcv, 2) if tbcv > 0 else 0.0

                    fem = datetime.now().strftime("%Y-%m-%d")
                    cc, cm, om = 0, 0, 0
                    for u in uact:
                        if u["id"] in ex:
                            om += 1
                            continue
                        is_moto = (u["tv"] == "Moto")
                        q_bs, q_usd = (m_bs, m_usd) if is_moto else (c_bs, c_usd)
                        if is_moto:
                            cm += 1
                        else:
                            cc += 1
                        cur.execute(
                            "INSERT INTO mensualidades (usuario_id,puesto,periodo,monto,monto_usd,tasa_aplicada,descripcion,fecha_emision,pagado) "
                            "VALUES (?,?,?,?,?,?,?,?,0)",
                            (u["id"], u["puesto"], per_f, q_bs, q_usd, tbcv, f"{dsc_f} ({'Moto' if is_moto else 'Carro'})", fem)
                        )
                        cur.execute(
                            "UPDATE usuarios SET saldo=COALESCE(saldo,0)+?, saldo_usd=COALESCE(saldo_usd,0)+? WHERE id=?",
                            (q_bs, q_usd, u["id"])
                        )
                    conn.commit()
                    conn.close()
                    st.success(f"Facturado {per_f}: {cc} Carros, {cm} Motos ({om} omitidos por duplicado).")
        st.divider()
        st.subheader("Gestion Manual de Deudas (Crear / Editar / Eliminar)")
        u_act = cached_query(_mandante=get_mandante_activo(), sql="SELECT id, puesto, nombre, COALESCE(tipo_vehiculo,'Carro') AS tv FROM usuarios WHERE activo=1 ORDER BY puesto")
        deudas_list = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM mensualidades ORDER BY id DESC LIMIT 250")
        with st.expander("1. Crear Deuda Manual Individual"):
            if u_act:
                ops_u = {f"{u['puesto']} ({u.get('tv','Carro')}) - {u['nombre']}": u for u in u_act}
                usel = ops_u[st.selectbox("Puesto", list(ops_u.keys()), key="sel_puesto_dm")]
                tarifa_auto_usd = float(cfg.get("tarifa_moto_usd") or 5.0) if usel.get("tv") == "Moto" else float(cfg.get("tarifa_carro_usd") or 10.0)
                st.caption(f"Tarifa configurada para {usel.get('tv','Carro')}: $ {tarifa_auto_usd:,.2f} USD (Bs. {tarifa_auto_usd * tbcv:,.2f})")
                with st.form("f_deuda_man"):
                    c1, c2, c3 = st.columns(3)
                    per_m = c1.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"))
                    mon_m = c2.selectbox("Moneda", ["USD", "BS"])
                    mto_m = c3.number_input("Monto", min_value=0.01, value=tarifa_auto_usd, format="%.2f")
                    desc_m = st.text_input("Concepto", value="Cargo Manual de Cobranza")
                    if st.form_submit_button("Guardar Deuda Manual"):
                        v_usd = round(mto_m, 2) if mon_m == "USD" else round(mto_m / tbcv, 2)
                        v_bs = round(mto_m * tbcv, 2) if mon_m == "USD" else round(mto_m, 2)
                        conn = get_conn()
                        conn.execute("INSERT INTO mensualidades (usuario_id,puesto,periodo,monto,monto_usd,tasa_aplicada,descripcion,fecha_emision,pagado) VALUES (?,?,?,?,?,?,?,?,0)", (usel["id"], usel["puesto"], fmt_periodo(per_m), v_bs, v_usd, tbcv, desc_m, datetime.now().strftime("%d/%m/%Y")))
                        conn.commit(); conn.close(); recalcular_saldo_usuario(usel["id"])
                        st.success("Deuda manual registrada."); limpiar_caches(); st.rerun()
        if deudas_list:
            ops_d = {f"#{d['id']} | Puesto {d['puesto']} | {fmt_periodo(d['periodo'])} | $ {float(d['monto_usd']):,.2f} - {d['descripcion']}": d for d in deudas_list}
            dsel = ops_d[st.selectbox("2. Seleccionar Deuda para Editar o Eliminar", list(ops_d.keys()))]
            with st.form("f_ed_deuda"):
                c1, c2, c3 = st.columns(3)
                ed_per = c1.text_input("Periodo (MM/AAAA)", value=fmt_periodo(dsel["periodo"]))
                ed_usd = c2.number_input("Monto USD", value=float(dsel["monto_usd"] or 0.0), format="%.2f")
                ed_bs = c3.number_input("Monto Bs.", value=float(dsel["monto"] or 0.0), format="%.2f")
                ed_desc = st.text_input("Concepto", value=dsel.get("descripcion", ""))
                ed_pag = st.selectbox("Estado", ["Pendiente", "Pagado"], index=1 if dsel.get("pagado") == 1 else 0)
                col_b1, col_b2 = st.columns(2)
                if col_b1.form_submit_button("Actualizar Deuda"):
                    conn = get_conn(); conn.execute("UPDATE mensualidades SET periodo=?, monto=?, monto_usd=?, descripcion=?, pagado=? WHERE id=?", (fmt_periodo(ed_per), ed_bs, ed_usd, ed_desc, 1 if ed_pag == "Pagado" else 0, dsel["id"])); conn.commit(); conn.close()
                    if dsel.get("usuario_id"): recalcular_saldo_usuario(dsel["usuario_id"])
                    st.success("Deuda actualizada."); limpiar_caches(); st.rerun()
                if col_b2.form_submit_button("Eliminar Deuda"):
                    conn = get_conn(); conn.execute("DELETE FROM mensualidades WHERE id=?", (dsel["id"],)); conn.commit(); conn.close()
                    if dsel.get("usuario_id"): recalcular_saldo_usuario(dsel["usuario_id"])
                    st.warning("Deuda eliminada."); limpiar_caches(); st.rerun()

    elif sec_a == "Validacion de Pagos":
        vp1, vp2, vp3 = st.columns(3)
        fe_p = vp1.selectbox("Estado", ["Pendiente", "Aprobado", "Rechazado", "Todos"])
        fp_p = vp2.text_input("Periodo (Opcional)", placeholder="2026-12").strip()
        fq_p = vp3.text_input("Puesto o Ref. (Opcional)").strip().upper()

        sql_p = "SELECT p.*, u.nombre AS nu, u.email AS eu, COALESCE(u.tipo_vehiculo,'Carro') AS tv FROM pagos p LEFT JOIN usuarios u ON p.usuario_id=u.id WHERE 1=1"
        prm = []
        if fe_p != "Todos":
            sql_p += " AND p.estado=?"
            prm.append(fe_p)
        if fp_p:
            sql_p += " AND p.periodo=?"
            prm.append(fp_p)
        if fq_p:
            sql_p += " AND (UPPER(p.puesto) LIKE ? OR UPPER(p.referencia) LIKE ?)"
            prm.extend([f"%{fq_p}%", f"%{fq_p}%"])
        sql_p += " ORDER BY p.id DESC LIMIT 50"

        conn = get_conn()
        plista = conn.execute(sql_p, prm).fetchall()
        conn.close()

        if not plista:
            st.info("Sin registros para esos filtros.")
        for p in plista:
            pr = dict(p)
            with st.container(border=True):
                st.write(f"**Puesto:** {pr['puesto']} ({pr['tv']}) — {pr.get('nu', '')} ({pr.get('eu', '')}) | **Estado:** `{pr['estado']}`")
                st.write(f"**Periodo:** {pr['periodo']} | **Fecha:** {pr['fecha_pago']} | **Ref:** `{pr['referencia']}` | **Monto:** Bs. {float(pr['monto']):,.2f} ($ {float(pr['monto_usd']):,.2f}) | **Banco:** {pr['banco_origen']}")
                if pr.get("comprobante_url"):
                    if str(pr["comprobante_url"]).startswith("IMG_B64:"):
                        with st.expander("Ver Foto del Comprobante Adjunto"):
                            st.image(base64.b64decode(pr["comprobante_url"][8:]), width=360)
                    else:
                        st.markdown(f"[Ver Comprobante]({pr['comprobante_url']})")
                if pr["estado"] == "Pendiente":
                    _ref_p = "".join(ch for ch in str(pr.get("referencia", "")) if ch.isdigit())
                    _mto_p = round(float(pr.get("monto") or 0), 2)
                    _conn_m = get_conn()
                    _cands_mb = []
                    if len(_ref_p) >= 4:
                        _cands_mb = [dict(x) for x in _conn_m.execute(
                            "SELECT * FROM movimientos_bancarios WHERE tipo='Credito' AND (referencia LIKE ? OR ? LIKE '%' || referencia || '%')",
                            (f"%{_ref_p}%", _ref_p)
                        ).fetchall()]
                    _conn_m.close()
                    if _cands_mb:
                        _best = min(_cands_mb, key=lambda x: abs(float(x.get("monto_bs") or 0) - _mto_p))
                        _dif_b = round(float(_best.get("monto_bs") or 0) - _mto_p, 2)
                        _ya_conc = int(_best.get("conciliado") or 0) == 1
                        if _ya_conc:
                            st.warning(f"Verificacion en Libro Bancario: Ref. `{_best['referencia']}` del {fmt_fecha(_best['fecha'])} por Bs. {float(_best['monto_bs']):,.2f} YA FUE CONCILIADA con otro pago (#{_best.get('pago_id')}).")
                        elif abs(_dif_b) <= 0.50:
                            st.success(f"Verificacion en Libro Bancario: COINCIDENCIA EXACTA | Fecha Banco: {fmt_fecha(_best['fecha'])} | Ref: `{_best['referencia']}` | Abono Banco: Bs. {float(_best['monto_bs']):,.2f} (Dif: Bs. {_dif_b:,.2f})")
                        else:
                            st.warning(f"Verificacion en Libro Bancario: REFERENCIA COINCIDE CON DIFERENCIA DE MONTO | Fecha Banco: {fmt_fecha(_best['fecha'])} | Abono Banco: Bs. {float(_best['monto_bs']):,.2f} vs Reportado: Bs. {_mto_p:,.2f} (Dif: Bs. {_dif_b:,.2f})")
                    else:
                        st.info("Verificacion en Libro Bancario: Sin coincidencia registrada aun en Movimientos Bancarios para esta referencia.")
                    c1, c2 = st.columns([1, 2])
                    if c1.button("Aprobar y Enviar Recibo", key=f"a_{pr['id']}", type="primary"):
                        ok, msg = aprobar_pago(pr["id"], cfg)
                        if ok:
                            st.success(msg)
                        else:
                            st.error(msg)
                        limpiar_caches(); st.rerun()
                    mot = c2.text_input("Motivo rechazo", key=f"m_{pr['id']}")
                    if c2.button("Rechazar", key=f"r_{pr['id']}"):
                        ok, msg = rechazar_pago(pr["id"], mot.strip() or "Referencia no verificada.", cfg)
                        st.warning(msg)
                        limpiar_caches(); st.rerun()
                else:
                    if st.button("Anular / Eliminar este Pago y Recalcular Saldo", key=f"delp_{pr['id']}"):
                        conn = get_conn()
                        conn.execute("DELETE FROM pagos WHERE id=?", (pr["id"],))
                        conn.commit()
                        conn.close()
                        if pr.get("usuario_id"):
                            recalcular_saldo_usuario(pr["usuario_id"])
                        limpiar_caches()
                        st.warning("Pago eliminado y saldo recalculado.")
                        st.rerun()

    elif sec_a == "Gastos y Egresos":
        st.subheader("Control y Totalizacion de Gastos por Periodo")
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        gastos_db = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM gastos ORDER BY id DESC")
        per_f_g = st.text_input("Filtrar Gastos por Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y")).strip()
        g_filt = [g for g in gastos_db if not per_f_g or fmt_periodo(per_f_g) == fmt_periodo(g["periodo"])]
        c1, c2 = st.columns(2)
        c1.metric("Total Gastos Periodo (Bs.)", f"Bs. {sum(float(x['monto'] or 0) for x in g_filt):,.2f}")
        c2.metric("Total Gastos Periodo (USD)", f"$ {sum(float(x['monto_usd'] or 0) for x in g_filt):,.2f}")
        if g_filt:
            st.dataframe(pd.DataFrame(g_filt)[["id", "fecha", "periodo", "categoria", "descripcion", "proveedor", "metodo_pago", "referencia", "monto", "monto_usd"]], use_container_width=True, hide_index=True)
        with st.expander("1. Registrar Nuevo Gasto"):
            with st.form("f_new_gasto", clear_on_submit=True):
                g1, g2, g3 = st.columns(3)
                gfch = g1.date_input("Fecha", value=datetime.now(), format="DD/MM/YYYY")
                gper = g2.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"))
                gcat = g3.selectbox("Categoria", CATEGORIAS_GASTO)
                g4, g5 = st.columns([2, 1])
                gdesc = g4.text_input("Descripcion del Gasto")
                gprov = g5.text_input("Proveedor / Beneficiario")
                g6, g7, g8 = st.columns(3)
                gmet = g6.selectbox("Como se Pago", METODOS_PAGO)
                gref = g7.text_input("Referencia")
                gmon = g8.selectbox("Moneda", ["BS", "USD"])
                gmto = st.number_input("Monto", min_value=0.01, value=10.0, format="%.2f")
                if st.form_submit_button("Guardar Gasto", type="primary"):
                    if not gdesc.strip() or not gper.strip():
                        st.error("Indique la descripcion y el periodo del gasto.")
                    else:
                        g_bs = round(gmto, 2) if gmon == "BS" else round(gmto * tbcv, 2)
                        g_usd = round(gmto / tbcv, 2) if gmon == "BS" else round(gmto, 2)
                        fch_str = gfch.strftime("%d/%m/%Y")
                        per_str = fmt_periodo(gper)
                        conn = get_conn()
                        dup = conn.execute(
                            "SELECT id FROM gastos WHERE fecha=? AND periodo=? AND LOWER(TRIM(descripcion))=LOWER(TRIM(?)) AND TRIM(referencia)=TRIM(?) AND ABS(monto - ?) < 0.01 LIMIT 1",
                            (fch_str, per_str, gdesc, gref, g_bs)
                        ).fetchone()
                        if dup:
                            conn.close()
                            st.warning("Este gasto ya fue registrado anteriormente (registro duplicado bloqueado).")
                        else:
                            conn.execute(
                                "INSERT INTO gastos (fecha,periodo,categoria,descripcion,proveedor,metodo_pago,referencia,moneda,monto,monto_usd,tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (fch_str, per_str, gcat, gdesc.strip(), gprov.strip(), gmet, gref.strip(), gmon, g_bs, g_usd, tbcv)
                            )
                            conn.commit()
                            conn.close()
                            limpiar_caches()
                            st.success("Gasto registrado correctamente.")
                            st.rerun()
        if gastos_db:
            ops_g = {f"#{g['id']} | {fmt_fecha(g['fecha'])} ({fmt_periodo(g['periodo'])}) | $ {float(g['monto_usd']):,.2f} - {g['descripcion']}": g for g in gastos_db}
            gsel = ops_g[st.selectbox("2. Editar o Eliminar Gasto", list(ops_g.keys()))]
            with st.form("f_ed_gasto"):
                e1, e2, e3 = st.columns(3)
                eg_per = e1.text_input("Periodo (MM/AAAA)", value=fmt_periodo(gsel["periodo"]))
                eg_cat = e2.selectbox("Categoria", CATEGORIAS_GASTO, index=CATEGORIAS_GASTO.index(gsel["categoria"]) if gsel.get("categoria") in CATEGORIAS_GASTO else 0)
                eg_met = e3.selectbox("Como se Pago", METODOS_PAGO, index=METODOS_PAGO.index(gsel["metodo_pago"]) if gsel.get("metodo_pago") in METODOS_PAGO else 0)
                ed1, ed2, ed3 = st.columns([2, 1, 1])
                eg_desc = ed1.text_input("Descripcion", value=gsel.get("descripcion", ""))
                eg_prov = ed2.text_input("Proveedor", value=gsel.get("proveedor", ""))
                eg_ref = ed3.text_input("Referencia", value=gsel.get("referencia", ""))
                e4, e5 = st.columns(2)
                eg_bs = e4.number_input("Monto Bs.", value=float(gsel["monto"] or 0.0), format="%.2f")
                eg_usd = e5.number_input("Monto USD", value=float(gsel["monto_usd"] or 0.0), format="%.2f")
                b1, b2 = st.columns(2)
                if b1.form_submit_button("Actualizar Gasto"):
                    conn = get_conn()
                    conn.execute("UPDATE gastos SET periodo=?, categoria=?, metodo_pago=?, referencia=?, descripcion=?, proveedor=?, monto=?, monto_usd=? WHERE id=?", (fmt_periodo(eg_per), eg_cat, eg_met, eg_ref, eg_desc, eg_prov, eg_bs, eg_usd, gsel["id"]))
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.success("Gasto actualizado.")
                    st.rerun()
                if b2.form_submit_button("Eliminar Gasto"):
                    conn = get_conn(); conn.execute("DELETE FROM gastos WHERE id=?", (gsel["id"],)); conn.commit(); conn.close(); st.warning("Gasto eliminado."); limpiar_caches(); st.rerun()
    elif sec_a == "Nomina y RRHH":
        st.subheader("Gestion de Nomina, Antiguedad y Vacaciones (LOTTT)")
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        t1, t2, t3, t4 = st.tabs(["1. Empleados", "2. Recibo de Nomina", "3. Vacaciones y Feriados", "4. Prestaciones Sociales (Art. 142)"])
        with t1:
            with st.expander("Registrar Nuevo Empleado", expanded=True):
                with st.form("f_nemp", clear_on_submit=True):
                    c1, c2, c3, c4 = st.columns(4)
                    eced = c1.text_input("Cedula").strip().upper()
                    enom = c2.text_input("Nombre").strip()
                    ecar = c3.text_input("Cargo", value="Vigilante").strip()
                    eing = c4.date_input("Ingreso", value=datetime.now(), format="DD/MM/YYYY")
                    s1, s2, s3 = st.columns(3)
                    esue = s1.number_input("Sueldo (USD)", min_value=0.0, value=150.0, format="%.2f")
                    ebon = s2.number_input("Bono (USD)", min_value=0.0, value=50.0, format="%.2f")
                    eces = s3.number_input("Cestaticket (USD)", min_value=0.0, value=40.0, format="%.2f")
                    if st.form_submit_button("Guardar Empleado", type="primary"):
                        if eced and enom:
                            try:
                                conn = get_conn()
                                conn.execute("INSERT INTO empleados (cedula,nombre,cargo,fecha_ingreso,sueldo_base_usd,bono_usd,cestaticket_usd,activo) VALUES (?,?,?,?,?,?,?,1)", (eced, enom, ecar, eing.strftime("%d/%m/%Y"), esue, ebon, eces))
                                conn.commit(); conn.close(); limpiar_caches(); st.success("Empleado guardado."); st.rerun()
                            except Exception:
                                st.error("Ya existe un empleado con esa cedula.")
                        else:
                            st.error("Cedula y nombre son obligatorios.")

            emps = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM empleados ORDER BY activo DESC, nombre ASC")
            if emps:
                df_e = pd.DataFrame(emps)[["cedula","nombre","cargo","fecha_ingreso","sueldo_base_usd","bono_usd","cestaticket_usd","activo"]].copy()
                df_e["activo"] = df_e["activo"].apply(lambda x: "Activo" if x == 1 else "Egresado")
                st.dataframe(df_e, use_container_width=True, hide_index=True)

                st.markdown("#### Editar o Eliminar Empleado")
                ops_ed = {f"{e['cedula']} - {e['nombre']} ({'Activo' if e['activo']==1 else 'Egresado'})": e for e in emps}
                eed = ops_ed[st.selectbox("Seleccionar Empleado", list(ops_ed.keys()), key="sel_ed_emp")]
                cfe, cde = st.columns([3, 1])
                with cfe:
                    with st.form(f"frm_ed_{eed['id']}"):
                        u1, u2, u3, u4 = st.columns(4)
                        uced = u1.text_input("Cedula", value=eed["cedula"]).strip().upper()
                        unom = u2.text_input("Nombre", value=eed["nombre"]).strip()
                        ucar = u3.text_input("Cargo", value=eed["cargo"]).strip()
                        try:
                            fid = datetime.strptime(str(eed["fecha_ingreso"])[:10], "%d/%m/%Y").date()
                        except Exception:
                            fid = datetime.now().date()
                        uing = u4.date_input("Ingreso", value=fid, format="DD/MM/YYYY")
                        u5, u6, u7, u8 = st.columns(4)
                        usue = u5.number_input("Sueldo (USD)", min_value=0.0, value=float(eed["sueldo_base_usd"] or 0), format="%.2f")
                        ubon = u6.number_input("Bono (USD)", min_value=0.0, value=float(eed["bono_usd"] or 0), format="%.2f")
                        uces = u7.number_input("Cestaticket (USD)", min_value=0.0, value=float(eed["cestaticket_usd"] or 0), format="%.2f")
                        uact = u8.selectbox("Estatus", ["Activo", "Egresado"], index=0 if eed["activo"] == 1 else 1)
                        if st.form_submit_button("Actualizar Empleado", type="primary"):
                            conn = get_conn()
                            if conn.execute("SELECT id FROM empleados WHERE UPPER(cedula)=? AND id<>?", (uced, eed["id"])).fetchone():
                                conn.close(); st.error("Cedula duplicada.")
                            else:
                                conn.execute("UPDATE empleados SET cedula=?,nombre=?,cargo=?,fecha_ingreso=?,sueldo_base_usd=?,bono_usd=?,cestaticket_usd=?,activo=? WHERE id=?", (uced, unom, ucar, uing.strftime("%d/%m/%Y"), usue, ubon, uces, 1 if uact=="Activo" else 0, eed["id"]))
                                conn.commit(); conn.close(); limpiar_caches(); st.success("Actualizado."); st.rerun()
                with cde:
                    st.write("**Eliminar**")
                    chk_d = st.checkbox("Confirmar", key=f"ck_de_{eed['id']}")
                    if st.button("Eliminar Empleado", disabled=not chk_d, use_container_width=True, key=f"bt_de_{eed['id']}"):
                        conn = get_conn(); conn.execute("DELETE FROM empleados WHERE id=?", (eed["id"],)); conn.commit(); conn.close(); limpiar_caches(); st.rerun()

        with t2:
            emps_n = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM empleados WHERE activo=1 ORDER BY nombre")
            if emps_n:
                ops_n = {f"{e['cedula']} - {e['nombre']}": e for e in emps_n}
                ep = ops_n[st.selectbox("Trabajador", list(ops_n.keys()), key="sen")]
                c1, c2 = st.columns(2)
                pnom = fmt_periodo(c1.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"), key="pnm"))
                tnom = c2.selectbox("Tipo Pago", ["Quincena 1 (50%)", "Quincena 2 (50%)", "Mes Completo (100%)", "Solo Cestaticket"], key="tnm")
                fac = 0.5 if "Quincena" in tnom else (0.0 if tnom == "Solo Cestaticket" else 1.0)
                sbs = round(float(ep["sueldo_base_usd"]) * fac * tbcv, 2)
                bbs = round(float(ep["bono_usd"]) * fac * tbcv, 2)
                cbs = round(float(ep["cestaticket_usd"]) * (1.0 if tnom != "Quincena 1 (50%)" else 0.0) * tbcv, 2)
                ded_sug = round(sbs * 0.055, 2)

                with st.form(f"frm_nom_{ep['id']}_{tnom}"):
                    f1, f2 = st.columns(2)
                    dbs = f1.number_input("Deducciones Bs. (IVSS/FAOV/RPE)", min_value=0.0, value=ded_sug, format="%.2f")
                    rgas = f2.checkbox("Contabilizar en Gastos y Egresos al cerrar", value=True)
                    nbs = round(sbs + bbs + cbs - dbs, 2)
                    nusd = round(nbs / tbcv, 2) if tbcv > 0 else 0.0
                    if st.form_submit_button("1. Previsualizar Nomina antes de Cerrar"):
                        st.session_state["prev_nom_data"] = {"ep": dict(ep), "pnom": pnom, "tnom": tnom, "sbs": sbs, "bbs": bbs, "cbs": cbs, "dbs": dbs, "nbs": nbs, "nusd": nusd, "rgas": rgas, "tbcv": tbcv}

                pvn = st.session_state.get("prev_nom_data")
                if pvn and pvn["ep"]["id"] == ep["id"] and pvn["pnom"] == pnom and pvn["tnom"] == tnom:
                    with st.container(border=True):
                        st.markdown("##### Vista Previa de Liquidacion de Nomina (Sin Contabilizar Aun)")
                        st.dataframe(pd.DataFrame([
                            {"Concepto": "Sueldo Base", "Tipo": "Asignacion", "Monto Bs.": pvn["sbs"]},
                            {"Concepto": "Bono Especial", "Tipo": "Asignacion", "Monto Bs.": pvn["bbs"]},
                            {"Concepto": "Cestaticket Socialista", "Tipo": "Asignacion", "Monto Bs.": pvn["cbs"]},
                            {"Concepto": "Deducciones Legales (IVSS/FAOV/RPE)", "Tipo": "Deduccion", "Monto Bs.": -pvn["dbs"]},
                            {"Concepto": "NETO A PAGAR", "Tipo": "Total", "Monto Bs.": pvn["nbs"]}
                        ]), use_container_width=True, hide_index=True)
                        st.caption(f"Trabajador: **{pvn['ep']['nombre']}** ({pvn['ep']['cedula']}) | Periodo: **{pvn['pnom']}** ({pvn['tnom']}) | Equivalente: **$ {pvn['nusd']:,.2f} USD** | Cruce con Gastos: **{'SI' if pvn['rgas'] else 'NO'}**")
                        b_p1, b_p2, b_p3 = st.columns([1.4, 2, 1])
                        mock_r = {"id": 0, "empleado_id": pvn["ep"]["id"], "cedula": pvn["ep"]["cedula"], "nombre": pvn["ep"]["nombre"], "cargo": pvn["ep"]["cargo"], "periodo": pvn["pnom"], "fecha_emision": datetime.now().strftime("%d/%m/%Y"), "tasa_bcv": pvn["tbcv"], "sueldo_bs": pvn["sbs"], "bono_bs": pvn["bbs"], "cestaticket_bs": pvn["cbs"], "deducciones_bs": pvn["dbs"], "neto_bs": pvn["nbs"], "neto_usd": pvn["nusd"], "tipo_pago": pvn["tnom"]}
                        b_p1.download_button("Descargar Borrador PDF", generar_recibo_nomina_pdf(mock_r, cfg), f"Borrador_Nomina_{pvn['ep']['cedula']}.pdf", "application/pdf", use_container_width=True)
                        if b_p2.button("2. Confirmar Cierre, Contabilizar y Emitir PDF", type="primary", use_container_width=True, key="btn_cierre_nom_ok"):
                            conn = get_conn(); cur = conn.cursor()
                            dup = cur.execute("SELECT id FROM recibos_nomina WHERE cedula=? AND periodo=? AND tipo_pago=?", (pvn["ep"]["cedula"], pvn["pnom"], pvn["tnom"])).fetchone()
                            if dup:
                                conn.close()
                                st.warning(f"Ya existe el recibo NOM-{dup[0]:04d} para {pvn['ep']['nombre']} ({pvn['tnom']} - {pvn['pnom']}). Eliminalo abajo si deseas reemitirlo.")
                            else:
                                fh = datetime.now().strftime("%d/%m/%Y")
                                cur.execute("INSERT INTO recibos_nomina (empleado_id,cedula,nombre,cargo,periodo,fecha_emision,tasa_bcv,sueldo_bs,bono_bs,cestaticket_bs,deducciones_bs,neto_bs,neto_usd,tipo_pago) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pvn["ep"]["id"], pvn["ep"]["cedula"], pvn["ep"]["nombre"], pvn["ep"]["cargo"], pvn["pnom"], fh, pvn["tbcv"], pvn["sbs"], pvn["bbs"], pvn["cbs"], pvn["dbs"], pvn["nbs"], pvn["nusd"], pvn["tnom"]))
                                if pvn["rgas"] and pvn["nbs"] > 0:
                                    cur.execute("INSERT INTO gastos (fecha,periodo,categoria,descripcion,proveedor,metodo_pago,banco_origen,referencia,moneda,monto,monto_usd,tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (fh, pvn["pnom"], "Vigilancia y Seguridad", f"Nomina {pvn['tnom']} - {pvn['ep']['nombre']}", pvn["ep"]["nombre"], "Transferencia", "", "", "BS", pvn["nbs"], pvn["nusd"], pvn["tbcv"]))
                                conn.commit(); conn.close(); limpiar_caches()
                                st.session_state.pop("prev_nom_data", None)
                                st.success(f"Cierre completado: Recibo emitido y contabilizado para {pvn['ep']['nombre']}.")
                                st.rerun()
                        if b_p3.button("Cancelar Vista Previa", use_container_width=True, key="btn_canc_prev_nom"):
                            st.session_state.pop("prev_nom_data", None)
                            st.rerun()

            recs = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM recibos_nomina ORDER BY id DESC LIMIT 40")
            if recs:
                st.markdown("#### Recibos Emitidos")
                for r in recs:
                    c1, c2, c3 = st.columns([4, 1, 1])
                    c1.write(f"**NOM-{r['id']:04d}** | {r['nombre']} ({r['cedula']}) | {r['tipo_pago']} ({r['periodo']}) | **Bs. {float(r['neto_bs']):,.2f}**")
                    c2.download_button("PDF", generar_recibo_nomina_pdf(r, cfg), f"Nomina_{r['cedula']}_{r['id']}.pdf", "application/pdf", key=f"pn_{r['id']}")
                    if c3.button("Eliminar", key=f"del_nom_{r['id']}"):
                        conn = get_conn()
                        conn.execute("DELETE FROM recibos_nomina WHERE id=?", (r["id"],))
                        conn.commit(); conn.close(); limpiar_caches()
                        st.rerun()
        with t3:
            _ = obtener_feriados_set()
            with st.expander("Calendario de Dias Feriados (Excluidos en calculo de regreso)", expanded=False):
                fc1, fc2, fc3 = st.columns([2, 3, 1])
                nf_dt = fc1.date_input("Fecha Feriado", value=datetime.now(), format="DD/MM/YYYY", key="inp_fer_dt")
                nf_ds = fc2.text_input("Descripcion", placeholder="Ej. Lunes de Carnaval", key="inp_fer_dsc").strip()
                if fc3.button("Agregar", use_container_width=True, key="btn_add_fer"):
                    conn = get_conn(); conn.execute("INSERT OR IGNORE INTO feriados_rrhh (fecha, descripcion) VALUES (?, ?)", (nf_dt.strftime("%d/%m/%Y"), nf_ds or "Feriado")); conn.commit(); conn.close(); limpiar_caches(); st.rerun()
                fdb = cached_query(_mandante=get_mandante_activo(), sql="SELECT id, fecha, descripcion FROM feriados_rrhh ORDER BY substr(fecha,7,4) DESC, substr(fecha,4,2) ASC, substr(fecha,1,2) ASC")
                if fdb:
                    st.dataframe(pd.DataFrame(fdb)[["fecha", "descripcion"]], use_container_width=True, hide_index=True)
                    ops_f = {f"{x['fecha']} - {x['descripcion']}": x["id"] for x in fdb}
                    fd1, fd2 = st.columns([3, 1])
                    fds = fd1.selectbox("Quitar feriado", list(ops_f.keys()), key="sel_del_fer")
                    if fd2.button("Eliminar Feriado", use_container_width=True, key="btn_del_fer"):
                        conn = get_conn(); conn.execute("DELETE FROM feriados_rrhh WHERE id=?", (ops_f[fds],)); conn.commit(); conn.close(); limpiar_caches(); st.rerun()
            emps_l = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM empleados WHERE activo=1 ORDER BY nombre")
            if emps_l:
                ops_l = {f"{e['cedula']} - {e['nombre']} ({e['fecha_ingreso']})": e for e in emps_l}
                el = ops_l[st.selectbox("Trabajador", list(ops_l.keys()), key="sel_lt")]
                c = calcular_beneficios_lottt(el["fecha_ingreso"], float(el["sueldo_base_usd"]) * tbcv, float(el["bono_usd"]) * tbcv)
                k1, k2, k3 = st.columns(3)
                k1.metric("Antiguedad", f"{c['anios']}a {c['meses']}m {c['dias']}d")
                k2.metric("Prestaciones Art. 142", f"Bs. {max(c['pg'], c['pr']):,.2f}")
                k3.metric("Vacaciones + Bono", f"Bs. {c['tv']:,.2f}", f"{c['dv']} dias")
                st.write(f"Garantia ({c['dg']}d): Bs. {c['pg']:,.2f} | Retroactivo: Bs. {c['pr']:,.2f} | Vacaciones ({c['dv']}d): Bs. {c['mv']:,.2f} | Bono Vac. ({c['dbv']}d): Bs. {c['mbv']:,.2f}")

                st.divider()
                st.markdown("#### Programacion y Liquidacion de Vacaciones (Art. 190 LOTTT)")
                if int(c["anios"]) < 1:
                    st.warning(f"A **{el['nombre']}** aun no le corresponden vacaciones anuales (Art. 190 LOTTT requiere **1 ano de servicio ininterrumpido**; antiguedad actual: **{c['meses']} meses y {c['dias']} dias**). Si el trabajador egresa antes del ano, las vacaciones fraccionadas (Art. 196 LOTTT) se liquidan en la pestaña **4. Prestaciones Sociales**.")
                else:
                    dv_l, dbv_l = int(c["dv"]), int(c["dbv"])
                    snd_l = ((float(el["sueldo_base_usd"]) + float(el["bono_usd"])) * tbcv) / 30.0
                    mv_l, mbv_l = round(dv_l * snd_l, 2), round(dbv_l * snd_l, 2)
                    tv_bs = round(mv_l + mbv_l, 2)
                    tv_usd = round(tv_bs / tbcv, 2) if tbcv > 0 else 0.0

                    fv1, fv2, fv3 = st.columns(3)
                    f_sal = fv1.date_input("Dia de Inicio / Disfrute", value=datetime.now(), format="DD/MM/YYYY", key=f"f_vi_{el['id']}")
                    f_ic, f_rc = calcular_fechas_vacaciones(f_sal, dv_l)
                    f_reg = fv2.date_input("Dia de Regreso / Reintegro", value=f_rc, format="DD/MM/YYYY", key=f"f_vr_{el['id']}")
                    anio_s = max(int(c["anios"]), 1)
                    fv3.metric("Periodo Vacacional", f"Ano {anio_s}", f"{dv_l} habiles + {dbv_l} bono")

                    st.info(f"**Disfrute:** {f_ic.strftime('%d/%m/%Y')} | **Regreso:** {f_reg.strftime('%d/%m/%Y')} | **Total a Liquidar:** Bs. {tv_bs:,.2f} ($ {tv_usd:,.2f} USD)")

                    with st.form(f"frm_lv_{el['id']}"):
                        rg_v = st.checkbox("Contabilizar liquidacion en Gastos y Egresos al cerrar", value=True)
                        if st.form_submit_button("1. Previsualizar Vacaciones antes de Cerrar"):
                            st.session_state["prev_vac_data"] = {"el": dict(el), "anio_s": anio_s, "dv_l": dv_l, "dbv_l": dbv_l, "fi_s": f_ic.strftime("%d/%m/%Y"), "fr_s": f_reg.strftime("%d/%m/%Y"), "mv_l": mv_l, "mbv_l": mbv_l, "tv_bs": tv_bs, "tv_usd": tv_usd, "rg_v": rg_v, "tbcv": tbcv}

                    pvv = st.session_state.get("prev_vac_data")
                    if pvv and pvv["el"]["id"] == el["id"] and pvv["anio_s"] == anio_s:
                        with st.container(border=True):
                            st.markdown("##### Vista Previa de Liquidacion de Vacaciones (Sin Contabilizar Aun)")
                            st.dataframe(pd.DataFrame([
                                {"Concepto": f"Dias de Disfrute Vacacional ({pvv['dv_l']} dias habiles)", "Monto Bs.": pvv["mv_l"]},
                                {"Concepto": f"Bono Vacacional Art. 192 LOTTT ({pvv['dbv_l']} dias)", "Monto Bs.": pvv["mbv_l"]},
                                {"Concepto": "TOTAL LIQUIDACION VACACIONES", "Monto Bs.": pvv["tv_bs"]}
                            ]), use_container_width=True, hide_index=True)
                            st.caption(f"Trabajador: **{pvv['el']['nombre']}** | Ano Servicio: **{pvv['anio_s']}** | Disfrute: **{pvv['fi_s']}** al **{pvv['fr_s']}** | Total: **$ {pvv['tv_usd']:,.2f} USD** | Cruce con Gastos: **{'SI' if pvv['rg_v'] else 'NO'}**")
                            bv1, bv2, bv3 = st.columns([1.4, 2, 1])
                            clc_prev_v = {"anios": pvv["anio_s"], "meses": 0, "dias": 0, "dv": pvv["dv_l"], "dbv": pvv["dbv_l"], "mv": pvv["mv_l"], "mbv": pvv["mbv_l"], "tv": pvv["tv_bs"]}
                            bv1.download_button("Descargar Borrador PDF", generar_recibo_vacaciones_pdf(pvv["el"], clc_prev_v, pvv["tbcv"], cfg, pvv["fi_s"], pvv["fr_s"], 0), f"Borrador_Vacaciones_{pvv['el']['cedula']}.pdf", "application/pdf", use_container_width=True)
                            if bv2.button("2. Confirmar Cierre, Contabilizar y Emitir PDF", type="primary", use_container_width=True, key="btn_cierre_vac_ok"):
                                conn = get_conn(); cur = conn.cursor()
                                dup = cur.execute("SELECT id FROM vacaciones_liquidadas WHERE cedula=? AND anio_servicio=?", (pvv["el"]["cedula"], pvv["anio_s"])).fetchone()
                                if dup:
                                    conn.close()
                                    st.warning(f"Ya existe VAC-{dup[0]:04d} para {pvv['el']['nombre']} (Ano {pvv['anio_s']}). Elimina la abajo si deseas reemitirla.")
                                else:
                                    fh_e, per_e = datetime.now().strftime("%d/%m/%Y"), datetime.now().strftime("%m/%Y")
                                    cur.execute("INSERT INTO vacaciones_liquidadas (empleado_id,cedula,nombre,cargo,anio_servicio,dias_disfrute,dias_bono,fecha_inicio,fecha_regreso,fecha_emision,tasa_bcv,monto_vac_bs,monto_bono_bs,total_bs,total_usd) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pvv["el"]["id"], pvv["el"]["cedula"], pvv["el"]["nombre"], pvv["el"]["cargo"], pvv["anio_s"], pvv["dv_l"], pvv["dbv_l"], pvv["fi_s"], pvv["fr_s"], fh_e, pvv["tbcv"], pvv["mv_l"], pvv["mbv_l"], pvv["tv_bs"], pvv["tv_usd"]))
                                    if pvv["rg_v"] and pvv["tv_bs"] > 0:
                                        cur.execute("INSERT INTO gastos (fecha,periodo,categoria,descripcion,proveedor,metodo_pago,banco_origen,referencia,moneda,monto,monto_usd,tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (fh_e, per_e, "Vigilancia y Seguridad", f"Liquidacion Vacaciones Ano {pvv['anio_s']} ({pvv['fi_s']} al {pvv['fr_s']}) - {pvv['el']['nombre']}", pvv["el"]["nombre"], "Transferencia", "", "", "BS", pvv["tv_bs"], pvv["tv_usd"], pvv["tbcv"]))
                                    conn.commit(); conn.close(); limpiar_caches()
                                    st.session_state.pop("prev_vac_data", None)
                                    st.success(f"Vacaciones cerradas y contabilizadas para {pvv['el']['nombre']}.")
                                    st.rerun()
                            if bv3.button("Cancelar Vista Previa", use_container_width=True, key="btn_canc_prev_vac"):
                                st.session_state.pop("prev_vac_data", None)
                                st.rerun()

                _c_v = get_conn(); _c_v.execute("""CREATE TABLE IF NOT EXISTS vacaciones_liquidadas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, anio_servicio INTEGER, dias_disfrute INTEGER, dias_bono INTEGER, fecha_inicio TEXT, fecha_regreso TEXT, fecha_emision TEXT, tasa_bcv REAL DEFAULT 1.0, monto_vac_bs REAL DEFAULT 0.0, monto_bono_bs REAL DEFAULT 0.0, total_bs REAL DEFAULT 0.0, total_usd REAL DEFAULT 0.0)"""); _c_v.commit(); _c_v.close()
                liqs = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM vacaciones_liquidadas ORDER BY id DESC LIMIT 30")
                if liqs:
                    st.markdown("#### Liquidaciones de Vacaciones Emitidas")
                    for lq in liqs:
                        lc1, lc2, lc3 = st.columns([4, 1, 1])
                        lc1.write(f"**VAC-{lq['id']:04d}** | {lq['nombre']} ({lq['cedula']}) | Ano {lq['anio_servicio']} | Disfrute: **{lq['fecha_inicio']}** | Regreso: **{lq['fecha_regreso']}** | **Bs. {float(lq['total_bs']):,.2f}**")
                        emp_l = {"nombre": lq["nombre"], "cedula": lq["cedula"], "cargo": lq["cargo"], "fecha_ingreso": el.get("fecha_ingreso", "")}
                        clc_l = {"anios": lq["anio_servicio"], "meses": 0, "dias": 0, "dv": lq["dias_disfrute"], "dbv": lq["dias_bono"], "mv": lq["monto_vac_bs"], "mbv": lq["monto_bono_bs"], "tv": lq["total_bs"]}
                        lc2.download_button("PDF", generar_recibo_vacaciones_pdf(emp_l, clc_l, float(lq["tasa_bcv"] or tbcv), cfg, lq["fecha_inicio"], lq["fecha_regreso"], lq["id"]), f"Vacaciones_{lq['cedula']}_{lq['id']}.pdf", "application/pdf", key=f"dl_v_{lq['id']}")
                        if lc3.button("Eliminar", key=f"del_v_{lq['id']}"):
                            conn = get_conn()
                            conn.execute("DELETE FROM vacaciones_liquidadas WHERE id=?", (lq["id"],))
                            conn.commit(); conn.close(); limpiar_caches()
                            st.rerun()

        with t4:
            st.markdown("#### Calculo y Liquidacion de Prestaciones Sociales (Art. 142 LOTTT)")
            emps_p = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM empleados ORDER BY activo DESC, nombre ASC")
            if emps_p:
                ops_p = {f"{e['cedula']} - {e['nombre']} ({e['fecha_ingreso']})": e for e in emps_p}
                eps = ops_p[st.selectbox("Trabajador a Liquidar", list(ops_p.keys()), key="sel_pres_emp")]
                cp = calcular_beneficios_lottt(eps["fecha_ingreso"], float(eps["sueldo_base_usd"]) * tbcv, float(eps["bono_usd"]) * tbcv)
                p1, p2, p3 = st.columns(3)
                p1.metric("Antiguedad", f"{cp['anios']}a {cp['meses']}m {cp['dias']}d")
                p2.metric("Garantia (Art. 142 a/b)", f"Bs. {cp['pg']:,.2f}", f"{cp['dg']} dias")
                p3.metric("Retroactivo (Art. 142 c)", f"Bs. {cp['pr']:,.2f}", "30d/ano integral")
                mm_bs = round(max(cp["pg"], cp["pr"]), 2)
                mm_usd = round(mm_bs / tbcv, 2) if tbcv > 0 else 0.0
                met_s = "Calculo Retroactivo (Art. 142 Lit. c)" if cp["pr"] >= cp["pg"] else "Garantia Trimestral/Anual (Art. 142 Lit. a y b)"
                st.success(f"**Monto Legal Aplicable (Art. 142 Lit. d):** Bs. {mm_bs:,.2f} ($ {mm_usd:,.2f} USD) — *{met_s}*")
                with st.form(f"frm_pres_{eps['id']}"):
                    fp1, fp2 = st.columns(2)
                    fegr = fp1.date_input("Fecha de Egreso", value=datetime.now(), format="DD/MM/YYYY")
                    megr = fp2.selectbox("Motivo", ["Renuncia Voluntaria", "Terminacion de Contrato", "Despido Justificado", "Despido Injustificado (Doble)", "Mutuo Acuerdo"])
                    fp3, fp4 = st.columns(2)
                    rgp = fp3.checkbox("Contabilizar en Gastos y Egresos al cerrar", value=True)
                    megr_chk = fp4.checkbox("Marcar como Egresado (inactivo) al cerrar", value=False)
                    if st.form_submit_button("1. Previsualizar Finiquito antes de Cerrar"):
                        tf_bs_p = round(mm_bs * 2.0, 2) if "Doble" in megr else mm_bs
                        tf_usd_p = round(tf_bs_p / tbcv, 2) if tbcv > 0 else 0.0
                        st.session_state["prev_pres_data"] = {"eps": dict(eps), "fegr_s": fegr.strftime("%d/%m/%Y"), "megr": megr, "ant_txt": f"{cp['anios']}a {cp['meses']}m {cp['dias']}d", "dg": cp["dg"], "pg": cp["pg"], "pr": cp["pr"], "met_s": met_s, "tf_bs": tf_bs_p, "tf_usd": tf_usd_p, "rgp": rgp, "megr_chk": megr_chk, "tbcv": tbcv}

                pvp = st.session_state.get("prev_pres_data")
                if pvp and pvp["eps"]["id"] == eps["id"]:
                    with st.container(border=True):
                        st.markdown("##### Vista Previa de Liquidacion de Prestaciones Sociales (Sin Contabilizar Aun)")
                        st.dataframe(pd.DataFrame([
                            {"Concepto": f"Garantia Trimestral/Anual ({pvp['dg']} dias)", "Monto Bs.": pvp["pg"]},
                            {"Concepto": "Calculo Retroactivo (30 dias/ano salario integral)", "Monto Bs.": pvp["pr"]},
                            {"Concepto": f"TOTAL FINIQUITO APLICABLE ({pvp['megr']})", "Monto Bs.": pvp["tf_bs"]}
                        ]), use_container_width=True, hide_index=True)
                        st.caption(f"Trabajador: **{pvp['eps']['nombre']}** | Ingreso: **{pvp['eps']['fecha_ingreso']}** | Egreso: **{pvp['fegr_s']}** | Antiguedad: **{pvp['ant_txt']}** | Total: **$ {pvp['tf_usd']:,.2f} USD** | Cruce Gastos: **{'SI' if pvp['rgp'] else 'NO'}**")
                        bp1, bp2, bp3 = st.columns([1.4, 2, 1])
                        mock_pr = {"id": 0, "empleado_id": pvp["eps"]["id"], "cedula": pvp["eps"]["cedula"], "nombre": pvp["eps"]["nombre"], "cargo": pvp["eps"]["cargo"], "fecha_ingreso": pvp["eps"]["fecha_ingreso"], "fecha_egreso": pvp["fegr_s"], "motivo_egreso": pvp["megr"], "antiguedad_txt": pvp["ant_txt"], "dias_garantia": pvp["dg"], "monto_garantia_bs": pvp["pg"], "monto_retroactivo_bs": pvp["pr"], "metodo_aplicado": pvp["met_s"], "total_bs": pvp["tf_bs"], "total_usd": pvp["tf_usd"], "tasa_bcv": pvp["tbcv"]}
                        bp1.download_button("Descargar Borrador PDF", generar_recibo_prestaciones_pdf(mock_pr, cfg), f"Borrador_Prestaciones_{pvp['eps']['cedula']}.pdf", "application/pdf", use_container_width=True)
                        if bp2.button("2. Confirmar Cierre, Contabilizar y Emitir PDF", type="primary", use_container_width=True, key="btn_cierre_pres_ok"):
                            conn = get_conn(); cur = conn.cursor()
                            cur.execute("""CREATE TABLE IF NOT EXISTS prestaciones_liquidadas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, fecha_ingreso TEXT, fecha_egreso TEXT, motivo_egreso TEXT DEFAULT 'Renuncia / Terminacion', antiguedad_txt TEXT, dias_garantia INTEGER DEFAULT 0, monto_garantia_bs REAL DEFAULT 0.0, monto_retroactivo_bs REAL DEFAULT 0.0, metodo_aplicado TEXT, total_bs REAL DEFAULT 0.0, total_usd REAL DEFAULT 0.0, tasa_bcv REAL DEFAULT 1.0)""")
                            cur.execute("INSERT INTO prestaciones_liquidadas (empleado_id,cedula,nombre,cargo,fecha_ingreso,fecha_egreso,motivo_egreso,antiguedad_txt,dias_garantia,monto_garantia_bs,monto_retroactivo_bs,metodo_aplicado,total_bs,total_usd,tasa_bcv) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pvp["eps"]["id"], pvp["eps"]["cedula"], pvp["eps"]["nombre"], pvp["eps"]["cargo"], pvp["eps"]["fecha_ingreso"], pvp["fegr_s"], pvp["megr"], pvp["ant_txt"], pvp["dg"], pvp["pg"], pvp["pr"], pvp["met_s"], pvp["tf_bs"], pvp["tf_usd"], pvp["tbcv"]))
                            if pvp["rgp"] and pvp["tf_bs"] > 0:
                                cur.execute("INSERT INTO gastos (fecha,periodo,categoria,descripcion,proveedor,metodo_pago,banco_origen,referencia,moneda,monto,monto_usd,tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (datetime.now().strftime("%d/%m/%Y"), datetime.now().strftime("%m/%Y"), "Vigilancia y Seguridad", f"Prestaciones Sociales ({pvp['megr']}) - {pvp['eps']['nombre']}", pvp["eps"]["nombre"], "Transferencia", "", "", "BS", pvp["tf_bs"], pvp["tf_usd"], pvp["tbcv"]))
                            if pvp["megr_chk"]: cur.execute("UPDATE empleados SET activo=0 WHERE id=?", (pvp["eps"]["id"],))
                            conn.commit(); conn.close(); limpiar_caches()
                            st.session_state.pop("prev_pres_data", None)
                            st.success("Liquidacion de prestaciones cerrada y contabilizada.")
                            st.rerun()
                        if bp3.button("Cancelar Vista Previa", use_container_width=True, key="btn_canc_prev_pres"):
                            st.session_state.pop("prev_pres_data", None)
                            st.rerun()

                _cpq = get_conn(); _cpq.execute("""CREATE TABLE IF NOT EXISTS prestaciones_liquidadas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, cedula TEXT, nombre TEXT, cargo TEXT, fecha_ingreso TEXT, fecha_egreso TEXT, motivo_egreso TEXT DEFAULT 'Renuncia / Terminacion', antiguedad_txt TEXT, dias_garantia INTEGER DEFAULT 0, monto_garantia_bs REAL DEFAULT 0.0, monto_retroactivo_bs REAL DEFAULT 0.0, metodo_aplicado TEXT, total_bs REAL DEFAULT 0.0, total_usd REAL DEFAULT 0.0, tasa_bcv REAL DEFAULT 1.0)"""); _cpq.commit(); _cpq.close()
                prests = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM prestaciones_liquidadas ORDER BY id DESC LIMIT 30")
                if prests:
                    st.markdown("#### Liquidaciones de Prestaciones Emitidas")
                    for pr in prests:
                        pc1, pc2, pc3 = st.columns([4, 1, 1])
                        pc1.write(f"**PRES-{pr['id']:04d}** | {pr['nombre']} ({pr['cedula']}) | Egreso: {pr['fecha_egreso']} | {pr['motivo_egreso']} | **Bs. {float(pr['total_bs']):,.2f}**")
                        pc2.download_button("PDF", generar_recibo_prestaciones_pdf(pr, cfg), f"Prestaciones_{pr['cedula']}_{pr['id']}.pdf", "application/pdf", key=f"dl_pr_{pr['id']}")
                        if pc3.button("Eliminar", key=f"del_pr_{pr['id']}"):
                            conn = get_conn(); conn.execute("DELETE FROM prestaciones_liquidadas WHERE id=?", (pr["id"],)); conn.commit(); conn.close(); limpiar_caches(); st.rerun()

    elif sec_a == "Estado de Resultado":
        render_estado_resultado_ui(cfg, key_pref="adm")

    elif sec_a == "Conciliacion Bancaria":
        st.subheader("Conciliacion y Libro de Movimientos Bancarios")
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        bco_def = cfg.get("banco_receptor") or BANCOS_VENEZUELA[0]

        def _parse_bs(val):
            s = str(val or "").strip()
            if not s or s.lower() == "nan": return 0.0
            neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
            s = "".join(ch for ch in s if ch.isdigit() or ch in ".,")
            if not s: return 0.0
            if "," in s and "." in s:
                s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
            elif "," in s:
                s = s.replace(".", "").replace(",", ".") if len(s.split(",")[-1]) == 2 else s.replace(",", "")
            try:
                return -float(s) if neg else float(s)
            except Exception: return 0.0

        def _norm_ref(val):
            raw = str(val or "").strip().upper()
            if raw.endswith(".0"): raw = raw[:-2]
            digits = "".join(ch for ch in raw if ch.isdigit())
            return digits if len(digits) >= 4 else "".join(ch for ch in raw if ch.isalnum())

        t_conc, t_lib, t_gas, t_ed = st.tabs([
            "1. Importar y Conciliar Pagos",
            "2. Libro y Registro Manual",
            "3. Enviar Debitos a Gastos",
            "4. Editar / Eliminar"
        ])
        with t_conc:
            st.caption("Suba su estado de cuenta bancario (.xlsx / .csv) para cruzar pagos pendientes y guardar automaticamente todos los movimientos en el libro.")
            fb = st.file_uploader("Estado de Cuenta Bancario (.xlsx / .csv)", type=["xlsx", "csv"], key="up_bco_concil")
            if fb:
                try:
                    dfb_raw = pd.read_csv(fb, dtype=str, header=None) if fb.name.lower().endswith(".csv") else pd.read_excel(fb, dtype=str, header=None)
                    hdr_idx = next((r_i for r_i in range(min(25, len(dfb_raw))) if sum(1 for k in ["fech","ref","desc","conc","monto","abon","cred","deb","sald","mov","doc","oper"] if any(k in str(v or "").lower() for v in dfb_raw.iloc[r_i].tolist())) >= 2), 0)
                    cols_clean = [f"{str(v or '').strip() or f'Columna_{i+1}'}_{i+1}" for i, v in enumerate(dfb_raw.iloc[hdr_idx].tolist())]
                    dfb = dfb_raw.iloc[hdr_idx + 1:].copy().reset_index(drop=True); dfb.columns = cols_clean
                except Exception as e:
                    st.error(f"Error al leer archivo: {e}")
                    dfb = pd.DataFrame()
                if not dfb.empty:
                    with st.expander("Vista previa del extracto", expanded=True):
                        st.dataframe(dfb.head(8), use_container_width=True, hide_index=True)
                    cols_b = list(dfb.columns)
                    idx_fch = next((i for i, c in enumerate(cols_b) if any(k in str(c).lower() for k in ["fech", "date", "dia"])), 0)
                    idx_ref = next((i for i, c in enumerate(cols_b) if i != idx_fch and any(k in str(c).lower() for k in ["ref", "doc", "comp", "oper", "nro", "num"])), min(1, len(cols_b)-1))
                    idx_mto = next((i for i, c in enumerate(cols_b) if i not in (idx_fch, idx_ref) and any(k in str(c).lower() for k in ["cred", "abon", "haber", "monto", "import", "valor", "depos", "bs", "boliv", "mov"])), len(cols_b)-1)
                    idx_dsc = next((i for i, c in enumerate(cols_b) if i not in (idx_fch, idx_ref, idx_mto) and any(k in str(c).lower() for k in ["desc", "conc", "det", "glosa", "obs"])), min(2, len(cols_b)-1))
                    c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
                    cref = c1.selectbox("Columna Referencia", cols_b, index=idx_ref)
                    cmto = c2.selectbox("Columna Monto / Abono (Bs.)", cols_b, index=idx_mto)
                    cfch = c3.selectbox("Columna Fecha", ["(Ninguna)"] + cols_b, index=idx_fch + 1)
                    tol_bs = c4.number_input("Tolerancia Bs.", min_value=0.0, value=0.50, step=0.10, format="%.2f")
                    cdsc = st.selectbox("Columna Descripcion (Opcional)", ["(Ninguna)"] + cols_b, index=idx_dsc + 1)
                    if cmto == cfch or cmto == cref:
                        st.error("Atencion: La 'Columna Monto / Abono (Bs.)' coincide con Fecha o Referencia. Seleccione la columna correcta de bolívares.")
                    elif st.button("Procesar e Importar Extracto", type="primary", key="btn_proc_extracto"):
                        movs_banco = []
                        dups_mb = []
                        conn_b = get_conn()
                        cur_b = conn_b.cursor()
                        ins_mb = 0
                        for _i_row, row in dfb.iterrows():
                            r_str = _norm_ref(row.get(cref, ""))
                            m_raw = _parse_bs(row.get(cmto, 0))
                            f_val = fmt_fecha(row.get(cfch, ""))[:10] if cfch != "(Ninguna)" else datetime.now().strftime("%d/%m/%Y")
                            if not f_val: f_val = datetime.now().strftime("%d/%m/%Y")
                            d_val = str(row.get(cdsc, "")).strip() if cdsc != "(Ninguna)" else "Extracto Bancario"
                            ya_conciliado = False
                            if m_raw != 0 and (len(r_str) >= 4 or m_raw < 0):
                                t_v = "Credito" if m_raw > 0 else "Debito"
                                m_abs = round(abs(m_raw), 2)
                                m_u = round(m_abs / tbcv, 2) if tbcv > 0 else 0.0
                                per_v = f_val[3:10] if len(f_val) >= 10 and "/" in f_val else datetime.now().strftime("%m/%Y")
                                ex_mb = cur_b.execute(
                                    "SELECT id, conciliado, pago_id, gasto_id FROM movimientos_bancarios WHERE fecha=? AND TRIM(referencia)=TRIM(?) AND tipo=? AND ABS(monto_bs - ?) < 0.01 LIMIT 1",
                                    (f_val, r_str, t_v, m_abs)
                                ).fetchone()
                                if not ex_mb:
                                    cur_b.execute(
                                        "INSERT INTO movimientos_bancarios (fecha, periodo, banco, tipo, referencia, descripcion, monto_bs, monto_usd, tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?)",
                                        (f_val, fmt_periodo(per_v), bco_def, t_v, r_str, d_val, m_abs, m_u, tbcv)
                                    )
                                    ins_mb += 1
                                else:
                                    ya_conciliado = int(ex_mb["conciliado"] or 0) == 1
                                    est_dup = f"Referencia ya conciliada anteriormente (Pago #{ex_mb['pago_id']})" if ex_mb["pago_id"] else (f"Transferida a Gastos (#{ex_mb['gasto_id']})" if ex_mb["gasto_id"] else ("Referencia ya conciliada anteriormente" if ya_conciliado else "Ya cargada en Libro Bancario (Pendiente de conciliar)"))
                                    dups_mb.append({
                                        "Fecha": f_val,
                                        "Tipo": t_v,
                                        "Referencia": r_str or "(Sin Ref)",
                                        "Monto Bs.": m_abs,
                                        "Motivo Bloqueo": est_dup
                                    })
                            if len(r_str) >= 4 and m_raw > 0 and not ya_conciliado:
                                movs_banco.append({"idx": _i_row, "ref": r_str, "monto": round(m_raw, 2), "fecha": f_val})
                        conn_b.commit()
                        pends = [dict(r) for r in conn_b.execute("SELECT p.*, u.nombre AS nu, u.email AS eu, COALESCE(u.tipo_vehiculo,'Carro') AS tv FROM pagos p LEFT JOIN usuarios u ON p.usuario_id=u.id WHERE p.estado='Pendiente' ORDER BY p.id ASC").fetchall()]
                        conn_b.close()
                        if ins_mb > 0:
                            limpiar_caches()
                            st.success(f"Se guardaron {ins_mb} movimiento(s) nuevo(s) en el Libro Bancario.")
                        if dups_mb:
                            st.warning(f"Control de Duplicidad: Se bloquearon {len(dups_mb)} operacion(es) porque ya fueron cargadas o conciliadas anteriormente.")
                            with st.expander(f"Ver detalle de {len(dups_mb)} operacion(es) omitida(s)", expanded=True):
                                st.dataframe(pd.DataFrame(dups_mb), use_container_width=True, hide_index=True)

                        st.info(f"Abonos validos en extracto: **{len(movs_banco)}** | Pagos pendientes: **{len(pends)}**")
                        if not pends:
                            st.success("No hay pagos pendientes por validar.")
                        elif not movs_banco:
                            st.warning("No se detectaron abonos positivos con referencia valida.")
                        else:
                            filas_match, usados_bco = [], set()
                            for p in pends:
                                rp = _norm_ref(p.get("referencia", ""))
                                mp = round(float(p.get("monto") or 0), 2)
                                cands = [mb for mb in movs_banco if mb["idx"] not in usados_bco and len(rp) >= 4 and (rp == mb["ref"] or (len(rp) >= 6 and len(mb["ref"]) >= 6 and (rp.endswith(mb["ref"]) or mb["ref"].endswith(rp) or rp in mb["ref"] or mb["ref"] in rp)))]
                                if cands:
                                    mejor = min(cands, key=lambda x: abs(x["monto"] - mp))
                                    dif = round(mejor["monto"] - mp, 2)
                                    exacto = abs(dif) <= tol_bs
                                    if exacto: usados_bco.add(mejor["idx"])
                                    filas_match.append({"Aprobar": exacto, "ID": p["id"], "Resultado Match": "Exacto (Ref + Monto)" if exacto else "Ref coincide / Dif. Monto", "Puesto": f"{p['puesto']} ({p['tv']})", "Usuario": p.get("nu") or "", "Periodo": p["periodo"], "Ref. Reportada": str(p["referencia"]), "Ref. Banco": mejor["ref"], "Fecha Banco": mejor["fecha"], "Reportado Bs.": mp, "Banco Bs.": mejor["monto"], "Diferencia Bs.": dif, "USD": round(float(p.get("monto_usd") or 0), 2)})
                                else:
                                    filas_match.append({"Aprobar": False, "ID": p["id"], "Resultado Match": "Sin coincidencia en extracto", "Puesto": f"{p['puesto']} ({p['tv']})", "Usuario": p.get("nu") or "", "Periodo": p["periodo"], "Ref. Reportada": str(p["referencia"]), "Ref. Banco": "-", "Fecha Banco": "-", "Reportado Bs.": mp, "Banco Bs.": 0.0, "Diferencia Bs.": -mp, "USD": round(float(p.get("monto_usd") or 0), 2)})
                            df_res = pd.DataFrame(filas_match)
                            k1, k2, k3 = st.columns(3)
                            k1.metric("Coincidencia Exacta", int((df_res["Resultado Match"] == "Exacto (Ref + Monto)").sum()))
                            k2.metric("Diferencia de Monto", int((df_res["Resultado Match"] == "Ref coincide / Dif. Monto").sum()))
                            k3.metric("Sin Coincidencia", int((df_res["Resultado Match"] == "Sin coincidencia en extracto").sum()))
                            solo_coinc = st.checkbox("Mostrar solo pagos con coincidencia en el banco", value=False)
                            df_mostrar = df_res[df_res["Resultado Match"] != "Sin coincidencia en extracto"].copy() if solo_coinc else df_res.copy()
                            df_solo_ver = df_mostrar.drop(columns=["Aprobar"], errors="ignore")
                            st.dataframe(df_solo_ver, use_container_width=True, hide_index=True)
                            st.info("Nota de Control Interno: Este modulo realiza el cruce y auditoria bancaria. Para aprobar o rechazar pagos de usuarios y emitir recibos, dirijase a 'Validacion de Pagos', donde vera estas mismas coincidencias en cada registro pendiente.")
                            buf_c = io.BytesIO()
                            with pd.ExcelWriter(buf_c, engine="openpyxl") as w: df_res.drop(columns=["Aprobar"], errors="ignore").to_excel(w, index=False, sheet_name="Conciliacion")
                            st.download_button("Exportar Analisis de Conciliacion (.xlsx)", buf_c.getvalue(), f"Conciliacion_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        with t_lib:
            with st.expander("Registrar Movimiento Bancario Manual", expanded=False):
                with st.form("f_mb_manual", clear_on_submit=True):
                    m1, m2, m3 = st.columns(3)
                    mfch = m1.date_input("Fecha", value=datetime.now(), format="DD/MM/YYYY")
                    mper = m2.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"))
                    mtipo = m3.selectbox("Tipo", ["Credito", "Debito"])
                    m4, m5, m6 = st.columns(3)
                    mbco = m4.selectbox("Banco", BANCOS_VENEZUELA, index=BANCOS_VENEZUELA.index(bco_def) if bco_def in BANCOS_VENEZUELA else 0)
                    mref = m5.text_input("Referencia").strip()
                    mmto = m6.number_input("Monto (Bs.)", min_value=0.01, format="%.2f")
                    mdsc = st.text_input("Descripcion / Concepto").strip()
                    if st.form_submit_button("Guardar Movimiento Bancario", type="primary"):
                        if not mdsc: st.error("Indique una descripcion.")
                        else:
                            f_man_str = mfch.strftime("%d/%m/%Y")
                            ref_norm_m = _norm_ref(mref)
                            m_abs_m = round(mmto, 2)
                            conn = get_conn()
                            dup_m = None
                            if len(ref_norm_m) >= 4:
                                dup_m = conn.execute(
                                    "SELECT id, fecha, conciliado, pago_id FROM movimientos_bancarios WHERE tipo=? AND TRIM(referencia)=TRIM(?) AND ABS(monto_bs - ?) < 0.01 LIMIT 1",
                                    (mtipo, ref_norm_m, m_abs_m)
                                ).fetchone()
                            if not dup_m:
                                dup_m = conn.execute(
                                    "SELECT id, fecha, conciliado, pago_id FROM movimientos_bancarios WHERE fecha=? AND tipo=? AND TRIM(referencia)=TRIM(?) AND ABS(monto_bs - ?) < 0.01 LIMIT 1",
                                    (f_man_str, mtipo, mref, m_abs_m)
                                ).fetchone()
                            if dup_m:
                                conn.close()
                                msg_conc = f" (Ya conciliada con Pago #{dup_m['pago_id']})" if dup_m["pago_id"] else (" (Ya conciliada anteriormente)" if int(dup_m["conciliado"] or 0) == 1 else "")
                                st.warning(f"Control de Duplicidad: Ya existe el movimiento #{dup_m['id']} del {fmt_fecha(dup_m['fecha'])} por Bs. {m_abs_m:,.2f} con esa referencia{msg_conc}.")
                            else:
                                m_usd = round(mmto / tbcv, 2) if tbcv > 0 else 0.0
                                conn.execute("INSERT INTO movimientos_bancarios (fecha, periodo, banco, tipo, referencia, descripcion, monto_bs, monto_usd, tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?)", (f_man_str, fmt_periodo(mper), mbco, mtipo, ref_norm_m if len(ref_norm_m) >= 4 else mref, mdsc, m_abs_m, m_usd, tbcv))
                                conn.commit(); conn.close(); limpiar_caches(); st.success("Movimiento registrado correctamente."); st.rerun()

            movs_db = cached_query(_mandante=get_mandante_activo(), sql="SELECT id, fecha, periodo, banco, tipo, referencia, descripcion, CAST(monto_bs AS REAL) AS monto_bs, CAST(monto_usd AS REAL) AS monto_usd, tasa_aplicada, COALESCE(conciliado,0) AS conciliado, pago_id, gasto_id FROM movimientos_bancarios ORDER BY id DESC")
            f1, f2, f3 = st.columns([1.2, 1.2, 2])
            per_mb = f1.text_input("Periodo (MM/AAAA)", value=datetime.now().strftime("%m/%Y"), key="mb_per_f").strip()
            tipo_mb = f2.selectbox("Tipo", ["Todos", "Credito", "Debito"], key="mb_tipo_f")
            busq_mb = f3.text_input("Buscar referencia o descripcion", key="mb_q_f").strip().lower()
            rf1, rf2, rf3 = st.columns([1, 1.2, 1.2])
            usar_rango_mb = rf1.checkbox("Filtrar por rango de fechas", value=False, key="mb_chk_rango")
            f_desde_mb = rf2.date_input("Desde", value=datetime.now().replace(day=1), format="DD/MM/YYYY", disabled=not usar_rango_mb, key="mb_f_desde")
            f_hasta_mb = rf3.date_input("Hasta", value=datetime.now(), format="DD/MM/YYYY", disabled=not usar_rango_mb, key="mb_f_hasta")

            def _en_rango_mb(f_str):
                if not usar_rango_mb: return True
                try:
                    dt_m = datetime.strptime(fmt_fecha(f_str)[:10], "%d/%m/%Y").date()
                    return f_desde_mb <= dt_m <= f_hasta_mb
                except Exception:
                    return False

            filtrados = [
                m for m in movs_db
                if (usar_rango_mb or not per_mb or fmt_periodo(per_mb) == fmt_periodo(m.get("periodo", "")))
                and _en_rango_mb(m.get("fecha", ""))
                and (tipo_mb == "Todos" or str(m.get("tipo", "")) == tipo_mb)
                and (not busq_mb or busq_mb in str(m.get("referencia", "")).lower() or busq_mb in str(m.get("descripcion", "")).lower())
            ]
            tot_cred_bs = sum(float(x["monto_bs"] or 0) for x in filtrados if x["tipo"] == "Credito")
            tot_deb_bs = sum(float(x["monto_bs"] or 0) for x in filtrados if x["tipo"] == "Debito")
            neto_bco_bs = round(tot_cred_bs - tot_deb_bs, 2)
            neto_bco_usd = round(neto_bco_bs / tbcv, 2) if tbcv > 0 else 0.0
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Total Creditos (Bs.)", f"Bs. {tot_cred_bs:,.2f}")
            k2.metric("Total Debitos (Bs.)", f"Bs. {tot_deb_bs:,.2f}")
            k3.metric("Saldo Neto (Bs.)", f"Bs. {neto_bco_bs:,.2f}")
            k4.metric("Equivalente (USD)", f"$ {neto_bco_usd:,.2f}")
            if filtrados:
                df_mb = pd.DataFrame(filtrados).copy()
                df_mb["fecha"] = df_mb["fecha"].apply(fmt_fecha)
                df_mb["Estado"] = df_mb.apply(lambda r: f"Conciliado (Pago #{int(r['pago_id'])})" if int(r.get("conciliado") or 0) == 1 and pd.notna(r.get("pago_id")) and int(r.get("pago_id") or 0) > 0 else (f"En Gastos (#{int(r['gasto_id'])})" if pd.notna(r.get("gasto_id")) and int(r.get("gasto_id") or 0) > 0 else ("Conciliado" if int(r.get("conciliado") or 0) == 1 else "Pendiente")), axis=1)
                cols_ver = ["id", "fecha", "periodo", "banco", "tipo", "referencia", "descripcion", "monto_bs", "monto_usd", "Estado"]
                st.dataframe(df_mb[cols_ver], use_container_width=True, hide_index=True)
                b_xl = io.BytesIO()
                with pd.ExcelWriter(b_xl, engine="openpyxl") as writer: df_mb[cols_ver].to_excel(writer, index=False, sheet_name="Movimientos_Bancarios")
                st.download_button("Descargar Libro Bancario (.xlsx)", b_xl.getvalue(), f"Movimientos_Bancarios_{datetime.now().strftime('%Y%m%d')}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            else:
                st.info("No hay movimientos bancarios registrados para estos filtros.")

        with t_gas:
            st.caption("Transfiera comisiones bancarias o cargos registrados como Debito directamente a Gastos y Egresos.")
            debs_pend = cached_query(_mandante=get_mandante_activo(), sql="SELECT * FROM movimientos_bancarios WHERE tipo='Debito' AND (gasto_id IS NULL OR gasto_id=0) ORDER BY id DESC")
            if debs_pend:
                cat_def_mb = st.selectbox("Categoria de Gasto por Defecto", CATEGORIAS_GASTO, index=CATEGORIAS_GASTO.index("Impuestos y Comisiones Bancarias") if "Impuestos y Comisiones Bancarias" in CATEGORIAS_GASTO else 0)
                df_deb = pd.DataFrame([{"Enviar": False, "ID": d["id"], "Fecha": fmt_fecha(d["fecha"]), "Periodo": fmt_periodo(d["periodo"]), "Referencia": d.get("referencia", ""), "Descripcion": d.get("descripcion", ""), "Monto Bs.": round(float(d.get("monto_bs") or 0), 2), "Monto USD": round(float(d.get("monto_usd") or 0), 2)} for d in debs_pend])
                ed_deb = st.data_editor(df_deb, use_container_width=True, hide_index=True, disabled=["ID", "Fecha", "Periodo", "Referencia", "Descripcion", "Monto Bs.", "Monto USD"])
                ids_g = ed_deb[ed_deb["Enviar"] == True]["ID"].tolist()
                if st.button(f"Registrar {len(ids_g)} Debito(s) en Gastos y Egresos", type="primary", disabled=len(ids_g) == 0):
                    conn = get_conn(); cur = conn.cursor(); env_g = 0
                    for mid in ids_g:
                        row_m = cur.execute("SELECT * FROM movimientos_bancarios WHERE id=?", (int(mid),)).fetchone()
                        if row_m:
                            cur.execute("INSERT INTO gastos (fecha,periodo,categoria,descripcion,proveedor,metodo_pago,banco_origen,referencia,moneda,monto,monto_usd,tasa_aplicada) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (row_m["fecha"], fmt_periodo(row_m["periodo"]), cat_def_mb, row_m["descripcion"], row_m["banco"], "Transferencia", row_m["banco"], row_m["referencia"], "BS", row_m["monto_bs"], row_m["monto_usd"], row_m["tasa_aplicada"]))
                            gid_new = cur.execute("SELECT last_insert_rowid()").fetchone()[0]
                            cur.execute("UPDATE movimientos_bancarios SET gasto_id=?, conciliado=1 WHERE id=?", (gid_new, int(mid)))
                            env_g += 1
                    conn.commit(); conn.close(); limpiar_caches(); st.success(f"Se transfirieron {env_g} movimiento(s) a Gastos y Egresos."); st.rerun()
            else:
                st.info("No hay debitos bancarios pendientes por enviar a Gastos y Egresos.")

        with t_ed:
            with st.expander("Limpieza Masiva del Libro Bancario (Borrar registros erroneos)", expanded=False):
                st.warning("Use esta opcion si desea vaciar los movimientos bancarios cargados con columnas desfasadas para volver a importar el extracto correctamente.")
                chk_vaciar_mb = st.checkbox("Confirmo eliminar TODOS los movimientos del Libro Bancario", key="chk_vaciar_mb")
                if st.button("Vaciar Libro Bancario Completo", disabled=not chk_vaciar_mb):
                    conn = get_conn()
                    conn.execute("DELETE FROM movimientos_bancarios")
                    try: conn.execute("DELETE FROM sqlite_sequence WHERE name='movimientos_bancarios'")
                    except Exception: pass
                    conn.commit(); conn.close(); limpiar_caches(); st.success("Libro Bancario vaciado."); st.rerun()
            movs_ed = cached_query(_mandante=get_mandante_activo(), sql="SELECT id, fecha, periodo, banco, tipo, referencia, descripcion, CAST(monto_bs AS REAL) AS monto_bs, CAST(monto_usd AS REAL) AS monto_usd, COALESCE(conciliado,0) AS conciliado, pago_id, gasto_id FROM movimientos_bancarios ORDER BY id DESC LIMIT 200")
            if movs_ed:
                ops_mb = {f"#{x['id']} | {fmt_fecha(x['fecha'])} | {x['tipo']} | Ref: {x['referencia']} | Bs. {float(x['monto_bs']):,.2f} - {str(x['descripcion'])[:30]}": x for x in movs_ed}
                msel = ops_mb[st.selectbox("Seleccionar Movimiento", list(ops_mb.keys()), key="sel_mb_ed")]
                with st.form("f_ed_mb"):
                    e1, e2, e3 = st.columns(3)
                    efch = e1.text_input("Fecha (DD/MM/AAAA)", value=fmt_fecha(msel["fecha"]))
                    eper = e2.text_input("Periodo (MM/AAAA)", value=fmt_periodo(msel["periodo"]))
                    etipo = e3.selectbox("Tipo", ["Credito", "Debito"], index=0 if msel["tipo"] == "Credito" else 1)
                    e4, e5, e6 = st.columns(3)
                    eref = e4.text_input("Referencia", value=msel.get("referencia", ""))
                    embs = e5.number_input("Monto Bs.", value=float(msel.get("monto_bs") or 0.0), format="%.2f")
                    emusd = e6.number_input("Monto USD", value=float(msel.get("monto_usd") or 0.0), format="%.2f")
                    edsc = st.text_input("Descripcion", value=msel.get("descripcion", ""))
                    econc = st.checkbox("Marcado como Conciliado", value=int(msel.get("conciliado") or 0) == 1)
                    b1, b2 = st.columns(2)
                    if b1.form_submit_button("Actualizar Movimiento", type="primary"):
                        conn = get_conn()
                        conn.execute("UPDATE movimientos_bancarios SET fecha=?, periodo=?, tipo=?, referencia=?, descripcion=?, monto_bs=?, monto_usd=?, conciliado=? WHERE id=?", (efch.strip(), fmt_periodo(eper), etipo, eref.strip(), edsc.strip(), embs, emusd, 1 if econc else 0, msel["id"]))
                        conn.commit(); conn.close(); limpiar_caches(); st.success("Movimiento actualizado."); st.rerun()
                    if b2.form_submit_button("Eliminar Movimiento"):
                        conn = get_conn(); conn.execute("DELETE FROM movimientos_bancarios WHERE id=?", (msel["id"],)); conn.commit(); conn.close(); limpiar_caches(); st.warning("Movimiento eliminado."); st.rerun()
            else:
                st.info("No hay movimientos registrados para editar.")

    elif sec_a == "Configuracion":
        with st.form("f_cfg"):
            c1, c2 = st.columns(2)
            ne = c1.text_input("Empresa", value=cfg.get("nombre_empresa", ""))
            rf = c2.text_input("RIF", value=cfg.get("rif", ""))
            dr = c1.text_input("Direccion", value=cfg.get("direccion", ""))
            tl = c2.text_input("Telefono", value=cfg.get("telefono", ""))
            cp = c1.color_picker("Color Primario", value=cfg.get("color_primario") or "#1E3A8A")
            cs = c2.color_picker("Color Secundario", value=cfg.get("color_secundario") or "#2563EB")
            br = c1.selectbox(
                "Banco Receptor",
                BANCOS_VENEZUELA,
                index=BANCOS_VENEZUELA.index(cfg["banco_receptor"]) if cfg.get("banco_receptor") in BANCOS_VENEZUELA else 0
            )
            cr = c2.text_input("Cuenta Receptora", value=cfg.get("cuenta_receptora", ""))
            pt = c1.text_input("Telefono Pago Movil", value=cfg.get("pago_movil_tel", ""))
            pc = c2.text_input("RIF/CI Pago Movil", value=cfg.get("pago_movil_ci", ""))
            rk = st.text_input("Resend API Key", value=cfg.get("resend_api_key", ""), type="password")
            rr = st.text_input("Remitente Resend", value=cfg.get("resend_remitente", "onboarding@resend.dev"))
            rp = st.text_input("Reply-To", value=cfg.get("resend_reply_to", ""))
            ap = st.text_input("Nueva Clave Admin (dejar vacio para conservar actual)", value="", type="password")
            lg = st.file_uploader("Logo Corporativo", type=["png", "jpg", "jpeg"])

            if st.form_submit_button("Guardar Configuracion"):
                lb64 = base64.b64encode(lg.read()).decode("utf-8") if lg else cfg.get("logo_base64", "")
                conn = get_conn()
                conn.execute(
                    "UPDATE configuracion SET nombre_empresa=?,rif=?,direccion=?,telefono=?,color_primario=?,color_secundario=?,"
                    "logo_base64=?,admin_pass=?,banco_receptor=?,cuenta_receptora=?,pago_movil_tel=?,pago_movil_ci=?,"
                    "resend_api_key=?,resend_remitente=?,resend_reply_to=?",
                    (ne, rf, dr, tl, cp, cs, lb64, hash_clave(ap) if ap.strip() else cfg.get("admin_pass"), br, cr, pt, pc, rk.strip(), rr.strip(), rp.strip())
                )
                conn.commit()
                conn.close()
                get_config.clear()
                st.success("Configuracion guardada.")
                limpiar_caches(); st.rerun()

        cp_mail = st.text_input("Correo para prueba")
        if st.button("Probar Correo"):
            ok, msg = enviar_correo(cp_mail, "Prueba ERP Estacionamiento", "Prueba exitosa.", get_config(_mandante=get_mandante_activo()))
            if ok:
                st.success(msg)
            else:
                st.error(msg)

        m_obj = get_mandante_activo()
        st.divider()
        with st.expander(f"Copia de Seguridad y Respaldo de Datos ({m_obj})"):
            st.caption("Descargue una copia completa de los datos actuales en Excel (puestos, mensualidades, pagos, gastos, nomina y conciliacion).")
            tablas_bk = ["configuracion", "usuarios", "mensualidades", "pagos", "gastos", "movimientos_bancarios", "empleados", "recibos_nomina", "vacaciones_liquidadas", "prestaciones_liquidadas", "historial_tasas", "feriados_rrhh"]
            if st.button("1. Preparar Copia de Seguridad (.xlsx)", key="btn_prep_bk"):
                conn_bk = get_conn()
                buf_bk = io.BytesIO()
                with pd.ExcelWriter(buf_bk, engine="openpyxl") as writer:
                    for tb_n in tablas_bk:
                        try:
                            df_t = leer_df(f"SELECT * FROM {tb_n}", conn_bk)
                            df_t.to_excel(writer, index=False, sheet_name=tb_n[:31])
                        except Exception:
                            pass
                conn_bk.close()
                st.session_state["bk_excel_bytes"] = buf_bk.getvalue()
                st.success("Copia de seguridad generada.")
            if st.session_state.get("bk_excel_bytes"):
                st.download_button(
                    f"Descargar Copia de Seguridad {m_obj} (.xlsx)",
                    st.session_state["bk_excel_bytes"],
                    f"Respaldo_BD_{m_obj}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    key="dl_bk_xlsx"
                )
            if st.session_state.get("dev_auth", False):
                st.divider()
                st.markdown("##### 2. Restaurar Datos Historicos desde Respaldo (.xlsx) [Solo Desarrollador]")
                up_rest = st.file_uploader("Seleccionar archivo de respaldo (.xlsx)", type=["xlsx"], key="up_rest_xlsx")
                if up_rest:
                    xl_obj = pd.ExcelFile(up_rest)
                    hojas_disp = [h for h in xl_obj.sheet_names if h in tablas_bk]
                    hojas_sel = st.multiselect("Tablas a restaurar", hojas_disp, default=hojas_disp, key="ms_rest_tablas")
                    modo_rest = st.radio(
                        "Modo de restauracion",
                        ["Anexar / Actualizar sin borrar lo actual (INSERT OR REPLACE)", "Reemplazar tabla completa (Borrar actual y cargar historico)"],
                        key="rad_modo_rest"
                    )
                    chk_rest = st.checkbox(f"Confirmo restaurar {len(hojas_sel)} tabla(s) en el mandante {m_obj}", key="chk_conf_rest")
                    if st.button("Ejecutar Restauracion Historica", type="primary", disabled=(not chk_rest or not hojas_sel), key="btn_exec_rest"):
                        conn_r = get_conn()
                        cur_r = conn_r.cursor()
                        res_log = []
                        for tb_r in hojas_sel:
                            df_r = pd.read_excel(xl_obj, sheet_name=tb_r)
                            cur_r.execute(f"PRAGMA table_info({tb_r})")
                            cols_db = [r["name"] for r in cur_r.fetchall()]
                            cols_ok = [col for col in df_r.columns if col in cols_db]
                            if not cols_ok:
                                continue
                            df_r = df_r[cols_ok].where(pd.notna(df_r[cols_ok]), None)
                            if modo_rest.startswith("Reemplazar"):
                                cur_r.execute(f"DELETE FROM {tb_r}")
                            ph = ",".join(["?"] * len(cols_ok))
                            col_str = ",".join(cols_ok)
                            sql_ins = f"INSERT OR REPLACE INTO {tb_r} ({col_str}) VALUES ({ph})"
                            for row_vals in df_r.itertuples(index=False, name=None):
                                cur_r.execute(sql_ins, row_vals)
                            res_log.append(f"{tb_r}: {len(df_r)} regs")
                        conn_r.commit()
                        conn_r.close()
                        limpiar_caches()
                        st.success("Restauracion completada: " + " | ".join(res_log))
                        st.rerun()
        if st.session_state.get("dev_auth", False):
            with st.expander(f"Consola Tecnica - Reinicio de Mandante ({m_obj})"):
                st.warning(f"Mandante activo: **{m_obj}**. Esta operacion elimina los registros transaccionales de {m_obj}.")
                modo_reset = st.radio("Alcance:", ["Conservar Puestos/Usuarios y Configuracion (Saldos en 0)", "Limpieza Completa (Borrar tambien puestos/usuarios)"])
                chk_reset = st.checkbox(f"Confirmo reiniciar mandante {m_obj}", key="chk_reset_prod")
                if st.button(f"Reiniciar Mandante {m_obj}", type="primary", disabled=not chk_reset):
                    conn = get_conn()
                    cur = conn.cursor()
                    for tb in ("pagos", "mensualidades", "gastos"):
                        cur.execute(f"DELETE FROM {tb}")
                    try:
                        cur.execute("DELETE FROM sqlite_sequence WHERE name IN ('pagos','mensualidades','gastos')")
                    except Exception:
                        pass
                    if modo_reset.startswith("Limpieza Completa"):
                        cur.execute("DELETE FROM usuarios")
                        try:
                            cur.execute("DELETE FROM sqlite_sequence WHERE name='usuarios'")
                        except Exception:
                            pass
                    else:
                        cur.execute("UPDATE usuarios SET deuda_inicial=0, deuda_inicial_usd=0, saldo=0, saldo_usd=0")
                    conn.commit()
                    conn.close()
                    limpiar_caches()
                    st.success(f"Mandante {m_obj} reiniciado.")
                    st.rerun()

        st.divider()
        st.subheader("Estado de Licencia del Sistema")
        inf_c = evaluar_estado_licencia(cfg)
        st.write(f"**Estado actual:** `{inf_c['estado']}` | **Vigencia hasta:** `{inf_c['vence']}`")
        lc1, lc2 = st.columns([3, 1])
        tok_cfg = lc1.text_input("Codigo de Licencia de Activacion", placeholder="AAAA-MM-DD:CODIGO", key="inp_tok_lic_cfg")
        if lc2.button("Aplicar Codigo", key="btn_act_lic_cfg", use_container_width=True):
            ok_l, n_fecha, msg_l = validar_token_licencia(tok_cfg, cfg.get("rif", ""))
            if ok_l:
                conn = get_conn()
                conn.execute("UPDATE configuracion SET licencia_vence = ?", (n_fecha,))
                conn.commit()
                conn.close()
                limpiar_caches()
                st.success(f"Licencia renovada hasta {fmt_fecha(n_fecha)}.")
                st.rerun()
            else:
                st.error(msg_l)

        if st.session_state.get("dev_auth", False):
            with st.expander("Generador de Codigos de Licencia (Uso Exclusivo Desarrollador)"):
                st.caption("Genere aqui el codigo de activacion para esta empresa tras confirmar su pago.")
                g1, g2 = st.columns(2)
                f_nueva_lic = g1.date_input("Nueva Fecha de Vencimiento", value=datetime.now(), format="DD/MM/YYYY", key="dev_f_lic")
                rif_obj = g2.text_input("RIF de la Empresa a Licenciar", value=cfg.get("rif", ""), key="dev_rif_lic")
                tok_generado = generar_token_licencia(f_nueva_lic.strftime("%Y-%m-%d"), rif_obj)
                st.code(tok_generado, language="text")
                st.caption("Copie este codigo y envieselo al administrador de la empresa. Esta vinculado exclusivamente a su RIF y fecha.")
