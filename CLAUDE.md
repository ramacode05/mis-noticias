# Sistema de facturación y cuentas corrientes

## Contexto del negocio

- Empresa argentina **Responsable Inscripta**.
- Emite **Factura A** a clientes Responsables Inscriptos y **Factura B** a Consumidor Final, Monotributo y Exento.
  La letra se decide automáticamente por la **condición frente al IVA** del cliente.
- **IVA 21% siempre.** Solo **pesos** (sin moneda extranjera).
- Volumen: 25 a 40 facturas por mes.
- El detalle de cada factura es **texto libre**, más algunos **conceptos fijos** guardados como plantillas.
- Los cobros son **siempre por el total** de la factura (no hay pagos parciales).
- Lo usan **2 personas** con Windows, desde el navegador (app web local), en **dos PCs (casa y
  departamento)** que comparten la carpeta del sistema por **Google Drive** (nunca a la vez).

## Usuario

- **No sabe programar.** Explicar todo en castellano simple.
- **Pedir confirmación antes de instalar cualquier cosa.**
- Al terminar cada parte, explicar **cómo probarla** paso a paso.
- Todo el texto visible en la app y los mensajes van en castellano (Argentina).
- Antes de cada tarea que tarde (comandos largos, pruebas, videos, cambios grandes), **avisar un tiempo
  estimado** ("esto tarda unos 2 minutos"): la app solo muestra el tiempo que ya pasó.

## Tecnología

- Python 3 + Flask + SQLite (módulo `sqlite3` de Python, sin ORM).
- App web local: corre en la PC y se abre en `http://127.0.0.1:5000`.
- **Google Drive**: la carpeta del sistema (programa + `instance/` con la base) está en Drive y la
  usan dos PCs. El entorno de Python NO va en Drive: `instalar.bat` lo crea en cada PC en
  `%LOCALAPPDATA%\FacturacionLouletano\venv`. `candado.py` impide abrirlo en las dos PCs a la vez
  (archivo `instance/en_uso.json` con latido cada minuto); el botón "Cerrar sistema" lo libera.
  Al abrir se guarda una copia de la base en `%LOCALAPPDATA%\FacturacionLouletano\copias` (30).
  No usar modo WAL de SQLite (sus archivos extra no se sincronizan bien con Drive).
  Alternativa evaluada: servidor pago en internet (uso simultáneo y desde el celular); se
  descartó por ahora. Los datos se pueden mudar después sin perder nada.
- Git para versionar.
- Dependencias mínimas: agregar una librería solo si hace falta y con el OK del usuario.
  Hoy: Flask, ReportLab (PDF y QR) y cryptography (certificado y firma para ARCA), fijadas en
  requirements.txt. `iniciar.bat` instala solo lo
  que falte al arrancar, así una versión nueva con otra librería no obliga a correr instalar.bat.

## Estructura del proyecto

```
facturacion/            Código de la aplicación
  __init__.py           Crea la app Flask
  db.py                 Conexión y creación de la base de datos
  esquema.sql           Tablas de la base
  validaciones.py       Validaciones (CUIT, DNI, etc.)
  inicio.py             Inicio (tablero: números del mes, "Para hacer", ventas 6 meses, últimas facturas)
                        y menú lateral por zonas (ZONAS: Ventas, Cobranzas, Administración, Configuración)
  clientes.py           Pantallas de clientes
  conceptos.py          Pantallas de conceptos fijos (plantillas de detalle)
  facturas.py           Facturas A/B: alta en 4 pasos como ARCA, lista, ver, eliminar (solo de prueba);
                        notas de crédito por el total desde la factura
  importes.py           Lectura de números en formato argentino, cálculos y formato $
  emisor.py             Datos de la empresa que emite (razón social, CUIT, IIBB, inicio de actividades)
  pdf.py                PDF de la factura con el diseño de ARCA (ReportLab) y QR de ARCA
  cobros.py             Cobros (por el total de una o varias facturas del cliente)
  pagos.py              Pagos recibidos (Mercado Pago y extracto del banco): propone a qué facturas
                        corresponde cada pago y lo convierte en cobro con un clic
  mercadopago.py        API de Mercado Pago (solo lectura de pagos) con urllib; revisión automática
  reclamos.py           Reclamos de deuda por mail (lista para aprobar o "mandar solos" una vez por día)
  fondo.py              Tareas de fondo mientras está abierto (Mercado Pago cada 30 min, reclamos,
                        resumen al contador)
  extracto.py           Lee el extracto bancario (.xlsx, CSV, tabla HTML o .zip) y saca los créditos
  recibidos.py          Lee "Mis Comprobantes → Recibidos" de ARCA (Excel/CSV/zip) para el cierre
  cuentas.py            Cuentas corrientes: saldos de todos los clientes y movimientos de cada uno
  cierre.py             Cierre de mes: ingresos (facturas + efectivo) contra gastos (proveedores +
                        categorías), Humberto 21% y beneficio; planilla anual y Excel
  resumen.py            Resumen mensual (ventas, cobros, detalle) y descarga en Excel y envío al contador
  excel.py              Arma archivos .xlsx con la biblioteca estándar de Python (zip + XML)
  arca.py               Cliente de ARCA: clave/CSR/certificado, WSAA (ticket, se reusa 12 h) y WSFEv1
                        (último autorizado, FECAESolicitar, FECompConsultar), padrón (constancia de
                        inscripción), SOAP con urllib
  arca_web.py           Pantalla "ARCA" (pasos del certificado, punto de venta, probar, activar) y
                        emisión con CAE (con recuperación si se corta la comunicación)
  mail.py               Envío de facturas por Gmail (SMTP + contraseña de aplicación) y pantalla "Mail"
  candado.py            Aviso de "sistema en uso" entre las dos PCs (Google Drive)
  copias.py             Copias de seguridad: automática al abrir, pantalla "Copias" y descarga manual
  templates/            Páginas HTML
  static/               Estilos (CSS) y factura.js (buscador de clientes y cálculo en vivo)
instance/               Base de datos real (NO se sube a Git)
tests/                  Pruebas automáticas
iniciar.py              Arranca el sistema
instalar.bat            Instalación en Windows (una vez por PC; el entorno queda fuera de Drive)
iniciar.bat             Abre el sistema en Windows
```

## Cómo factura la empresa (para ARCA)

- Hoy factura en la web de ARCA "Comprobantes en Línea" (RCEL), puntos de venta 00002 y 00003.
- La pantalla "Nueva factura" imita los pasos de RCEL (el usuario lo pidió así):
  1. Datos de emisión: punto de venta (lista PUNTOS_VENTA en facturas.py, propone el último
     usado), fecha, conceptos a incluir, período facturado (desde/hasta/vto. pago).
     Sin moneda extranjera, actividades asociadas ni referencia comercial (no se usan).
  2. Datos del receptor: buscador de cliente por nombre o CUIT (mejora sobre RCEL), alta rápida
     de cliente, condición de venta fija y remito asociado opcional (punto de venta del remito
     editable, 00001 por defecto).
  No hay pantalla de Configuración: el usuario prefirió elegir todo en la factura, como en ARCA.
  3. Datos de la operación: solo descripción, cantidad y precio unitario (sin código, unidad de
     medida, bonificación ni tributos: no se usan). Al escribir en la descripción se sugieren los
     conceptos fijos que contienen esas palabras ("tras izq"), sin importar mayúsculas ni tildes.
  4. Resumen con "Modificar" por sección y "Confirmar Datos".
  Los datos de los pasos viajan en campos ocultos; se guarda recién al confirmar (con token
  para no duplicar si se toca dos veces).
- Concepto habitual: **Productos y Servicios** (código 3): pide período del servicio y vencimiento del pago.
- Renglones con **cantidad y precio unitario sin IVA**.
- Condición de venta: **siempre Cuenta Corriente** (no se elige).
- **Remito R** asociado: opcional, uno por factura, punto de venta 00001 por defecto.
  Avisa si el remito ya está en otra factura. En WSFEv1 irá como comprobante asociado (tipo 91).
- Factura B: casi nunca; el usuario la hace directo en ARCA y pidió no dedicarle tiempo. El sistema
  la soporta igual (precio sin IVA; el PDF de B muestra precios con IVA y el recuadro Ley 27.743).
- La patente va como texto en el primer renglón: "Int. AB123CD" (renglón con precio 0 permitido).
- Códigos ARCA: Factura A = 1, Factura B = 6 (NC A = 3, NC B = 8).
- Fecha de emisión: ±5 días (productos) o ±10 días (servicios) de hoy, y no anterior a la última del mismo tipo.
- La factura copia los datos del cliente al emitirse (editar el cliente no cambia facturas viejas).
- "Repetir esta factura" (en la factura, no en NC): abre "Nueva factura" en el paso 2 con el mismo
  cliente, concepto, observaciones y renglones; fechas de hoy y remito vacío (`?repetir=<id>`).

## Envío por mail (pedido del usuario)

- Al autorizarse una factura **real** (ARCA producción) se manda sola al email del cliente (puede tener
  varios, separados por coma). Asunto "Factura A 00004-00000012", texto exacto
  "Buenos días, adjunto factura", adjunto el PDF ORIGINAL. Las de prueba/homologación y las notas de
  crédito NO se mandan solas. Botón "Enviar/Reenviar por mail" en la factura real.
- Desde Gmail con contraseña de aplicación (smtp.gmail.com:465). Config en `configuracion`:
  mail_usuario, mail_clave, mail_automatico. Si falla el mail, la factura igual queda emitida y se
  anota el motivo (columnas mail_enviado, mail_para, mail_error).

## Cierre de mes (pedido del usuario, como sus planillas)

- Menú "Cierre de mes". Cada mes arranca vacío. Tarjetas: Ingresos (verde) = facturas del mes con IVA
  (menos NC) + efectivo no facturado (un solo importe por mes, cargado a fin de mes; se guarda como
  una fila en `ingresos_efectivo` con fecha AAAA-MM-01); Gastos (rojo) = facturas de
  proveedores (tabla `compras`, solo el total, con "pagada"; sin aviso de
  vencimiento: el usuario no lo quiere) + gastos por categoría
  (`categorias_gasto`, editables, y `gastos_mes`); Resultado = ingresos - gastos;
  **Humberto = siempre 21% del resultado**; Beneficio = resultado - Humberto.
- "Traerlas de ARCA": se sube el archivo de "Mis Comprobantes → Recibidos" y cada comprobante va a
  "Facturas de proveedores" (`compras`, con `cuit`), se SUMA a una categoría del mes (ej. Edesur → Luz,
  para no contar dos veces) o "No cargar". La elección se recuerda por CUIT (`proveedores_arca`) y
  `comprobantes_importados` evita cargarlos dos veces. NC restan; moneda extranjera × tipo de cambio.
  Si se borra a mano una compra importada, no vuelve a aparecer al reimportar.
- "Copiar del mes anterior" (gastos por categoría): copia solo en las categorías vacías del mes y
  NO copia las que se cargan desde ARCA (destino cat:<id> en `proveedores_arca`), para no duplicar.
- "Ver el año": planilla con los
  12 meses (categorías, totales, resultado, Humberto, beneficio) y descarga en Excel.

## Cobros automáticos (pedido del usuario: "tener baja participación en la administración")

- Menú Cobros → "Pagos recibidos" (`/pagos/`). El menú muestra un contador rojo con los pendientes.
- Mercado Pago: el usuario carga el Access Token de producción (APP_USR-..., guardado en
  `configuracion`: mp_token, mp_usuario, mp_cuenta, mp_ultima_revision). Se revisa solo cada 30 min
  mientras el sistema está abierto (hilo en iniciar.py) y al entrar a la pantalla. Primera vez: 30
  días; después desde la última revisión menos 3 días. Ignora pagos no aprobados y los que hizo la
  propia cuenta.
- Banco (Santander; los mails de aviso no llegan siempre, por eso no se usan): el usuario sube el
  extracto. El .xls viejo no se lee (se pide guardarlo como .xlsx). Huella por renglón para no
  repetir si se sube dos veces. **Falta ver un extracto real de Santander** para ajustar columnas.
- Tabla `pagos_recibidos` (pendiente/cobrado/ignorado). Propuesta: CUIT (o DNI) del cliente →
  nombre del cliente en el detalle → solo importe (única factura/cliente con ese importe). Facturas:
  una justa, todas las del cliente, o combinación de 2 a 4. "Confirmar todos" solo confirma los que
  suman justo y NO coinciden solo por importe. Si el importe difiere (ej. retenciones), se puede
  confirmar igual y queda anotada la diferencia en observaciones. Borrar el cobro devuelve el pago
  a pendiente. Medio de cobro nuevo: "Mercado Pago".

## Reclamos de deuda (pedido del usuario)

- Cuentas corrientes → "Reclamos de deuda por mail" (`/reclamos/`); contador rojo en el menú cuando
  hay clientes para reclamar a mano. Solo facturas REALES (prueba = 0) impagas con más de
  `reclamo_dias` (30) días desde la fecha. Un mail por cliente con las facturas en PDF (máx. 10) y el
  texto editable ({facturas} {total} {cliente} {empresa}). No se repite al mismo cliente antes de
  `reclamo_cada` (15) días (los envíos fallidos no cuentan). "Mandar solos" (`reclamo_automatico`):
  una vez por día desde las 9 (`fondo.py`). Historial en la tabla `reclamos`.

## Resumen al contador (pedido del usuario)

- En "Resumen mensual", sección "Mandar al contador": manda por Gmail el mismo Excel del resumen
  (ventas, NC y cobros; NO el cierre de mes). Config: contador_mail, contador_automatico,
  contador_dia (5); se anota `contador_enviado_<AAAA-MM>`. "Mandarlo solo": desde ese día manda el mes
  anterior una sola vez, solo si tiene facturas reales (prueba = 0); lo hace `fondo.py` desde las 9.

## Padrón de ARCA (búsqueda de clientes por CUIT)

- Botón "Buscar en ARCA" junto al número en "Nuevo/Editar cliente" y en el alta rápida del paso 2
  (`static/padron.js` → `/clientes/padron?cuit=` JSON). Se ve solo si hay certificado de ARCA.
- Servicio `ws_sr_constancia_inscripcion` (getPersona_v2, personaServiceA5), con su propio ticket
  (`ticket_ws_sr_constancia_inscripcion.json`). Usa producción si tiene certificado, si no homologación
  (avisa que los datos pueden no ser reales). Condición: impuesto 30 → RI; monotributo → MT; 32 → EX;
  si no, CF. Hay que autorizar el certificado a ese servicio (paso 5 de la pantalla ARCA, con botón
  "Probar el padrón" que busca a la propia empresa). Probado solo con ARCA simulado (tests/test_padron.py).

## Aspecto (pedido del usuario: "toque profesional", quizás venderlo en el futuro)

- Menú lateral por zonas con la marca de la empresa (iniciales + nombre de `EMISOR`, sin "SH"),
  barra superior con "Zona › Página" y botón "+ Nueva factura", y abajo el modo (ARCA conectado /
  homologación / modo prueba) y "Cerrar sistema". En pantallas angostas el menú pasa arriba.
- Movimiento (pedido del usuario, "como páginas novedosas", con sentido): entrada escalonada del contenido,
  transición entre páginas (`@view-transition`), números que cuentan y barras que crecen en Inicio
  (`static/animaciones.js`), tarjetas que se levantan al pasar el mouse, contadores rojos que laten,
  tilde que se dibuja en los avisos OK, íconos SVG propios (`templates/_iconos.html`) y favicon con las
  iniciales. Todo se apaga con "reducir movimiento" de Windows y al imprimir. Sin librerías.
- Diseño unificado (bloque "PULIDO GENERAL" al final de estilo.css, con variables de color en :root): listados
  en tarjetas con encabezados en mayúsculas chicas, botones/campos redondeados con foco azul, avisos con ícono
  (clases ok, error, atencion, aviso-info; el flash "aviso" se muestra como "atencion"), etiquetas de estado
  iguales en todo el sistema (etiqueta-prueba, -cobrada, -anulada, -pendiente "A COBRAR", -nc), pantallas vacías
  con ícono. La lista de facturas tiene columna Estado (y Remito solo si alguna lo tiene); la ficha de la factura
  parece un comprobante (cliente, total y estado arriba, datos con rótulos); los pasos de ARCA son una línea de
  tiempo que se pone verde al completar cada paso.
- Para venderlo faltaría: datos de la empresa editables (hoy en emisor.py), usuarios con clave,
  sacar lo propio de esta empresa (Humberto 21%, categorías) a configuración.

## Mejoras propuestas para más adelante

- Producción: crear en ARCA el punto de venta "RECE para aplicativo y web services" (00002/00003
  son de la web y no sirven) y cargarlo en la pantalla ARCA.
- Notas de crédito parciales (por una parte de la factura): hoy solo por el total.
- Retenciones en los cobros (IIBB, Ganancias, IVA, SUSS): las empresas grandes suelen retener al
  pagar y el importe recibido es menor al total. Preguntar al usuario si le pasa.
- Facturas de Crédito Electrónicas MiPyMEs (FCE): ARCA las exige a ciertos clientes grandes
  por encima de un monto; revisar si algún cliente lo requiere.

## Convenciones

- Montos: guardar como **enteros en centavos** para evitar errores de redondeo.
- Los precios se cargan **sin IVA** (como en la web de ARCA); el sistema calcula IVA 21% y total.
- Cambios en la base: solo agregar tablas/columnas que se creen solas al arrancar, sin borrar
  datos existentes (la base del usuario en `instance/` ya tiene información real).
- Fechas: guardar como texto ISO `AAAA-MM-DD`.
- CUIT: guardar solo dígitos (11), mostrar como `XX-XXXXXXXX-X`. Validar dígito verificador.
- Facturas emitidas no se borran: se anulan con nota de crédito.
- Pruebas con `unittest` (viene con Python): `python -m unittest discover tests`.

## Plan por etapas

1. **Base y clientes** ✅
   Proyecto, base de datos, pantalla de clientes: alta, edición, búsqueda.
   Condición frente al IVA y CUIT/DNI validados. Muestra qué letra de factura le corresponde.
2. **Plantillas de conceptos** ✅
   ABM de conceptos fijos: solo el texto (el precio cambia en cada factura).
   Ej.: "Desarme y Reparación en Elásticos Delanteros Derecho". Búsqueda por palabras.
3. **Facturas (de prueba, sin ARCA)** ✅
   Alta de factura A/B: cliente, fecha, renglones (cantidad × precio unitario sin IVA) de texto
   libre o desde concepto fijo, neto + IVA 21% + total. Numeración por punto de venta y tipo.
   Marcadas como "PRUEBA" (`prueba = 1`); solo esas se pueden eliminar.
4. **PDF de la factura** ✅
   Copia del diseño del PDF de RCEL: ORIGINAL, DUPLICADO y TRIPLICADO (o solo original con
   ?copias=1), paginado si hay muchos renglones. Nombre de archivo como ARCA
   (CUIT_TIPO_PTOVTA_NUMERO.pdf). Las de prueba llevan marca de agua "PRUEBA - SIN VALIDEZ FISCAL"
   y un recuadro en lugar del QR; el QR (RG 4892) se dibuja solo cuando hay CAE (etapa 10).
   Posiciones y tamaños medidos sobre un PDF real de RCEL (se superpusieron para comparar).
   Importes como ARCA (150000,00, sin puntos de miles); condiciones frente al IVA con los
   textos de ARCA; domicilio y localidad separados por " - ". NO lleva el logo de ARCA ni su leyenda
   "Esta Agencia no se responsabiliza...": eso lo agrega ARCA solo a los PDF que genera su web.
5. **Notas de crédito** ✅
   Desde la factura, botón "Hacer nota de crédito (anular)": NC A/B (códigos 3/8) por el total,
   copia renglones y datos del cliente, `asociado_id` = factura anulada, numeración propia por punto
   de venta. Fecha >= factura, vto. de pago = fecha de la NC. Una sola NC por factura. La lista
   resta las NC y marca la factura como ANULADA. PDF con "NOTA DE CREDITO", COD. 03/08 y
   "Comprobante Asociado". En WSFEv1 la factura irá en CbtesAsoc.
6. **Cobros** ✅
   Menú "Cobros" o botón "Registrar cobro" en la factura. Siempre por el total de cada factura; un
   cobro puede pagar varias facturas del mismo cliente (tablas `cobros` y `cobro_facturas`). Fecha,
   medio (Transferencia, Efectivo, Cheque, E-cheq, Depósito, Otro), referencia y observaciones.
   La factura queda COBRADA. Un cobro se puede eliminar (no es fiscal) y la factura vuelve a
   pendiente. Una factura cobrada no se puede anular ni borrar sin eliminar antes el cobro.
7. **Cuenta corriente por cliente** ✅
   Menú "Cuentas corrientes": saldo de cada cliente (facturado, NC, cobrado, saldo, facturas
   pendientes y desde cuándo debe; en rojo más de 30 días) y total a cobrar. Cuenta de cada
   cliente: facturas pendientes con días, y movimientos (factura = debe; NC y cobro = haber) con
   saldo acumulado. Botón Imprimir (estilos de impresión sin menú).
8. **Resumen mensual y Excel** ✅
   Menú "Resumen mensual": ventas por tipo de comprobante (cantidad, neto, IVA, total; NC en
   negativo), cobros del mes y detalle de comprobantes (tipo libro IVA Ventas). "Bajar en Excel"
   arma un .xlsx con 3 hojas (Resumen, Comprobantes, Cobros) con `excel.py`, sin librerías extra.
9. **Backup automático** ✅
   Copia local en cada PC al abrir (conserva 30, fuera de Drive) + Google Drive. Menú "Copias":
   lista de copias de esta PC y botón "Bajar una copia ahora" (copia consistente con la API de
   backup de SQLite). Restaurar: a mano y guiado (no hay botón, a propósito).
10. **Conexión con ARCA (homologación y luego producción)** — código hecho, falta probar con ARCA real
    Pantalla "ARCA": por ambiente (homologación / producción) genera clave + CSR (CN=facturacion,
    serialNumber "CUIT 30707871918"), recibe el .crt (valida que sea de la clave), punto de venta de
    web services, "Probar conexión" (FEDummy, WSAA, último autorizado) y activar (producción pide
    confirmación). Archivos en instance/arca/<ambiente>/ (Drive, no Git). Config en `configuracion`:
    arca_ambiente, arca_pv_homologacion, arca_pv_produccion.
    Con ARCA activo: el paso 1 ofrece solo el PV de web services; al confirmar, número = último
    autorizado de ARCA + 1 y se pide CAE (FECAESolicitar con CondicionIVAReceptorId RG 5616, IVA 21%
    Id 5, fechas de servicio). Si ARCA rechaza no se guarda nada y se muestra el motivo. Si se corta
    la comunicación, se consulta si quedó autorizado (FECompConsultar) para no perder el CAE.
    NC: misma vía, con CbtesAsoc = factura. Columna `arca` en facturas (NULL/homologacion/produccion);
    numeración única por (pv, tipo, prueba, arca). Homologación: prueba=1 (marca de agua + QR).
    El remito NO se envía a ARCA como comprobante asociado (solo se imprime).
    Probado con un ARCA simulado (tests/test_arca.py); el entorno de desarrollo no llega a los
    servidores de ARCA: la prueba real se hace desde la PC del usuario.
