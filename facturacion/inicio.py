"""Pantalla de Inicio (tablero) y el menú lateral organizado por zonas."""
from datetime import date, datetime

from flask import Blueprint, render_template, request

from . import arca_web, cierre, cuentas, mail, resumen
from .db import get_db
from .emisor import EMISOR

bp = Blueprint("inicio", __name__)

# Menú lateral: (zona, [(texto, endpoint, blueprints que lo marcan como "activo", aviso en rojo)]).
# Si la lista de blueprints está vacía, se marca solo con ese endpoint exacto.
ZONAS = [
    ("", [("Inicio", "inicio.ver", (), None)]),
    ("Ventas", [
        ("Nueva factura", "facturas.nueva", (), None),
        ("Facturas", "facturas.lista", ("facturas",), None),
        ("Clientes", "clientes.lista", ("clientes",), None),
        ("Conceptos", "conceptos.lista", ("conceptos",), None),
    ]),
    ("Cobranzas", [
        ("Cobros", "cobros.lista", ("cobros",), None),
        ("Pagos recibidos", "pagos.ver", ("pagos",), "pagos_para_revisar"),
        ("Cuentas corrientes", "cuentas.lista", ("cuentas",), None),
        ("Reclamos de deuda", "reclamos.ver", ("reclamos",), "reclamos_pendientes"),
    ]),
    ("Administración", [
        ("Cierre de mes", "cierre.ver", ("cierre",), None),
        ("Resumen mensual", "resumen.ver", ("resumen",), None),
    ]),
    ("Configuración", [
        ("ARCA", "arca.ver", ("arca",), None),
        ("Mail", "mail.configurar", ("mail",), None),
        ("Copias de seguridad", "copias.ver", ("copias",), None),
    ]),
]

MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre")
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


SOCIEDAD = {"SH", "SA", "SRL", "SAS", "SC", "S.H.", "S.A.", "S.R.L.", "S.A.S."}
CHICAS = {"EL", "LA", "LOS", "LAS", "DE", "DEL", "Y"}


def nombre_empresa():
    """El nombre de la empresa para el menú: sin "SH"/"SA" y con mayúsculas normales."""
    palabras = [p for p in EMISOR["nombre_fantasia"].split() if p.upper() not in SOCIEDAD]
    return " ".join(p.capitalize() for p in palabras)


def iniciales():
    palabras = [p for p in EMISOR["nombre_fantasia"].split() if p.upper() not in SOCIEDAD | CHICAS]
    return "".join(p[0] for p in palabras[:2]).upper() or "?"


def item_activo():
    """(zona, texto) del ítem del menú que corresponde a la página actual."""
    endpoint, blueprint = request.endpoint or "", request.blueprint or ""
    for zona, items in ZONAS:
        for texto, destino, blueprints, _ in items:
            if endpoint == destino:
                return zona, texto
    for zona, items in ZONAS:
        for texto, destino, blueprints, _ in items:
            if blueprint in blueprints:
                return zona, texto
    return "", ""


def modo_arca():
    """Cómo se está facturando: (texto, clase) para la etiqueta del menú."""
    try:
        ambiente = arca_web.ambiente_activo()
    except Exception:
        return "Modo prueba", "prueba"
    if ambiente == "produccion":
        return "ARCA conectado", "real"
    if ambiente == "homologacion":
        return "ARCA homologación", "prueba"
    return "Modo prueba (sin ARCA)", "prueba"


@bp.app_context_processor
def menu():
    try:
        zona, texto = item_activo()
    except RuntimeError:  # fuera de una petición
        zona, texto = "", ""
    return {"ZONAS": ZONAS, "zona_activa": zona, "item_activo": texto, "EMPRESA": EMISOR,
            "nombre_empresa": nombre_empresa(), "iniciales": iniciales(), "modo_arca": modo_arca}


def saludo(hora):
    if 5 <= hora < 13:
        return "Buen día"
    return "Buenas tardes" if 13 <= hora < 20 else "Buenas noches"


def fecha_larga(d):
    return f"{DIAS[d.weekday()].capitalize()} {d.day} de {MESES[d.month - 1].lower()} de {d.year}"


def pesos_corto(centavos):
    """$ 1,2 M / $ 850 mil / $ 900, para las etiquetas del gráfico."""
    pesos = centavos / 100
    if abs(pesos) >= 1_000_000:
        return "$ " + f"{pesos / 1_000_000:.1f}".replace(".", ",").replace(",0", "") + " M"
    if abs(pesos) >= 1000:
        return f"$ {round(pesos / 1000)} mil"
    return f"$ {round(pesos)}"


def ventas_por_mes(hasta, cantidad=6):
    """Ventas (con IVA, menos notas de crédito) de los últimos meses, del más viejo al actual."""
    meses = []
    mes = hasta
    for _ in range(cantidad):
        meses.insert(0, mes)
        mes = cierre.mes_vecino(mes, -1)
    filas = dict(get_db().execute(
        "SELECT substr(fecha, 1, 7), SUM(CASE WHEN cbte_tipo IN (3, 8) THEN -total ELSE total END) "
        "FROM facturas WHERE substr(fecha, 1, 7) BETWEEN ? AND ? GROUP BY 1", (meses[0], meses[-1])).fetchall())
    maximo = max([filas.get(m) or 0 for m in meses] + [1])
    return [{"mes": m, "nombre": MESES[int(m[5:]) - 1][:3], "nombre_largo": resumen.nombre_mes(m),
             "total": filas.get(m) or 0, "corto": pesos_corto(filas.get(m) or 0), "alto": round(100 * max(filas.get(m) or 0, 0) / maximo)}
            for m in meses]


def tareas(hoy, pagos_para_revisar, reclamos_pendientes):
    """Lo que conviene hacer hoy: (texto, enlace, texto del enlace, tipo)."""
    from flask import url_for
    lista = []
    if pagos_para_revisar:
        lista.append((f"{pagos_para_revisar} pago(s) recibido(s) para confirmar a qué facturas corresponden.",
                      url_for("pagos.ver"), "Revisar pagos", "accion"))
    if reclamos_pendientes:
        lista.append((f"{reclamos_pendientes} cliente(s) con facturas impagas para reclamar.",
                      url_for("reclamos.ver"), "Ver reclamos", "accion"))
    impagas = get_db().execute("SELECT COUNT(*), COALESCE(SUM(total), 0) FROM compras WHERE pagada IS NULL").fetchone()
    if impagas[0]:
        lista.append((f"{impagas[0]} factura(s) de proveedores sin marcar como pagadas.",
                      url_for("cierre.ver"), "Ver cierre de mes", "info"))
    anterior = cierre.mes_vecino(hoy.strftime("%Y-%m"), -1)
    contador = resumen.config_contador()
    if contador["para"] and not contador["automatico"] and hoy.day >= contador["dia"] \
            and not resumen.enviado(anterior):
        lista.append((f"Falta mandarle al contador el resumen de {resumen.nombre_mes(anterior)}.",
                      url_for("resumen.ver", mes=anterior, _anchor="contador"), "Mandar resumen", "accion"))
    if not mail.configurado():
        lista.append(("El mail no está configurado: las facturas y reclamos no se pueden mandar solos.",
                      url_for("mail.configurar"), "Configurar mail", "aviso"))
    if not arca_web.ambiente_activo():
        lista.append(("Todavía no está conectado ARCA: las facturas que hagas son de prueba.",
                      url_for("arca.ver"), "Ver ARCA", "aviso"))
    return lista


@bp.route("/favicon.svg", endpoint="favicon")
def favicon():
    """Ícono de la pestaña del navegador: las iniciales de la empresa."""
    from flask import Response
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" '
           'x2="1" y2="1"><stop offset="0" stop-color="#3d7fd1"/><stop offset="1" stop-color="#1f5fa8"/></linearGradient>'
           '</defs><rect width="64" height="64" rx="15" fill="url(#g)"/><text x="32" y="42" font-family="Segoe UI,Arial,'
           f'sans-serif" font-size="27" font-weight="700" fill="#fff" text-anchor="middle">{iniciales()}</text></svg>')
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "max-age=86400"})


@bp.route("/favicon.ico")
def favicon_ico():
    from flask import redirect, url_for
    return redirect(url_for("inicio.favicon"))


@bp.route("/")
def ver():
    from . import pagos, reclamos
    hoy = date.today()
    mes = hoy.strftime("%Y-%m")
    db = get_db()
    t = cierre.totales_mes(mes)
    cobrado = db.execute("SELECT COALESCE(SUM(total), 0), COUNT(*) FROM cobros WHERE substr(fecha, 1, 7) = ?",
                         (mes,)).fetchone()
    saldos = cuentas.saldos()
    por_cobrar = sum(s["saldo"] for s in saldos)
    vencido = [s for s in saldos if s["dias"] is not None and s["dias"] > 30]
    ultimas = db.execute("SELECT * FROM facturas ORDER BY fecha DESC, id DESC LIMIT 6").fetchall()
    cobradas = {f["factura_id"] for f in db.execute(
        "SELECT factura_id FROM cobro_facturas WHERE factura_id IN (%s)" % ",".join("?" * len(ultimas)),
        [f["id"] for f in ultimas])} if ultimas else set()
    anuladas = {f["asociado_id"] for f in db.execute(
        "SELECT asociado_id FROM facturas WHERE asociado_id IS NOT NULL")}
    try:
        pendientes_pagos = pagos.cantidad_pendientes()
    except Exception:
        pendientes_pagos = 0
    reclamos_ctx = reclamos.aviso_en_menu()["reclamos_pendientes"]
    return render_template(
        "inicio.html", hoy=fecha_larga(hoy), saludo=saludo(datetime.now().hour), nombre_mes=f"{MESES[hoy.month - 1]} {hoy.year}", t=t,
        cobrado=cobrado[0], cantidad_cobros=cobrado[1], por_cobrar=por_cobrar,
        clientes_deben=len(saldos), vencido=sum(s["saldo"] for s in vencido), clientes_vencidos=len(vencido),
        ventas=ventas_por_mes(mes), ultimas=ultimas, cobradas=cobradas, anuladas=anuladas,
        tareas=tareas(hoy, pendientes_pagos, reclamos_ctx))
