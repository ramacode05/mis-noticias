"""Pruebas del envío del resumen mensual al contador (Gmail simulado)."""
import sqlite3
from datetime import date, timedelta

from facturacion import resumen
from tests.test_arca import ConArca
from tests.test_mail import Base, GmailFalso
from tests.test_resumen import leer_hoja

MES = date.today().strftime("%Y-%m")
ANTERIOR = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


class ContadorTest(Base, ConArca):
    def setUp(self):
        super().setUp()
        self.preparar_mail()
        GmailFalso.enviados = []

    def test_configurar_y_mandar(self):
        self.confirmar()
        html = self.cli.post("/resumen/contador", data={"para": "mal", "dia": "5"},
                             follow_redirects=True).get_data(as_text=True)
        self.assertIn("no parece válido", html)
        self.cli.post("/resumen/contador", data={"para": "Estudio@Contable.com", "dia": "5"})
        html = self.cli.get(f"/resumen/?mes={MES}").get_data(as_text=True)
        self.assertIn("a Estudio@Contable.com", html)
        html = self.cli.post(f"/resumen/contador/enviar?mes={MES}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("mandado a Estudio@Contable.com", html)
        self.assertIn("ya se mandó el", html)
        m = GmailFalso.enviados[0]
        self.assertIn("Resumen de", m["Subject"])
        adjunto = next(m.iter_attachments())
        self.assertEqual(adjunto.get_filename(), f"resumen_{MES}.xlsx")
        self.assertEqual(leer_hoja(adjunto.get_content(), 2)[1][1], "Factura A")

    def test_automatico_mes_anterior_una_vez_y_solo_reales(self):
        self.cli.post("/resumen/contador", data={"para": "estudio@contable.com", "dia": "5", "automatico": "1"})
        hoy = date.today().replace(day=10)
        self.configurar("produccion")
        self.confirmar(punto_venta="4")          # real
        GmailFalso.enviados = []
        con = sqlite3.connect(self.ruta)
        with self.app.app_context():
            self.assertFalse(resumen.contador_automatico(hoy))      # el mes anterior no tiene facturas reales
            con.execute("UPDATE facturas SET fecha = ?", (ANTERIOR + "-15",))
            con.commit()
            self.assertFalse(resumen.contador_automatico(hoy.replace(day=4)))   # antes del día 5
            self.assertTrue(resumen.contador_automatico(hoy))
            self.assertFalse(resumen.contador_automatico(hoy))      # no se repite
        con.close()
        self.assertEqual(len(GmailFalso.enviados), 1)
        self.assertIn(f"resumen_{ANTERIOR}.xlsx", next(GmailFalso.enviados[0].iter_attachments()).get_filename())

    def test_sin_email_del_contador(self):
        html = self.cli.post(f"/resumen/contador/enviar?mes={MES}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Falta cargar el email del contador", html)
