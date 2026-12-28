"""Métodos whitelisted del tablero CRM Retail (asesores de Abito GT y Abito PA).

Todo el cálculo se hace en el servidor; la página solo pinta lo que devuelven estos
métodos y llama a las acciones (especificación Retail, §4):

- Llamar / Mensaje / Ver: panel «Registrar seguimiento» de la cotización.
- Contacté al cliente: Opportunity Activity con próximo contacto en 3 días.
- Ganada: orden de venta desde la cotización (formulario de ERPNext) o vinculada.
- Dar por perdida: motivo de Lost Reason obligatorio (no «Especificar motivo»).
- Renovar o perder las vencidas; enviar o eliminar los borradores.
- Crear (o vincular) la oportunidad de una visita que pidió cotización.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, getdate, nowdate

from crm_dashboard_v3.crm_tableros.common import acciones, actividad, alcance, consolidado, consultas, contexto, etapas, historico, venta_pos
from crm_dashboard_v3.crm_tableros.common.etapas import CAMPO_ETAPA, etapa_efectiva
from crm_dashboard_v3.crm_tableros.common.formato import nombres_de_usuarios
from crm_dashboard_v3.crm_tableros.common.tableros import tablero_de_oportunidad
from crm_dashboard_v3.crm_tableros.retail import dia
from crm_dashboard_v3.crm_tableros.retail.config import (
	CODIGO_PAIS_POR_EMPRESA,
	DIAS_CANDIDATAS_VISITA,
	DIGITOS_TELEFONO_LOCAL,
	DIAS_PROXIMO_CONTACTO,
	RETAIL,
	TABLERO,
)

HISTORIAL = 30
# Órdenes de venta del cliente que se ofrecen para vincular al ganar.
MESES_ORDENES_PARA_VINCULAR = 6
CAMPO_VISITA = "custom_visit_log"


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_tablero(mes: str | None = None, asesor: str | None = None, establecimiento: str | None = None):
	a = alcance.obtener(TABLERO, mes, asesor, establecimiento)
	if a.sin_datos:
		return a.base
	campo_tipo = frappe.get_meta("Opportunity").get_field("tipo_de_oportunidad")
	return {
		**a.base,
		**dia.construir(a.tablero, a.ctx, a.seleccion, a.vista_tienda, a.ocultos),
		# Opciones de los paneles: motivos de pérdida válidos y tipos de oportunidad.
		"motivos": acciones.motivos_de_perdida_cotizacion(TABLERO.etapas),
		"tipos_oportunidad": [o for o in (campo_tipo.options or "").split("\n") if o] if campo_tipo else [],
	}


@frappe.whitelist()
def get_consolidado(mes: str | None = None, asesor: str | None = None, establecimiento: str | None = None):
	a = alcance.obtener(TABLERO, mes, asesor, establecimiento)
	if a.sin_datos:
		return a.base
	return {**a.base, **consolidado.construir(a.tablero, a.ctx, a.seleccion, a.vista_tienda, a.ocultos)}


@frappe.whitelist()
def get_actividad(mes: str | None = None, asesor: str | None = None, establecimiento: str | None = None):
	"""Pestaña «Actividad»: visitas, prospecciones, test drives, leads y actividades del mes.

	Solo los asesores visibles: los jefes con ventas propias que el jefe que mira no ve
	(``Alcance.ocultos``) tampoco entran en «Toda la tienda»."""
	a = alcance.obtener(TABLERO, mes, asesor, establecimiento)
	if a.sin_datos:
		return a.base
	return {**a.base, **actividad.construir(a.tablero, a.ctx, a.seleccion, a.vista_tienda)}


@frappe.whitelist()
def get_historico(mes: str | None = None, asesor: str | None = None, establecimiento: str | None = None):
	a = alcance.obtener(TABLERO, mes, asesor, establecimiento)
	if a.sin_datos:
		return a.base
	return {**a.base, **historico.construir(a.tablero, a.ctx, a.seleccion, a.ocultos, vista_tienda=a.vista_tienda)}


@frappe.whitelist()
def get_ciclo(
	tipo: str, mes: str | None = None, asesor: str | None = None, establecimiento: str | None = None
):
	"""Lista de «Cerrar el ciclo» (vencidas, borradores o más de 14 días sin contacto)."""
	a = alcance.obtener(TABLERO, mes, asesor, establecimiento)
	if a.sin_datos:
		return []
	return dia.detalle_ciclo(a.tablero, a.ctx, a.seleccion, tipo)


def _es_de_mis_usuarios(*usuarios: str | None) -> bool:
	"""Alguno de los usuarios es el del asesor o el «User» de uno de sus Sales Person."""
	ctx = contexto.obtener(TABLERO)
	mios = {ctx.usuario, *ctx.usuarios_extra}
	return any(u in mios for u in usuarios if u)


def _verificar(doc, permiso: str, *otros_usuarios: str | None):
	"""Permiso del ERP; para leer basta con que el documento sea de los usuarios del asesor
	(lo creó el usuario de su Sales Person). Escribir sigue dependiendo solo del ERP."""
	try:
		doc.check_permission(permiso)
	except frappe.PermissionError:
		if permiso != "read" or not _es_de_mis_usuarios(doc.owner, *otros_usuarios):
			raise
		if frappe.message_log:
			frappe.message_log.pop()


def _cotizacion(nombre: str, permiso: str = "read"):
	"""Cotización del tablero: de una oportunidad Retail de Abito o, si no tiene, de modelo Retail."""
	contexto.exigir_acceso(TABLERO)
	q = frappe.get_doc("Quotation", nombre)
	_verificar(q, permiso)
	if q.get("opportunity"):
		op = frappe.db.get_value(
			"Opportunity", q.opportunity, ["sales_model", "establecimiento_lista"], as_dict=True
		)
		if not op or tablero_de_oportunidad(op) != TABLERO:
			frappe.throw(_("La cotización {0} no pertenece a {1}.").format(nombre, TABLERO.titulo))
	elif q.get("sales_model") not in TABLERO.sales_models:
		frappe.throw(_("La cotización {0} no pertenece a {1}.").format(nombre, TABLERO.titulo))
	return q


@frappe.whitelist()
def get_cotizacion(nombre: str):
	"""Datos del panel «Registrar seguimiento»: cotización, oportunidad, historial y opciones."""
	q = _cotizacion(nombre)
	hoy = getdate(nowdate())
	op = frappe.get_doc("Opportunity", q.opportunity) if q.get("opportunity") else None
	historial, etapa = [], None
	ultima = None
	if op:
		# La oportunidad de una cotización que el asesor puede ver también se puede leer.
		_verificar(op, "read", q.owner, op.get("asesor_comercial_user_id"))
		etapa = etapa_efectiva(op, TABLERO.etapas)
		# get_all: la oportunidad ya se verificó arriba; su historial va con ella.
		historial = frappe.get_all(
			"Opportunity Activity",
			filters={"opportunity": op.name},
			fields=["created_on", "activity_type", "comment", "next_contact_date", "owner"],
			order_by="created_on desc",
			page_length=HISTORIAL,
		)
		ultima = historial[0] if historial else None
	autores = nombres_de_usuarios([h.owner for h in historial] + [q.owner])
	cerrada = bool(op and etapa and etapa.status and op.status == etapa.status)
	meta_act = frappe.get_meta("Opportunity Activity")
	campo_tipo = meta_act.get_field("activity_type")
	return {
		"name": q.name,
		"cliente": q.customer_name or q.party_name,
		"contacto": _contacto(q),
		**_visita_pendiente(q, hoy),
		"monto": flt(q.base_grand_total),
		"status": q.status,
		"docstatus": q.docstatus,
		"valid_till": str(q.valid_till) if q.valid_till else None,
		"vigente": bool(q.valid_till and getdate(q.valid_till) >= hoy),
		"dias": dia.dias_sin_contacto(q, ultima, hoy),
		"asesor": autores.get(q.owner, ""),
		"oportunidad": op.name if op else None,
		"etapa": etapa.titulo if etapa else None,
		"cerrada": cerrada,
		"historial": [
			{
				"fecha": str(h.created_on),
				"tipo": h.activity_type,
				"comentario": h.comment,
				"proximo": str(h.next_contact_date) if h.next_contact_date else None,
				"autor": autores.get(h.owner, ""),
			}
			for h in historial
		],
		"proximo_contacto_sugerido": str(add_days(hoy, DIAS_PROXIMO_CONTACTO)),
		"ordenes_del_cliente": _ordenes_del_cliente(q, op) if op and not cerrada else [],
		"opciones": {
			"tipos_actividad": [o for o in (campo_tipo.options or "").split("\n") if o] if campo_tipo else [],
			"motivos": acciones.motivos_de_perdida_cotizacion(TABLERO.etapas),
		},
	}


CONSUMIDOR_FINAL = ("CF", "C/F", "C.F.", "CONSUMIDOR FINAL")


def _contacto(q) -> dict:
	"""Contacto de la cotización (nombre, teléfono, correo) para llamar o escribir desde el panel.

	Sale de la propia cotización, que ya se verificó: solo el asesor que la puede ver lo recibe.
	"""
	telefono = (q.get("contact_mobile") or q.get("contact_phone") or "").strip()
	cliente = (q.customer_name or q.party_name or "").strip()
	# WhatsApp: solo dígitos y con código de país (un número local recibe el de la empresa).
	whatsapp = "".join(c for c in telefono if c.isdigit())
	if whatsapp and len(whatsapp) <= DIGITOS_TELEFONO_LOCAL:
		whatsapp = CODIGO_PAIS_POR_EMPRESA.get(q.get("company"), "") + whatsapp
	return {
		# Algunos contactos traen un guion al inicio («-Maria …»).
		"nombre": (q.get("contact_display") or q.get("contact_person") or "").strip().lstrip("-").strip(),
		"telefono": telefono,
		"whatsapp": whatsapp,
		"correo": (q.get("contact_email") or "").strip(),
		"consumidor_final": cliente.upper() in CONSUMIDOR_FINAL,
	}


def _visita_pendiente(q, hoy) -> dict:
	"""Cotización sin oportunidad: la visita desde la que se crea la oportunidad (especificación
	Retail: visita y oportunidad quedan ligadas) y la ventana de fechas en que se buscó."""
	if q.get("opportunity") or not q.transaction_date:
		return {"visita": None, "ventana_visita": None}
	v = dia.visita_de_cotizacion(q)
	fila = None
	if v:
		candidatas = dia.candidatas_de_visitas([v], TABLERO).get(v.name, [])
		fila = dia.fila_visita(v, candidatas, nombres_de_usuarios([v.asesor]), hoy)
	return {
		"visita": fila,
		"ventana_visita": [str(add_days(q.transaction_date, -DIAS_CANDIDATAS_VISITA)), str(q.transaction_date)],
	}


def _ordenes_del_cliente(q, op) -> list[dict]:
	"""Órdenes de venta enviadas del cliente en los últimos meses, con la oportunidad a la que ya pertenecen."""
	cliente = venta_pos.cliente_de(op)
	if not cliente:
		return []
	ordenes = frappe.get_list(
		"Sales Order",
		filters={
			"customer": cliente,
			"company": q.company,
			"docstatus": 1,
			"transaction_date": [">=", add_months(getdate(), -MESES_ORDENES_PARA_VINCULAR)],
		},
		fields=["name", "transaction_date", "base_grand_total", "status"],
		order_by="transaction_date desc",
		limit_page_length=0,
	)
	ligadas = consultas.oportunidades_de_ordenes([o.name for o in ordenes]) if ordenes else {}
	return [
		{
			"name": o.name,
			"fecha": str(o.transaction_date),
			"monto": flt(o.base_grand_total),
			"status": o.status,
			"ligada_a": ligadas.get(o.name) if ligadas.get(o.name) != op.name else None,
		}
		for o in ordenes
	]


# ---------------------------------------------------------------------------
# Acciones sobre una cotización de «Mi lista de hoy»
# ---------------------------------------------------------------------------


def _oportunidad_de(q, permiso: str = "write"):
	if not q.get("opportunity"):
		frappe.throw(
			_("La cotización {0} no tiene oportunidad. Liga la visita o crea la oportunidad primero.").format(q.name),
			title=_("Sin oportunidad"),
		)
	return acciones.oportunidad_del_tablero(q.opportunity, TABLERO, permiso)


@frappe.whitelist(methods=["POST"])
def registrar_seguimiento(
	cotizacion: str, activity_type: str, comment: str, next_contact_date: str | None = None
):
	"""«Contacté al cliente»: actividad en la oportunidad (próximo contacto en 3 días por defecto).

	Reinicia el contador de días. Si la oportunidad sigue en Cotizada y ya cumple los
	requisitos de Seguimiento, pasa a Seguimiento; si no, solo se registra la actividad.
	"""
	q = _cotizacion(cotizacion)
	op = _oportunidad_de(q, "read")
	proximo = next_contact_date or str(add_days(getdate(nowdate()), DIAS_PROXIMO_CONTACTO))
	actividad = acciones.registrar_actividad(op, activity_type, comment, proximo)
	etapa = _a_seguimiento(op.name)
	return {"actividad": actividad, "etapa": etapa}


def _a_seguimiento(oportunidad: str) -> str | None:
	cfg = TABLERO.etapas
	doc = frappe.get_doc("Opportunity", oportunidad)
	if not doc.has_permission("write"):
		return None
	actual = etapa_efectiva(doc, cfg)
	seguimiento = cfg.etapa("seg")
	if actual.clave != "cot" or etapas.faltantes(doc, seguimiento, cfg):
		return actual.titulo
	try:
		acciones.cambiar_etapa(doc, seguimiento, cfg)
	except frappe.ValidationError:
		# El contacto ya quedó registrado; el cambio de etapa es un extra que no debe fallar.
		if frappe.message_log:
			frappe.message_log.pop()
		return actual.titulo
	return seguimiento.titulo


@frappe.whitelist(methods=["POST"])
def orden_de_venta_para_cotizacion(source_name: str):
	"""Orden de venta sin guardar, mapeada desde la cotización, para abrirla en el formulario.

	Se llama con frappe.model.open_mapped_doc (args: delivery_date). Al enviarla, el hook
	de Sales Order deja la oportunidad Ganada (Converted).
	"""
	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	delivery_date = (frappe.flags.args or {}).get("delivery_date")
	if not delivery_date:
		frappe.throw(_("Falta la fecha de entrega."))
	if getdate(delivery_date) < getdate():
		frappe.throw(_("La fecha de entrega debe ser hoy o una fecha futura."))
	q = _cotizacion(source_name)
	if q.docstatus != 1 or q.status in ("Ordered", "Lost", "Cancelled"):
		frappe.throw(_("La cotización {0} no está abierta.").format(q.name))
	if getdate(q.valid_till) < getdate():
		frappe.throw(_("La cotización {0} está vencida: renuévala antes de crear la orden.").format(q.name))
	frappe.has_permission("Sales Order", "create", throw=True)
	orden = make_sales_order(q.name)
	orden.delivery_date = delivery_date
	for item in orden.items:
		item.delivery_date = delivery_date
	if orden.meta.has_field("sales_model_1") and not orden.get("sales_model_1"):
		orden.set("sales_model_1", RETAIL)
	# Las condiciones de pago vienen de la cotización con su fecha; ERPNext las recalcula.
	orden.payment_schedule = []
	return orden


@frappe.whitelist(methods=["POST"])
def vincular_orden_de_venta(cotizacion: str, sales_order: str):
	"""Ganada con una orden de venta existente del mismo cliente (no ligada a otra oportunidad)."""
	q = _cotizacion(cotizacion)
	op = _oportunidad_de(q)
	return acciones.ganar_con_orden_existente(op, sales_order, TABLERO)


@frappe.whitelist(methods=["POST"])
def perder_cotizacion(cotizacion: str, motivo: str, detalle: str | None = None):
	"""«Dar por perdida»: cotización Lost con su motivo y la oportunidad en Perdida."""
	_cotizacion(cotizacion, "write")
	return acciones.perder_cotizacion(cotizacion, TABLERO, motivo, detalle, sin_oportunidad=True)


@frappe.whitelist(methods=["POST"])
def renovar_cotizacion(cotizacion: str, valid_till: str | None = None):
	_cotizacion(cotizacion)
	return acciones.renovar_cotizacion(cotizacion, TABLERO, valid_till, sin_oportunidad=True)


@frappe.whitelist(methods=["POST"])
def enviar_borrador(cotizacion: str):
	q = _cotizacion(cotizacion, "submit")
	if q.docstatus != 0:
		frappe.throw(_("La cotización {0} no es un borrador.").format(cotizacion))
	q.submit()
	return {"name": q.name, "status": q.status}


@frappe.whitelist(methods=["POST"])
def eliminar_borrador(cotizacion: str):
	q = _cotizacion(cotizacion, "delete")
	if q.docstatus != 0:
		frappe.throw(_("Solo se eliminan borradores; {0} ya está enviada.").format(cotizacion))
	frappe.delete_doc("Quotation", q.name)
	return {"name": cotizacion}


# ---------------------------------------------------------------------------
# Visitas que pidieron cotización
# ---------------------------------------------------------------------------


def _visita(nombre: str):
	contexto.exigir_acceso(TABLERO)
	visita = frappe.get_doc("Visit Log", nombre)
	visita.check_permission("write")
	if visita.docstatus != 1:
		frappe.throw(_("La visita {0} no está enviada.").format(nombre))
	if visita.get("establecimiento") not in TABLERO.establecimientos:
		frappe.throw(_("La visita {0} no es de {1}.").format(nombre, TABLERO.titulo))
	if visita.get("from_opportunity"):
		frappe.throw(_("La visita {0} ya está ligada a {1}.").format(nombre, visita.from_opportunity))
	return visita


def _ligar(visita, oportunidad):
	"""Liga la visita y la oportunidad en los dos sentidos."""
	oportunidad.set(CAMPO_VISITA, visita.name)
	oportunidad.save()
	# from_opportunity se puede cambiar en una visita enviada (allow_on_submit).
	visita.from_opportunity = oportunidad.name
	visita.save()


@frappe.whitelist(methods=["POST"])
def crear_oportunidad_de_visita(
	visita: str,
	opportunity_from: str,
	party_name: str,
	opportunity_amount: float,
	tipo_de_oportunidad: str,
	requerimiento: str | None = None,
	expected_closing: str | None = None,
):
	"""Crea la oportunidad Retail de la visita: fuente y establecimiento copiados de la visita,
	``custom_visit_log`` = la visita y la visita con ``from_opportunity`` = la oportunidad."""
	v = _visita(visita)
	falta = []
	if opportunity_from not in ("Customer", "Lead") or not party_name:
		falta.append(_("cliente o lead"))
	if flt(opportunity_amount) <= 0:
		falta.append(_("monto estimado mayor que cero"))
	if not tipo_de_oportunidad:
		falta.append(_("tipo de oportunidad"))
	if falta:
		frappe.throw(_("Falta: {0}.").format(", ".join(falta)), title=_("Crear oportunidad"))
	frappe.has_permission("Opportunity", "create", throw=True)
	cierre = expected_closing or str(add_days(getdate(nowdate()), TABLERO.etapas.dias_cierre_por_defecto))
	op = frappe.get_doc(
		{
			"doctype": "Opportunity",
			"opportunity_from": opportunity_from,
			"party_name": party_name,
			"company": v.company,
			"sales_model": RETAIL,
			"source": v.source,
			"establecimiento_lista": v.establecimiento,
			"tipo_de_oportunidad": tipo_de_oportunidad,
			"opportunity_amount": flt(opportunity_amount),
			"presupuesto_declarado_por_el_cliente": flt(opportunity_amount),
			"expected_closing": cierre,
			"requerimiento": (requerimiento or v.get("comentario") or "").strip() or _("Visita {0}").format(v.name),
			"asesor_comercial_user_id": v.asesor,
			"asignar_asesor_comercial": "No",
			"dias_para_proximo_seguimiento": DIAS_PROXIMO_CONTACTO,
		}
	)
	op.insert()
	_ligar(v, op)
	return {"name": op.name, "visita": v.name}


@frappe.whitelist(methods=["POST"])
def vincular_oportunidad_a_visita(visita: str, oportunidad: str):
	"""Liga la visita a una oportunidad Retail existente que todavía no tiene visita."""
	v = _visita(visita)
	op = acciones.oportunidad_del_tablero(oportunidad, TABLERO, "write")
	if op.get(CAMPO_VISITA) and op.get(CAMPO_VISITA) != v.name:
		frappe.throw(_("La oportunidad {0} ya está ligada a la visita {1}.").format(op.name, op.get(CAMPO_VISITA)))
	_ligar(v, op)
	return {"name": op.name, "visita": v.name, "etapa": op.get(CAMPO_ETAPA)}
