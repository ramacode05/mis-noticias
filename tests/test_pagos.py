"""Pruebas de pagos recibidos: Mercado Pago (simulado) y extracto del banco."""
import sqlite3
import unittest
from datetime import date
from io import BytesIO
from unittest import mock

from facturacion import extracto, mercadopago
from facturacion.excel import Pesos, libro
from tests.test_facturas import HOY, BaseFacturas

HOY_AR = date.today().strftime("%d/%m/%Y")


class MercadoPagoFalso:
    """Imita la API de Mercado Pago."""

    def __init__(self, pagos):
        self.pagos = pagos
        self.busquedas = []
        self.error = None

    def __call__(self, ruta, token, parametros=None):
        if self.error:
            raise self.error
        assert token == "APP_USR-123-abc"
        if ruta == "/users/me":
            return {"id": 999, "first_name": "Elasticos", "last_name": "El Louletano"}
        if ruta == "/v1/payments/search":
            self.busquedas.append(parametros)
            inicio = parametros["offset"]
            return {"results": self.pagos[inicio:inicio + 2], "paging": {"total": len(self.pagos)}}
        raise AssertionError(ruta)


def pago_mp(id, importe, documento="", nombre="", status="approved", pagador=1):
    return {"id": id, "status": status, "transaction_amount": importe, "date_approved": HOY + "T10:00:00.000-03:00",
            "description": "Transferencia", "payer": {"id": pagador, "first_name": nombre, "last_name": "",
                                                       "identification": {"type": "CUIT", "number": documento}}}


class Base(BaseFacturas):
    def pagos(self):
        con = sqlite3.connect(self.ruta)
        con.row_factory = sqlite3.Row
        filas = con.execute("SELECT * FROM pagos_recibidos ORDER BY id").fetchall()
        con.close()
        return filas

    def cobros(self):
        con = sqlite3.connect(self.ruta)
        con.row_factory = sqlite3.Row
        filas = con.execute("SELECT * FROM cobros ORDER BY id").fetchall()
        con.close()
        return filas

    def subir(self, datos, nombre="extracto.csv"):
        return self.cli.post("/pagos/extracto", data={"archivo": (BytesIO(datos), nombre)},
                             content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)


class MercadoPagoTest(Base):
    def conectar(self, pagos):
        self.falso = MercadoPagoFalso(pagos)
        parche = mock.patch.object(mercadopago, "_get", self.falso)
        parche.start()
        self.addCleanup(parche.stop)
        return self.cli.post("/pagos/mercadopago", data={"token": " APP_USR-123-abc "},
                             follow_redirects=True).get_data(as_text=True)

    def test_trae_pagos_y_confirma_los_seguros(self):
        self.confirmar()                                   # Factura A de Transportes Sur: 72.600
        html = self.conectar([
            pago_mp(1, 72600.0, documento="30712345671"),
            pago_mp(2, 5000.0, status="rejected"),         # rechazado: no cuenta
            pago_mp(3, 1000.0, pagador=999),               # lo pagó la propia empresa: no cuenta
            pago_mp(4, 333.33, nombre="Alguien"),          # no se sabe de quién es
        ])
        self.assertIn("Mercado Pago conectado (Elasticos El Louletano)", html)
        self.assertIn("2 pago(s) nuevo(s)", html)
        self.assertEqual([p["importe"] for p in self.pagos()], [7260000, 33333])
        self.assertEqual(len(self.falso.busquedas), 2)     # pidió las dos páginas
        html = self.cli.get("/pagos/").get_data(as_text=True)
        self.assertIn("coincide el CUIT", html)
        self.assertIn("Confirmar los 1 que coinciden justo", html)
        self.assertIn("No encontré a qué cliente corresponde", html)
        self.assertIn('class="contador"', html)            # aviso en el menú
        self.cli.post("/pagos/confirmar-todos")
        c = self.cobros()[0]
        self.assertEqual((c["medio"], c["total"], c["referencia"], c["fecha"]),
                         ("Mercado Pago", 7260000, "Operación 1", HOY))
        self.assertEqual([p["estado"] for p in self.pagos()], ["cobrado", "pendiente"])
        # Revisar de nuevo no repite pagos
        self.cli.post("/pagos/mercadopago/revisar")
        self.assertEqual(len(self.pagos()), 2)

    def test_clave_mal(self):
        html = self.cli.post("/pagos/mercadopago", data={"token": "TEST-123"},
                             follow_redirects=True).get_data(as_text=True)
        self.assertIn("empieza con APP_USR-", html)
        self.conectar([])
        self.falso.error = mercadopago.ErrorMP("Mercado Pago no aceptó la clave de acceso.")
        html = self.cli.post("/pagos/mercadopago/revisar", follow_redirects=True).get_data(as_text=True)
        self.assertIn("no aceptó la clave", html)

    def test_revision_automatica(self):
        self.conectar([])
        with self.app.app_context():
            self.assertFalse(mercadopago.toca_revisar())   # recién revisado
            mercadopago.guardar("mp_ultima_revision", "2020-01-01T00:00:00")
            self.assertTrue(mercadopago.toca_revisar())
            mercadopago.revisar()
            self.assertIn("2019-12-29", self.falso.busquedas[-1]["begin_date"])  # 3 días de margen


class ExtractoTest(Base):
    CSV = (f"Banco Santander - Movimientos de cuenta\n"
           f"Cuenta Corriente en Pesos 000-123456/7\n\n"
           f"Fecha;Sucursal origen;Descripción;Referencia;Débito;Crédito;Saldo\n"
           f"{HOY_AR};000;Transf. recibida TRANSPORTES SUR SA 30-71234567-1;123;;72.600,00;100.000,00\n"
           f"{HOY_AR};000;Pago de servicios Edesur;456;15.000,00;;27.400,00\n"
           f"{HOY_AR};000;Transferencia de JUAN PEREZ;789;;12.100,00;42.400,00\n"
           f";;Saldo final;;;;42.400,00\n").encode("cp1252")

    def test_csv_de_santander(self):
        self.confirmar()                                                   # A: 72.600 Transportes Sur
        self.confirmar(cliente_id="2", renglones=(("Arreglo", "1", "10.000"),))   # B: 12.100 Juan Pérez
        html = self.subir(self.CSV)
        self.assertIn("Extracto leído: 2 crédito(s), 2 nuevo(s)", html)
        pagos = self.pagos()
        self.assertEqual([(p["importe"], p["documento"]) for p in pagos],
                         [(7260000, "30712345671"), (1210000, "")])
        html = self.cli.get("/pagos/").get_data(as_text=True)
        self.assertIn("coincide el CUIT", html)
        self.assertIn("coincide el nombre", html)
        self.assertIn("Confirmar los 2 que coinciden justo", html)
        # Subir el mismo extracto otra vez no repite nada
        html = self.subir(self.CSV)
        self.assertIn("0 nuevo(s) para revisar (2 ya estaban cargados)", html)
        self.cli.post("/pagos/confirmar-todos")
        self.assertEqual([(c["cliente_id"], c["medio"]) for c in self.cobros()],
                         [(1, "Transferencia"), (2, "Transferencia")])

    def test_xlsx_y_html(self):
        datos = libro([("Movimientos", [["Movimientos"], ["Fecha", "Concepto", "Importe"],
                                        [HOY_AR, "Transferencia recibida", Pesos(7260000)],
                                        [HOY_AR, "Comisión", Pesos(-150000)]])])
        self.assertIn("1 crédito(s)", self.subir(datos, "movimientos.xlsx"))
        html = (f"<html><table><tr><th>Fecha</th><th>Descripción</th><th>Crédito</th></tr>"
                f"<tr><td>{HOY_AR}</td><td>Otra transferencia</td><td>$ 500,50</td></tr></table></html>")
        self.assertIn("1 crédito(s)", self.subir(html.encode(), "movimientos.xls"))
        self.assertEqual([p["importe"] for p in self.pagos()], [7260000, 50050])

    def test_archivos_que_no_sirven(self):
        self.assertIn("formato viejo (.xls)", self.subir(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100, "a.xls"))
        self.assertIn("No encontré en el archivo las columnas", self.subir(b"hola;chau\n1;2\n"))

    def test_lectura_de_importes_y_fechas(self):
        casos = {"72.600,00": 7260000, "72600,5": 7260050, "$ 1,234.50": 123450, "-500,00": -50000,
                 "(500,00)": -50000, "1.250.000": 125000000, 72600.5: 7260050, "": None, "abc": None}
        for texto, centavos in casos.items():
            self.assertEqual(extracto.leer_importe(texto), centavos, texto)
        self.assertEqual(extracto.leer_fecha("05/12/26"), date(2026, 12, 5))
        self.assertEqual(extracto.leer_fecha("2026-12-05"), date(2026, 12, 5))
        self.assertEqual(extracto.leer_fecha(46361.0), date(2026, 12, 5))   # fecha de Excel
        self.assertIsNone(extracto.leer_fecha("Saldo"))
        self.assertEqual(extracto.buscar_documento("CUIT 30-71234567-1 / 20123456789"), "30712345671")


class PropuestasTest(Base):
    def cargar(self, *pagos):
        with self.app.app_context():
            from facturacion.pagos import guardar_pagos
            guardar_pagos([{"origen": "banco", "externo": str(i), "fecha": HOY, "nombre": "", "documento": "",
                            "detalle": "", **p} for i, p in enumerate(pagos)])

    def test_solo_importe_no_se_confirma_solo(self):
        self.confirmar()
        self.cargar({"importe": 7260000, "detalle": "Transferencia recibida"})
        html = self.cli.get("/pagos/").get_data(as_text=True)
        self.assertIn("solo coincide el importe", html)
        self.assertNotIn("que coinciden justo", html)
        self.cli.post("/pagos/confirmar-todos")
        self.assertEqual(self.cobros(), [])

    def test_varias_facturas_en_un_pago(self):
        for _ in range(3):
            self.confirmar()
        self.cargar({"importe": 2 * 7260000, "documento": "30712345671"})
        self.cli.post("/pagos/confirmar-todos")
        c = self.cobros()[0]
        self.assertEqual(c["total"], 2 * 7260000)

    def test_elegir_cliente_y_diferencia(self):
        self.confirmar()
        self.cargar({"importe": 7000000, "detalle": "Pago con retenciones"})
        html = self.cli.get("/pagos/").get_data(as_text=True)
        self.assertIn("No encontré a qué cliente corresponde", html)
        self.cli.post("/pagos/1/cliente", data={"cliente": "1"})
        html = self.cli.get("/pagos/").get_data(as_text=True)
        self.assertIn("elegido a mano", html)
        self.cli.post("/pagos/1/confirmar", data={"cliente": "1", "factura": "1", "seguir": "1"})
        c = self.cobros()[0]
        self.assertEqual(c["total"], 7260000)
        self.assertIn("Importe recibido $ 70.000,00, diferencia $ -2.600,00", c["observaciones"])
        # Si se borra el cobro, el pago vuelve a quedar para revisar
        self.cli.post(f"/cobros/{c['id']}/eliminar")
        self.assertEqual(self.pagos()[0]["estado"], "pendiente")

    def test_ignorar_y_volver(self):
        self.cargar({"importe": 100})
        self.cli.post("/pagos/1/ignorar")
        self.assertEqual(self.pagos()[0]["estado"], "ignorado")
        self.assertIn("No es cobro de facturas", self.cli.get("/pagos/").get_data(as_text=True))
        self.cli.post("/pagos/1/reabrir")
        self.assertEqual(self.pagos()[0]["estado"], "pendiente")

    def test_confirmar_sin_facturas(self):
        self.confirmar()
        self.cargar({"importe": 7260000})
        html = self.cli.post("/pagos/1/confirmar", data={"cliente": "1"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Marcá al menos una factura", html)


if __name__ == "__main__":
    unittest.main()
