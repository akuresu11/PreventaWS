"""Pruebas automaticas de PreventaWS.

Ejecutar desde la raiz del proyecto:
    python -m unittest discover -s tests -v

Cada prueba usa una base SQLite temporal nueva, asi que no toca preventa.db.
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import init_db  # noqa: E402
from app import app  # noqa: E402


class BaseAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="preventa_")
        self.db = os.path.join(self.tmp, "prueba.db")
        init_db.main(self.db)
        app.config["DATABASE"] = self.db
        app.testing = False  # errores reales en JSON, no excepciones propagadas
        self.c = app.test_client()
        self.cli = self.token("esperanza", "cliente123")
        self.otro = self.token("donpepe", "cliente123")
        self.adm = self.token("admin", "admin123")

    def tearDown(self):
        # en Windows un archivo abierto no se puede borrar; no se debe marcar
        # la prueba como error por la limpieza de la carpeta temporal
        shutil.rmtree(self.tmp, ignore_errors=True)

    def token(self, usuario, password):
        r = self.c.post("/auth/login", json={"usuario": usuario, "password": password})
        return {"Authorization": "Bearer " + r.get_json()["token"]}

    def existencias(self, prod_id):
        return self.c.get(f"/productos/{prod_id}", headers=self.adm).get_json()["existencias"]

    def assertErrorJSON(self, r, codigo):
        self.assertEqual(r.status_code, codigo, r.get_data(as_text=True))
        self.assertTrue(r.is_json, "el error debe responder en JSON")
        self.assertEqual(r.get_json()["codigo"], codigo)


class TestAutenticacion(BaseAPI):
    def test_login_correcto_devuelve_token(self):
        r = self.c.post("/auth/login", json={"usuario": "esperanza", "password": "cliente123"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("token", r.get_json())

    def test_login_incorrecto(self):
        r = self.c.post("/auth/login", json={"usuario": "esperanza", "password": "mal"})
        self.assertErrorJSON(r, 401)

    def test_sin_token(self):
        self.assertErrorJSON(self.c.get("/categorias"), 401)

    def test_token_invalido(self):
        self.assertErrorJSON(self.c.get("/categorias", headers={"Authorization": "Bearer abc"}), 401)

    def test_contrasenas_no_en_texto_plano(self):
        with closing(sqlite3.connect(self.db)) as con:  # cerrar evita bloquear el archivo en Windows
            guardada = con.execute("SELECT password FROM clientes WHERE usuario = 'admin'").fetchone()[0]
        self.assertNotEqual(guardada, "admin123")


class TestCatalogo(BaseAPI):
    def test_categorias(self):
        r = self.c.get("/categorias", headers=self.cli)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()), 6)

    def test_productos_por_categoria(self):
        prods = self.c.get("/categorias/2/productos", headers=self.cli).get_json()
        self.assertTrue(prods)
        self.assertTrue(all(p["categoria_id"] == 2 for p in prods))

    def test_categoria_inexistente(self):
        self.assertErrorJSON(self.c.get("/categorias/99/productos", headers=self.cli), 404)

    def test_detalle_tiene_campos_del_planteamiento(self):
        p = self.c.get("/productos/1", headers=self.cli).get_json()
        for campo in ("nombre", "marca", "imagen", "imagen_url", "precio", "existencias", "presentacion"):
            self.assertIn(campo, p)

    def test_imagen_se_puede_descargar(self):
        url = self.c.get("/productos/1", headers=self.cli).get_json()["imagen_url"]
        r = self.c.get(url.replace("http://localhost", ""))
        self.addCleanup(r.close)  # se cierra aunque falle una verificacion
        self.assertEqual(r.status_code, 200)
        # Windows puede reportar los .jpg como image/pjpeg segun su registro
        self.assertIn(r.mimetype, ("image/jpeg", "image/pjpeg"))


class TestProductosAdmin(BaseAPI):
    NUEVO = {"nombre": "Azucar 1 kg", "marca": "Zulka", "imagen": "img/azucar.jpg", "precio": 480.0,
             "existencias": 30, "presentacion": "Bulto 20 piezas", "categoria_id": 1}

    def test_crud_completo(self):
        r = self.c.post("/productos", json=self.NUEVO, headers=self.adm)
        self.assertEqual(r.status_code, 201)
        pid = r.get_json()["id"]
        r = self.c.put(f"/productos/{pid}", json={"precio": 465.5}, headers=self.adm)
        self.assertEqual(r.get_json()["precio"], 465.5)
        self.assertEqual(self.c.delete(f"/productos/{pid}", headers=self.adm).status_code, 200)
        self.assertErrorJSON(self.c.get(f"/productos/{pid}", headers=self.adm), 404)

    def test_cliente_no_puede_crear(self):
        self.assertErrorJSON(self.c.post("/productos", json=self.NUEVO, headers=self.cli), 403)

    def test_campos_faltantes(self):
        self.assertErrorJSON(self.c.post("/productos", json={"nombre": "x"}, headers=self.adm), 400)

    def test_rechaza_booleanos_y_textos_vacios(self):
        self.assertErrorJSON(self.c.post("/productos", json={**self.NUEVO, "precio": True}, headers=self.adm), 400)
        self.assertErrorJSON(self.c.post("/productos", json={**self.NUEVO, "nombre": "  "}, headers=self.adm), 400)

    def test_actualizar_con_categoria_inexistente(self):
        self.assertErrorJSON(self.c.put("/productos/1", json={"categoria_id": 999}, headers=self.adm), 404)

    def test_actualizar_con_nombre_null(self):
        self.assertErrorJSON(self.c.put("/productos/1", json={"nombre": None}, headers=self.adm), 400)

    def test_no_eliminar_producto_con_pedidos(self):
        self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": 1}, headers=self.cli)
        self.c.post("/pedidos", json={}, headers=self.cli)
        self.assertErrorJSON(self.c.delete("/productos/1", headers=self.adm), 409)


class TestCarrito(BaseAPI):
    def test_agregar_cambiar_y_quitar(self):
        r = self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": 5}, headers=self.cli)
        self.assertEqual(r.status_code, 201)
        self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": 2}, headers=self.cli)
        carrito = self.c.get("/carrito", headers=self.cli).get_json()
        self.assertEqual(carrito["articulos"][0]["cantidad"], 7)
        self.assertEqual(carrito["total"], 7 * 520.0)
        r = self.c.patch("/carrito/productos/1", json={"cantidad": 2}, headers=self.cli)
        self.assertEqual(r.get_json()["articulos"][0]["cantidad"], 2)
        r = self.c.delete("/carrito/productos/1", headers=self.cli)
        self.assertEqual(r.get_json()["articulos"], [])

    def test_exceder_existencias(self):
        r = self.c.post("/carrito/productos", json={"producto_id": 5, "cantidad": 999}, headers=self.cli)
        self.assertErrorJSON(r, 409)

    def test_cantidad_booleana(self):
        r = self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": True}, headers=self.cli)
        self.assertErrorJSON(r, 400)

    def test_carritos_separados_por_cliente(self):
        self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": 1}, headers=self.cli)
        self.assertEqual(self.c.get("/carrito", headers=self.otro).get_json()["articulos"], [])


class TestPedidos(BaseAPI):
    def crear_pedido(self, headers=None, cantidad=5, referencia=None):
        headers = headers or self.cli
        self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": cantidad}, headers=headers)
        cuerpo = {"referencia": referencia} if referencia else {}
        return self.c.post("/pedidos", json=cuerpo, headers=headers)

    def test_confirmar_descuenta_existencias_y_vacia_carrito(self):
        r = self.crear_pedido()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.existencias(1), 35)
        self.assertEqual(self.c.get("/carrito", headers=self.cli).get_json()["articulos"], [])

    def test_carrito_vacio(self):
        self.assertErrorJSON(self.c.post("/pedidos", json={}, headers=self.cli), 409)

    def test_referencia_idempotente(self):
        primero = self.crear_pedido(referencia="OP-1").get_json()["id"]
        r = self.crear_pedido(referencia="OP-1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["id"], primero)

    def test_modificar_ajusta_inventario(self):
        pid = self.crear_pedido(cantidad=5).get_json()["id"]
        r = self.c.put(f"/pedidos/{pid}", json={"articulos": [{"producto_id": 1, "cantidad": 3},
                                                               {"producto_id": 6, "cantidad": 2}]}, headers=self.cli)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["total"], 3 * 520.0 + 2 * 210.0)
        self.assertEqual(self.existencias(1), 37)
        self.assertEqual(self.existencias(6), 78)

    def test_modificar_con_producto_repetido(self):
        pid = self.crear_pedido().get_json()["id"]
        r = self.c.put(f"/pedidos/{pid}", json={"articulos": [{"producto_id": 1, "cantidad": 1},
                                                               {"producto_id": 1, "cantidad": 1}]}, headers=self.cli)
        self.assertErrorJSON(r, 400)
        self.assertEqual(self.existencias(1), 35, "un error no debe alterar el inventario")

    def test_modificar_con_articulos_mal_formados(self):
        pid = self.crear_pedido().get_json()["id"]
        self.assertErrorJSON(self.c.put(f"/pedidos/{pid}", json={"articulos": [1, 2]}, headers=self.cli), 400)

    def test_modificar_excediendo_existencias_no_altera_inventario(self):
        pid = self.crear_pedido().get_json()["id"]
        r = self.c.put(f"/pedidos/{pid}", json={"articulos": [{"producto_id": 1, "cantidad": 500}]}, headers=self.cli)
        self.assertErrorJSON(r, 409)
        self.assertEqual(self.existencias(1), 35)

    def test_cancelar_devuelve_existencias(self):
        pid = self.crear_pedido().get_json()["id"]
        self.assertEqual(self.c.delete(f"/pedidos/{pid}", headers=self.cli).status_code, 200)
        self.assertEqual(self.existencias(1), 40)
        self.assertErrorJSON(self.c.delete(f"/pedidos/{pid}", headers=self.cli), 409)

    def test_pedido_ajeno(self):
        pid = self.crear_pedido().get_json()["id"]
        self.assertErrorJSON(self.c.get(f"/pedidos/{pid}", headers=self.otro), 403)
        self.assertErrorJSON(self.c.delete(f"/pedidos/{pid}", headers=self.otro), 403)

    def test_historial_cliente_y_admin(self):
        self.crear_pedido(headers=self.cli)
        self.crear_pedido(headers=self.otro)
        self.assertEqual(len(self.c.get("/pedidos", headers=self.cli).get_json()), 1)
        self.assertEqual(len(self.c.get("/pedidos", headers=self.adm).get_json()), 2)

    def test_pedidos_simultaneos_no_venden_de_mas(self):
        """Dos clientes piden 30 de un producto con 40 en existencia al mismo tiempo."""
        for h in (self.cli, self.otro):
            self.c.post("/carrito/productos", json={"producto_id": 1, "cantidad": 30}, headers=h)
        barrera = threading.Barrier(2)
        codigos = []

        def confirmar(h):
            cliente = app.test_client()
            barrera.wait()
            codigos.append(cliente.post("/pedidos", json={}, headers=h).status_code)

        hilos = [threading.Thread(target=confirmar, args=(h,)) for h in (self.cli, self.otro)]
        for t in hilos:
            t.start()
        for t in hilos:
            t.join()
        self.assertEqual(sorted(codigos), [201, 409])
        self.assertEqual(self.existencias(1), 10)


class TestErrores(BaseAPI):
    def test_recurso_inexistente(self):
        self.assertErrorJSON(self.c.get("/no-existe"), 404)

    def test_metodo_no_permitido(self):
        self.assertErrorJSON(self.c.patch("/categorias", headers=self.cli), 405)


if __name__ == "__main__":
    unittest.main()
