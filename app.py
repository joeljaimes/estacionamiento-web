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

TIPOS_VEHICULO = ["Carro", "Moto"]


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


def get_conn():
    url = st.secrets["TURSO_DATABASE_URL"].strip()
    token = st.secrets["TURSO_AUTH_TOKEN"].strip()
    return TursoConnectionWrapper(libsql.connect(database=url, auth_token=token))


def leer_df(sql, conn, params=()):
    cur = conn.execute(sql, params)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description] if cur.description else []
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame([dict(r) for r in rows], columns=cols)


def agregar_fila_total(df, col_etiqueta, cols_sumar):
    if df.empty:
        return df
    df_out = df.copy()
    fila_tot = {c: "" for c in df_out.columns}
    fila_tot[col_etiqueta] = f"TOTAL ({len(df_out)} reg.)"
    for col in cols_sumar:
        if col in df_out.columns:
            df_out[col] = pd.to_numeric(df_out[col], errors="coerce").fillna(0.0)
            fila_tot[col] = round(float(df_out[col].sum()), 2)
    return pd.concat([df_out, pd.DataFrame([fila_tot])], ignore_index=True)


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

    migraciones = {
        "configuracion": {
            "resend_reply_to": "TEXT DEFAULT ''",
            "dominio_verificado": "INTEGER DEFAULT 0",
            "tasa_bcv": "REAL DEFAULT 1.0",
            "fecha_tasa_bcv": "TEXT DEFAULT ''"
        },
        "usuarios": {
            "tipo_vehiculo": "TEXT DEFAULT 'Carro'",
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

    conn.commit()
    conn.close()
    return True


@st.cache_data(ttl=300)
def get_config():
    conn = get_conn()
    r = conn.execute("SELECT * FROM configuracion LIMIT 1").fetchone()
    conn.close()
    return dict(r) if r else {}


@st.cache_data(ttl=300)
def get_usuarios_cache():
    conn = get_conn()
    rows = [dict(u) for u in conn.execute("SELECT * FROM usuarios ORDER BY puesto ASC").fetchall()]
    conn.close()
    for u in rows:
        u["tipo_vehiculo"] = u.get("tipo_vehiculo") or "Carro"
    return rows


@st.cache_data(ttl=120)
def get_resumen_admin_cache():
    conn = get_conn()
    stats = conn.execute("""
        SELECT 
            COUNT(*) AS cnt,
            COALESCE(SUM(saldo), 0) AS sbs,
            COALESCE(SUM(saldo_usd), 0) AS susd,
            SUM(CASE WHEN COALESCE(tipo_vehiculo, 'Carro') = 'Carro' THEN 1 ELSE 0 END) AS cc,
            SUM(CASE WHEN tipo_vehiculo = 'Moto' THEN 1 ELSE 0 END) AS cm
        FROM usuarios WHERE activo = 1
    """).fetchone()
    pp = conn.execute("SELECT COUNT(*) AS c FROM pagos WHERE estado='Pendiente'").fetchone()["c"]
    df_moro = leer_df(
        "SELECT puesto AS Puesto, COALESCE(tipo_vehiculo,'Carro') AS Vehiculo, nombre AS Propietario, "
        "cedula AS Cedula, telefono AS Telefono, email AS Correo, deuda_inicial_usd AS 'Deuda Ini USD', "
        "saldo AS 'Saldo Bs.', saldo_usd AS 'Saldo USD' "
        "FROM usuarios WHERE activo=1 ORDER BY saldo_usd DESC, puesto ASC",
        conn
    )
    conn.close()
    return dict(stats), pp, df_moro


@st.cache_data(ttl=120)
def get_historial_tasas_cache():
    conn = get_conn()
    df = leer_df("SELECT fecha AS Fecha, tasa AS 'Tasa Bs.', fuente AS Fuente FROM historial_tasas ORDER BY id DESC LIMIT 20", conn)
    conn.close()
    return df


@st.cache_data(ttl=60)
def get_pagos_cache(estado, periodo, query):
    sql_p = "SELECT p.*, u.nombre AS nu, u.email AS eu, COALESCE(u.tipo_vehiculo,'Carro') AS tv FROM pagos p LEFT JOIN usuarios u ON p.usuario_id=u.id WHERE 1=1"
    prm = []
    if estado != "Todos":
        sql_p += " AND p.estado=?"
        prm.append(estado)
    if periodo:
        sql_p += " AND p.periodo=?"
        prm.append(periodo)
    if query:
        sql_p += " AND (UPPER(p.puesto) LIKE ? OR UPPER(p.referencia) LIKE ?)"
        prm.extend([f"%{query}%", f"%{query}%"])
    sql_p += " ORDER BY p.id DESC LIMIT 50"

    conn = get_conn()
    rows = [dict(r) for r in conn.execute(sql_p, prm).fetchall()]
    conn.close()
    return rows


def limpiar_caches_datos():
    get_usuarios_cache.clear()
    get_resumen_admin_cache.clear()
    get_pagos_cache.clear()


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
    get_historial_tasas_cache.clear()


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
    limpiar_caches_datos()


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
    c.drawString(50, y, "DATOS DEL PROPIETARIO / PUESTO")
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

    y -= 55
    c.setFont("Helvetica-Oblique", 9)
    c.setFillColor(colors.dimgray)
    c.drawString(50, y, f"Constancia oficial de pago aprobada. Emitido el {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


def enviar_correo(dest, asunto, html, cfg, pdf_bytes=None, pdf_nom="recibo.pdf"):
    key = (cfg.get("resend_api_key") or "").strip()
    if not key:
        return False, "Sin API Key Resend configurada."
    if not dest or "@" not in dest:
        return False, "Usuario sin correo valido."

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
        r = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
            timeout=15
        )
        if r.status_code in (200, 201):
            return True, "Correo enviado."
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
        "UPDATE pagos SET estado='Aprobado', motivo_rechazo='', fecha_revision=?, numero_recibo=? WHERE id=?",
        (datetime.now().strftime("%Y-%m-%d %H:%M"), rec, pid)
    )
    cur.execute(
        "UPDATE mensualidades SET pagado=1 WHERE usuario_id=? AND periodo=?",
        (u["id"], p["periodo"])
    )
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
        "UPDATE pagos SET estado='Rechazado', motivo_rechazo=?, fecha_revision=? WHERE id=?",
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
    limpiar_caches_datos()
    return True, "Rechazado."


@st.fragment
def seccion_lista_edicion_puestos():
    ulista = get_usuarios_cache()

    with st.form("f_filtros_puestos", border=False):
        fc1, fc2, fc3 = st.columns([3, 1.5, 1])
        bq_in = fc1.text_input("Buscar puesto, nombre o cedula", key="in_bq_usr")
        ft_in = fc2.selectbox("Filtrar Vehiculo", ["Todos", "Carro", "Moto"], key="in_ft_usr")
        fc3.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        fc3.form_submit_button("Filtrar", use_container_width=True)

    bq = bq_in.strip().lower()
    ft = ft_in

    if not ulista:
        st.info("No hay puestos registrados. Usa la pestana 'Nuevo Puesto Individual' o 'Carga Masiva'.")
        return

    filt = [
        u for u in ulista
        if (ft == "Todos" or u["tipo_vehiculo"] == ft)
        and (not bq or bq in u["puesto"].lower() or bq in u["nombre"].lower() or bq in str(u.get("cedula", "")).lower())
    ]

    if filt:
        cols_u = ["puesto", "tipo_vehiculo", "nombre", "cedula", "telefono", "email", "deuda_inicial", "deuda_inicial_usd", "saldo", "saldo_usd"]
        df_show = pd.DataFrame(filt)[cols_u].copy()
        df_show.insert(0, "Editar", False)
        ed_tabla = st.data_editor(
            df_show,
            use_container_width=True,
            hide_index=True,
            disabled=cols_u,
            column_config={
                "Editar": st.column_config.CheckboxColumn("Sel.", help="Marca la casilla para editar este puesto", default=False)
            },
            key="tabla_puestos_editor"
        )
        seleccionados = ed_tabla[ed_tabla["Editar"] == True]
        if not seleccionados.empty:
            puesto_sel = seleccionados.iloc[0]["puesto"]
            ued = next((u for u in filt if u["puesto"] == puesto_sel), filt[0])
        else:
            ued = filt[0]
    else:
        st.warning("No se encontraron puestos con ese filtro.")
        ued = ulista[0]

    st.markdown(f"#### Editar Puesto: {ued['puesto']} ({ued['tipo_vehiculo']}) — {ued['nombre']}")
    st.caption("Marca la casilla 'Sel.' en la tabla superior para cargar otro puesto aqui.")
    with st.form(f"f_ed_u_{ued['id']}"):
        e1, e2, e3, e4 = st.columns(4)
        enom = e1.text_input("Nombre", value=ued["nombre"])
        etv = e2.selectbox("Vehiculo", TIPOS_VEHICULO, index=TIPOS_VEHICULO.index(ued["tipo_vehiculo"]))
        eced = e3.text_input("Cedula", value=ued.get("cedula", ""))
        etel = e4.text_input("Telefono", value=ued.get("telefono", ""))
        e5, e6, e7 = st.columns(3)
        eem = e5.text_input("Correo", value=ued.get("email", ""))
        edbs = e6.number_input("Deuda Ini (Bs.)", value=float(ued.get("deuda_inicial") or 0.0), format="%.2f")
        edusd = e7.number_input("Deuda Ini (USD)", value=float(ued.get("deuda_inicial_usd") or 0.0), format="%.2f")

        if st.form_submit_button("Actualizar Puesto", type="primary"):
            conn = get_conn()
            conn.execute(
                "UPDATE usuarios SET nombre=?, tipo_vehiculo=?, cedula=?, telefono=?, email=?, deuda_inicial=?, deuda_inicial_usd=? WHERE id=?",
                (enom.strip(), etv, eced.strip(), etel.strip(), eem.strip(), edbs, edusd, ued["id"])
            )
            conn.commit()
            conn.close()
            recalcular_saldo_usuario(ued["id"])
            st.success(f"Puesto {ued['puesto']} actualizado.")
            st.rerun(scope="fragment")


@st.fragment
def seccion_validacion_pagos(cfg):
    with st.form("f_filtros_pagos", border=False):
        vp1, vp2, vp3, vp4 = st.columns([1.5, 1.5, 2, 1])
        fe_p = vp1.selectbox("Estado", ["Pendiente", "Aprobado", "Rechazado", "Todos"])
        fp_p = vp2.text_input("Periodo (Opcional)", placeholder="2026-12").strip()
        fq_p = vp3.text_input("Puesto o Ref. (Opcional)").strip().upper()
        vp4.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        vp4.form_submit_button("Buscar", use_container_width=True)

    plista = get_pagos_cache(fe_p, fp_p, fq_p)

    if not plista:
        st.info("Sin registros para esos filtros.")
    for pr in plista:
        with st.container(border=True):
            st.write(f"**Puesto:** {pr['puesto']} ({pr['tv']}) — {pr.get('nu', '')} ({pr.get('eu', '')}) | **Estado:** `{pr['estado']}`")
            st.write(f"**Periodo:** {pr['periodo']} | **Fecha:** {pr['fecha_pago']} | **Ref:** `{pr['referencia']}` | **Monto:** Bs. {float(pr['monto']):,.2f} ($ {float(pr['monto_usd']):,.2f}) | **Banco:** {pr['banco_origen']}")
            if pr.get("comprobante_url"):
                st.markdown(f"[Ver Comprobante]({pr['comprobante_url']})")
            if pr["estado"] == "Pendiente":
                c1, c2 = st.columns([1, 2])
                if c1.button("Aprobar y Enviar Recibo", key=f"a_{pr['id']}", type="primary"):
                    ok, msg = aprobar_pago(pr["id"], cfg)
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)
                    st.rerun(scope="fragment")
                mot = c2.text_input("Motivo rechazo", key=f"m_{pr['id']}")
                if c2.button("Rechazar", key=f"r_{pr['id']}"):
                    ok, msg = rechazar_pago(pr["id"], mot.strip() or "Referencia no verificada.", cfg)
                    st.warning(msg)
                    st.rerun(scope="fragment")


init_db()
cfg = get_config()
c_prim = cfg.get("color_primario") or "#1E3A8A"
c_sec = cfg.get("color_secundario") or "#2563EB"

st.markdown(f"""
<style>
.header-corp {{
    background: linear-gradient(90deg, {c_prim} 0%, {c_sec} 100%);
    padding: 18px 24px;
    border-radius: 8px;
    color: white;
    margin-bottom: 18px;
}}
.header-corp h1 {{
    margin: 0;
    font-size: 1.55rem;
    color: white;
}}
.header-corp p {{
    margin: 4px 0 0 0;
    font-size: 0.9rem;
    opacity: 0.92;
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
    <div class="header-corp">
        <h1>{cfg.get('nombre_empresa', 'Administradora Estacionamiento C.A.')}</h1>
        <p>RIF: {cfg.get('rif', '')} | Tasa BCV: <strong>Bs. {float(cfg.get('tasa_bcv') or 1.0):,.2f} / USD</strong> ({cfg.get('fecha_tasa_bcv') or 'Sin actualizar'})</p>
    </div>
    """, unsafe_allow_html=True)

st.session_state.setdefault("rol", None)
st.session_state.setdefault("usuario_actual", None)

with st.sidebar:
    st.subheader("Acceso al Sistema")
    if st.session_state.rol is None:
        perfil = st.radio("Perfil", ["Propietario / Usuario", "Administrador"])
        if perfil == "Propietario / Usuario":
            p_in = st.text_input("Numero de Puesto").strip().upper()
            cl_in = st.text_input("Clave de Acceso", type="password")
            if st.button("Ingresar como Usuario", use_container_width=True):
                conn = get_conn()
                u = conn.execute("SELECT * FROM usuarios WHERE UPPER(puesto)=? AND clave=? AND activo=1", (p_in, cl_in)).fetchone()
                conn.close()
                if u:
                    st.session_state.rol = "usuario"
                    st.session_state.usuario_actual = u["id"]
                    st.rerun()
                else:
                    st.error("Puesto o clave incorrectos.")
        else:
            ap_in = st.text_input("Clave Administrador", type="password")
            if st.button("Ingresar como Administrador", use_container_width=True):
                if ap_in == cfg.get("admin_pass", "admin123"):
                    st.session_state.rol = "admin"
                    st.rerun()
                else:
                    st.error("Clave incorrecta.")
    else:
        st.success(f"Sesion: {st.session_state.rol.upper()}")
        if st.button("Cerrar Sesion", use_container_width=True):
            st.session_state.rol = None
            st.session_state.usuario_actual = None
            st.rerun()

if st.session_state.rol is None:
    st.info("Inicie sesion en el panel izquierdo para gestionar puestos, cuotas, pagos y recibos.")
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
    if not u_row:
        conn.close()
        st.session_state.rol = None
        st.rerun()
    usr = dict(u_row)

    df_m = leer_df(
        "SELECT periodo AS Periodo, descripcion AS Concepto, monto AS 'Monto Bs.', monto_usd AS 'Monto USD', "
        "tasa_aplicada AS 'Tasa BCV', fecha_emision AS Emision, "
        "CASE WHEN pagado=1 THEN 'Pagado' ELSE 'Pendiente' END AS Estado "
        "FROM mensualidades WHERE usuario_id=? ORDER BY id DESC LIMIT 60",
        conn,
        (usr["id"],)
    )
    pags = conn.execute("SELECT * FROM pagos WHERE usuario_id=? ORDER BY id DESC LIMIT 60", (usr["id"],)).fetchall()
    conn.close()

    st.subheader(f"Bienvenido, {usr['nombre']} — Puesto {usr['puesto']} ({usr.get('tipo_vehiculo') or 'Carro'})")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Deuda Inicial (Bs.)", f"Bs. {float(usr.get('deuda_inicial', 0)):,.2f}")
    c2.metric("Deuda Inicial (USD)", f"$ {float(usr.get('deuda_inicial_usd', 0)):,.2f}")
    c3.metric("Saldo Pendiente (Bs.)", f"Bs. {float(usr.get('saldo', 0)):,.2f}")
    c4.metric("Saldo Pendiente (USD)", f"$ {float(usr.get('saldo_usd', 0)):,.2f}")

    t1, t2, t3, t4 = st.tabs(["Estado de Cuenta", "Reportar Pago", "Pagos y Recibos", "Mis Datos"])

    with t1:
        if not df_m.empty:
            df_m_tot = agregar_fila_total(df_m, "Periodo", ["Monto Bs.", "Monto USD"])
            st.dataframe(
                df_m_tot,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Monto Bs.": st.column_config.NumberColumn("Monto Bs.", format="%.2f"),
                    "Monto USD": st.column_config.NumberColumn("Monto USD", format="%.2f")
                }
            )
            tot_bs_m = pd.to_numeric(df_m["Monto Bs."], errors="coerce").fillna(0).sum()
            tot_usd_m = pd.to_numeric(df_m["Monto USD"], errors="coerce").fillna(0).sum()
            st.caption(f"**Total Facturado ({len(df_m)} cuotas):** Bs. {tot_bs_m:,.2f}  |  $ {tot_usd_m:,.2f} USD")
        else:
            st.info("Sin mensualidades registradas.")

    with t2:
        st.caption(f"Receptor: {cfg.get('banco_receptor')} | {cfg.get('cuenta_receptora')} | PM: {cfg.get('pago_movil_tel')} ({cfg.get('pago_movil_ci')})")
        with st.form("f_rep_pago"):
            ca, cb = st.columns(2)
            per_p = ca.text_input("Periodo (YYYY-MM)", value=datetime.now().strftime("%Y-%m"))
            mon_p = ca.selectbox("Moneda", ["BS", "USD"])
            mto_p = ca.number_input("Monto Pagado", min_value=0.01, step=1.0, format="%.2f")
            met_p = cb.selectbox("Metodo", ["Transferencia", "Pago Movil", "Efectivo USD", "Zelle"])
            bco_p = cb.selectbox("Banco Origen", BANCOS_VENEZUELA)
            ref_p = cb.text_input("Numero de Referencia").strip()
            cc, cd = st.columns(2)
            fch_p = cc.date_input("Fecha Operacion", value=datetime.now())
            url_p = cd.text_input("Enlace Comprobante (Opcional - Drive/Cloud)", placeholder="https://...").strip()

            if st.form_submit_button("Enviar Reporte"):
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

                    conn = get_conn()
                    conn.execute(
                        "INSERT INTO pagos (usuario_id, puesto, fecha_pago, periodo, monto, monto_usd, tasa_aplicada, "
                        "moneda, metodo, banco_origen, referencia, comprobante_url, estado) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'Pendiente')",
                        (usr["id"], usr["puesto"], str(fch_p), per_p.strip(), m_bs, m_usd, tasa, mon_p, met_p, bco_p, ref_p, url_p)
                    )
                    conn.commit()
                    conn.close()
                    limpiar_caches_datos()
                    st.success("Reporte enviado correctamente.")

    with t3:
        if not pags:
            st.info("No hay pagos registrados.")
        else:
            tot_pag_bs = sum(float(p["monto"] or 0) for p in pags if p["estado"] == "Aprobado")
            tot_pag_usd = sum(float(p["monto_usd"] or 0) for p in pags if p["estado"] == "Aprobado")
            st.info(f"**Total Pagos Aprobados:** Bs. {tot_pag_bs:,.2f}  |  $ {tot_pag_usd:,.2f} USD")
        for p in pags:
            pd_r = dict(p)
            with st.container(border=True):
                ci, ca = st.columns([4, 1])
                ci.write(f"**Periodo:** {pd_r['periodo']} | **Fecha:** {pd_r['fecha_pago']} | **Ref:** {pd_r['referencia']} | **Monto:** Bs. {float(pd_r['monto']):,.2f} ($ {float(pd_r['monto_usd']):,.2f})")
                if pd_r.get("comprobante_url"):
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

    with t4:
        with st.form("f_perf"):
            em_u = st.text_input("Correo", value=usr.get("email", ""))
            tl_u = st.text_input("Telefono", value=usr.get("telefono", ""))
            cl_u = st.text_input("Clave", value=usr.get("clave", ""), type="password")
            if st.form_submit_button("Guardar"):
                conn = get_conn()
                conn.execute("UPDATE usuarios SET email=?, telefono=?, clave=? WHERE id=?", (em_u.strip(), tl_u.strip(), cl_u.strip(), usr["id"]))
                conn.commit()
                conn.close()
                limpiar_caches_datos()
                st.success("Datos actualizados.")

elif st.session_state.rol == "admin":
    t_res, t_tasa, t_usr, t_fac, t_pag, t_bco, t_cfg = st.tabs([
        "Resumen y Reportes",
        "Tasa BCV",
        "Puestos y Usuarios",
        "Facturacion Mensual",
        "Validacion de Pagos",
        "Conciliacion Bancaria",
        "Configuracion"
    ])

    with t_res:
        ru, pp, df_moro = get_resumen_admin_cache()

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Puestos Activos", f"{ru['cnt']} ({ru['cc'] or 0} Carros / {ru['cm'] or 0} Motos)")
        m2.metric("Por Cobrar (Bs.)", f"Bs. {float(ru['sbs']):,.2f}")
        m3.metric("Por Cobrar (USD)", f"$ {float(ru['susd']):,.2f}")
        m4.metric("Pagos Pendientes", pp)

        st.markdown("#### Estado de Cuenta General y Morosidad")
        if not df_moro.empty:
            solo_moro = st.checkbox("Mostrar solo puestos con saldo pendiente (> $0)")
            df_ver = df_moro[df_moro["Saldo USD"] > 0].copy() if solo_moro else df_moro.copy()
            df_ver_tot = agregar_fila_total(df_ver, "Puesto", ["Deuda Ini USD", "Saldo Bs.", "Saldo USD"])

            st.dataframe(
                df_ver_tot,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Deuda Ini USD": st.column_config.NumberColumn("Deuda Ini USD", format="%.2f"),
                    "Saldo Bs.": st.column_config.NumberColumn("Saldo Bs.", format="%.2f"),
                    "Saldo USD": st.column_config.NumberColumn("Saldo USD", format="%.2f")
                }
            )

            tot_dini = pd.to_numeric(df_ver["Deuda Ini USD"], errors="coerce").fillna(0).sum()
            tot_sbs = pd.to_numeric(df_ver["Saldo Bs."], errors="coerce").fillna(0).sum()
            tot_susd = pd.to_numeric(df_ver["Saldo USD"], errors="coerce").fillna(0).sum()
            st.caption(
                f"**Totales ({len(df_ver)} puestos):** Deuda Ini USD: **$ {tot_dini:,.2f}**  |  "
                f"Saldo Bs.: **Bs. {tot_sbs:,.2f}**  |  Saldo USD: **$ {tot_susd:,.2f}**"
            )

            buf_xl = io.BytesIO()
            with pd.ExcelWriter(buf_xl, engine="openpyxl") as writer:
                df_ver_tot.to_excel(writer, index=False, sheet_name="Cobranza")
            st.download_button(
                "Descargar Reporte en Excel (.xlsx)",
                buf_xl.getvalue(),
                f"Reporte_Cobranza_{datetime.now().strftime('%Y%m%d')}.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    with t_tasa:
        c1, c2 = st.columns(2)
        with c1:
            st.info(f"Tasa actual: **Bs. {float(cfg.get('tasa_bcv', 1.0)):,.2f}** ({cfg.get('fecha_tasa_bcv', 'N/A')})")
            if st.button("Consultar Tasa BCV en Linea"):
                ok, tw, fw = consultar_tasa_bcv_online()
                if ok and tw > 0:
                    guardar_tasa_bcv(tw, fw)
                    st.success(f"Actualizada ({fw}): Bs. {tw:,.2f}")
                    st.rerun()
                else:
                    st.error(fw)
        with c2:
            with st.form("f_tasa"):
                tm = st.number_input("Tasa Manual (Bs.)", min_value=0.01, value=float(cfg.get("tasa_bcv") or 1.0), format="%.2f")
                if st.form_submit_button("Guardar Tasa"):
                    guardar_tasa_bcv(tm, "Manual")
                    st.success("Tasa guardada.")
                    st.rerun()

        dft = get_historial_tasas_cache()
        if not dft.empty:
            st.dataframe(dft, use_container_width=True, hide_index=True)

    with t_usr:
        sub_lista, sub_nuevo, sub_masivo = st.tabs([
            "Lista y Edicion de Puestos",
            "Nuevo Puesto Individual",
            "Carga Masiva (Excel / CSV)"
        ])

        with sub_lista:
            seccion_lista_edicion_puestos()

        with sub_nuevo:
            st.markdown("#### Registrar Nuevo Puesto o Usuario")
            with st.form("f_nusr"):
                c1, c2, c3, c4 = st.columns(4)
                pn = c1.text_input("Numero de Puesto").strip().upper()
                tvn = c2.selectbox("Tipo de Vehiculo", TIPOS_VEHICULO)
                nn = c3.text_input("Nombre Propietario").strip()
                cn = c4.text_input("Cedula / RIF").strip()
                c5, c6, c7 = st.columns(3)
                tn = c5.text_input("Telefono").strip()
                en = c6.text_input("Correo").strip()
                cln = c7.text_input("Clave Acceso", value="1234").strip()
                c8, c9 = st.columns(2)
                dbs = c8.number_input("Deuda Inicial (Bs.)", min_value=0.0, format="%.2f")
                dusd = c9.number_input("Deuda Inicial (USD)", min_value=0.0, format="%.2f")

                if st.form_submit_button("Guardar Nuevo Puesto", type="primary"):
                    if not pn or not nn:
                        st.error("Puesto y Nombre son obligatorios.")
                    else:
                        try:
                            conn = get_conn()
                            conn.execute(
                                "INSERT INTO usuarios (puesto,tipo_vehiculo,nombre,cedula,telefono,email,clave,deuda_inicial,deuda_inicial_usd,saldo,saldo_usd) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (pn, tvn, nn, cn, tn, en, cln, dbs, dusd, dbs, dusd)
                            )
                            conn.commit()
                            conn.close()
                            limpiar_caches_datos()
                            st.success(f"Puesto {pn} creado correctamente.")
                            st.rerun()
                        except Exception:
                            st.error("Ese puesto ya existe.")

        with sub_masivo:
            st.markdown("#### Carga Masiva de Puestos desde Excel o CSV")
            st.caption("Columnas esperadas: `puesto`, `tipo_vehiculo` (Carro o Moto), `nombre`, `cedula`, `telefono`, `email`, `deuda_inicial_usd`, `deuda_inicial`")
            plantilla = pd.DataFrame([{
                "puesto": "C-01",
                "tipo_vehiculo": "Carro",
                "nombre": "Juan Perez",
                "cedula": "V-12345678",
                "telefono": "0414-0000000",
                "email": "correo@ejemplo.com",
                "deuda_inicial_usd": 0.0,
                "deuda_inicial": 0.0
            }])
            b_pl = io.BytesIO()
            with pd.ExcelWriter(b_pl, engine="openpyxl") as w:
                plantilla.to_excel(w, index=False)
            st.download_button("Descargar Plantilla Excel", b_pl.getvalue(), "Plantilla_Puestos.xlsx")

            up_u = st.file_uploader("Subir archivo de puestos (.xlsx o .csv)", type=["xlsx", "csv"], key="up_usr_xl")
            if up_u and st.button("Importar Puestos", type="primary"):
                df_up = pd.read_csv(up_u) if up_u.name.endswith(".csv") else pd.read_excel(up_u)
                df_up.columns = [str(c).strip().lower() for c in df_up.columns]
                conn = get_conn()
                cur = conn.cursor()
                ins, om = 0, 0
                for _, r in df_up.iterrows():
                    pst = str(r.get("puesto", "")).strip().upper()
                    nom = str(r.get("nombre", "")).strip()
                    if not pst or pst == "NAN" or not nom or nom == "NAN":
                        continue
                    tv = str(r.get("tipo_vehiculo", "Carro")).strip().capitalize()
                    if tv not in TIPOS_VEHICULO:
                        tv = "Carro"
                    d_usd = float(r.get("deuda_inicial_usd", 0) or 0)
                    d_bs = float(r.get("deuda_inicial", 0) or 0)
                    try:
                        cur.execute(
                            "INSERT INTO usuarios (puesto,tipo_vehiculo,nombre,cedula,telefono,email,deuda_inicial,deuda_inicial_usd,saldo,saldo_usd) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (pst, tv, nom, str(r.get("cedula", "") or ""), str(r.get("telefono", "") or ""), str(r.get("email", "") or ""), d_bs, d_usd, d_bs, d_usd)
                        )
                        ins += 1
                    except Exception:
                        om += 1
                conn.commit()
                conn.close()
                limpiar_caches_datos()
                st.success(f"Importacion lista: {ins} puestos agregados, {om} omitidos (ya existian).")
                st.rerun()

    with t_fac:
        tbcv = float(cfg.get("tasa_bcv") or 1.0)
        st.caption(f"Tasa BCV activa: Bs. {tbcv:,.2f} / USD")
        with st.form("f_fac"):
            c1, c2 = st.columns(2)
            per_f = c1.text_input("Periodo (YYYY-MM)", value=datetime.now().strftime("%Y-%m")).strip()
            mon_f = c2.selectbox("Moneda Base", ["USD", "BS"])
            c3, c4 = st.columns(2)
            mc_f = c3.number_input("Tarifa Mensual CARRO", min_value=0.01, value=10.0, format="%.2f")
            mm_f = c4.number_input("Tarifa Mensual MOTO", min_value=0.01, value=5.0, format="%.2f")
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
                    limpiar_caches_datos()
                    st.success(f"Facturado {per_f}: {cc} Carros, {cm} Motos ({om} omitidos por duplicado).")

    with t_pag:
        seccion_validacion_pagos(cfg)

    with t_bco:
        fb = st.file_uploader("Estado de Cuenta Bancario (.xlsx / .csv)", type=["xlsx", "csv"])
        if fb:
            dfb = pd.read_csv(fb, dtype=str) if fb.name.endswith(".csv") else pd.read_excel(fb, dtype=str)
            st.dataframe(dfb.head(10), use_container_width=True)
            cref = st.selectbox("Columna de Referencia", dfb.columns)
            if st.button("Conciliar Automaticamente"):
                refs = set(dfb[cref].dropna().astype(str).str.strip().tolist())
                conn = get_conn()
                pends = conn.execute("SELECT id, referencia FROM pagos WHERE estado='Pendiente'").fetchall()
                conn.close()
                cnt = 0
                for p in pends:
                    rp = str(p["referencia"]).strip()
                    if any(rp in rb or rb in rp for rb in refs if len(rb) >= 4):
                        aprobar_pago(p["id"], cfg)
                        cnt += 1
                st.success(f"Conciliados y aprobados: {cnt} pagos.")

    with t_cfg:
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
            ap = st.text_input("Clave Admin", value=cfg.get("admin_pass", "admin123"), type="password")
            lg = st.file_uploader("Logo Corporativo", type=["png", "jpg", "jpeg"])

            if st.form_submit_button("Guardar Configuracion"):
                lb64 = base64.b64encode(lg.read()).decode("utf-8") if lg else cfg.get("logo_base64", "")
                conn = get_conn()
                conn.execute(
                    "UPDATE configuracion SET nombre_empresa=?,rif=?,direccion=?,telefono=?,color_primario=?,color_secundario=?,"
                    "logo_base64=?,admin_pass=?,banco_receptor=?,cuenta_receptora=?,pago_movil_tel=?,pago_movil_ci=?,"
                    "resend_api_key=?,resend_remitente=?,resend_reply_to=?",
                    (ne, rf, dr, tl, cp, cs, lb64, ap, br, cr, pt, pc, rk.strip(), rr.strip(), rp.strip())
                )
                conn.commit()
                conn.close()
                get_config.clear()
                st.success("Configuracion guardada.")
                st.rerun()

        cp_mail = st.text_input("Correo para prueba")
        if st.button("Probar Correo"):
            ok, msg = enviar_correo(cp_mail, "Prueba ERP Estacionamiento", "Prueba exitosa.", get_config())
            if ok:
                st.success(msg)
            else:
                st.error(msg)
