"""Lectura del listado de ARCA "Mis Comprobantes" → Recibidos (Excel o CSV).

Cada renglón es un comprobante que un proveedor le hizo a la empresa. Se toman fecha, tipo,
punto de venta, número, CUIT y nombre del emisor e importe total (pasado a pesos si vino en
otra moneda). Las notas de crédito restan.
"""
import re

from .extracto import ErrorExtracto, _simple, leer_fecha, leer_filas, leer_importe

# Códigos de ARCA de las notas de crédito (A, B, C, M, de FCE MiPyMEs y otras).
NOTAS_DE_CREDITO = {3, 8, 13, 53, 110, 112, 113, 114, 203, 208, 213}


def _columnas(fila):
    simples = [_simple(c) for c in fila]
    col = {}
    for i, s in enumerate(simples):
        if s.startswith("fecha") and "fecha" not in col:
            col["fecha"] = i
        elif s.startswith("tipo") and not s.startswith(("tipo doc", "tipo cambio", "tipo de cambio")):
            col.setdefault("tipo", i)
        elif s.startswith("punto de venta"):
            col.setdefault("pto_vta", i)
        elif s.startswith(("numero desde", "nro desde", "numero")) and "doc" not in s:
            col.setdefault("numero", i)
        elif s.startswith(("nro. doc", "nro doc", "numero doc")) and "emisor" in s:
            col.setdefault("cuit", i)
        elif s.startswith("denominacion") and "emisor" in s:
            col.setdefault("nombre", i)
        elif s.startswith(("imp. total", "importe total", "imp total")):
            col.setdefault("total", i)
        elif s.startswith("moneda"):
            col.setdefault("moneda", i)
        elif s.startswith(("tipo cambio", "tipo de cambio")):
            col.setdefault("cambio", i)
    necesarias = {"fecha", "tipo", "numero", "cuit", "nombre", "total"}
    return col if necesarias <= col.keys() else None


def _tipo(texto):
    """'1 - Factura A' -> (1, 'Factura A');  'Factura A' -> (None, 'Factura A')."""
    texto = " ".join(str(texto or "").split())
    if isinstance(texto, str):
        m = re.match(r"(\d+)(?:\.0)?\s*-\s*(.*)", texto)
        if m:
            return int(m.group(1)), m.group(2)
        if re.fullmatch(r"\d+(\.0)?", texto):
            return int(float(texto)), ""
    return None, texto


def _entero(valor):
    try:
        return int(float(str(valor).strip() or 0))
    except ValueError:
        return 0


def comprobantes(datos, nombre_archivo=""):
    filas = leer_filas(datos, nombre_archivo)
    columnas, inicio = None, 0
    for i, fila in enumerate(filas[:20]):
        columnas = _columnas(fila)
        if columnas:
            inicio = i + 1
            break
    if not columnas:
        raise ErrorExtracto("No parece el listado de \"Mis Comprobantes\" de ARCA (no encontré las columnas "
                            "de fecha, tipo, emisor e importe total). Bajalo de nuevo desde Mis Comprobantes → "
                            "Recibidos, en Excel o CSV.")
    resultado = []
    for fila in filas[inicio:]:
        celda = lambda clave: fila[columnas[clave]] if clave in columnas and columnas[clave] < len(fila) else ""  # noqa: E731
        fecha = leer_fecha(celda("fecha"))
        total = leer_importe(celda("total"))
        cuit = "".join(c for c in str(celda("cuit")).split(".")[0] if c.isdigit())
        if fecha is None or total is None or not cuit:
            continue
        moneda = _simple(celda("moneda"))
        if moneda and moneda not in ("pes", "$", "ars", "pesos"):
            cambio = leer_importe(celda("cambio")) or 100
            total = round(total * cambio / 100)
        codigo, nombre_tipo = _tipo(celda("tipo"))
        if codigo in NOTAS_DE_CREDITO or "nota de credito" in _simple(nombre_tipo):
            total = -abs(total)
        comprobante = f"{nombre_tipo or 'Comprobante ' + str(codigo or '')} " \
                      f"{_entero(celda('pto_vta')):05d}-{_entero(celda('numero')):08d}"
        resultado.append({"fecha": fecha.isoformat(), "cuit": cuit,
                          "nombre": " ".join(str(celda("nombre")).split())[:200],
                          "comprobante": " ".join(comprobante.split())[:80], "total": total})
    return resultado
