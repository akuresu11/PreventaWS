"""Crea la base de datos SQLite de PreventaWS con datos de ejemplo.
Ejecutar una sola vez (o cada vez que se quiera reiniciar los datos):
    python init_db.py
"""
import os
import sqlite3

from werkzeug.security import generate_password_hash

DB = os.environ.get("PREVENTA_DB", "preventa.db")

ESQUEMA = """
CREATE TABLE clientes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    usuario TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    rol TEXT NOT NULL DEFAULT 'cliente'
);
CREATE TABLE categorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL
);
CREATE TABLE productos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    marca TEXT NOT NULL,
    imagen TEXT,
    precio REAL NOT NULL CHECK (precio > 0),
    existencias INTEGER NOT NULL CHECK (existencias >= 0),
    presentacion TEXT NOT NULL,
    categoria_id INTEGER NOT NULL REFERENCES categorias(id)
);
CREATE TABLE carrito (
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    cantidad INTEGER NOT NULL CHECK (cantidad > 0),
    PRIMARY KEY (cliente_id, producto_id)
);
CREATE TABLE pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    fecha TEXT NOT NULL,
    estado TEXT NOT NULL,
    total REAL NOT NULL,
    referencia TEXT
);
CREATE TABLE pedido_detalle (
    pedido_id INTEGER NOT NULL REFERENCES pedidos(id),
    producto_id INTEGER NOT NULL REFERENCES productos(id),
    cantidad INTEGER NOT NULL,
    precio_unitario REAL NOT NULL,
    PRIMARY KEY (pedido_id, producto_id)
);
"""

CLIENTES = [
    ("Administrador Abastos", "admin", "admin123", "admin"),
    ("Abarrotes La Esperanza", "esperanza", "cliente123", "cliente"),
    ("Miscelanea Don Pepe", "donpepe", "cliente123", "cliente"),
]

CATEGORIAS = ["Abarrotes secos", "Lacteos", "Refrescos y bebidas",
              "Perecederos", "Articulos de limpieza", "Botanas y dulces"]

# nombre, marca, imagen, precio, existencias, presentacion, categoria_id
PRODUCTOS = [
    ("Arroz super extra 1 kg", "Verde Valle", "img/arroz.jpg", 520.00, 40, "Bulto 20 piezas", 1),
    ("Frijol negro 1 kg", "La Sierra", "img/frijol.jpg", 610.00, 35, "Bulto 20 piezas", 1),
    ("Aceite vegetal 1 L", "Nutrioli", "img/aceite.jpg", 480.00, 50, "Caja 12 piezas", 1),
    ("Leche entera 1 L", "Lala", "img/leche.jpg", 290.00, 60, "Caja 12 piezas", 2),
    ("Queso panela 400 g", "Lala", "img/panela.jpg", 85.00, 30, "Pieza", 2),
    ("Refresco cola 600 ml", "Coca-Cola", "img/cola.jpg", 210.00, 80, "Paquete 12 piezas", 3),
    ("Agua natural 1 L", "Bonafont", "img/agua.jpg", 150.00, 70, "Paquete 12 piezas", 3),
    ("Huevo blanco", "San Juan", "img/huevo.jpg", 95.00, 45, "Paquete 30 piezas", 4),
    ("Detergente en polvo 1 kg", "Roma", "img/roma.jpg", 390.00, 25, "Caja 10 bolsas", 5),
    ("Galletas Marias 170 g", "Gamesa", "img/marias.jpg", 260.00, 55, "Caja exhibidora 20 piezas", 6),
]


def main(db_path=DB):
    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    con.executescript(ESQUEMA)
    # las contrasenas se guardan como hash (PBKDF2/scrypt de Werkzeug), no en texto plano
    con.executemany(
        "INSERT INTO clientes (nombre, usuario, password, rol) VALUES (?, ?, ?, ?)",
        [(n, u, generate_password_hash(p), r) for n, u, p, r in CLIENTES],
    )
    con.executemany("INSERT INTO categorias (nombre) VALUES (?)", [(c,) for c in CATEGORIAS])
    con.executemany(
        "INSERT INTO productos (nombre, marca, imagen, precio, existencias, presentacion, categoria_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        PRODUCTOS,
    )
    con.commit()
    con.close()
    print(f"Base de datos creada: {db_path}")


if __name__ == "__main__":
    main()
