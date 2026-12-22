"""Tareas automáticas que corren de fondo mientras el sistema está abierto (las arranca iniciar.py).

- Mercado Pago: trae los pagos nuevos cada 30 minutos (si está conectado).
- Reclamos de deuda: una vez por día, desde las 9 de la mañana (si están en "mandar solos").
- Resumen al contador: el mes anterior, desde el día elegido (si está en "mandar solo").
Si algo falla (por ejemplo, sin internet), se vuelve a intentar 10 minutos después.
"""
from datetime import datetime, timedelta

from . import mercadopago, reclamos, resumen

HORA_RECLAMOS = 9


def una_vuelta(ahora=None):
    ahora = ahora or datetime.now()
    if mercadopago.toca_revisar(ahora):
        mercadopago.revisar(ahora)
    if ahora.hour >= HORA_RECLAMOS:
        reclamos.automatico(ahora.date())
        resumen.contador_automatico(ahora.date())


def trabajar(app, parar):
    proximo_intento = datetime.min
    while not parar.wait(60):
        if datetime.now() < proximo_intento:
            continue
        with app.app_context():
            try:
                una_vuelta()
            except Exception:
                proximo_intento = datetime.now() + timedelta(minutes=10)
