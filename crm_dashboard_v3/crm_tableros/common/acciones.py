"""Acciones compartidas entre tableros: actividades, pérdidas y renovación de cotizaciones.

Todas respetan permisos: cargan el documento y llaman check_permission antes de
escribir; las inserciones y submits pasan por los permisos normales de Frappe.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, getdate, nowdate

from crm_dashboard_v3.crm_tableros.common.etapas import (
	CAMPO_ETAPA,
	CAMPO_FECHA_PROXIMO_PASO,
	CAMPO_ORDEN_DE_VENTA,
	CAMPO_PRESUPUESTO,
	CAMPO_PROXIMO_PASO,
	ConfigModelo,
	DatosRelacionados,
	Etapa,
	cruza_etapa_de_cotizacion,
	etapa_efectiva,
	etapa_para_retomar,
	faltantes,
	motivo_valido,
	tasa_de,
	texto_paso_de_actividad,
)
from crm_dashboard_v3.crm_tableros.common import consultas, contexto, flujo, venta_pos
from crm_dashboard_v3.crm_tableros.common.eventos import FLAG_TABLERO
from crm_dashboard_v3.crm_tableros.common.tableros import ConfigTablero, tablero_de_oportunidad


def motivos_de_perdida(cfg: ConfigModelo, doctype: str = "Lost Reason") -> list[str]:
	"""Motivos disponibles en el catálogo, sin los genéricos excluidos por configuración.

	Opportunity.lost_reason usa «Lost Reason»; Quotation usa «Quotation Lost Reason».
	"""
	# get_all: es un catálogo de configuración (solo nombres). Los asesores de Abito no tienen
	# permiso de lectura sobre «Quotation Lost Reason» y sin esto no podrían abrir su tablero.
	return [
		m
		for m in frappe.get_all(doctype, pluck="name", order_by="name asc", limit_page_length=0)
		if motivo_valido(m, cfg)
	]


def motivos_de_perdida_cotizacion(cfg: ConfigModelo) -> list[str]:
	"""Motivos que existen en ambos catálogos: al perder la cotización también puede perderse la oportunidad."""
	de_cotizacion = set(motivos_de_perdida(cfg, "Quotation Lost Reason"))
	return [m for m in motivos_de_perdida(cfg) if m in de_cotizacion]


def oportunidad_del_tablero(nombre: str, t: ConfigTablero, permiso: str = "read"):
	contexto.exigir_acceso(t)
	doc = frappe.get_doc("Opportunity", nombre)
	doc.check_permission(permiso)
	if tablero_de_oportunidad(doc) != t:
		frappe.throw(_("La oportunidad {0} no pertenece a {1}.").format(nombre, t.titulo))
	return doc


def registrar_actividad(oportunidad, activity_type: str, comment: str, next_contact_date: str):
	"""Crea una Opportunity Activity; su próximo contacto pasa a ser el próximo paso de la oportunidad."""
	falta = []
	if not activity_type:
		falta.append(_("tipo"))
	if not (comment or "").strip():
		falta.append(_("comentario"))
	if not next_contact_date:
		falta.append(_("próximo contacto"))
	if falta:
		frappe.throw(_("Falta: {0}.").format(", ".join(falta)), title=_("Opportunity Activity"))
	if getdate(next_contact_date) < getdate(nowdate()):
		frappe.throw(_("El próximo contacto debe ser hoy o una fecha futura."))
	actividad = frappe.get_doc(
		{
			"doctype": "Opportunity Activity",
			"opportunity": oportunidad.name,
			"company": oportunidad.company,
			"activity_type": activity_type,
			"comment": comment.strip(),
			"next_contact_date": next_contact_date,
		}
	)
	actividad.insert()
	if oportunidad.meta.has_field(CAMPO_FECHA_PROXIMO_PASO) and oportunidad.has_permission("write"):
		oportunidad.reload()
		oportunidad.set(CAMPO_PROXIMO_PASO, texto_paso_de_actividad(activity_type))
		oportunidad.set(CAMPO_FECHA_PROXIMO_PASO, next_contact_date)
		oportunidad.save()
	return actividad.name


def cambiar_etapa(doc, destino: Etapa, cfg: ConfigModelo):
	"""Cambia la etapa (embudo_state_v2) validando en el servidor los requisitos del destino.

	La probabilidad y el status los ajusta después el hook validate de Opportunity.
	"""
	actual = etapa_efectiva(doc, cfg)
	if actual.status == "Converted" and doc.status == "Converted" and destino.clave != actual.clave:
		frappe.throw(_("Una oportunidad ganada no puede cambiar de etapa."), title=_("Etapa"))
	rel = DatosRelacionados(doc.name)
	falta = faltantes(doc, destino, cfg, rel)
	# El workflow que controla embudo_state_v2 también debe permitir el cambio. Se evalúa
	# sobre doc tal como está (sin guardado=): si el llamador acaba de guardarlo (p. ej. el
	# vínculo de la venta POS), su get_doc_before_save() es la versión anterior a ese guardado.
	bloqueo = flujo.bloqueo(doc, destino.valor)
	if bloqueo:
		frappe.throw(bloqueo, title=_("Workflow"))
	if falta:
		frappe.throw(
			_("Para pasar a {0} falta: {1}.").format(destino.titulo, ", ".join(falta)),
			title=_("Faltan datos"),
		)
	if not actual.activa and not actual.status and destino.activa:
		# Al retomar no se salta ninguna etapa: todas las anteriores deben cumplirse.
		tope = etapa_para_retomar(doc, cfg, rel)
		if destino not in cfg.activas_hasta(tope.clave):
			frappe.throw(
				_("Para retomar en {0} faltan los requisitos de las etapas anteriores. Puede retomarse en {1}.").format(
					destino.titulo, tope.titulo
				),
				title=_("Faltan datos"),
			)
	if cruza_etapa_de_cotizacion(actual, destino, cfg) and rel.monto_cotizacion:
		# El monto de la cotización (en moneda de la empresa) reemplaza al estimado,
		# guardado en la moneda de la oportunidad.
		monto = rel.monto_cotizacion / tasa_de(doc)
		doc.opportunity_amount = monto
		doc.set(CAMPO_PRESUPUESTO, monto)
	doc.set(CAMPO_ETAPA, destino.valor)
	# El hook validate no debe ignorar este cambio: ya se validó aquí.
	doc.flags[FLAG_TABLERO] = True
	doc.save()
	return doc


def perder_oportunidad(doc, cfg: ConfigModelo, motivo: str, detalle: str | None = None):
	"""Lleva la oportunidad a la etapa de pérdida con un Lost Reason válido."""
	if not motivo_valido(motivo, cfg):
		frappe.throw(_("Elige un motivo de pérdida específico."), title=_("Motivo de pérdida"))
	doc.lost_reason = motivo
	if detalle:
		doc.order_lost_reason = detalle
	return cambiar_etapa(doc, cfg.por_status("Lost"), cfg)


def _cotizacion_del_tablero(nombre: str, t: ConfigTablero, sin_oportunidad: bool = False):
	"""Cotización enviada del tablero.

	``sin_oportunidad``: también acepta una cotización sin oportunidad (en Retail hay
	cotizaciones sueltas); entonces pertenece al tablero por su modelo de venta.
	"""
	contexto.exigir_acceso(t)
	cotizacion = frappe.get_doc("Quotation", nombre)
	cotizacion.check_permission("read")
	if cotizacion.docstatus != 1:
		frappe.throw(_("La cotización {0} no está enviada.").format(nombre))
	if not cotizacion.get("opportunity"):
		if sin_oportunidad and cotizacion.get("sales_model") in t.sales_models:
			return cotizacion
		frappe.throw(_("La cotización {0} no está ligada a una oportunidad.").format(nombre))
	op = frappe.db.get_value(
		"Opportunity", cotizacion.opportunity, ["sales_model", "establecimiento_lista"], as_dict=True
	)
	if not op or tablero_de_oportunidad(op) != t:
		frappe.throw(_("La cotización {0} no pertenece a {1}.").format(nombre, t.titulo))
	return cotizacion


def renovar_cotizacion(
	nombre: str, t: ConfigTablero, valid_till: str | None = None, sin_oportunidad: bool = False
) -> str:
	"""Copia enviada de la cotización con nueva vigencia (por defecto, la misma duración que tenía)."""
	original = _cotizacion_del_tablero(nombre, t, sin_oportunidad)
	frappe.has_permission("Quotation", "create", throw=True)
	hoy = getdate(nowdate())
	if not valid_till:
		duracion = max(1, date_diff(original.valid_till, original.transaction_date))
		valid_till = add_days(hoy, duracion)
	if getdate(valid_till) < hoy:
		frappe.throw(_("La nueva vigencia debe ser hoy o una fecha futura."))
	copia = frappe.copy_doc(original)
	copia.docstatus = 0
	copia.status = "Draft"
	copia.transaction_date = hoy
	copia.valid_till = valid_till
	# Las condiciones de pago copiadas vencen en la fecha de la original: ERPNext las
	# recalcula con la plantilla y la nueva fecha (si no, la orden de venta no se puede crear).
	copia.payment_schedule = []
	copia.insert()
	copia.submit()
	return copia.name


def perder_cotizacion(
	nombre: str, t: ConfigTablero, motivo: str, detalle: str | None = None, sin_oportunidad: bool = False
) -> str:
	"""Perder una cotización vencida = mismo flujo que «Dar por perdida» (especificación Retail).

	La cotización queda Lost con su motivo y la oportunidad en la etapa Perdida, aunque
	tenga otras cotizaciones: para seguir con otra cotización, el asesor renueva en lugar
	de perder.
	"""
	cfg = t.etapas
	if not motivo_valido(motivo, cfg):
		frappe.throw(_("Elige un motivo de pérdida específico."), title=_("Motivo de pérdida"))
	if not (frappe.db.exists("Quotation Lost Reason", motivo) and frappe.db.exists("Lost Reason", motivo)):
		frappe.throw(
			_("El motivo «{0}» debe existir como motivo de cotización y de oportunidad.").format(motivo),
			title=_("Motivo de pérdida"),
		)
	cotizacion = _cotizacion_del_tablero(nombre, t, sin_oportunidad)
	cotizacion.check_permission("write")
	if not cotizacion.get("opportunity"):
		# Cotización suelta (sin oportunidad): solo la cotización queda perdida.
		cotizacion.declare_enquiry_lost([{"lost_reason": motivo}], [], detalle)
		return cotizacion.name

	perdida = cfg.por_status("Lost")
	oportunidad = oportunidad_del_tablero(cotizacion.opportunity, t, "write")
	# Antes de tocar nada, el workflow debe permitir pasar la oportunidad a Perdida.
	if oportunidad.get(CAMPO_ETAPA) != perdida.valor:
		bloqueo = flujo.bloqueo(oportunidad, perdida.valor)
		if bloqueo:
			frappe.throw(bloqueo, title=_("Workflow"))

	cotizacion.declare_enquiry_lost([{"lost_reason": motivo}], [], detalle)
	# ERPNext pudo haber cambiado el status de la oportunidad (db_set, sin validate).
	oportunidad.reload()
	if oportunidad.get(CAMPO_ETAPA) != perdida.valor:
		perder_oportunidad(oportunidad, cfg, motivo, detalle)
	return cotizacion.name


def ganar_con_orden_existente(doc, sales_order: str, t: ConfigTablero) -> dict:
	"""Cierra la oportunidad como ganada con una orden de venta enviada del mismo cliente.

	La orden no puede estar ligada a otra oportunidad (por su cotización o vinculada a mano).
	"""
	orden = frappe.get_doc("Sales Order", sales_order)
	orden.check_permission("read")
	if orden.docstatus != 1:
		frappe.throw(_("La orden de venta {0} no está enviada.").format(sales_order))
	if orden.customer != venta_pos.cliente_de(doc):
		frappe.throw(_("La orden de venta {0} es de otro cliente.").format(sales_order))
	ligada = consultas.oportunidades_de_ordenes([sales_order]).get(sales_order)
	if ligada and ligada != doc.name:
		frappe.throw(_("La orden de venta {0} ya está ligada a {1}.").format(sales_order, ligada))
	doc.set(CAMPO_ORDEN_DE_VENTA, sales_order)
	ganada = t.etapas.por_status("Converted")
	cambiar_etapa(doc, ganada, t.etapas)
	return {"name": doc.name, "status": doc.status, "etapa": ganada.titulo}
