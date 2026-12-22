"""Pruebas de reclamos de deuda (Gmail simulado: no se manda nada de verdad)."""
import sqlite3
from datetime import date, datetime, timedelta

from facturacion import fondo, reclamos
from tests.test_mail import Base, GmailFalso
from tests.test_arca import ConArca

HACE_40 = (date.today() - timedelta(days=40)).isoformat()


class ReclamosTest(Base, ConArca):
    def setUp(self):
        super().setUp()
        self.preparar_mail()
        self.configurar("produccion")
        self.confirmar(punto_venta="4")      # factura real de Transportes Sur (se manda sola por mail)
        self.confirmar(punto_venta="4")
        self.confirmar()                     # factura de PRUEBA del sistema: nunca se reclama
        self.sql("UPDATE facturas SET fecha = ?", (HACE_40,))
        GmailFalso.enviados = []

    def sql(self, consulta, parametros=()):
        con = sqlite3.connect(self.ruta)
        filas = con.execute(consulta, parametros).fetchall()
        con.commit()
        con.close()
        return filas

    def test_lista_y_envio(self):
        html = self.cli.get("/reclamos/").get_data(as_text=True)
        self.assertIn("Transportes Sur SA", html)
        self.assertIn("(40 días)", html)
        self.assertIn("$ 145.200,00", html)          # solo las 2 reales, no la de prueba
        self.assertIn('class="contador" title="Clientes para reclamar">1<', html)
        html = self.cli.post("/reclamos/enviar", data={"cliente": "1"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Reclamo mandado a 1 cliente(s)", html)
        m = GmailFalso.enviados[0]
        self.assertEqual(m["Subject"], "Facturas pendientes de pago - ELASTICOS EL LOULETANO SH")
        self.assertEqual(m["To"], "pagos@transur.com, admin@transur.com")
        texto = m.get_body().get_content()
        self.assertIn("Factura A 00004-00000001", texto)
        self.assertIn("Total adeudado: $ 145.200,00", texto)
        self.assertEqual(len(list(m.iter_attachments())), 2)
        # Ya reclamado: no corresponde de nuevo hasta dentro de 15 días
        html = self.cli.get("/reclamos/").get_data(as_text=True)
        self.assertIn("Ya se le reclamó el", html)
        self.assertNotIn('title="Clientes para reclamar"', html)
        self.assertIn("Enviado a pagos@transur.com", html)

    def test_no_reclama_lo_cobrado_ni_lo_reciente(self):
        self.sql("UPDATE facturas SET fecha = ? WHERE id = 2", (date.today().isoformat(),))
        self.cli.post("/cobros/nuevo", data={"cliente": "1", "factura": "1", "fecha": date.today().isoformat(),
                                             "medio": "Transferencia", "token": "c"})
        self.assertIn("No hay clientes con facturas impagas", self.cli.get("/reclamos/").get_data(as_text=True))

    def test_configuracion_y_texto(self):
        html = self.cli.post("/reclamos/configurar", data={"dias": "60", "cada": "15", "texto": "Hola"},
                             follow_redirects=True).get_data(as_text=True)
        self.assertIn("tiene que incluir {facturas}", html)
        self.cli.post("/reclamos/configurar", data={"dias": "60", "cada": "15",
                                                    "texto": "Estimados {cliente}: deben {total}.\n{facturas}"})
        self.assertIn("No hay clientes", self.cli.get("/reclamos/").get_data(as_text=True))   # 40 < 60 días
        self.cli.post("/reclamos/configurar", data={"dias": "30", "cada": "15",
                                                    "texto": "Estimados {cliente}: deben {total}.\n{facturas}"})
        self.assertIn("Estimados Transportes Sur SA: deben $ 145.200,00.",
                      self.cli.get("/reclamos/").get_data(as_text=True))

    def test_automatico_una_vez_por_dia(self):
        self.cli.post("/reclamos/configurar", data={"dias": "30", "cada": "15", "automatico": "1",
                                                    "texto": reclamos.TEXTO})
        with self.app.app_context():
            fondo.una_vuelta(datetime.now().replace(hour=8))      # antes de las 9: nada
            self.assertEqual(GmailFalso.enviados, [])
            fondo.una_vuelta(datetime.now().replace(hour=10))
            fondo.una_vuelta(datetime.now().replace(hour=11))     # el mismo día: no repite
        self.assertEqual(len(GmailFalso.enviados), 1)
        self.assertEqual(self.sql("SELECT automatico FROM reclamos"), [(1,)])
        self.assertNotIn('title="Clientes para reclamar"', self.cli.get("/facturas/").get_data(as_text=True))

    def test_error_de_gmail_queda_anotado(self):
        import smtplib
        GmailFalso.error = smtplib.SMTPAuthenticationError(535, b"bad")
        html = self.cli.post("/reclamos/enviar", data={"cliente": "1"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("No se pudo mandar a: Transportes Sur SA", html)
        self.assertIn("No salió:", html)
        self.assertNotIn("Ya se le reclamó", html)     # un envío fallido no cuenta como reclamo
