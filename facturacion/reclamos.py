"""Reclamos de deuda: mail a los clientes con facturas impagas hace más de X días.

Solo facturas REALES (con CAE de producción, prueba = 0): las de prueba nunca se reclaman.
Por defecto el sistema arma la lista y el usuario aprueba; si activa "mandar solos", se mandan
una vez por día mientras el sistema está abierto. A un mismo cliente no se lo vuelve a reclamar
hasta que pasen `reclamo_cada` días.

Configuración (tabla `configuracion`): reclamo_dias, reclamo_cada, reclamo_automatico,
reclamo_texto, reclamo_ultima_auto (fecha del último envío automático).
"""
from datetime import date, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for

from . import mail
from .db import get_db
from .emisor import EMISOR
from .importes import formato_pesos

bp = Blueprint("reclamos", __name__, url_prefix="/reclamos")

NOMBRE_CBTE = {1: "Factura A", 6: "Factura B"}
DIAS, CADA = 30, 15
MAXIMO_ADJUNTOS = 10
TEXTO = """Buenos días,

Les recordamos que figuran pendientes de pago las siguientes facturas:

{facturas}

Total adeudado: {total}

Les adjuntamos las facturas. Si ya realizaron el pago, por favor desestimen este mensaje
(y si pueden, envíennos el comprobante).

Saludos cordiales,
{empresa}"""


def config():
    leer = mail.leer
    return {
        "dias": int(leer("reclamo_dias") or DIAS),
        "cada": int(leer("reclamo_cada") or CADA),
        "automatico": bool(leer("reclamo_automatico")),
        "texto": leer("reclamo_texto") or TEXTO,
    }


def asunto():
    return f"Facturas pendientes de pago - {EMISOR['nombre_fantasia']}"


def nombre_factura(f):
    return f"{NOMBRE_CBTE.get(f['cbte_tipo'], 'Factura')} {f['punto_venta']:05d}-{f['numero']:08d}"


def armar_texto(plantilla, cliente, facturas):
    lineas = "\n".join(f"  - {nombre_factura(f)} del {date.fromisoformat(f['fecha']):%d/%m/%Y}: "
                       f"{formato_pesos(f['total'])}" for f in facturas)
    valores = {"facturas": lineas, "total": formato_pesos(sum(f["total"] for f in facturas)),
               "cliente": cliente["razon_social"], "empresa": EMISOR["nombre_fantasia"]}
    try:
        return plantilla.format(**valores)
    except (KeyError, IndexError, ValueError):  # el usuario rompió algún {…} del texto
        return TEXTO.format(**valores)


def para_reclamar(hoy=None):
    """Clientes con facturas reales impagas viejas. Cada uno con 'corresponde' y, si no, el motivo."""
    hoy = hoy or date.today()
    c = config()
    db = get_db()
    vencidas = db.execute(
        """SELECT f.* FROM facturas f
           WHERE f.cbte_tipo IN (1, 6) AND f.prueba = 0 AND f.fecha <= ?
             AND NOT EXISTS (SELECT 1 FROM cobro_facturas cf WHERE cf.factura_id = f.id)
             AND NOT EXISTS (SELECT 1 FROM facturas nc WHERE nc.asociado_id = f.id)
           ORDER BY f.fecha, f.id""", ((hoy - timedelta(days=c["dias"])).isoformat(),)).fetchall()
    por_cliente = {}
    for f in vencidas:
        por_cliente.setdefault(f["cliente_id"], []).append(f)
    resultado = []
    for cliente_id, facturas in por_cliente.items():
        cliente = db.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,)).fetchone()
        ultimo = db.execute("SELECT MAX(fecha) FROM reclamos WHERE cliente_id = ? AND error IS NULL",
                            (cliente_id,)).fetchone()[0]
        para = [d for d in mail.direcciones(cliente["email"]) if mail.mail_valido(d)]
        motivo = ""
        if not para:
            motivo = "no tiene email cargado"
        elif ultimo and (hoy - date.fromisoformat(ultimo[:10])).days < c["cada"]:
            motivo = f"ya se le reclamó el {date.fromisoformat(ultimo[:10]):%d/%m/%Y}"
        resultado.append({
            "cliente": cliente, "facturas": facturas, "total": sum(f["total"] for f in facturas),
            "dias": (hoy - date.fromisoformat(facturas[0]["fecha"])).days, "para": para, "ultimo": ultimo,
            "motivo": motivo, "corresponde": not motivo,
            "texto": armar_texto(c["texto"], cliente, facturas)})
    resultado.sort(key=lambda r: -r["dias"])
    return resultado


def enviar_reclamo(r, automatico=False):
    """Manda el mail de un cliente (un elemento de para_reclamar). Lanza mail.ErrorMail si falla."""
    from .pdf import generar_pdf, nombre_archivo

    db = get_db()
    adjuntos = []
    for f in r["facturas"][:MAXIMO_ADJUNTOS]:
        renglones = db.execute("SELECT * FROM factura_renglones WHERE factura_id = ? ORDER BY orden",
                               (f["id"],)).fetchall()
        adjuntos.append((generar_pdf(f, renglones, ("ORIGINAL",), None), nombre_archivo(f)))
    detalle = ", ".join(nombre_factura(f) for f in r["facturas"])
    try:
        mail.enviar(r["para"], asunto(), r["texto"], adjuntos=adjuntos)
    except mail.ErrorMail as error:
        db.execute("INSERT INTO reclamos (cliente_id, para, facturas, total, automatico, error) VALUES (?, ?, ?, ?, ?, ?)",
                   (r["cliente"]["id"], ", ".join(r["para"]), detalle, r["total"], int(automatico), str(error)))
        db.commit()
        raise
    db.execute("INSERT INTO reclamos (cliente_id, para, facturas, total, automatico) VALUES (?, ?, ?, ?, ?)",
               (r["cliente"]["id"], ", ".join(r["para"]), detalle, r["total"], int(automatico)))
    db.commit()


def cantidad_para_reclamar():
    return sum(1 for r in para_reclamar() if r["corresponde"])


@bp.app_context_processor
def aviso_en_menu():
    """El menú muestra "Cuentas corrientes (2)" cuando hay clientes para reclamar a mano."""
    try:
        if config()["automatico"] or not mail.configurado():
            return {"reclamos_pendientes": 0}
        return {"reclamos_pendientes": cantidad_para_reclamar()}
    except Exception:
        return {"reclamos_pendientes": 0}


def automatico(hoy=None):
    """Si está activado, manda los reclamos que correspondan (una vez por día). Devuelve cuántos."""
    hoy = hoy or date.today()
    if not config()["automatico"] or not mail.configurado() or mail.leer("reclamo_ultima_auto") == hoy.isoformat():
        return 0
    mandados = 0
    for r in para_reclamar(hoy):
        if r["corresponde"]:
            try:
                enviar_reclamo(r, automatico=True)
                mandados += 1
            except mail.ErrorMail:
                pass  # queda anotado el error; se reintenta mañana
    mail.guardar("reclamo_ultima_auto", hoy.isoformat())
    return mandados


# --- Pantalla ------------------------------------------------------------------------------

@bp.route("/")
def ver():
    historial = get_db().execute(
        "SELECT r.*, c.razon_social FROM reclamos r JOIN clientes c ON c.id = r.cliente_id "
        "ORDER BY r.fecha DESC, r.id DESC LIMIT 30").fetchall()
    return render_template("reclamos.html", lista=para_reclamar(), c=config(), historial=historial,
                           mail_configurado=mail.configurado(), asunto=asunto(), TEXTO=TEXTO)


@bp.route("/configurar", methods=("POST",))
def configurar():
    dias = request.form.get("dias", type=int)
    cada = request.form.get("cada", type=int)
    if not dias or not 1 <= dias <= 365 or not cada or not 1 <= cada <= 365:
        flash("Los días tienen que ser un número entre 1 y 365.", "error")
        return redirect(url_for("reclamos.ver"))
    texto = (request.form.get("texto") or "").strip().replace("\r\n", "\n")
    if "{facturas}" not in texto:
        flash("El texto tiene que incluir {facturas} (ahí va la lista de facturas). Si te perdiste, "
              "tocá \"Volver al texto original\".", "error")
        return redirect(url_for("reclamos.ver"))
    mail.guardar("reclamo_dias", str(dias))
    mail.guardar("reclamo_cada", str(cada))
    mail.guardar("reclamo_automatico", "1" if request.form.get("automatico") else "")
    mail.guardar("reclamo_texto", "" if texto == TEXTO.strip() else texto)
    flash("Configuración de reclamos guardada.", "ok")
    return redirect(url_for("reclamos.ver"))


@bp.route("/enviar", methods=("POST",))
def enviar():
    elegidos = {int(x) for x in request.form.getlist("cliente") if x.isdigit()}
    bien, mal = 0, []
    for r in para_reclamar():
        if r["cliente"]["id"] in elegidos and r["para"]:
            try:
                enviar_reclamo(r)
                bien += 1
            except mail.ErrorMail as error:
                mal.append(f"{r['cliente']['razon_social']}: {error}")
    if bien:
        flash(f"Reclamo mandado a {bien} cliente(s).", "ok")
    if mal:
        flash("No se pudo mandar a: " + " ".join(mal), "error")
    if not bien and not mal:
        flash("Marcá al menos un cliente.", "error")
    return redirect(url_for("reclamos.ver"))

