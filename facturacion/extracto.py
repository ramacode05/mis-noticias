"""Lectura del extracto bancario (Santander u otro banco) para encontrar las transferencias recibidas.

Acepta lo que suelen dar los homebankings:
  - Excel moderno (.xlsx), leído con la biblioteca estándar (zip + XML)
  - CSV o texto separado por ; , o tabulaciones
  - "Excel" que en realidad es una página web (tabla HTML), como bajan algunos bancos
El Excel viejo (.xls) no se puede leer sin instalar nada: se pide guardarlo como .xlsx.

Busca la fila de títulos (la que tiene "Fecha") y de ahí las columnas de fecha, descripción e
importe (o crédito/débito). Solo se quedan los créditos: la plata que ENTRÓ.
"""
import csv
import hashlib
import io
import re
import unicodedata
import zipfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from xml.etree import ElementTree

from .validaciones import cuit_valido


class ErrorExtracto(Exception):
    """El archivo no se pudo leer, con el motivo en castellano."""


def _simple(texto):
    """'Descripción ' -> 'descripcion' (para reconocer títulos de columnas)."""
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(texto.lower().split())


# --- Leer el archivo como filas de celdas ----------------------------------------------------

NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _filas_xlsx(datos):
    try:
        z = zipfile.ZipFile(io.BytesIO(datos))
        compartidos = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).iterfind("x:si", NS):
                compartidos.append("".join(t.text or "" for t in si.iter(f"{{{NS['x']}}}t")))
        hojas = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        raiz = ElementTree.fromstring(z.read(hojas[0]))
    except (zipfile.BadZipFile, KeyError, IndexError, ElementTree.ParseError):
        raise ErrorExtracto("El archivo Excel está dañado o no tiene hojas.")
    filas = []
    for fila in raiz.iterfind(".//x:sheetData/x:row", NS):
        celdas = {}
        for c in fila.iterfind("x:c", NS):
            columna = re.match(r"[A-Z]+", c.get("r", "A"))[0]
            numero = 0
            for letra in columna:
                numero = numero * 26 + ord(letra) - 64
            tipo, v = c.get("t"), c.find("x:v", NS)
            if tipo == "s" and v is not None:
                valor = compartidos[int(v.text)]
            elif tipo == "inlineStr":
                valor = "".join(t.text or "" for t in c.iter(f"{{{NS['x']}}}t"))
            elif v is not None and tipo in (None, "n"):
                valor = float(v.text)          # número (o fecha de Excel)
            else:
                valor = v.text if v is not None else ""
            celdas[numero - 1] = valor
        filas.append([celdas.get(i, "") for i in range(max(celdas) + 1)] if celdas else [])
    return filas


class _TablaHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.filas, self._fila, self._celda = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._fila = []
        elif tag in ("td", "th") and self._fila is not None:
            self._celda = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._celda is not None:
            self._fila.append(" ".join("".join(self._celda).split()))
            self._celda = None
        elif tag == "tr" and self._fila is not None:
            self.filas.append(self._fila)
            self._fila = None

    def handle_data(self, data):
        if self._celda is not None:
            self._celda.append(data)


def _texto(datos):
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(codificacion)
        except UnicodeDecodeError:
            pass
    return datos.decode("latin-1")


def leer_filas(datos, nombre_archivo=""):
    """Devuelve las filas del archivo (listas de celdas: texto o número)."""
    if not datos:
        raise ErrorExtracto("El archivo está vacío.")
    if datos[:4] == b"PK\x03\x04":
        try:
            nombres = zipfile.ZipFile(io.BytesIO(datos)).namelist()
        except zipfile.BadZipFile:
            raise ErrorExtracto("El archivo está dañado.")
        if "xl/workbook.xml" not in nombres:
            # Un .zip con el archivo adentro (ARCA baja así el CSV de Mis Comprobantes).
            adentro = [n for n in nombres if n.lower().endswith((".csv", ".txt", ".xlsx"))]
            if not adentro:
                raise ErrorExtracto("El .zip no tiene adentro un archivo Excel o CSV.")
            return leer_filas(zipfile.ZipFile(io.BytesIO(datos)).read(adentro[0]), adentro[0])
        return _filas_xlsx(datos)
    if datos[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ErrorExtracto("Es un Excel del formato viejo (.xls), que el sistema no puede leer. Abrilo "
                            "con Excel, tocá Archivo → Guardar como, elegí \"Libro de Excel (.xlsx)\" y "
                            "subí ese archivo.")
    texto = _texto(datos)
    if re.search(r"<\s*(table|tr)\b", texto[:200000], re.I):
        tabla = _TablaHTML()
        tabla.feed(texto)
        return tabla.filas
    muestra = "\n".join(texto.splitlines()[:30])
    try:
        dialecto = csv.Sniffer().sniff(muestra, delimiters=";,\t|")
    except csv.Error:
        class dialecto(csv.excel):
            delimiter = ";" if muestra.count(";") > muestra.count(",") else ","
    return [fila for fila in csv.reader(io.StringIO(texto), dialecto)]


# --- Entender las columnas ------------------------------------------------------------------

TITULOS = {
    "fecha": ("fecha", "fecha operacion", "fecha de operacion", "fecha mov", "fecha movimiento",
              "fecha valor"),
    "detalle": ("descripcion", "concepto", "detalle", "movimiento", "descripcion del movimiento",
                "leyenda", "referencia", "observaciones", "origen", "ordenante"),
    "credito": ("credito", "creditos", "credito $", "creditos $", "haber", "ingresos", "deposito"),
    "debito": ("debito", "debitos", "debito $", "debitos $", "debe", "egresos", "extraccion"),
    "importe": ("importe", "monto", "importe $", "monto $", "importe en pesos", "valor"),
}


def _columnas(fila):
    """Si la fila es la de títulos, devuelve {'fecha': 0, 'detalle': [2, 3], ...}; si no, None."""
    simples = [_simple(c) for c in fila]
    encontradas = {"detalle": []}
    for i, s in enumerate(simples):
        for clave, nombres in TITULOS.items():
            if s in nombres:
                if clave == "detalle":
                    encontradas["detalle"].append(i)
                elif clave == "fecha":
                    encontradas.setdefault("fecha", i)   # la primera fecha (no la "fecha valor")
                else:
                    encontradas.setdefault(clave, i)
    if "fecha" in encontradas and ("credito" in encontradas or "importe" in encontradas):
        return encontradas
    return None


def leer_importe(valor):
    """Importe de una celda en centavos: 72600.5, "72.600,50", "$ -1,234.50", "(500,00)"... """
    if isinstance(valor, float):
        return round(valor * 100)
    texto = str(valor or "").strip().replace("$", "").replace(" ", "").replace("\xa0", "")
    negativo = texto.startswith("(") and texto.endswith(")") or texto.endswith("-")
    texto = texto.strip("()").rstrip("-")
    if not texto:
        return None
    if "," in texto and "." in texto:
        decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
        texto = texto.replace("." if decimal == "," else ",", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".") if re.fullmatch(r"-?\d+,\d{1,2}", texto) else texto.replace(",", "")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", texto):
        texto = texto.replace(".", "")
    try:
        centavos = int((Decimal(texto) * 100).to_integral_value())
    except InvalidOperation:
        return None
    return -abs(centavos) if negativo else centavos


def leer_fecha(valor):
    if isinstance(valor, float):  # fecha de Excel: días desde el 30/12/1899
        return date(1899, 12, 30) + timedelta(days=int(valor))
    texto = str(valor or "").strip()[:10]
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2}|\d{4})", texto)
    try:
        if m:
            dia, mes, anio = (int(x) for x in m.groups())
            return date(anio + 2000 if anio < 100 else anio, mes, dia)
        return date.fromisoformat(texto)
    except ValueError:
        return None


def buscar_documento(texto):
    """Un CUIT válido escrito en el detalle (con o sin guiones), o ''."""
    for posible in re.findall(r"(?<!\d)(\d{2}-?\d{8}-?\d)(?!\d)", texto or ""):
        digitos = posible.replace("-", "")
        if cuit_valido(digitos):
            return digitos
    return ""


def movimientos(datos, nombre_archivo="", banco="banco"):
    """Lee el extracto y devuelve los créditos como pagos recibidos (dicts)."""
    filas = leer_filas(datos, nombre_archivo)
    columnas, inicio = None, 0
    for i, fila in enumerate(filas[:60]):
        columnas = _columnas(fila)
        if columnas:
            inicio = i + 1
            break
    if not columnas:
        raise ErrorExtracto("No encontré en el archivo las columnas de fecha e importe. ¿Es el extracto "
                            "de movimientos de la cuenta? Si lo es, mandáselo a quien te armó el sistema "
                            "para que lo adapte.")
    pagos, vistas = [], {}
    for fila in filas[inicio:]:
        celda = lambda i: fila[i] if i is not None and i < len(fila) else ""  # noqa: E731
        fecha = leer_fecha(celda(columnas["fecha"]))
        if fecha is None:
            continue  # renglones de saldo, totales, títulos repetidos, etc.
        if "credito" in columnas:
            importe = leer_importe(celda(columnas["credito"]))
        else:
            importe = leer_importe(celda(columnas["importe"]))
        if not importe or importe <= 0:
            continue  # débitos (plata que salió) o renglones sin importe
        detalle = " ".join(str(celda(i)).strip() for i in columnas["detalle"] if str(celda(i)).strip())
        detalle = " ".join(detalle.split())
        # Huella del renglón: si se sube dos veces el mismo extracto (o dos que se pisan),
        # el mismo movimiento no se carga dos veces.
        clave = f"{fecha.isoformat()}|{importe}|{_simple(detalle)}"
        vistas[clave] = vistas.get(clave, 0) + 1
        huella = hashlib.sha1(f"{clave}|{vistas[clave]}".encode()).hexdigest()[:20]
        pagos.append({"origen": "banco", "externo": huella, "fecha": fecha.isoformat(), "importe": importe,
                      "nombre": "", "documento": buscar_documento(detalle), "detalle": detalle[:300]})
    return pagos
