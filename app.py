from flask import Flask, render_template, request, redirect, url_for, make_response, jsonify, send_file
import redis
from redis import exceptions as redis_exceptions
import uuid
import json
from datetime import datetime
from io import BytesIO
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from db import fetch_one, fetch_all, execute, execute_returning

app = Flask(__name__)

# Intento seguro de conectar a Redis
try:
    redis_client = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)
    redis_client.ping()
except redis_exceptions.ConnectionError:
    redis_client = None

SESSION_TTL = 15 * 60  # 15 minutos

# -------- helpers redis seguros --------

def redis_available():
    return redis_client is not None

def r_get(key):
    if not redis_available():
        return None
    try:
        return redis_client.get(key)
    except redis_exceptions.ConnectionError:
        return None

def r_setex(key, ttl, value):
    if not redis_available():
        return False
    try:
        redis_client.setex(key, ttl, value)
        return True
    except redis_exceptions.ConnectionError:
        return False

def r_hset(key, mapping):
    if not redis_available():
        return False
    try:
        redis_client.hset(key, mapping=mapping)
        redis_client.expire(key, SESSION_TTL)
        return True
    except redis_exceptions.ConnectionError:
        return False

def r_hget(key, field):
    if not redis_available():
        return None
    try:
        return redis_client.hget(key, field)
    except redis_exceptions.ConnectionError:
        return None

def r_hgetall(key):
    if not redis_available():
        return {}
    try:
        return redis_client.hgetall(key)
    except redis_exceptions.ConnectionError:
        return {}

def r_exists(key):
    if not redis_available():
        return False
    try:
        return redis_client.exists(key)
    except redis_exceptions.ConnectionError:
        return False

def r_delete(key):
    if not redis_available():
        return False
    try:
        return redis_client.delete(key)
    except redis_exceptions.ConnectionError:
        return False

# -------- helpers de sesión --------

def crear_sesion_usuario(usuario):
    if not redis_available():
        return None
    session_id = str(uuid.uuid4())
    key = f"session:{session_id}"
    ok = r_setex(key, SESSION_TTL, json.dumps(usuario))
    return session_id if ok else None

def get_session(request):
    if not redis_available():
        return None, None
    session_id = request.cookies.get("session_id")
    if not session_id:
        return None, None
    key = f"session:{session_id}"
    data = r_get(key)
    if not data:
        return None, None
    # renovar TTL
    try:
        redis_client.expire(key, SESSION_TTL)
    except Exception:
        pass
    return json.loads(data), session_id

def get_turno_key(session_id):
    return f"turno:{session_id}"

def get_orden_key(session_id):
    return f"orden:{session_id}"

# -------- rutas --------

@app.route("/", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        codigo = request.form.get("codigo","").strip()
        if len(codigo) != 4 or not codigo.isdigit():
            error = "El código debe ser de 4 dígitos."
            return render_template("login.html", error=error)
        row = fetch_one(
            "SELECT id_empleado, nombre, rol FROM empleado WHERE codigo = %s",
            (codigo,)
        )
        if not row:
            error = "Código incorrecto."
            return render_template("login.html", error=error)

        usuario = {
            "id_empleado": row["id_empleado"],
            "nombre": row["nombre"],
            "rol": row["rol"],
            "codigo": codigo
        }
        session_id = crear_sesion_usuario(usuario)
        if session_id is None:
            # Redis no disponible
            return "Servicio temporalmente no disponible. Intente más tarde.", 503

        resp = make_response(redirect(url_for("inicio_caja") if row["rol"] == "cajero" else url_for("menu")))
        resp.set_cookie("session_id", session_id, max_age=SESSION_TTL, httponly=True, samesite="Lax")
        return resp

    return render_template("login.html", error=error)

@app.route("/inicio_caja", methods=["GET","POST"])
def inicio_caja():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))
    if usuario["rol"] != "cajero":
        return redirect(url_for("menu"))

    error = None
    if request.method == "POST":
        monto_inicial = request.form.get("monto_inicial","").strip()
        try:
            monto = float(monto_inicial)
            if monto < 0:
                raise ValueError()
        except ValueError:
            error = "Monto inválido."
            return render_template("inicio_caja.html", usuario=usuario, error=error)

        if not redis_available():
            return "Servicio temporalmente no disponible. No se puede abrir el turno.", 503

        turno_key = get_turno_key(session_id)
        ok = r_hset(turno_key, mapping={
            "id_empleado": usuario["id_empleado"],
            "nombre": usuario["nombre"],
            "fecha_inicio": datetime.now().isoformat(),
            "monto_inicial": monto,
            "total_vendido": 0.0,
            "efectivo_actual": monto
        })
        if not ok:
            return "No se pudo guardar el turno. Intente más tarde.", 503

        return redirect(url_for("menu"))

    return render_template("inicio_caja.html", usuario=usuario, error=error)

@app.route("/menu")
def menu():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))
    productos = fetch_all("SELECT id_producto, nombre, precio, categoria, status FROM producto WHERE status = 'disponible'")
    orden_key = get_orden_key(session_id)
    orden_json = r_get(orden_key)
    orden = json.loads(orden_json) if orden_json else {"lineas": [], "total": 0.0}
    return render_template("menu.html", usuario=usuario, productos=productos, orden=orden)

@app.route("/orden/agregar", methods=["POST"])
def orden_agregar():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))

    id_producto = request.form.get("id_producto")
    cantidad = int(request.form.get("cantidad", "1"))

    prod = fetch_one("SELECT id_producto, nombre, precio FROM producto WHERE id_producto = %s", (id_producto,))
    if not prod:
        return "Producto no encontrado", 404

    orden_key = get_orden_key(session_id)
    orden_json = r_get(orden_key)
    if orden_json:
        orden = json.loads(orden_json)
    else:
        orden = {"lineas": [], "total": 0.0}

    subtotal = float(prod["precio"]) * cantidad
    orden["lineas"].append({
        "id_producto": prod["id_producto"],
        "nombre": prod["nombre"],
        "precio": float(prod["precio"]),
        "cantidad": cantidad,
        "subtotal": subtotal
    })
    orden["total"] = float(orden["total"]) + subtotal

    if not r_setex(orden_key, SESSION_TTL, json.dumps(orden)):
        return "No se pudo guardar la orden. Servicio temporalmente no disponible.", 503

    return redirect(url_for("menu"))

@app.route("/orden/resumen")
def orden_resumen():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))
    orden_key = get_orden_key(session_id)
    orden_json = r_get(orden_key)
    if not orden_json:
        return redirect(url_for("menu"))
    orden = json.loads(orden_json)
    return render_template("resumen_orden.html", usuario=usuario, orden=orden)

@app.route("/pago", methods=["POST"])
def pago():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))
    orden_key = get_orden_key(session_id)
    orden_json = r_get(orden_key)
    if not orden_json:
        return redirect(url_for("menu"))
    orden = json.loads(orden_json)

    efectivo_recibido = float(request.form.get("efectivo_recibido", "0"))
    total = float(orden["total"])
    if efectivo_recibido < total:
        return "Efectivo insuficiente", 400
    cambio = efectivo_recibido - total

    row = execute_returning(
        """
        INSERT INTO orden (id_empleado, total, pagado, cambio, status)
        VALUES (%s, %s, %s, %s, 'pagada')
        RETURNING id_orden
        """,
        (usuario["id_empleado"], total, efectivo_recibido, cambio)
    )
    id_orden = row["id_orden"]

    lineas = orden.get("lineas") or orden.get("items") or []
    for item in lineas:
        execute(
            """
            INSERT INTO orden_detalle (id_orden, id_producto, cantidad, precio, subtotal)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (id_orden, item["id_producto"], item["cantidad"], item["precio"], item["subtotal"])
        )

    # actualizar turno en Redis
    turno_key = get_turno_key(session_id)
    if redis_available() and r_exists(turno_key):
        total_vendido = float(r_hget(turno_key, "total_vendido") or 0)
        efectivo_actual = float(r_hget(turno_key, "efectivo_actual") or 0)
        total_vendido += total
        nuevo_efectivo = efectivo_actual + efectivo_recibido - cambio
        if nuevo_efectivo < 0:
            return "Error: el efectivo en caja no puede ser negativo.", 400
        r_hset(turno_key, mapping={
            "total_vendido": total_vendido,
            "efectivo_actual": nuevo_efectivo
        })

    # limpiar orden actual
    r_delete(orden_key)

    return render_template("pago_exitoso.html", usuario=usuario, total=total, efectivo_recibido=efectivo_recibido, cambio=cambio, id_orden=id_orden)

@app.route("/ticket/<int:id_orden>")
def ticket_pdf(id_orden):
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))

    # Traer datos de la orden
    orden = fetch_one(
        """
        SELECT o.id_orden, o.fecha, o.total, o.pagado, o.cambio,
                e.nombre AS cajero
        FROM orden o
        JOIN empleado e ON o.id_empleado = e.id_empleado
        WHERE o.id_orden = %s
        """,
        (id_orden,)
    )

    if not orden:
        return "Orden no encontrada", 404

    # Traer detalles de la orden
    detalles = fetch_all(
        """
        SELECT d.cantidad, d.precio, d.subtotal, p.nombre
        FROM orden_detalle d
        JOIN producto p ON d.id_producto = p.id_producto
        WHERE d.id_orden = %s
        """,
        (id_orden,)
    )

    # Crear PDF en memoria
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 40

    # Encabezado
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, "RESTAURANTE DEMO")
    y -= 18

    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Ticket #{orden['id_orden']}")
    y -= 14
    c.drawString(50, y, f"Fecha: {orden['fecha']}")
    y -= 14
    c.drawString(50, y, f"Cajero: {orden['cajero']}")
    y -= 22

    # Encabezado de tabla
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Cant")
    c.drawString(90, y, "Producto")
    c.drawRightString(300, y, "P.U.")
    c.drawRightString(380, y, "Importe")
    y -= 14

    c.setFont("Helvetica", 9)

    for d in detalles:
        if y < 80:  # salto de página si se acaba espacio
            c.showPage()
            y = height - 40
            c.setFont("Helvetica", 9)

        nombre_prod = (d["nombre"] or "")[:28]

        c.drawString(50, y, str(d["cantidad"]))
        c.drawString(90, y, nombre_prod)
        c.drawRightString(300, y, f"{float(d['precio']):.2f}")
        c.drawRightString(380, y, f"{float(d['subtotal']):.2f}")
        y -= 12

    # Totales
    y -= 18
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(380, y, f"TOTAL: {float(orden['total']):.2f}")
    y -= 14
    c.drawRightString(380, y, f"PAGADO: {float(orden['pagado']):.2f}")
    y -= 14
    c.drawRightString(380, y, f"CAMBIO: {float(orden['cambio']):.2f}")
    y -= 20

    c.setFont("Helvetica", 9)
    c.drawString(50, y, "Gracias por su compra :)")

    c.showPage()
    c.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=False,
        download_name=f"ticket_{id_orden}.pdf",
        mimetype="application/pdf"
    )

@app.route("/turno/cerrar", methods=["POST"])
def cerrar_turno():
    usuario, session_id = get_session(request)
    if not usuario:
        return redirect(url_for("login"))
    turno_key = get_turno_key(session_id)
    if not redis_available() or not r_exists(turno_key):
        return "No hay turno abierto o servicio no disponible", 400
    data = r_hgetall(turno_key)
    fecha_inicio = data.get("fecha_inicio")
    monto_inicial = float(data.get("monto_inicial", 0))
    total_vendido = float(data.get("total_vendido", 0))
    efectivo_actual = float(data.get("efectivo_actual", 0))

    execute(
        "INSERT INTO turno (id_empleado, fecha_inicio, fecha_fin, monto_inicial, total_vendido, efectivo_final) VALUES (%s,%s,NOW(),%s,%s,%s)",
        (usuario["id_empleado"], fecha_inicio, monto_inicial, total_vendido, efectivo_actual)
    )

    r_delete(turno_key)

    return "Turno cerrado"

if __name__ == "__main__":
    app.run(debug=True)