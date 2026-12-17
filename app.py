import streamlit as st
import libsql_experimental as libsql
import pandas as pd
import requests
import base64
import io
from datetime import datetime
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.lib import colors

# ==============================================================================
# CONFIGURACION DE PAGINA (ESTETICA CORPORATIVA)
# ==============================================================================
st.set_page_config(
    page_title="Gestion de Estacionamiento ERP",
    page_icon="▪",
    layout="wide",
    initial_sidebar_state="expanded"
)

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
# ADAPTADOR TURSO (PERSISTENCIA EN LA NUBE CON COMPATIBILIDAD DICT/INDEX)
# ==============================================================================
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

    @property
    def lastrowid(self):
        return getattr(self._cursor, "lastrowid", None)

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

def get_conn():
    url = st.secrets["TURSO_DATABASE_URL"].strip()
    token = st.secrets["TURSO_AUTH_TOKEN"].strip()
    raw_conn = libsql.connect(database=url, auth_token=token)
    return TursoConnectionWrapper(raw_conn)

def leer_df(sql, conn, params=()):
    cur = conn.execute(sql, params)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description] if cur.description else []
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame([dict(r) for r in rows], columns=cols)

# ==============================================================================
# BASE DE DATOS Y MIGRACION AUTOMATICA
# ==============================================================================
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
            estado TEXT DEFAULT 'Pendiente',
            motivo_rechazo TEXT DEFAULT '',
            fecha_revision TEXT DEFAULT '',
            numero_recibo TEXT DEFAULT ''
        )
    """)

    cur.execute("PRAGMA table_info(pagos)")
    cols_pag = [row["name"] for row in cur.fetchall()]
    nuevas_cols_pag = {
        "usuario_id": "INTEGER",
        "puesto": "TEXT DEFAULT ''",
        "monto_usd": "REAL DEFAULT 0.0",
        "tasa_aplicada": "REAL DEFAULT 1.0",
        "moneda": "TEXT DEFAULT 'BS'",
        "metodo": "TEXT DEFAULT 'Transferencia'",
        "banco_origen": "TEXT DEFAULT ''",
        "estado": "TEXT DEFAULT 'Pendiente'",
        "motivo_rechazo": "TEXT DEFAULT ''",
        "fecha_revision": "TEXT DEFAULT ''",
        "numero_recibo": "TEXT DEFAULT ''"
    }
    for col, col_def in nuevas_cols_pag.items():
        if col not in cols_pag:
            cur.execute(f"ALTER TABLE pagos ADD COLUMN {col} {col_def}")

    conn.commit()
    conn.close()

def get_config():
    conn = get_conn()
    row = conn.execute("SELECT * FROM configuracion LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else {}

# ==============================================================================
# CONSULTA DE TASA BCV EN LINEA
# ==============================================================================
def consultar_tasa_bcv_online():
    urls = [
        "https://ve.dolarapi.com/v1/dolares/oficial",
        "https://pydolarve.org/api/v1/dollar?page=bcv"
    ]
    for url in urls:
        try:
            resp = requests.get(url, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    if data.get("promedio"):
                        return True, float(data["promedio"]), "DolarAPI (BCV Oficial)"
                    if "monitors" in data and "usd" in data["monitors"]:
                        return True, float(data["monitors"]["usd"]["price"]), "PyDolarVE (BCV)"
        except Exception:
            continue
    return False, 0.0, "No se pudo conectar al servicio BCV"

def guardar_tasa_bcv(nueva_tasa, fuente="Manual"):
    conn = get_conn()
    cur = conn.cursor()
    fecha_hoy = datetime.now().strftime("%d%m%Y %H:%M")
    cur.execute("UPDATE configuracion SET tasa_bcv = ?, fecha_tasa_bcv = ?", (float(nueva_tasa), fecha_hoy))
    cur.execute("INSERT INTO historial_tasas (fecha, tasa, fuente) VALUES (?, ?, ?)", (fecha_hoy, float(nueva_tasa), fuente))
    conn.commit()
    conn.close()

# ==============================================================================
# RECALCULO DE SALDOS Y DEUDA HISTORICA
# ==============================================================================
def recalcular_saldo_usuario(usuario_id):
    conn = get_conn()
    cur = conn.cursor()
    usr = cur.execute("SELECT deuda_inicial, deuda_inicial_usd FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
    if not usr:
        conn.close()
        return

    deuda_ini_bs = float(usr["deuda_inicial"] or 0.0)
    deuda_ini_usd = float(usr["deuda_inicial_usd"] or 0.0)

    cargos = cur.execute("SELECT COALESCE(SUM(monto), 0) AS tbs, COALESCE(SUM(monto_usd), 0) AS tusd FROM mensualidades WHERE usuario_id = ?", (usuario_id,)).fetchone()
    abonos = cur.execute("SELECT COALESCE(SUM(monto), 0) AS pbs, COALESCE(SUM(monto_usd), 0) AS pusd FROM pagos WHERE usuario_id = ? AND estado = 'Aprobado'", (usuario_id,)).fetchone()

    saldo_bs = round(deuda_ini_bs + float(cargos["tbs"]) - float(abonos["pbs"]), 2)
    saldo_usd = round(deuda_ini_usd + float(cargos["tusd"]) - float(abonos["pusd"]), 2)

    cur.execute("UPDATE usuarios SET saldo = ?, saldo_usd = ? WHERE id = ?", (saldo_bs, saldo_usd, usuario_id))
    conn.commit()
    conn.close()

# ==============================================================================
# GENERACION DE RECIBO PDF
# ==============================================================================
def generar_recibo_pdf(pago_dict, usuario_dict, cfg):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter

    color_prim = cfg.get("color_primario") or "#1E3A8A"
    try:
        c.setFillColor(colors.HexColor(color_prim))
    except Exception:
        c.setFillColor(colors.darkblue)

    c.rect(40, height - 110, width - 80, 70, fill=1, stroke=0)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(55, height - 68, str(cfg.get("nombre_empresa", "Administradora Estacionamiento C.A.")))
    c.setFont("Helvetica", 9)
    c.drawString(55, height - 84, f"RIF: {cfg.get('rif', '')} | Tel: {cfg.get('telefono', '')}")
    c.drawString(55, height - 98, f"Direccion: {cfg.get('direccion', '')}")

    c.setFont("Helvetica-Bold", 12)
    recibo_num = pago_dict.get("numero_recibo") or f"REC-{pago_dict.get('id', 0):05d}"
    c.drawRightString(width - 55, height - 72, "COMPROBANTE DE PAGO")
    c.setFont("Helvetica", 10)
    c.drawRightString(width - 55, height - 90, f"Nro: {recibo_num}")

    c.setFillColor(colors.black)
    y = height - 145
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "DATOS DEL PROPIETARIO / PUESTO")
    c.line(50, y - 4, width - 50, y - 4)

    y -= 24
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Nombre / Razon Social: {usuario_dict.get('nombre', '')}")
    c.drawRightString(width - 50, y, f"Puesto: {usuario_dict.get('puesto', '')}")
    y -= 18
    c.drawString(50, y, f"Cedula / RIF: {usuario_dict.get('cedula', '')}")
    c.drawRightString(width - 50, y, f"Telefono: {usuario_dict.get('telefono', '')}")
    y -= 18
    c.drawString(50, y, f"Correo Electronico: {usuario_dict.get('email', '')}")

    y -= 35
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, y, "DETALLE DE LA TRANSACCION")
    c.line(50, y - 4, width - 50, y - 4)

    y -= 24
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Periodo Cancelado: {pago_dict.get('periodo', '')}")
    c.drawRightString(width - 50, y, f"Fecha de Pago: {pago_dict.get('fecha_pago', '')}")
    y -= 18
    c.drawString(50, y, f"Metodo de Pago: {pago_dict.get('metodo', '')}")
    c.drawRightString(width - 50, y, f"Referencia: {pago_dict.get('referencia', '')}")
    y -= 18
    c.drawString(50, y, f"Banco Origen: {pago_dict.get('banco_origen', '')}")
    c.drawRightString(width - 50, y, f"Estado: {pago_dict.get('estado', '')}")
    y -= 18
    c.drawString(50, y, f"Tasa BCV Aplicada: Bs. {float(pago_dict.get('tasa_aplicada', 1.0)):,.2f}")

    y -= 32
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(50, y - 14, width - 100, 34, fill=1, stroke=1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    monto_bs = float(pago_dict.get("monto", 0.0))
    monto_usd = float(pago_dict.get("monto_usd", 0.0))
    c.drawString(62, y, f"MONTO PAGADO: Bs. {monto_bs:,.2f}   |   Equivalente: $ {monto_usd:,.2f} USD")

    y -= 55
    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y, "Este documento sirve como constancia oficial de recepcion y aprobacion de pago.")
    c.drawString(50, y - 14, f"Emitido el {datetime.now().strftime('%d%m%Y %H:%M')}")

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer.getvalue()

# ==============================================================================
# ENVIO DE CORREO ELECTRONICO (RESEND API)
# ==============================================================================
def enviar_correo_notificacion(destinatario, asunto, html_body, cfg, pdf_bytes=None, pdf_nombre="recibo.pdf"):
    api_key = (cfg.get("resend_api_key") or "").strip()
    remitente = (cfg.get("resend_remitente") or "onboarding@resend.dev").strip()
    reply_to = (cfg.get("resend_reply_to") or "").strip()

    if not api_key:
        return False, "No hay API Key de Resend configurada en Administracion."
    if not destinatario or "@" not in destinatario:
        return False, "El usuario no tiene un correo electronico valido registrado."

    payload = {
        "from": remitente,
        "to": [destinatario.strip()],
        "subject": asunto,
        "html": html_body
    }
    if reply_to and "@" in reply_to:
        payload["reply_to"] = reply_to

    if pdf_bytes:
        b64_pdf = base64.b64encode(pdf_bytes).decode("utf-8")
        payload["attachments"] = [
            {
                "filename": pdf_nombre,
                "content": b64_pdf
            }
        ]

    try:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=15
        )
        if resp.status_code in (200, 201):
            return True, "Correo enviado exitosamente."
        return False, f"Error API Correo ({resp.status_code}): {resp.text}"
    except Exception as e:
        return False, f"Fallo de conexion al enviar correo: {str(e)}"

def procesar_aprobacion_pago(pago_id, cfg):
    conn = get_conn()
    cur = conn.cursor()
    pago = cur.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone()
    if not pago:
        conn.close()
        return False, "Pago no encontrado."

    usr = cur.execute("SELECT * FROM usuarios WHERE id = ?", (pago["usuario_id"],)).fetchone()
    if not usr:
        conn.close()
        return False, "Usuario no encontrado."

    recibo_num = pago["numero_recibo"] or f"REC-{pago_id:05d}"
    fecha_rev = datetime.now().strftime("%d%m%Y %H:%M")

    cur.execute("""
        UPDATE pagos
        SET estado = 'Aprobado', motivo_rechazo = '', fecha_revision = ?, numero_recibo = ?
        WHERE id = ?
    """, (fecha_rev, recibo_num, pago_id))

    cur.execute("""
        UPDATE mensualidades
        SET pagado = 1
        WHERE usuario_id = ? AND periodo = ?
    """, (usr["id"], pago["periodo"]))

    conn.commit()
    pago_act = dict(cur.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone())
    usr_dict = dict(usr)
    conn.close()

    recalcular_saldo_usuario(usr_dict["id"])

    pdf_bytes = generar_recibo_pdf(pago_act, usr_dict, cfg)
    html_msg = (
        '<div style="font-family: Arial, sans-serif; color: #1e293b;">'
        '<h2 style="color: #1e3a8a;">Comprobante de Pago Aprobado</h2>'
        f"<p>Estimado(a) <strong>{usr_dict['nombre']}</strong> (Puesto <strong>{usr_dict['puesto']}</strong>),</p>"
        "<p>Le informamos que su pago ha sido verificado y aprobado exitosamente.</p>"
        "<ul>"
        f"<li><strong>Recibo Nro:</strong> {recibo_num}</li>"
        f"<li><strong>Periodo:</strong> {pago_act['periodo']}</li>"
        f"<li><strong>Monto Bs.:</strong> {float(pago_act['monto']):,.2f}</li>"
        f"<li><strong>Monto USD:</strong> $ {float(pago_act['monto_usd']):,.2f}</li>"
        f"<li><strong>Referencia:</strong> {pago_act['referencia']}</li>"
        "</ul>"
        "<p>Adjunto encontrara su recibo oficial en formato PDF.</p>"
        f"<p>Atentamente,<br>{cfg.get('nombre_empresa', 'Administracion')}</p>"
        "</div>"
    )
    ok_mail, msg_mail = enviar_correo_notificacion(
        usr_dict.get("email", ""),
        f"Recibo de Pago Aprobado - {recibo_num} ({pago_act['periodo']})",
        html_msg,
        cfg,
        pdf_bytes=pdf_bytes,
        pdf_nombre=f"{recibo_num}.pdf"
    )
    return True, f"Pago aprobado ({recibo_num}). Notificacion: {msg_mail}"

def procesar_rechazo_pago(pago_id, motivo, cfg):
    conn = get_conn()
    cur = conn.cursor()
    pago = cur.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone()
    if not pago:
        conn.close()
        return False, "Pago no encontrado."

    usr = cur.execute("SELECT * FROM usuarios WHERE id = ?", (pago["usuario_id"],)).fetchone()
    fecha_rev = datetime.now().strftime("%d%m%Y %H:%M")

    cur.execute("""
        UPDATE pagos
        SET estado = 'Rechazado', motivo_rechazo = ?, fecha_revision = ?
        WHERE id = ?
    """, (motivo, fecha_rev, pago_id))
    conn.commit()
    pago_act = dict(cur.execute("SELECT * FROM pagos WHERE id = ?", (pago_id,)).fetchone())
    usr_dict = dict(usr) if usr else {}
    conn.close()

    if usr_dict:
        recalcular_saldo_usuario(usr_dict["id"])
        html_msg = (
            '<div style="font-family: Arial, sans-serif; color: #1e293b;">'
            '<h2 style="color: #b91c1c;">Notificacion de Pago No Aprobado</h2>'
            f"<p>Estimado(a) <strong>{usr_dict['nombre']}</strong> (Puesto <strong>{usr_dict['puesto']}</strong>),</p>"
            "<p>Su reporte de pago ha sido marcado como <strong>Rechazado</strong> por la administracion.</p>"
            "<ul>"
            f"<li><strong>Periodo:</strong> {pago_act['periodo']}</li>"
            f"<li><strong>Referencia:</strong> {pago_act['referencia']}</li>"
            f"<li><strong>Monto Reportado:</strong> Bs. {float(pago_act['monto']):,.2f} ($ {float(pago_act['monto_usd']):,.2f})</li>"
            f"<li><strong>Motivo del Rechazo:</strong> {motivo}</li>"
            "</ul>"
            "<p>Por favor verifique los datos e ingrese nuevamente el reporte en el portal.</p>"
            f"<p>Atentamente,<br>{cfg.get('nombre_empresa', 'Administracion')}</p>"
            "</div>"
        )
        ok_mail, msg_mail = enviar_correo_notificacion(
            usr_dict.get("email", ""),
            f"Pago Rechazado - Ref. {pago_act['referencia']}",
            html_msg,
            cfg
        )
        return True, f"Pago rechazado. Notificacion: {msg_mail}"
    return True, "Pago rechazado."

# ==============================================================================
# INICIALIZACION Y ESTILOS CORPORATIVOS
# ==============================================================================
init_db()
cfg = get_config()

color_prim = cfg.get("color_primario") or "#1E3A8A"
color_sec = cfg.get("color_secundario") or "#2563EB"

st.markdown(f"""
<style>
    .header-corp {{
        background: linear-gradient(90deg, {color_prim} 0%, {color_sec} 100%);
        padding: 18px 24px;
        border-radius: 8px;
        color: white;
        margin-bottom: 18px;
    }}
    .header-corp h1 {{
        margin: 0;
        font-size: 1.55rem;
        font-weight: 700;
        color: white;
    }}
    .header-corp p {{
        margin: 4px 0 0 0;
        font-size: 0.9rem;
        opacity: 0.92;
    }}
</style>
""", unsafe_allow_html=True)

col_logo, col_titulo = st.columns([1, 6])
with col_logo:
    if cfg.get("logo_base64"):
        try:
            st.image(base64.b64decode(cfg["logo_base64"]), width=95)
        except Exception:
            pass

with col_titulo:
    tasa_actual = float(cfg.get("tasa_bcv") or 1.0)
    fecha_tasa = cfg.get("fecha_tasa_bcv") or "Sin actualizar"
    st.markdown(f"""
    <div class="header-corp">
        <h1>{cfg.get('nombre_empresa', 'Administradora Estacionamiento C.A.')}</h1>
        <p>RIF: {cfg.get('rif', '')} | Tasa BCV Vigente: <strong>Bs. {tasa_actual:,.2f} / USD</strong> ({fecha_tasa})</p>
    </div>
    """, unsafe_allow_html=True)

# ==============================================================================
# NAVEGACION LATERAL
# ==============================================================================
if "rol" not in st.session_state:
    st.session_state.rol = None
if "usuario_actual" not in st.session_state:
    st.session_state.usuario_actual = None

with st.sidebar:
    st.subheader("Acceso al Sistema")
    if st.session_state.rol is None:
        tipo_acceso = st.radio("Seleccione Perfil", ["Propietario / Usuario", "Administrador"])
        if tipo_acceso == "Propietario / Usuario":
            puesto_in = st.text_input("Numero de Puesto").strip().upper()
            clave_in = st.text_input("Clave de Acceso", type="password")
            if st.button("Ingresar como Usuario", use_container_width=True):
                conn = get_conn()
                usr = conn.execute("SELECT * FROM usuarios WHERE UPPER(puesto) = ? AND clave = ? AND activo = 1", (puesto_in, clave_in)).fetchone()
                conn.close()
                if usr:
                    recalcular_saldo_usuario(usr["id"])
                    st.session_state.rol = "usuario"
                    st.session_state.usuario_actual = usr["id"]
                    st.rerun()
                else:
                    st.error("Puesto o clave incorrectos.")
        else:
            admin_pass_in = st.text_input("Clave Administrador", type="password")
            if st.button("Ingresar como Administrador", use_container_width=True):
                if admin_pass_in == cfg.get("admin_pass", "admin123"):
                    st.session_state.rol = "admin"
                    st.rerun()
                else:
                    st.error("Clave de administrador incorrecta.")
    else:
        st.success(f"Sesion activa: {st.session_state.rol.upper()}")
        if st.button("Cerrar Sesion", use_container_width=True):
            st.session_state.rol = None
            st.session_state.usuario_actual = None
            st.rerun()

# ==============================================================================
# VISTA DE INICIO (SIN SESION)
# ==============================================================================
if st.session_state.rol is None:
    st.info("Inicie sesion en el panel izquierdo para gestionar puestos, cuotas en USD/Bs., reportes de pago y recibos oficiales.")
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Datos Bancarios para Pagos")
        st.write(f"**Banco Receptor:** {cfg.get('banco_receptor', '')}")
        st.write(f"**Cuenta Bancaria:** {cfg.get('cuenta_receptora', '')}")
    with col2:
        st.subheader("Pago Movil")
        st.write(f"**Telefono:** {cfg.get('pago_movil_tel', '')}")
        st.write(f"**RIF / Cedula:** {cfg.get('pago_movil_ci', '')}")

# ==============================================================================
# PORTAL DE USUARIO / PROPIETARIO
# ==============================================================================
elif st.session_state.rol == "usuario":
    recalcular_saldo_usuario(st.session_state.usuario_actual)
    conn = get_conn()
    usr = dict(conn.execute("SELECT * FROM usuarios WHERE id = ?", (st.session_state.usuario_actual,)).fetchone())
    conn.close()

    st.subheader(f"Bienvenido, {usr['nombre']} — Puesto {usr['puesto']}")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Deuda Historica Inicial (Bs.)", f"Bs. {float(usr.get('deuda_inicial', 0)):,.2f}")
    c2.metric("Deuda Historica Inicial (USD)", f"$ {float(usr.get('deuda_inicial_usd', 0)):,.2f}")
    c3.metric("Saldo Total Pendiente (Bs.)", f"Bs. {float(usr.get('saldo', 0)):,.2f}")
    c4.metric("Saldo Total Pendiente (USD)", f"$ {float(usr.get('saldo_usd', 0)):,.2f}")

    tab_estado, tab_reportar, tab_recibos, tab_perfil = st.tabs([
        "Estado de Cuenta",
        "Reportar Pago",
        "Historial de Pagos y Recibos",
        "Mis Datos"
    ])

    with tab_estado:
        st.markdown("#### Cuotas Mensuales Emitidas")
        conn = get_conn()
        df_men = leer_df(
            "SELECT periodo AS Periodo, descripcion AS Concepto, monto AS 'Monto Bs.', monto_usd AS 'Monto USD', tasa_aplicada AS 'Tasa BCV', fecha_emision AS Emision, CASE WHEN pagado=1 THEN 'Pagado' ELSE 'Pendiente' END AS Estado FROM mensualidades WHERE usuario_id = ? ORDER BY id DESC",
            conn, params=(usr["id"],)
        )
        conn.close()
        if not df_men.empty:
            st.dataframe(df_men, use_container_width=True, hide_index=True)
        else:
            st.info("No tiene mensualidades registradas aun.")

    with tab_reportar:
        st.markdown("#### Registrar Nuevo Reporte de Pago")
        st.caption(f"Cuenta receptora: {cfg.get('banco_receptor')} | {cfg.get('cuenta_receptora')} | Pago Movil: {cfg.get('pago_movil_tel')} ({cfg.get('pago_movil_ci')})")

        with st.form("form_reporte_pago"):
            col_a, col_b = st.columns(2)
            with col_a:
                periodo_p = st.text_input("Periodo a pagar (MMAAAA)", value=datetime.now().strftime("%m%Y"))
                moneda_p = st.selectbox("Moneda del Pago", ["BS", "USD"])
                monto_p = st.number_input("Monto Pagado", min_value=0.01, step=1.0, format="%.2f")
            with col_b:
                metodo_p = st.selectbox("Metodo de Pago", ["Transferencia", "Pago Movil", "Efectivo USD", "Zelle"])
                banco_p = st.selectbox("Banco Origen", BANCOS_VENEZUELA)
                ref_p = st.text_input("Numero de Referencia").strip()

            fecha_p = st.date_input("Fecha de la Operacion", value=datetime.now())
            submitted = st.form_submit_button("Enviar Reporte de Pago")

            if submitted:
                if not ref_p or not periodo_p:
                    st.error("Debe indicar el periodo y el numero de referencia.")
                else:
                    tasa = float(cfg.get("tasa_bcv") or 1.0)
                    if moneda_p == "BS":
                        monto_bs = round(monto_p, 2)
                        monto_usd = round(monto_p / tasa, 2) if tasa > 0 else 0.0
                    else:
                        monto_usd = round(monto_p, 2)
                        monto_bs = round(monto_p * tasa, 2)

                    fecha_str = fecha_p.strftime("%d%m%Y")
                    conn = get_conn()
                    conn.execute("""
                        INSERT INTO pagos (usuario_id, puesto, fecha_pago, periodo, monto, monto_usd, tasa_aplicada, moneda, metodo, banco_origen, referencia, estado)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pendiente')
                    """, (usr["id"], usr["puesto"], fecha_str, periodo_p.strip(), monto_bs, monto_usd, tasa, moneda_p, metodo_p, banco_p, ref_p))
                    conn.commit()
                    conn.close()
                    st.success("Reporte de pago enviado correctamente. Queda sujeto a verificacion administrativa.")

    with tab_recibos:
        st.markdown("#### Pagos Reportados y Recibos Oficiales")
        conn = get_conn()
        pagos_usr = conn.execute("SELECT * FROM pagos WHERE usuario_id = ? ORDER BY id DESC", (usr["id"],)).fetchall()
        conn.close()

        if not pagos_usr:
            st.info("No hay pagos registrados.")
        else:
            for p in pagos_usr:
                p_dict = dict(p)
                estado = p_dict["estado"]
                with st.container(border=True):
                    c_info, c_acc = st.columns([4, 1])
                    with c_info:
                        st.write(f"**Periodo:** {p_dict['periodo']} | **Fecha:** {p_dict['fecha_pago']} | **Ref:** {p_dict['referencia']}")
                        st.write(f"**Monto:** Bs. {float(p_dict['monto']):,.2f} ($ {float(p_dict['monto_usd']):,.2f}) | **Metodo:** {p_dict['metodo']}")
                        if estado == "Aprobado":
                            st.success(f"Estado: APROBADO — Recibo {p_dict.get('numero_recibo', '')}")
                        elif estado == "Rechazado":
                            st.error(f"Estado: RECHAZADO — Motivo: {p_dict.get('motivo_rechazo', 'Sin especificar')}")
                        else:
                            st.warning("Estado: PENDIENTE DE REVISION")

                    with c_acc:
                        if estado == "Aprobado":
                            pdf_data = generar_recibo_pdf(p_dict, usr, cfg)
                            st.download_button(
                                label="Descargar PDF",
                                data=pdf_data,
                                file_name=f"{p_dict.get('numero_recibo') or 'Recibo'}.pdf",
                                mime="application/pdf",
                                key=f"dl_pdf_{p_dict['id']}"
                            )

    with tab_perfil:
        st.markdown("#### Actualizar Informacion de Contacto")
        with st.form("form_perfil_usr"):
            email_u = st.text_input("Correo Electronico", value=usr.get("email", ""))
            tel_u = st.text_input("Telefono", value=usr.get("telefono", ""))
            clave_u = st.text_input("Clave de Acceso", value=usr.get("clave", ""), type="password")
            if st.form_submit_button("Guardar Cambios"):
                conn = get_conn()
                conn.execute("UPDATE usuarios SET email = ?, telefono = ?, clave = ? WHERE id = ?", (email_u.strip(), tel_u.strip(), clave_u.strip(), usr["id"]))
                conn.commit()
                conn.close()
                st.success("Datos actualizados correctamente.")

# ==============================================================================
# PANEL DE ADMINISTRACION
# ==============================================================================
elif st.session_state.rol == "admin":
    tab_resumen, tab_tasa, tab_usuarios, tab_facturacion, tab_pagos, tab_banco, tab_config = st.tabs([
        "Resumen",
        "Tasa BCV",
        "Puestos y Usuarios",
        "Facturacion Mensual",
        "Validacion de Pagos",
        "Conciliacion Bancaria",
        "Configuracion"
    ])

    # 1. RESUMEN
    with tab_resumen:
        conn = get_conn()
        tot_usr = conn.execute("SELECT COUNT(*) FROM usuarios WHERE activo = 1").fetchone()[0]
        deuda_tot_bs = conn.execute("SELECT COALESCE(SUM(saldo), 0) FROM usuarios WHERE activo = 1").fetchone()[0]
        deuda_tot_usd = conn.execute("SELECT COALESCE(SUM(saldo_usd), 0) FROM usuarios WHERE activo = 1").fetchone()[0]
        pend_pagos = conn.execute("SELECT COUNT(*) FROM pagos WHERE estado = 'Pendiente'").fetchone()[0]
        conn.close()

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Puestos Activos", tot_usr)
        m2.metric("Por Cobrar Total (Bs.)", f"Bs. {float(deuda_tot_bs):,.2f}")
        m3.metric("Por Cobrar Total (USD)", f"$ {float(deuda_tot_usd):,.2f}")
        m4.metric("Pagos por Validar", pend_pagos)

    # 2. TASA BCV
    with tab_tasa:
        st.subheader("Gestion de Tasa Oficial BCV (USD / Bs.)")
        col_t1, col_t2 = st.columns(2)
        with col_t1:
            st.info(f"Tasa actual guardada: **Bs. {float(cfg.get('tasa_bcv', 1.0)):,.2f}** (Actualizada: {cfg.get('fecha_tasa_bcv', 'N/A')})")
            if st.button("Consultar Tasa BCV en Linea"):
                ok, tasa_web, fuente_web = consultar_tasa_bcv_online()
                if ok and tasa_web > 0:
                    guardar_tasa_bcv(tasa_web, fuente_web)
                    st.success(f"Tasa actualizada desde {fuente_web}: Bs. {tasa_web:,.2f}")
                    st.rerun()
                else:
                    st.error(fuente_web)

        with col_t2:
            with st.form("form_tasa_manual"):
                tasa_man = st.number_input("Ingresar Tasa BCV Manualmente (Bs.)", min_value=0.01, value=float(cfg.get("tasa_bcv") or 1.0), format="%.2f")
                if st.form_submit_button("Guardar Tasa Manual"):
                    guardar_tasa_bcv(tasa_man, "Manual")
                    st.success("Tasa BCV guardada correctamente.")
                    st.rerun()

        conn = get_conn()
        df_tasas = leer_df("SELECT fecha AS Fecha, tasa AS 'Tasa Bs.', fuente AS Fuente FROM historial_tasas ORDER BY id DESC LIMIT 20", conn)
        conn.close()
        if not df_tasas.empty:
            st.dataframe(df_tasas, use_container_width=True, hide_index=True)

    # 3. PUESTOS Y USUARIOS
    with tab_usuarios:
        st.subheader("Registro, Edicion y Eliminacion de Puestos")
        with st.expander("Registrar Nuevo Puesto"):
            with st.form("form_nuevo_usr"):
                c1, c2, c3 = st.columns(3)
                puesto_n = c1.text_input("Puesto (Ej. A-01)").strip().upper()
                nombre_n = c2.text_input("Nombre Propietario").strip()
                cedula_n = c3.text_input("Cedula / RIF").strip()

                c4, c5, c6 = st.columns(3)
                tel_n = c4.text_input("Telefono").strip()
                email_n = c5.text_input("Correo Electronico").strip()
                clave_n = c6.text_input("Clave Inicial", value="1234").strip()

                c7, c8 = st.columns(2)
                banco_n = c7.selectbox("Banco del Propietario", BANCOS_VENEZUELA)
                cuenta_n = c8.text_input("Cuenta Bancaria Propietario").strip()

                c9, c10 = st.columns(2)
                deuda_bs_n = c9.number_input("Deuda Historica Inicial (Bs.)", min_value=0.0, step=1.0, format="%.2f")
                deuda_usd_n = c10.number_input("Deuda Historica Inicial (USD)", min_value=0.0, step=1.0, format="%.2f")

                if st.form_submit_button("Guardar Puesto"):
                    if not puesto_n or not nombre_n:
                        st.error("Puesto y Nombre son obligatorios.")
                    else:
                        try:
                            conn = get_conn()
                            cur = conn.cursor()
                            cur.execute("""
                                INSERT INTO usuarios (puesto, nombre, cedula, telefono, email, banco, cuenta, clave, deuda_inicial, deuda_inicial_usd, saldo, saldo_usd)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """, (puesto_n, nombre_n, cedula_n, tel_n, email_n, banco_n, cuenta_n, clave_n, deuda_bs_n, deuda_usd_n, deuda_bs_n, deuda_usd_n))
                            conn.commit()
                            conn.close()
                            st.success(f"Puesto {puesto_n} registrado.")
                            st.rerun()
                        except Exception:
                            st.error("Ya existe un usuario con ese numero de puesto.")

        conn = get_conn()
        usuarios_lista = conn.execute("SELECT * FROM usuarios ORDER BY puesto ASC").fetchall()
        conn.close()

        if usuarios_lista:
            df_u = pd.DataFrame([dict(u) for u in usuarios_lista])
            cols_ver = ["id", "puesto", "nombre", "cedula", "telefono", "email", "deuda_inicial", "deuda_inicial_usd", "saldo", "saldo_usd"]
            st.dataframe(df_u[cols_ver], use_container_width=True, hide_index=True)

            st.markdown("#### Editar o Eliminar Puesto")
            opciones_u = {f"{u['puesto']} - {u['nombre']}": dict(u) for u in usuarios_lista}
            sel_u_label = st.selectbox("Seleccione Puesto", list(opciones_u.keys()))
            u_edit = opciones_u[sel_u_label]

            with st.form("form_editar_usr"):
                ec1, ec2, ec3 = st.columns(3)
                e_nombre = ec1.text_input("Nombre", value=u_edit["nombre"])
                e_cedula = ec2.text_input("Cedula / RIF", value=u_edit.get("cedula", ""))
                e_tel = ec3.text_input("Telefono", value=u_edit.get("telefono", ""))

                ec4, ec5, ec6 = st.columns(3)
                e_email = ec4.text_input("Correo Electronico", value=u_edit.get("email", ""))
                e_clave = ec5.text_input("Clave de Acceso", value=u_edit.get("clave", "1234"))
                idx_b = BANCOS_VENEZUELA.index(u_edit["banco"]) if u_edit.get("banco") in BANCOS_VENEZUELA else 0
                e_banco = ec6.selectbox("Banco", BANCOS_VENEZUELA, index=idx_b)

                ec7, ec8, ec9 = st.columns(3)
                e_cuenta = ec7.text_input("Cuenta Bancaria", value=u_edit.get("cuenta", ""))
                e_deuda_bs = ec8.number_input("Deuda Historica Inicial (Bs.)", value=float(u_edit.get("deuda_inicial") or 0.0), format="%.2f")
                e_deuda_usd = ec9.number_input("Deuda Historica Inicial (USD)", value=float(u_edit.get("deuda_inicial_usd") or 0.0), format="%.2f")

                if st.form_submit_button("Actualizar Puesto y Recalcular Saldo"):
                    conn = get_conn()
                    conn.execute("""
                        UPDATE usuarios
                        SET nombre = ?, cedula = ?, telefono = ?, email = ?, clave = ?, banco = ?, cuenta = ?, deuda_inicial = ?, deuda_inicial_usd = ?
                        WHERE id = ?
                    """, (e_nombre.strip(), e_cedula.strip(), e_tel.strip(), e_email.strip(), e_clave.strip(), e_banco, e_cuenta.strip(), e_deuda_bs, e_deuda_usd, u_edit["id"]))
                    conn.commit()
                    conn.close()
                    recalcular_saldo_usuario(u_edit["id"])
                    st.success("Usuario y saldos actualizados.")
                    st.rerun()

            if st.button(f"Eliminar Puesto {u_edit['puesto']}", type="secondary"):
                conn = get_conn()
                conn.execute("DELETE FROM mensualidades WHERE usuario_id = ?", (u_edit["id"],))
                conn.execute("DELETE FROM pagos WHERE usuario_id = ?", (u_edit["id"],))
                conn.execute("DELETE FROM usuarios WHERE id = ?", (u_edit["id"],))
                conn.commit()
                conn.close()
                st.warning(f"Puesto {u_edit['puesto']} eliminado.")
                st.rerun()

    # 4. FACTURACION MENSUAL
    with tab_facturacion:
        st.subheader("Generacion y Gestion de Cuotas Mensuales")
        tasa_bcv = float(cfg.get("tasa_bcv") or 1.0)
        st.caption(f"Tasa BCV activa para conversion: Bs. {tasa_bcv:,.2f} / USD")

        with st.form("form_generar_cuota"):
            fc1, fc2, fc3 = st.columns(3)
            periodo_f = fc1.text_input("Periodo a Facturar (MMAAAA)", value=datetime.now().strftime("%m%Y")).strip()
            moneda_f = fc2.selectbox("Moneda Base de la Cuota", ["USD", "BS"])
            monto_f = fc3.number_input("Monto de la Cuota", min_value=0.01, step=1.0, format="%.2f")
            desc_f = st.text_input("Concepto", value="Cuota Mensual de Estacionamiento")

            if st.form_submit_button("Generar Facturacion Masiva"):
                if not periodo_f:
                    st.error("Debe especificar el periodo.")
                else:
                    conn = get_conn()
                    cur = conn.cursor()
                    usuarios_act = cur.execute("SELECT id, puesto FROM usuarios WHERE activo = 1").fetchall()

                    if moneda_f == "USD":
                        m_usd = round(monto_f, 2)
                        m_bs = round(monto_f * tasa_bcv, 2)
                    else:
                        m_bs = round(monto_f, 2)
                        m_usd = round(monto_f / tasa_bcv, 2) if tasa_bcv > 0 else 0.0

                    fecha_em = datetime.now().strftime("%d%m%Y")
                    creados = 0
                    omitidos = 0

                    for u in usuarios_act:
                        existe = cur.execute(
                            "SELECT id FROM mensualidades WHERE usuario_id = ? AND periodo = ?",
                            (u["id"], periodo_f)
                        ).fetchone()
                        if existe:
                            omitidos += 1
                            continue

                        cur.execute("""
                            INSERT INTO mensualidades (usuario_id, puesto, periodo, monto, monto_usd, tasa_aplicada, descripcion, fecha_emision, pagado)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """, (u["id"], u["puesto"], periodo_f, m_bs, m_usd, tasa_bcv, desc_f, fecha_em))
                        creados += 1

                    conn.commit()
                    conn.close()

                    for u in usuarios_act:
                        recalcular_saldo_usuario(u["id"])

                    st.success(f"Facturacion completada: {creados} cuotas creadas, {omitidos} omitidas (ya existian para el periodo {periodo_f}).")

        conn = get_conn()
        df_cuotas = leer_df("SELECT id, puesto AS Puesto, periodo AS Periodo, monto AS 'Monto Bs.', monto_usd AS 'Monto USD', descripcion AS Concepto, fecha_emision AS Fecha, CASE WHEN pagado=1 THEN 'Pagado' ELSE 'Pendiente' END AS Estado FROM mensualidades ORDER BY id DESC LIMIT 100", conn)
        conn.close()
        if not df_cuotas.empty:
            st.markdown("#### Cuotas Emitidas Recientes")
            st.dataframe(df_cuotas, use_container_width=True, hide_index=True)

    # 5. VALIDACION DE PAGOS
    with tab_pagos:
        st.subheader("Validacion Manual de Reportes de Pago")
        conn = get_conn()
        pagos_pend = conn.execute("""
            SELECT p.*, u.nombre AS nombre_usuario, u.email AS email_usuario
            FROM pagos p
            LEFT JOIN usuarios u ON p.usuario_id = u.id
            WHERE p.estado = 'Pendiente'
            ORDER BY p.id ASC
        """).fetchall()
        conn.close()

        if not pagos_pend:
            st.info("No hay pagos pendientes por validar.")
        else:
            for p in pagos_pend:
                pd_row = dict(p)
                with st.container(border=True):
                    st.write(f"**Puesto:** {pd_row['puesto']} — {pd_row.get('nombre_usuario', '')} ({pd_row.get('email_usuario', 'Sin correo')})")
                    st.write(f"**Periodo:** {pd_row['periodo']} | **Fecha:** {pd_row['fecha_pago']} | **Ref:** `{pd_row['referencia']}`")
                    st.write(f"**Monto:** Bs. {float(pd_row['monto']):,.2f} ($ {float(pd_row['monto_usd']):,.2f}) | **Metodo:** {pd_row['metodo']} | **Banco:** {pd_row['banco_origen']}")

                    col_ok, col_rej = st.columns([1, 2])
                    with col_ok:
                        if st.button("Aprobar y Enviar Recibo", key=f"apr_{pd_row['id']}", type="primary"):
                            ok_p, msg_p = procesar_aprobacion_pago(pd_row["id"], cfg)
                            if ok_p:
                                st.success(msg_p)
                                st.rerun()
                            else:
                                st.error(msg_p)
                    with col_rej:
                        motivo_r = st.text_input("Motivo de rechazo", key=f"mot_{pd_row['id']}", placeholder="Ej. Referencia no encontrada en banco")
                        if st.button("Rechazar Pago", key=f"rec_{pd_row['id']}"):
                            mot = motivo_r.strip() or "Referencia no verificada en estado de cuenta."
                            ok_r, msg_r = procesar_rechazo_pago(pd_row["id"], mot, cfg)
                            if ok_r:
                                st.warning(msg_r)
                                st.rerun()

    # 6. CONCILIACION BANCARIA
    with tab_banco:
        st.subheader("Conciliacion Bancaria Automatica (Excel / CSV)")
        archivo_banco = st.file_uploader("Subir Estado de Cuenta Bancario (.xlsx o .csv)", type=["xlsx", "csv"])
        if archivo_banco is not None:
            try:
                if archivo_banco.name.endswith(".csv"):
                    df_b = pd.read_csv(archivo_banco, dtype=str)
                else:
                    df_b = pd.read_excel(archivo_banco, dtype=str)

                st.dataframe(df_b.head(10), use_container_width=True)
                col_ref_banco = st.selectbox("Seleccione la columna que contiene el Numero de Referencia", df_b.columns)

                if st.button("Ejecutar Conciliacion Automatica"):
                    refs_banco = set(df_b[col_ref_banco].dropna().astype(str).str.strip().tolist())
                    conn = get_conn()
                    pendientes = conn.execute("SELECT id, referencia FROM pagos WHERE estado = 'Pendiente'").fetchall()
                    conn.close()

                    conciliados = 0
                    for p in pendientes:
                        ref_p = str(p["referencia"]).strip()
                        if any(ref_p in r_b or r_b in ref_p for r_b in refs_banco if len(r_b) >= 4):
                            procesar_aprobacion_pago(p["id"], cfg)
                            conciliados += 1

                    st.success(f"Conciliacion finalizada: {conciliados} pagos aprobados y notificados por correo.")
            except Exception as e:
                st.error(f"Error al procesar el archivo bancario: {str(e)}")

    # 7. CONFIGURACION
    with tab_config:
        st.subheader("Configuracion General y Notificaciones por Correo")
        with st.form("form_config_general"):
            c1, c2 = st.columns(2)
            n_emp = c1.text_input("Nombre de la Empresa", value=cfg.get("nombre_empresa", ""))
            rif_emp = c2.text_input("RIF", value=cfg.get("rif", ""))
            dir_emp = c1.text_input("Direccion", value=cfg.get("direccion", ""))
            tel_emp = c2.text_input("Telefono", value=cfg.get("telefono", ""))

            c3, c4 = st.columns(2)
            col_p = c3.color_picker("Color Primario", value=cfg.get("color_primario") or "#1E3A8A")
            col_s = c4.color_picker("Color Secundario", value=cfg.get("color_secundario") or "#2563EB")

            b_rec = c1.selectbox("Banco Receptor", BANCOS_VENEZUELA, index=BANCOS_VENEZUELA.index(cfg["banco_receptor"]) if cfg.get("banco_receptor") in BANCOS_VENEZUELA else 0)
            cta_rec = c2.text_input("Cuenta Receptora", value=cfg.get("cuenta_receptora", ""))
            pm_tel = c1.text_input("Telefono Pago Movil", value=cfg.get("pago_movil_tel", ""))
            pm_ci = c2.text_input("RIF / Cedula Pago Movil", value=cfg.get("pago_movil_ci", ""))

            st.markdown("#### Configuracion de Correo Electronico (Resend)")
            r_key = st.text_input("Resend API Key", value=cfg.get("resend_api_key", ""), type="password")
            r_rem = st.text_input("Correo Remitente", value=cfg.get("resend_remitente", "onboarding@resend.dev"))
            r_rep = st.text_input("Correo Reply-To (Opcional)", value=cfg.get("resend_reply_to", ""))

            a_pass = st.text_input("Clave de Administrador", value=cfg.get("admin_pass", "admin123"), type="password")
            logo_file = st.file_uploader("Subir Logo Corporativo (PNG/JPG)", type=["png", "jpg", "jpeg"])

            if st.form_submit_button("Guardar Configuracion"):
                logo_b64 = cfg.get("logo_base64", "")
                if logo_file is not None:
                    logo_b64 = base64.b64encode(logo_file.read()).decode("utf-8")

                conn = get_conn()
                conn.execute("""
                    UPDATE configuracion SET
                        nombre_empresa = ?, rif = ?, direccion = ?, telefono = ?,
                        color_primario = ?, color_secundario = ?, logo_base64 = ?,
                        admin_pass = ?, banco_receptor = ?, cuenta_receptora = ?,
                        pago_movil_tel = ?, pago_movil_ci = ?,
                        resend_api_key = ?, resend_remitente = ?, resend_reply_to = ?
                """, (n_emp, rif_emp, dir_emp, tel_emp, col_p, col_s, logo_b64, a_pass, b_rec, cta_rec, pm_tel, pm_ci, r_key.strip(), r_rem.strip(), r_rep.strip()))
                conn.commit()
                conn.close()
                st.success("Configuracion guardada correctamente.")
                st.rerun()

        st.markdown("#### Probar Envio de Correo")
        correo_prueba = st.text_input("Correo destino para prueba")
        if st.button("Enviar Correo de Prueba"):
            ok_t, msg_t = enviar_correo_notificacion(
                correo_prueba,
                "Prueba de Correo - Sistema de Estacionamiento",
                "<p>Este es un correo de prueba exitoso desde su sistema ERP.</p>",
                get_config()
            )
            if ok_t:
                st.success(msg_t)
            else:
                st.error(msg_t)
