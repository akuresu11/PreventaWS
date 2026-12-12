"""
PreventaWS - Servicio web REST para la preventa movil de abarrotes
Distribuidora Abastos del Centro (caso ficticio)

Proyecto integrador, etapa 3 - Tecnologia de Construccion de Servicios Web
Lenguaje: Python 3 + Flask | Base de datos: SQLite | Formato: JSON | Auth: JWT
"""
import datetime
import os
import sqlite3
from functools import wraps

import jwt
from flask import Flask, g, jsonify, request
from werkzeug.security import check_password_hash

app = Flask(__name__)
# La clave y la ruta de la base se leen de variables de entorno; los valores
# por defecto solo sirven para desarrollo local.
app.config["SECRET_KEY"] = os.environ.get("PREVENTA_SECRET_KEY", "clave-solo-para-desarrollo-local")
app.config["DATABASE"] = os.environ.get("PREVENTA_DB", "preventa.db")
app.json.ensure_ascii = False
app.json.sort_keys = False


# ----------------------------------------------------------------------
# Base de datos
# ----------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def iniciar_transaccion(db):
    """Abre una transaccion con bloqueo de escritura (BEGIN IMMEDIATE).

    Asi, entre revisar las existencias y descontarlas ninguna otra peticion
    puede modificar el inventario: dos pedidos simultaneos no pueden vender
    mas unidades de las que hay. Si la peticion termina sin commit, al cerrar
    la conexion SQLite deshace los cambios.
    """
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def fila(row):
    return dict(row) if row else None


# ----------------------------------------------------------------------
# Respuestas de error uniformes (codigos definidos en la etapa 2)
# ----------------------------------------------------------------------
def error(codigo, mensaje):
    return jsonify({"error": mensaje, "codigo": codigo}), codigo


@app.errorhandler(404)
def no_encontrado(_e):
    return error(404, "Recurso no encontrado")


@app.errorhandler(405)
def metodo_no_permitido(_e):
    return error(405, "Metodo HTTP no permitido para este recurso")


@app.errorhandler(400)
def peticion_invalida(_e):
    return error(400, "Peticion mal formada")


@app.errorhandler(sqlite3.IntegrityError)
def violacion_integridad(_e):
    # una restriccion de la base (llave, NOT NULL, CHECK) rechazo la operacion:
    # se deshace la transaccion y se responde en JSON en lugar de un 500 en HTML
    db = g.get("db")
    if db is not None:
        db.rollback()
    return error(409, "La operacion viola una restriccion de integridad de los datos")


@app.errorhandler(500)
def error_interno(_e):
    db = g.get("db")
    if db is not None:
        db.rollback()
    return error(500, "Error interno del servidor")


# ----------------------------------------------------------------------
# Validacion de tipos
# ----------------------------------------------------------------------
def es_entero(valor):
    """En Python True/False son int; aqui no se aceptan como numeros."""
    return isinstance(valor, int) and not isinstance(valor, bool)


def es_numero(valor):
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def es_texto(valor):
    return isinstance(valor, str) and valor.strip() != ""


# ----------------------------------------------------------------------
# Autenticacion con JWT
# ----------------------------------------------------------------------
def token_requerido(f):
    @wraps(f)
    def envoltura(*args, **kwargs):
        cabecera = request.headers.get("Authorization", "")
        if not cabecera.startswith("Bearer "):
            return error(401, "Falta el token de autenticacion")
        try:
            datos = jwt.decode(cabecera[7:], app.config["SECRET_KEY"], algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return error(401, "El token ha expirado")
        except jwt.InvalidTokenError:
            return error(401, "Token invalido")
        g.cliente_id = datos["cliente_id"]
        g.rol = datos["rol"]
        return f(*args, **kwargs)
    return envoltura


def solo_admin(f):
    @wraps(f)
    def envoltura(*args, **kwargs):
        if g.rol != "admin":
            return error(403, "No tiene permiso para realizar esta accion")
        return f(*args, **kwargs)
    return envoltura


@app.post("/auth/login")
def login():
    datos = request.get_json(silent=True) or {}
    usuario = datos.get("usuario")
    password = datos.get("password")
    if not usuario or not password:
        return error(400, "Se requieren usuario y password")
    cliente = get_db().execute("SELECT * FROM clientes WHERE usuario = ?", (usuario,)).fetchone()
    # la contrasena se compara contra su hash; nunca se guarda en texto plano
    if cliente is None or not check_password_hash(cliente["password"], str(password)):
        return error(401, "Credenciales incorrectas")
    token = jwt.encode(
        {
            "cliente_id": cliente["id"],
            "rol": cliente["rol"],
            "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8),
        },
        app.config["SECRET_KEY"],
        algorithm="HS256",
    )
    return jsonify({"token": token, "cliente": cliente["nombre"], "rol": cliente["rol"]}), 200


# ----------------------------------------------------------------------
# Catalogo: categorias y productos
# ----------------------------------------------------------------------
@app.get("/")
def inicio():
    return jsonify({"servicio": "PreventaWS", "version": "1.0", "estado": "activo"})


@app.get("/categorias")
@token_requerido
def listar_categorias():
    filas = get_db().execute("SELECT * FROM categorias ORDER BY id").fetchall()
    return jsonify([dict(f) for f in filas])


@app.get("/categorias/<int:cat_id>/productos")
@token_requerido
def productos_por_categoria(cat_id):
    db = get_db()
    if db.execute("SELECT 1 FROM categorias WHERE id = ?", (cat_id,)).fetchone() is None:
        return error(404, "La categoria no existe")
    filas = db.execute("SELECT * FROM productos WHERE categoria_id = ?", (cat_id,)).fetchall()
    return jsonify([producto_json(f) for f in filas])


CAMPOS_PRODUCTO = ["nombre", "marca", "imagen", "precio", "existencias", "presentacion", "categoria_id"]


def validar_producto(datos, parcial=False):
    if not parcial:
        faltan = [c for c in CAMPOS_PRODUCTO if c not in datos]
        if faltan:
            return "Faltan campos: " + ", ".join(faltan)
    for campo in ("nombre", "marca", "presentacion"):
        if campo in datos and not es_texto(datos[campo]):
            return f"El campo {campo} debe ser un texto no vacio"
    if "imagen" in datos and datos["imagen"] is not None and not isinstance(datos["imagen"], str):
        return "El campo imagen debe ser texto"
    if "precio" in datos and (not es_numero(datos["precio"]) or datos["precio"] <= 0):
        return "El precio debe ser un numero mayor que cero"
    if "existencias" in datos and (not es_entero(datos["existencias"]) or datos["existencias"] < 0):
        return "Las existencias deben ser un entero mayor o igual a cero"
    if "categoria_id" in datos and not es_entero(datos["categoria_id"]):
        return "El campo categoria_id debe ser un entero"
    return None


def producto_json(row):
    """Producto con la URL completa de su imagen, lista para que la app Android la cargue.

    Las imagenes viven en static/ (p. ej. static/img/arroz.jpg) y Flask las sirve en
    /static/<ruta>. Si el campo imagen ya es una URL absoluta, se respeta tal cual.
    """
    prod = dict(row)
    imagen = prod.get("imagen")
    if not imagen:
        prod["imagen_url"] = None
    elif imagen.startswith(("http://", "https://")):
        prod["imagen_url"] = imagen
    else:
        prod["imagen_url"] = request.host_url + "static/" + imagen.lstrip("/")
    return prod


def categoria_existe(db, cat_id):
    return db.execute("SELECT 1 FROM categorias WHERE id = ?", (cat_id,)).fetchone() is not None


# CREATE
@app.post("/productos")
@token_requerido
@solo_admin
def crear_producto():
    datos = request.get_json(silent=True)
    if datos is None:
        return error(400, "El cuerpo debe ser JSON valido")
    problema = validar_producto(datos)
    if problema:
        return error(400, problema)
    db = get_db()
    if not categoria_existe(db, datos["categoria_id"]):
        return error(404, "La categoria indicada no existe")
    cur = db.execute(
        "INSERT INTO productos (nombre, marca, imagen, precio, existencias, presentacion, categoria_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        tuple(datos[c] for c in CAMPOS_PRODUCTO),
    )
    db.commit()
    nuevo = db.execute("SELECT * FROM productos WHERE id = ?", (cur.lastrowid,)).fetchone()
    return jsonify(producto_json(nuevo)), 201


# READ (lista y detalle)
@app.get("/productos")
@token_requerido
def listar_productos():
    filas = get_db().execute("SELECT * FROM productos ORDER BY id").fetchall()
    return jsonify([producto_json(f) for f in filas])


@app.get("/productos/<int:prod_id>")
@token_requerido
def detalle_producto(prod_id):
    prod = get_db().execute("SELECT * FROM productos WHERE id = ?", (prod_id,)).fetchone()
    if prod is None:
        return error(404, "El producto no existe")
    return jsonify(producto_json(prod))


# UPDATE
@app.put("/productos/<int:prod_id>")
@token_requerido
@solo_admin
def actualizar_producto(prod_id):
    datos = request.get_json(silent=True)
    if datos is None:
        return error(400, "El cuerpo debe ser JSON valido")
    problema = validar_producto(datos, parcial=True)
    if problema:
        return error(400, problema)
    db = get_db()
    if db.execute("SELECT 1 FROM productos WHERE id = ?", (prod_id,)).fetchone() is None:
        return error(404, "El producto no existe")
    cambios = {c: datos[c] for c in CAMPOS_PRODUCTO if c in datos}
    if not cambios:
        return error(400, "No se envio ningun campo para actualizar")
    if "categoria_id" in cambios and not categoria_existe(db, cambios["categoria_id"]):
        return error(404, "La categoria indicada no existe")
    asignaciones = ", ".join(f"{c} = ?" for c in cambios)
    db.execute(f"UPDATE productos SET {asignaciones} WHERE id = ?", (*cambios.values(), prod_id))
    db.commit()
    prod = db.execute("SELECT * FROM productos WHERE id = ?", (prod_id,)).fetchone()
    return jsonify(producto_json(prod))


# DELETE
@app.delete("/productos/<int:prod_id>")
@token_requerido
@solo_admin
def eliminar_producto(prod_id):
    db = get_db()
    if db.execute("SELECT 1 FROM productos WHERE id = ?", (prod_id,)).fetchone() is None:
        return error(404, "El producto no existe")
    if db.execute("SELECT 1 FROM pedido_detalle WHERE producto_id = ?", (prod_id,)).fetchone():
        return error(409, "No se puede eliminar: el producto forma parte de pedidos registrados")
    db.execute("DELETE FROM carrito WHERE producto_id = ?", (prod_id,))
    db.execute("DELETE FROM productos WHERE id = ?", (prod_id,))
    db.commit()
    return jsonify({"mensaje": f"Producto {prod_id} eliminado"}), 200


# ----------------------------------------------------------------------
# Carrito del cliente
# ----------------------------------------------------------------------
def carrito_actual(db, cliente_id):
    filas = db.execute(
        "SELECT c.producto_id, p.nombre, p.presentacion, p.precio, c.cantidad, "
        "ROUND(p.precio * c.cantidad, 2) AS subtotal "
        "FROM carrito c JOIN productos p ON p.id = c.producto_id WHERE c.cliente_id = ?",
        (cliente_id,),
    ).fetchall()
    articulos = [dict(f) for f in filas]
    total = round(sum(a["subtotal"] for a in articulos), 2)
    return {"articulos": articulos, "total": total}


@app.get("/carrito")
@token_requerido
def ver_carrito():
    return jsonify(carrito_actual(get_db(), g.cliente_id))


@app.post("/carrito/productos")
@token_requerido
def agregar_al_carrito():
    datos = request.get_json(silent=True) or {}
    prod_id = datos.get("producto_id")
    cantidad = datos.get("cantidad")
    if not es_entero(prod_id) or not es_entero(cantidad) or cantidad <= 0:
        return error(400, "Se requieren producto_id y cantidad enteros (cantidad > 0)")
    db = get_db()
    prod = db.execute("SELECT * FROM productos WHERE id = ?", (prod_id,)).fetchone()
    if prod is None:
        return error(404, "El producto no existe")
    actual = db.execute(
        "SELECT cantidad FROM carrito WHERE cliente_id = ? AND producto_id = ?", (g.cliente_id, prod_id)
    ).fetchone()
    nueva = cantidad + (actual["cantidad"] if actual else 0)
    if nueva > prod["existencias"]:
        return error(409, f"Existencias insuficientes: disponibles {prod['existencias']}")
    db.execute(
        "INSERT INTO carrito (cliente_id, producto_id, cantidad) VALUES (?, ?, ?) "
        "ON CONFLICT(cliente_id, producto_id) DO UPDATE SET cantidad = excluded.cantidad",
        (g.cliente_id, prod_id, nueva),
    )
    db.commit()
    return jsonify(carrito_actual(db, g.cliente_id)), 201


@app.patch("/carrito/productos/<int:prod_id>")
@token_requerido
def cambiar_cantidad(prod_id):
    datos = request.get_json(silent=True) or {}
    cantidad = datos.get("cantidad")
    if not es_entero(cantidad) or cantidad <= 0:
        return error(400, "La cantidad debe ser un entero mayor que cero")
    db = get_db()
    if db.execute(
        "SELECT 1 FROM carrito WHERE cliente_id = ? AND producto_id = ?", (g.cliente_id, prod_id)
    ).fetchone() is None:
        return error(404, "El producto no esta en el carrito")
    prod = db.execute("SELECT existencias FROM productos WHERE id = ?", (prod_id,)).fetchone()
    if cantidad > prod["existencias"]:
        return error(409, f"Existencias insuficientes: disponibles {prod['existencias']}")
    db.execute(
        "UPDATE carrito SET cantidad = ? WHERE cliente_id = ? AND producto_id = ?",
        (cantidad, g.cliente_id, prod_id),
    )
    db.commit()
    return jsonify(carrito_actual(db, g.cliente_id))


@app.delete("/carrito/productos/<int:prod_id>")
@token_requerido
def quitar_del_carrito(prod_id):
    db = get_db()
    cur = db.execute("DELETE FROM carrito WHERE cliente_id = ? AND producto_id = ?", (g.cliente_id, prod_id))
    db.commit()
    if cur.rowcount == 0:
        return error(404, "El producto no esta en el carrito")
    return jsonify(carrito_actual(db, g.cliente_id))


# ----------------------------------------------------------------------
# Pedidos
# ----------------------------------------------------------------------
def pedido_completo(db, pedido_id):
    ped = db.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
    if ped is None:
        return None
    det = db.execute(
        "SELECT d.producto_id, p.nombre, d.cantidad, d.precio_unitario, "
        "ROUND(d.cantidad * d.precio_unitario, 2) AS subtotal "
        "FROM pedido_detalle d JOIN productos p ON p.id = d.producto_id WHERE d.pedido_id = ?",
        (pedido_id,),
    ).fetchall()
    resultado = dict(ped)
    resultado["articulos"] = [dict(d) for d in det]
    return resultado


def obtener_pedido_propio(db, pedido_id):
    """Devuelve (pedido, respuesta_error)."""
    ped = db.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
    if ped is None:
        return None, error(404, "El pedido no existe")
    if ped["cliente_id"] != g.cliente_id and g.rol != "admin":
        return None, error(403, "El pedido no pertenece a este cliente")
    return ped, None


# CREATE: confirmar el carrito como pedido
@app.post("/pedidos")
@token_requerido
def crear_pedido():
    db = get_db()
    iniciar_transaccion(db)
    datos = request.get_json(silent=True) or {}
    referencia = datos.get("referencia")
    if referencia:
        previo = db.execute(
            "SELECT id FROM pedidos WHERE referencia = ? AND cliente_id = ?", (referencia, g.cliente_id)
        ).fetchone()
        if previo:  # idempotencia: la misma referencia no crea un pedido duplicado
            return jsonify(pedido_completo(db, previo["id"])), 200
    articulos = carrito_actual(db, g.cliente_id)["articulos"]
    if not articulos:
        return error(409, "El carrito esta vacio")
    for a in articulos:
        exist = db.execute("SELECT existencias FROM productos WHERE id = ?", (a["producto_id"],)).fetchone()
        if a["cantidad"] > exist["existencias"]:
            return error(409, f"Existencias insuficientes para {a['nombre']}")
    total = round(sum(a["subtotal"] for a in articulos), 2)
    cur = db.execute(
        "INSERT INTO pedidos (cliente_id, fecha, estado, total, referencia) VALUES (?, ?, 'confirmado', ?, ?)",
        (g.cliente_id, datetime.datetime.now().astimezone().isoformat(timespec="seconds"), total, referencia),
    )
    pedido_id = cur.lastrowid
    for a in articulos:
        db.execute(
            "INSERT INTO pedido_detalle (pedido_id, producto_id, cantidad, precio_unitario) VALUES (?, ?, ?, ?)",
            (pedido_id, a["producto_id"], a["cantidad"], a["precio"]),
        )
        db.execute("UPDATE productos SET existencias = existencias - ? WHERE id = ?", (a["cantidad"], a["producto_id"]))
    db.execute("DELETE FROM carrito WHERE cliente_id = ?", (g.cliente_id,))
    db.commit()
    return jsonify(pedido_completo(db, pedido_id)), 201


# READ
@app.get("/pedidos")
@token_requerido
def historial_pedidos():
    db = get_db()
    if g.rol == "admin":
        # el administrador consulta los pedidos de todos los clientes para surtirlos
        filas = db.execute("SELECT id FROM pedidos ORDER BY id DESC").fetchall()
    else:
        filas = db.execute(
            "SELECT id FROM pedidos WHERE cliente_id = ? ORDER BY id DESC", (g.cliente_id,)
        ).fetchall()
    return jsonify([pedido_completo(db, f["id"]) for f in filas])


@app.get("/pedidos/<int:pedido_id>")
@token_requerido
def detalle_pedido(pedido_id):
    db = get_db()
    _ped, err = obtener_pedido_propio(db, pedido_id)
    if err:
        return err
    return jsonify(pedido_completo(db, pedido_id))


# UPDATE: reemplazar los articulos de un pedido que aun no se surte
@app.put("/pedidos/<int:pedido_id>")
@token_requerido
def modificar_pedido(pedido_id):
    db = get_db()
    iniciar_transaccion(db)
    ped, err = obtener_pedido_propio(db, pedido_id)
    if err:
        return err
    if ped["estado"] != "confirmado":
        return error(409, f"El pedido no admite cambios (estado: {ped['estado']})")
    datos = request.get_json(silent=True) or {}
    nuevos = datos.get("articulos")
    if not isinstance(nuevos, list) or not nuevos:
        return error(400, "Se requiere una lista 'articulos' con producto_id y cantidad")
    # validar la forma de cada articulo antes de tocar el inventario
    vistos = set()
    for art in nuevos:
        if not isinstance(art, dict) or not es_entero(art.get("producto_id")) or not es_entero(art.get("cantidad")):
            return error(400, "Cada articulo debe ser un objeto con producto_id y cantidad enteros")
        if art["producto_id"] in vistos:
            return error(400, f"El producto {art['producto_id']} esta repetido; indique una sola linea con la cantidad total")
        vistos.add(art["producto_id"])
    # devolver al inventario lo apartado por el pedido anterior
    anteriores = db.execute("SELECT producto_id, cantidad FROM pedido_detalle WHERE pedido_id = ?", (pedido_id,)).fetchall()
    for a in anteriores:
        db.execute("UPDATE productos SET existencias = existencias + ? WHERE id = ?", (a["cantidad"], a["producto_id"]))
    total = 0.0
    lineas = []
    for art in nuevos:
        pid, cant = art.get("producto_id"), art.get("cantidad")
        prod = db.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
        if prod is None or not isinstance(cant, int) or cant <= 0:
            db.rollback()
            return error(400, f"Articulo invalido: {art}")
        if cant > prod["existencias"]:
            db.rollback()
            return error(409, f"Existencias insuficientes para {prod['nombre']}")
        lineas.append((pid, cant, prod["precio"]))
        total += cant * prod["precio"]
    db.execute("DELETE FROM pedido_detalle WHERE pedido_id = ?", (pedido_id,))
    for pid, cant, precio in lineas:
        db.execute(
            "INSERT INTO pedido_detalle (pedido_id, producto_id, cantidad, precio_unitario) VALUES (?, ?, ?, ?)",
            (pedido_id, pid, cant, precio),
        )
        db.execute("UPDATE productos SET existencias = existencias - ? WHERE id = ?", (cant, pid))
    db.execute("UPDATE pedidos SET total = ? WHERE id = ?", (round(total, 2), pedido_id))
    db.commit()
    return jsonify(pedido_completo(db, pedido_id))


# DELETE: cancelar el pedido
@app.delete("/pedidos/<int:pedido_id>")
@token_requerido
def cancelar_pedido(pedido_id):
    db = get_db()
    iniciar_transaccion(db)
    ped, err = obtener_pedido_propio(db, pedido_id)
    if err:
        return err
    if ped["estado"] != "confirmado":
        return error(409, f"El pedido no se puede cancelar (estado: {ped['estado']})")
    det = db.execute("SELECT producto_id, cantidad FROM pedido_detalle WHERE pedido_id = ?", (pedido_id,)).fetchall()
    for d in det:
        db.execute("UPDATE productos SET existencias = existencias + ? WHERE id = ?", (d["cantidad"], d["producto_id"]))
    db.execute("UPDATE pedidos SET estado = 'cancelado' WHERE id = ?", (pedido_id,))
    db.commit()
    return jsonify({"mensaje": f"Pedido {pedido_id} cancelado", "estado": "cancelado"})


if __name__ == "__main__":
    # host 0.0.0.0 permite que otros equipos de la red LAN (p. ej. el telefono Android)
    # consuman el servicio. El modo debug queda apagado salvo que se pida con
    # FLASK_DEBUG=1, porque expone el depurador interactivo a toda la red.
    app.run(host="0.0.0.0", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")
