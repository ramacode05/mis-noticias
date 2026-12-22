"""Pruebas de la importación de "Mis Comprobantes → Recibidos" de ARCA al cierre de mes."""
import io
import re
import sqlite3
import zipfile
from datetime import date
from io import BytesIO

from facturacion import recibidos
from facturacion.excel import Pesos, libro
from tests.test_facturas import BaseFacturas

MES = date.today().strftime("%Y-%m")
DIA = date.today().strftime("%d/%m/%Y")

# Como el CSV nuevo de Mis Comprobantes (separado por ; y con coma decimal).
CSV = (
    '"Fecha de Emisión";"Tipo de Comprobante";"Punto de Venta";"Número Desde";"Número Hasta";'
    '"Cód. Autorización";"Tipo Doc. Emisor";"Nro. Doc. Emisor";"Denominación Emisor";"Tipo Cambio";'
    '"Moneda";"Imp. Neto Gravado";"IVA";"Imp. Total"\n'
    f'"{DIA}";"1 - Factura A";"2";"1234";"1234";"7400";"80";"30500010912";"ACEROS DEL SUR SA";"1,00";"PES";'
    '"100000,00";"21000,00";"121000,00"\n'
    f'"{DIA}";"3 - Nota de Crédito A";"2";"55";"55";"7401";"80";"30500010912";"ACEROS DEL SUR SA";"1,00";"PES";'
    '"10000,00";"2100,00";"12100,00"\n'
    f'"{DIA}";"6 - Factura B";"10";"999";"999";"7402";"80";"30655116512";"EDESUR SA";"1,00";"PES";'
    '"30000,00";"0,00";"36300,00"\n'
    f'"{DIA}";"1 - Factura A";"1";"7";"7";"7403";"80";"20123456786";"PROVEEDOR USA";"1000,00";"DOL";'
    '"100,00";"21,00";"121,00"\n'
).encode("utf-8")


class ImportarTest(BaseFacturas):
    def subir(self, datos, nombre="comprobantes.csv"):
        return self.cli.post("/cierre/importar", data={"archivo": (BytesIO(datos), nombre)},
                             content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)

    def confirmar_importacion(self, html, destinos):
        """destinos: {cuit: destino}; usa el JSON que viene en la página."""
        import html as h
        datos = h.unescape(re.search(r'name="datos" value="([^"]*)"', html).group(1))
        import json
        filas = json.loads(datos)
        form = {"datos": datos}
        for i, c in enumerate(filas):
            form[f"destino_{i}"] = destinos.get(c["cuit"], c["destino"])
        return self.cli.post("/cierre/importar/confirmar", data=form, follow_redirects=True).get_data(as_text=True)

    def consulta(self, sql):
        con = sqlite3.connect(self.ruta)
        filas = con.execute(sql).fetchall()
        con.close()
        return filas

    def luz(self):
        return self.consulta("SELECT id FROM categorias_gasto WHERE nombre = 'Luz'")[0][0]

    def test_lectura(self):
        c = recibidos.comprobantes(CSV)
        self.assertEqual([(x["cuit"], x["comprobante"], x["total"]) for x in c], [
            ("30500010912", "Factura A 00002-00001234", 12100000),
            ("30500010912", "Nota de Crédito A 00002-00000055", -1210000),
            ("30655116512", "Factura B 00010-00000999", 3630000),
            ("20123456786", "Factura A 00001-00000007", 12100000),   # 121 dólares a $ 1000
        ])

    def test_importar_recordar_y_no_repetir(self):
        html = self.subir(CSV)
        self.assertIn("Encontré <strong>4</strong> comprobante(s) nuevo(s)", html)
        html = self.confirmar_importacion(html, {"30655116512": f"cat:{self.luz()}", "20123456786": "omitir"})
        self.assertIn("Listo: 2 a facturas de proveedores, 1 sumada(s) a categorías de gastos y 1 sin cargar", html)
        self.assertEqual(sorted(self.consulta("SELECT proveedor, total, cuit FROM compras")), [
            ("ACEROS DEL SUR SA", -1210000, "30500010912"), ("ACEROS DEL SUR SA", 12100000, "30500010912")])
        self.assertEqual(self.consulta(f"SELECT importe FROM gastos_mes WHERE mes = '{MES}'"), [(3630000,)])
        # Subir de nuevo el mismo archivo: no hay nada nuevo
        self.assertIn("ya estaban todos cargados", self.subir(CSV))
        # Un comprobante nuevo de Edesur ya viene elegido para Luz, y se suma a lo que había
        otro = CSV.replace(b'"10";"999";"999"', b'"10";"1000";"1000"')
        html = self.subir(otro)
        self.assertIn("Encontré <strong>1</strong> comprobante(s) nuevo(s) (3 ya estaban cargados)", html)
        self.assertRegex(html, rf'value="cat:{self.luz()}" selected')
        self.confirmar_importacion(html, {})
        self.assertEqual(self.consulta(f"SELECT importe FROM gastos_mes WHERE mes = '{MES}'"), [(7260000,)])

    def test_excel_y_zip(self):
        datos = libro([("Recibidos", [
            ["Mis Comprobantes Recibidos - CUIT 30707871918"],
            ["Fecha", "Tipo", "Punto de Venta", "Número Desde", "Número Hasta", "Cód. Autorización",
             "Tipo Doc. Emisor", "Nro. Doc. Emisor", "Denominación Emisor", "Tipo Cambio", "Moneda",
             "Imp. Neto Gravado", "IVA", "Imp. Total"],
            [DIA, "1 - Factura A", 2, 1234, 1234, "74", 80, 30500010912, "ACEROS DEL SUR SA", 1, "$",
             Pesos(10000000), Pesos(2100000), Pesos(12100000)]])])
        self.assertIn("Encontré <strong>1</strong>", self.subir(datos, "recibidos.xlsx"))
        empaquetado = io.BytesIO()
        with zipfile.ZipFile(empaquetado, "w") as z:
            z.writestr("comprobantes.csv", CSV)
        self.assertIn("Encontré <strong>4</strong>", self.subir(empaquetado.getvalue(), "recibidos.zip"))

    def test_archivo_equivocado(self):
        self.assertIn("No parece el listado", self.subir(b"Fecha;Importe\n01/12/2026;100\n"))
