"""Pagos recibidos: lo que entró por Mercado Pago o figura en el extracto del banco.

El sistema propone a qué facturas corresponde cada pago (por CUIT, por nombre y por importe) y
el usuario lo confirma con un clic, o con "Confirmar todos" para los que coinciden justo.
Al confirmar se registra el cobro como si se hubiera cargado a mano.
"""
import itertools
import unicodedata

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from . import extracto, mercadopago
from .db import get_db
from .importes import formato_pesos

bp = Blueprint("pagos", __name__, url_prefix="/pagos")

ORIGENES = {"mercadopago": "Mercado Pago", "banco": "Banco"}
SOLO_IMPORTE = "solo coincide el importe: revisá que sea de este cliente"
# Palabras que no sirven para reconocer a un cliente por el nombre.
COMUNES = {"sa", "srl", "sas", "sh", "sociedad", "anonima", "de", "del", "la", "las", "los", "el", "y",
           "e", "hijos", "hnos", "cia", "transferencia", "transf", "pago", "cuit", "cuil"}


def guardar_pagos(pagos):
    """Guarda los pagos que todavía no estaban. Devuelve cuántos son nuevos."""
    db = get_db()
    nuevos = 0
    for p in pagos:
        cur = db.execute(
            "INSERT OR IGNORE INTO pagos_recibidos (origen, externo, fecha, importe, nombre, documento, "
            "detalle) VALUES (:origen, :externo, :fecha, :importe, :nombre, :documento, :detalle)", p)
        nuevos += cur.rowcount
    db.commit()
    return nuevos


def cantidad_pendientes():
    return get_db().execute("SELECT COUNT(*) FROM pagos_recibidos WHERE estado = 'pendiente'").fetchone()[0]


@bp.app_context_processor
def aviso_en_menu():
    """El menú muestra "Cobros (3)" cuando hay pagos recibidos para revisar."""
    try:
        return {"pagos_para_revisar": cantidad_pendientes()}
    except Exception:  # antes de que exista la tabla, o fuera de una petición
        return {"pagos_para_revisar": 0}


# --- Propuestas ---------------------------------------------------------------------------

def _palabras(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    limpio = "".join(c if c.isalnum() else " " for c in texto)
    return {p for p in limpio.split() if len(p) >= 3 and p not in COMUNES and not p.isdigit()}


def facturas_que_suman(facturas, importe, combinaciones=True):
    """Las facturas (de las más viejas a las más nuevas) que suman justo el importe, o []."""
    for f in facturas:
        if f["total"] == importe:
            return [f]
    if len(facturas) > 1 and sum(f["total"] for f in facturas) == importe:
        return list(facturas)
    if not combinaciones:
        return []
    candidatas = list(facturas)[:16]
    for cantidad in range(2, min(5, len(candidatas))):
        for combinacion in itertools.combinations(candidatas, cantidad):
            if sum(f["total"] for f in combinacion) == importe:
                return list(combinacion)
    return []


def datos_para_proponer():
    """Clientes y sus facturas pendientes (todo junto, para no consultar la base por cada pago)."""
    db = get_db()
    pendientes = {}
    for f in db.execute(
            """SELECT f.* FROM facturas f
               WHERE f.cbte_tipo IN (1, 6)
                 AND NOT EXISTS (SELECT 1 FROM cobro_facturas cf WHERE cf.factura_id = f.id)
                 AND NOT EXISTS (SELECT 1 FROM facturas nc WHERE nc.asociado_id = f.id)
               ORDER BY f.fecha, f.id"""):
        pendientes.setdefault(f["cliente_id"], []).append(f)
    clientes = {c["id"]: c for c in db.execute("SELECT * FROM clientes")}
    return clientes, pendientes


def proponer(pago, clientes, pendientes):
    """Devuelve (cliente, facturas propuestas, motivo). Cualquiera puede ser None / []."""
    importe = pago["importe"]
    if pago["cliente_id"] and pago["cliente_id"] in clientes:
        cliente = clientes[pago["cliente_id"]]
        return cliente, facturas_que_suman(pendientes.get(cliente["id"], []), importe), "elegido a mano"

    if pago["documento"]:
        for c in clientes.values():
            doc = "".join(x for x in c["nro_doc"] if x.isdigit())
            if doc and (doc == pago["documento"] or
                        (len(doc) == 8 and len(pago["documento"]) == 11 and pago["documento"][2:10] == doc)):
                return c, facturas_que_suman(pendientes.get(c["id"], []), importe), "coincide el CUIT"

    texto = _palabras(f"{pago['nombre']} {pago['detalle']}")
    if texto:
        puntajes = []
        for c in clientes.values():
            palabras = _palabras(c["razon_social"])
            if palabras:
                comunes = len(palabras & texto)
                if comunes:
                    puntajes.append((comunes / len(palabras), comunes, c))
        puntajes.sort(key=lambda x: (x[0], x[1]), reverse=True)
        # Se usa si se parece bastante y no hay otro cliente igual de parecido.
        if puntajes and puntajes[0][0] >= 0.5 and (len(puntajes) == 1 or puntajes[1][:2] < puntajes[0][:2]):
            c = puntajes[0][2]
            facturas = facturas_que_suman(pendientes.get(c["id"], []), importe)
            if facturas or puntajes[0][0] == 1:
                return c, facturas, "coincide el nombre"

    # Sin CUIT ni nombre: solo si hay UNA factura pendiente (o un cliente) con ese importe justo.
    posibles = [(clientes[cid], facturas_que_suman(lista, importe, combinaciones=False))
                for cid, lista in pendientes.items()
                if cid in clientes]
    posibles = [(c, fs) for c, fs in posibles if fs]
    if len(posibles) == 1:
        return posibles[0][0], posibles[0][1], SOLO_IMPORTE
    return None, [], ""


def es_seguro(pago, facturas, motivo):
    """¿Se puede confirmar sin mirar? Suma justo y se reconoció al cliente (no solo por el importe)."""
    return bool(facturas) and motivo != SOLO_IMPORTE and sum(f["total"] for f in facturas) == pago["importe"]


def _pago(id):
    pago = get_db().execute("SELECT * FROM pagos_recibidos WHERE id = ?", (id,)).fetchone()
    if pago is None:
        abort(404)
    return pago


def registrar_cobro(pago, cliente, facturas):
    """Registra el cobro de esas facturas con este pago. Devuelve el id del cobro."""
    db = get_db()
    total = sum(f["total"] for f in facturas)
    observaciones = f"Cargado desde {ORIGENES[pago['origen']]}"
    if pago["detalle"]:
        observaciones += f": {pago['detalle']}"
    if total != pago["importe"]:
        observaciones += (f". Importe recibido {formato_pesos(pago['importe'])}, diferencia "
                          f"{formato_pesos(pago['importe'] - total)}")
    referencia = f"Operación {pago['externo']}" if pago["origen"] == "mercadopago" else ""
    cur = db.execute(
        "INSERT INTO cobros (cliente_id, fecha, medio, referencia, total, observaciones, token) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (cliente["id"], pago["fecha"], "Mercado Pago" if pago["origen"] == "mercadopago" else "Transferencia",
         referencia[:100], total, observaciones[:1000], f"pago-{pago['id']}"))
    db.executemany("INSERT INTO cobro_facturas (cobro_id, factura_id, importe) VALUES (?, ?, ?)",
                   [(cur.lastrowid, f["id"], f["total"]) for f in facturas])
    db.execute("UPDATE pagos_recibidos SET estado = 'cobrado', cobro_id = ?, cliente_id = ? WHERE id = ?",
               (cur.lastrowid, cliente["id"], pago["id"]))
    db.commit()
    return cur.lastrowid


# --- Pantallas ----------------------------------------------------------------------------

@bp.route("/")
def ver():
    if mercadopago.toca_revisar():
        try:
            nuevos = mercadopago.revisar()
            if nuevos:
                flash(f"Mercado Pago: {nuevos} pago(s) nuevo(s).", "ok")
        except mercadopago.ErrorMP as error:
            flash(str(error), "error")
    db = get_db()
    clientes, pendientes = datos_para_proponer()
    filas = []
    for pago in db.execute("SELECT * FROM pagos_recibidos WHERE estado = 'pendiente' ORDER BY fecha, id"):
        cliente, propuestas, motivo = proponer(pago, clientes, pendientes)
        filas.append({"pago": pago, "cliente": cliente, "propuestas": {f["id"] for f in propuestas},
                      "motivo": motivo, "facturas": pendientes.get(cliente["id"], []) if cliente else [],
                      "seguro": es_seguro(pago, propuestas, motivo),
                      "suma": sum(f["total"] for f in propuestas)})
    hechos = db.execute(
        "SELECT p.*, c.razon_social FROM pagos_recibidos p LEFT JOIN clientes c ON c.id = p.cliente_id "
        "WHERE p.estado != 'pendiente' ORDER BY p.fecha DESC, p.id DESC LIMIT 30").fetchall()
    con_pendientes = sorted((clientes[cid] for cid in pendientes if cid in clientes),
                            key=lambda c: c["razon_social"].lower())
    return render_template(
        "pagos/ver.html", filas=filas, hechos=hechos, ORIGENES=ORIGENES, con_pendientes=con_pendientes,
        mp_configurado=mercadopago.configurado(), mp_cuenta=mercadopago.leer("mp_cuenta"),
        mp_ultima=mercadopago.leer("mp_ultima_revision"),
        seguros=sum(1 for f in filas if f["seguro"]))


@bp.route("/<int:id>/confirmar", methods=("POST",))
def confirmar(id):
    pago = _pago(id)
    if pago["estado"] != "pendiente":
        return redirect(url_for("pagos.ver"))
    cliente_id = request.form.get("cliente", type=int)
    elegidas = {int(x) for x in request.form.getlist("factura") if x.isdigit()}
    clientes, pendientes = datos_para_proponer()
    facturas = [f for f in pendientes.get(cliente_id, []) if f["id"] in elegidas]
    if cliente_id not in clientes or not facturas:
        flash("Marcá al menos una factura pendiente del cliente.", "error")
        return redirect(url_for("pagos.ver", _anchor=f"pago-{id}"))
    cobro_id = registrar_cobro(pago, clientes[cliente_id], facturas)
    flash(f"Cobro registrado: {len(facturas)} factura(s) de {clientes[cliente_id]['razon_social']}.", "ok")
    return redirect(url_for("pagos.ver", _anchor="pagos") if request.form.get("seguir")
                    else url_for("cobros.ver", id=cobro_id))


@bp.route("/confirmar-todos", methods=("POST",))
def confirmar_todos():
    """Confirma de una vez los pagos cuya propuesta suma justo el importe recibido."""
    db = get_db()
    hechos = 0
    for pago in db.execute("SELECT * FROM pagos_recibidos WHERE estado = 'pendiente' ORDER BY fecha, id").fetchall():
        clientes, pendientes = datos_para_proponer()   # de nuevo: cada cobro cambia las pendientes
        cliente, facturas, motivo = proponer(pago, clientes, pendientes)
        if cliente and es_seguro(pago, facturas, motivo):
            registrar_cobro(pago, cliente, facturas)
            hechos += 1
    flash(f"{hechos} cobro(s) registrado(s)." if hechos else "No había pagos para confirmar solos.", "ok")
    return redirect(url_for("pagos.ver"))


@bp.route("/<int:id>/cliente", methods=("POST",))
def elegir_cliente(id):
    _pago(id)
    cliente_id = request.form.get("cliente", type=int)
    db = get_db()
    db.execute("UPDATE pagos_recibidos SET cliente_id = ? WHERE id = ? AND estado = 'pendiente'",
               (cliente_id or None, id))
    db.commit()
    return redirect(url_for("pagos.ver", _anchor=f"pago-{id}"))


@bp.route("/<int:id>/ignorar", methods=("POST",))
def ignorar(id):
    _pago(id)
    db = get_db()
    db.execute("UPDATE pagos_recibidos SET estado = 'ignorado' WHERE id = ? AND estado = 'pendiente'", (id,))
    db.commit()
    flash("Listo, ese pago quedó como \"no es cobro de facturas\".", "ok")
    return redirect(url_for("pagos.ver"))


@bp.route("/<int:id>/reabrir", methods=("POST",))
def reabrir(id):
    _pago(id)
    db = get_db()
    db.execute("UPDATE pagos_recibidos SET estado = 'pendiente' WHERE id = ? AND estado = 'ignorado'", (id,))
    db.commit()
    return redirect(url_for("pagos.ver"))


@bp.route("/mercadopago", methods=("POST",))
def configurar_mp():
    token = "".join((request.form.get("token") or "").split())
    if request.form.get("quitar"):
        for clave in ("mp_token", "mp_cuenta", "mp_usuario"):
            mercadopago.guardar(clave, "")
        flash("Se quitó la conexión con Mercado Pago.", "ok")
        return redirect(url_for("pagos.ver"))
    if not token.startswith("APP_USR-"):
        flash("La clave de acceso de Mercado Pago empieza con APP_USR- (la de \"Credenciales de "
              "producción\"). Copiala de nuevo.", "error")
        return redirect(url_for("pagos.ver", _anchor="mercadopago"))
    try:
        usuario, nombre = mercadopago.cuenta(token)
    except mercadopago.ErrorMP as error:
        flash(str(error), "error")
        return redirect(url_for("pagos.ver", _anchor="mercadopago"))
    mercadopago.guardar("mp_token", token)
    mercadopago.guardar("mp_usuario", usuario)
    mercadopago.guardar("mp_cuenta", nombre)
    flash(f"Mercado Pago conectado ({nombre or 'cuenta ' + usuario}). Ahora se revisa solo cada 30 minutos "
          "mientras el sistema está abierto.", "ok")
    return redirect(url_for("pagos.revisar_mp"), code=307)


@bp.route("/mercadopago/revisar", methods=("POST",))
def revisar_mp():
    try:
        nuevos = mercadopago.revisar()
        flash(f"Mercado Pago revisado: {nuevos} pago(s) nuevo(s)." if nuevos
              else "Mercado Pago revisado: no hay pagos nuevos.", "ok")
    except mercadopago.ErrorMP as error:
        flash(str(error), "error")
    return redirect(url_for("pagos.ver"))


@bp.route("/extracto", methods=("POST",))
def subir_extracto():
    archivo = request.files.get("archivo")
    if not archivo or not archivo.filename:
        flash("Elegí el archivo del extracto.", "error")
        return redirect(url_for("pagos.ver"))
    try:
        movimientos = extracto.movimientos(archivo.read(), archivo.filename)
    except extracto.ErrorExtracto as error:
        flash(str(error), "error")
        return redirect(url_for("pagos.ver"))
    nuevos = guardar_pagos(movimientos)
    flash(f"Extracto leído: {len(movimientos)} crédito(s), {nuevos} nuevo(s) para revisar"
          + (f" ({len(movimientos) - nuevos} ya estaban cargados)." if nuevos < len(movimientos) else "."),
          "ok")
    return redirect(url_for("pagos.ver"))
