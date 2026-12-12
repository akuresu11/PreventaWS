# PreventaWS

Servicio web REST para la preventa móvil de abarrotes de **Distribuidora Abastos del Centro** (caso ficticio).
Proyecto integrador, etapa 3: desarrollo del servicio web. Asignatura: Tecnología de Construcción de Servicios Web, UVM.

El servicio expone el catálogo por categorías, el detalle de cada producto, el carrito del cliente y la gestión de pedidos (confirmar, modificar y cancelar), para que una aplicación Android pueda consumirlo.

## Tecnologías

| Componente | Tecnología |
| --- | --- |
| Lenguaje y framework | Python 3 + Flask |
| Base de datos | SQLite |
| Formato de intercambio | JSON |
| Autenticación | JWT (PyJWT) |
| Pruebas | Postman |

## Cómo ejecutarlo

```bash
# 1. Instalar dependencias
pip install -r requirements.txt

# 2. Crear la base de datos con datos de ejemplo
python init_db.py

# 3. Levantar el servicio (http://localhost:5000)
python app.py
```

## Usuarios de prueba

| Usuario | Contraseña | Rol |
| --- | --- | --- |
| `admin` | `admin123` | admin |
| `esperanza` | `cliente123` | cliente |
| `donpepe` | `cliente123` | cliente |

## Recursos del servicio

| Método | Recurso | Función | Rol |
| --- | --- | --- | --- |
| POST | `/auth/login` | Iniciar sesión y obtener token | público |
| GET | `/categorias` | Listar categorías | cliente |
| GET | `/categorias/{id}/productos` | Productos de una categoría | cliente |
| GET | `/productos` | Listar productos | cliente |
| GET | `/productos/{id}` | Detalle de un producto | cliente |
| POST | `/productos` | Crear producto | admin |
| PUT | `/productos/{id}` | Actualizar producto | admin |
| DELETE | `/productos/{id}` | Eliminar producto | admin |
| GET | `/carrito` | Ver el carrito | cliente |
| POST | `/carrito/productos` | Agregar producto al carrito | cliente |
| PATCH | `/carrito/productos/{id}` | Cambiar cantidad | cliente |
| DELETE | `/carrito/productos/{id}` | Quitar producto | cliente |
| POST | `/pedidos` | Confirmar el carrito como pedido | cliente |
| GET | `/pedidos` | Historial de pedidos | cliente |
| GET | `/pedidos/{id}` | Detalle de un pedido | cliente |
| PUT | `/pedidos/{id}` | Modificar un pedido confirmado | cliente |
| DELETE | `/pedidos/{id}` | Cancelar un pedido | cliente |

Todas las rutas, salvo `/` y `/auth/login`, requieren la cabecera `Authorization: Bearer <token>`.

## Pruebas con Postman

1. Ejecuta `python init_db.py` para partir de datos limpios.
2. Importa `PreventaWS.postman_collection.json` en Postman.
3. Ejecuta la colección completa con *Run collection*.

## Equipo

- akuresu11
- Mariano Martínez Marrón ([@MARIANOMM1103](https://github.com/MARIANOMM1103))
