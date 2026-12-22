"""Pruebas de la pantalla de Inicio y del menú por zonas."""
from tests.test_facturas import BaseFacturas


class InicioTest(BaseFacturas):
    def test_inicio_vacio(self):
        html = self.cli.get("/").get_data(as_text=True)
        self.assertIn("Todavía no hay facturas", html)
        self.assertIn("Modo prueba (sin ARCA)", html)
        self.assertIn("Todavía no está conectado ARCA", html)      # en "Para hacer"
        self.assertRegex(html, r'<a href="/" class="activo"\s+aria-current="page">')

    def test_con_facturas_y_menu_activo(self):
        self.confirmar()
        html = self.cli.get("/").get_data(as_text=True)
        self.assertIn("Factura A 00002-00000001", html)
        self.assertIn("Pendiente", html)
        self.assertIn("$ 72.600,00", html)                     # facturado y por cobrar
        html = self.cli.get("/clientes/nuevo").get_data(as_text=True)
        self.assertIn("<span>Ventas</span> › <strong>Clientes</strong>", html)
        html = self.cli.get("/facturas/nueva").get_data(as_text=True)
        self.assertIn("<strong>Nueva factura</strong>", html)
