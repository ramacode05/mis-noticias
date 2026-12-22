"""Mercado Pago: trae los pagos que entraron a la cuenta para proponerlos como cobros.

Usa la API de Mercado Pago (https://api.mercadopago.com) con la "clave de acceso" (Access Token)
de la cuenta, que el usuario saca una sola vez en la página de desarrolladores de Mercado Pago.
Solo LEE pagos: no puede mover plata.

Configuración (tabla `configuracion`):
  mp_token            la clave de acceso (APP_USR-...)
  mp_cuenta           nombre de la cuenta, para mostrar
  mp_usuario          número de usuario de la cuenta (para no traer los pagos que hizo la empresa)
  mp_ultima_revision  cuándo se revisó por última vez (AAAA-MM-DDTHH:MM:SS)
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from .db import get_db

API = "https://api.mercadopago.com"
ESPERA = 20
PRIMERA_VEZ = 30         # la primera vez trae los pagos de los últimos 30 días
SOLAPAMIENTO = 3         # y después vuelve a mirar 3 días para atrás, por si alguno se acreditó tarde
CADA_CUANTO = timedelta(minutes=30)   # revisión automática mientras el sistema está abierto


class ErrorMP(Exception):
    """Error con Mercado Pago, con un mensaje en castellano para mostrar."""


def leer(clave, defecto=""):
    fila = get_db().execute("SELECT valor FROM configuracion WHERE clave = ?", (clave,)).fetchone()
    return fila["valor"] if fila else defecto


def guardar(clave, valor):
    db = get_db()
    db.execute("INSERT OR REPLACE INTO configuracion (clave, valor) VALUES (?, ?)", (clave, valor))
    db.commit()


def configurado():
    return bool(leer("mp_token"))


def _get(ruta, token, parametros=None):
    """GET a la API de Mercado Pago. Devuelve el JSON. (Las pruebas lo reemplazan.)"""
    url = API + ruta + ("?" + urllib.parse.urlencode(parametros) if parametros else "")
    pedido = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(pedido, timeout=ESPERA) as respuesta:
            return json.loads(respuesta.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise ErrorMP("Mercado Pago no aceptó la clave de acceso. Revisala en la pantalla "
                          "\"Pagos recibidos\" (tiene que ser la de producción, empieza con APP_USR-).")
        raise ErrorMP(f"Mercado Pago respondió con un error ({error.code}). Probá de nuevo en un rato.")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        raise ErrorMP(f"No se pudo comunicar con Mercado Pago ({error}). Revisá la conexión a internet.")


def cuenta(token):
    """Datos de la cuenta dueña de la clave: (número de usuario, nombre para mostrar)."""
    datos = _get("/users/me", token)
    nombre = (datos.get("company") or {}).get("brand_name") or " ".join(
        x for x in (datos.get("first_name"), datos.get("last_name")) if x) or datos.get("nickname") or ""
    return str(datos.get("id", "")), nombre


def _fecha_mp(momento):
    """2026-12-01T10:00:00 -> 2026-12-01T10:00:00.000-03:00 (formato que pide la búsqueda)."""
    return momento.strftime("%Y-%m-%dT%H:%M:%S.000-03:00")


def _pago(dato, mi_usuario):
    """Convierte un pago de Mercado Pago en un pago recibido (o None si no es un cobro)."""
    if dato.get("status") != "approved":
        return None
    pagador = dato.get("payer") or {}
    if mi_usuario and str(pagador.get("id") or "") == mi_usuario:
        return None  # un pago que hizo la propia empresa
    importe = round(float(dato.get("transaction_amount") or 0) * 100)
    if importe <= 0:
        return None
    documento = "".join(c for c in str((pagador.get("identification") or {}).get("number") or "")
                        if c.isdigit())
    nombre = " ".join(x for x in (pagador.get("first_name"), pagador.get("last_name")) if x)
    fecha = (dato.get("date_approved") or dato.get("date_created") or "")[:10]
    detalle = " ".join(x for x in (dato.get("description"), pagador.get("email")) if x)
    return {"origen": "mercadopago", "externo": str(dato["id"]), "fecha": fecha, "importe": importe,
            "nombre": nombre[:200], "documento": documento[:11], "detalle": detalle[:300]}


def traer_pagos(token, desde, hasta, mi_usuario=""):
    """Pagos aprobados que entraron entre esas fechas (datetime)."""
    pagos, offset = [], 0
    while True:
        datos = _get("/v1/payments/search", token, {
            "sort": "date_created", "criteria": "asc", "range": "date_created",
            "begin_date": _fecha_mp(desde), "end_date": _fecha_mp(hasta),
            "status": "approved", "limit": 100, "offset": offset})
        resultados = datos.get("results") or []
        pagos += [p for p in (_pago(d, mi_usuario) for d in resultados) if p]
        offset += len(resultados)
        total = (datos.get("paging") or {}).get("total") or 0
        if not resultados or offset >= total or offset >= 1000:
            return pagos


def revisar(ahora=None):
    """Trae los pagos nuevos y los guarda como pendientes. Devuelve cuántos nuevos hay.

    Lanza ErrorMP si no se pudo. Necesita estar dentro de la app (usa la base de datos).
    """
    from .pagos import guardar_pagos

    token = leer("mp_token")
    if not token:
        raise ErrorMP("Falta cargar la clave de acceso de Mercado Pago.")
    ahora = ahora or datetime.now()
    ultima = leer("mp_ultima_revision")
    desde = (datetime.fromisoformat(ultima) - timedelta(days=SOLAPAMIENTO) if ultima
             else ahora - timedelta(days=PRIMERA_VEZ))
    nuevos = guardar_pagos(traer_pagos(token, desde, ahora, leer("mp_usuario")))
    guardar("mp_ultima_revision", ahora.isoformat(timespec="seconds"))
    return nuevos


def toca_revisar(ahora=None):
    """¿Pasó suficiente tiempo desde la última revisión automática?"""
    if not configurado():
        return False
    ultima = leer("mp_ultima_revision")
    return not ultima or (ahora or datetime.now()) - datetime.fromisoformat(ultima) >= CADA_CUANTO


def revisar_cada_tanto(app, parar):
    """Hilo de fondo (lo arranca iniciar.py): revisa Mercado Pago mientras el sistema está abierto."""
    proximo_intento = datetime.min
    while not parar.wait(60):
        if datetime.now() < proximo_intento:
            continue
        with app.app_context():
            try:
                if toca_revisar():
                    revisar()
            except Exception:  # sin internet, clave mal, etc.: se vuelve a intentar más tarde
                proximo_intento = datetime.now() + timedelta(minutes=10)
