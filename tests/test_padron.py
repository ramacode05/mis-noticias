"""Pruebas de la búsqueda de clientes en el padrón de ARCA (ws_sr_constancia_inscripcion simulado)."""
import os
import re
from unittest import mock

from facturacion import arca
from tests.test_arca import ConArca, sobre

RI = ("30712345671", "<datosGenerales><razonSocial>TRANSPORTES DEL SUR SA</razonSocial><estadoClave>ACTIVO</estadoClave>"
      "<tipoPersona>JURIDICA</tipoPersona><domicilioFiscal><direccion>AV MITRE 1234</direccion>"
      "<localidad>AVELLANEDA</localidad><descripcionProvincia>BUENOS AIRES</descripcionProvincia>"
      "<codPostal>1870</codPostal></domicilioFiscal></datosGenerales>"
      "<datosRegimenGeneral><impuesto><idImpuesto>10</idImpuesto></impuesto>"
      "<impuesto><idImpuesto>30</idImpuesto><descripcionImpuesto>IVA</descripcionImpuesto></impuesto></datosRegimenGeneral>")
MONO = ("20123456786", "<datosGenerales><apellido>PEREZ</apellido><nombre>JUAN CARLOS</nombre><estadoClave>ACTIVO</estadoClave>"
        "<domicilioFiscal><direccion>CALLE 5 N 100</direccion><descripcionProvincia>CIUDAD AUTONOMA BUENOS AIRES</descripcionProvincia>"
        "</domicilioFiscal></datosGenerales><datosMonotributo><impuesto><idImpuesto>20</idImpuesto></impuesto>"
        "<categoriaMonotributo><descripcionCategoria>D LOCACIONES</descripcionCategoria></categoriaMonotributo></datosMonotributo>")
SIN_INSCRIPCION = ("20111111112", "<errorConstancia><apellido>GOMEZ</apellido><nombre>ANA</nombre>"
                   "<error>La CUIT no se encuentra inscripta en impuestos</error><idPersona>20111111112</idPersona></errorConstancia>")


class PadronFalso:
    def __init__(self, arca_falso):
        self.arca_falso = arca_falso
        self.personas = dict([RI, MONO, SIN_INSCRIPCION])
        self.servicios = []          # servicios pedidos al WSAA
        self.sin_autorizacion = False

    def __call__(self, url, cuerpo, accion):
        if "LoginCms" in url:
            import base64
            from cryptography.hazmat.primitives.serialization import pkcs7
            # El TRA va firmado: lo buscamos en el CMS para saber qué servicio pidió.
            cms = base64.b64decode(re.search(r"<wsaa:in0>([^<]*)</wsaa:in0>", cuerpo).group(1))
            servicio = re.search(rb"<service>([^<]*)</service>", cms).group(1).decode()
            self.servicios.append(servicio)
            if servicio == arca.SERVICIO_PADRON and self.sin_autorizacion:
                return sobre("<soap:Fault><faultcode>ns1:coe.notAuthorized</faultcode>"
                             "<faultstring>Computador no autorizado a acceder al servicio</faultstring></soap:Fault>")
        if "personaServiceA5" in url:
            assert "<token>TOKEN</token>" in cuerpo and "<cuitRepresentada>30707871918</cuitRepresentada>" in cuerpo
            cuit = re.search(r"<idPersona>(\d+)</idPersona>", cuerpo).group(1)
            if cuit not in self.personas:
                return sobre("<soap:Fault><faultcode>soap:Server</faultcode>"
                             "<faultstring>No existe persona con ese Id</faultstring></soap:Fault>")
            return sobre(f"<ns2:getPersona_v2Response xmlns:ns2=\"{arca.NS_PADRON}\"><personaReturn>"
                         f"{self.personas[cuit]}</personaReturn></ns2:getPersona_v2Response>")
        return self.arca_falso(url, cuerpo, accion)


class PadronTest(ConArca):
    def setUp(self):
        super().setUp()
        self.padron = PadronFalso(self.falso)
        parche = mock.patch.object(arca, "_post", self.padron)
        parche.start()
        self.addCleanup(parche.stop)
        self.padron.personas[arca.EMISOR["cuit"]] = RI[1].replace("TRANSPORTES DEL SUR SA", "ELASTICOS EL LOULETANO SH")

    def buscar(self, cuit):
        return self.cli.get(f"/clientes/padron?cuit={cuit}")

    def test_sin_certificado_no_hay_boton(self):
        self.assertNotIn("Buscar en ARCA", self.cli.get("/clientes/nuevo").get_data(as_text=True))
        self.assertIn("primero hay que cargar el certificado", self.buscar("30712345671").get_json()["error"])

    def test_responsable_inscripto(self):
        self.configurar(activar=False)
        self.assertIn("Buscar en ARCA", self.cli.get("/clientes/nuevo").get_data(as_text=True))
        d = self.buscar("30-71234567-1").get_json()
        self.assertEqual((d["razon_social"], d["condicion_iva"], d["nro_doc"], d["tipo_doc"]),
                         ("TRANSPORTES DEL SUR SA", "RI", "30-71234567-1", "CUIT"))
        self.assertEqual((d["domicilio"], d["localidad"]), ("AV MITRE 1234", "AVELLANEDA, BUENOS AIRES (1870)"))
        self.assertIn("homologación", " ".join(d["avisos"]))
        # El permiso del padrón es aparte del de facturar, y se reusa
        self.buscar("20123456786")
        self.assertEqual(self.padron.servicios.count(arca.SERVICIO_PADRON), 1)
        self.assertTrue(os.path.exists(os.path.join(arca.carpeta(self.carpeta, "homologacion"),
                                                    "ticket_ws_sr_constancia_inscripcion.json")))

    def test_monotributo_sin_inscripcion_e_inexistente(self):
        self.configurar(activar=False)
        d = self.buscar("20123456786").get_json()
        self.assertEqual((d["razon_social"], d["condicion_iva"], d["localidad"]),
                         ("PEREZ JUAN CARLOS", "MT", "CIUDAD AUTONOMA BUENOS AIRES"))
        d = self.buscar("20111111112").get_json()
        self.assertEqual((d["razon_social"], d["condicion_iva"]), ("GOMEZ ANA", "CF"))
        self.assertIn("Consumidor Final", " ".join(d["avisos"]))
        r = self.buscar("20222222223")
        self.assertIn("no encontró el CUIT", r.get_json()["error"])
        self.assertIn("válido", self.buscar("20123456787").get_json()["error"])

    def test_avisa_si_ya_existe_y_falta_autorizacion(self):
        self.configurar(activar=False)
        self.cli.post("/clientes/nuevo", data={"razon_social": "Transportes", "condicion_iva": "RI",
                                               "tipo_doc": "CUIT", "nro_doc": "30712345671", "activo": "1"})
        self.assertIn("Ya hay un cliente con este CUIT", " ".join(self.buscar("30712345671").get_json()["avisos"]))
        os.remove(os.path.join(arca.carpeta(self.carpeta, "homologacion"), "ticket_ws_sr_constancia_inscripcion.json"))
        self.padron.sin_autorizacion = True
        error = self.buscar("30712345671").get_json()["error"]
        self.assertIn("todavía no autoriza este certificado a consultar el padrón", error)

    def test_probar_desde_pantalla_arca_y_alta_rapida(self):
        self.configurar(activar=False)
        html = self.cli.post("/arca/homologacion/probar-padron").get_data(as_text=True)
        self.assertIn("Encontró ELASTICOS EL LOULETANO SH", html)
        html = self.cli.get("/facturas/nueva").get_data(as_text=True)
        self.assertIn("padron.js", html)
