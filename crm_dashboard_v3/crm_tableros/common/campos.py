"""Custom Fields que necesitan los tableros CRM (se crean en after_install / after_migrate)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from crm_dashboard_v3.crm_tableros.common.etapas import (
	CAMPO_ETAPA,
	CAMPO_ETAPA_ANTERIOR,
	CAMPO_FECHA_PROXIMO_PASO,
	CAMPO_MIGRADA_EL,
	CAMPO_MOTIVO_ANTERIOR,
	CAMPO_PROBABILIDAD_ANTERIOR,
	CAMPO_STATUS_ANTERIOR,
	CAMPO_FECHA_RETOMAR,
	CAMPO_FACTURA_POS,
	CAMPO_ORDEN_DE_VENTA,
	CAMPO_PROXIMO_PASO,
)
from crm_dashboard_v3.crm_tableros.common.tableros import valores_de_etapa
from crm_dashboard_v3.crm_tableros.common.ventas import CAMPO_NO_SUMA_META


def definicion_campos() -> dict:
	# La etapa es embudo_state_v2 (campo existente); aquí solo los campos nuevos.
	return {
		"Sales Invoice": [
			{
				"fieldname": CAMPO_NO_SUMA_META,
				"label": "No suma a la meta",
				"fieldtype": "Check",
				"default": "0",
				"insert_after": "no_calcular_comisiones",
				# En el apartado Sales Team, junto a «No calcular comisiones». Se marca también en
				# facturas ya enviadas, sin cancelarlas.
				"allow_on_submit": 1,
				"description": "Marcada: la factura no cuenta para el avance de la meta del asesor en los tableros CRM (sí se ve y se comisiona en el consolidado).",
			},
		],
		"Opportunity": [
			{
				"fieldname": CAMPO_FECHA_RETOMAR,
				"label": "Fecha para retomar",
				"fieldtype": "Date",
				"insert_after": CAMPO_ETAPA,
				"depends_on": f"eval:in_list({valores_de_etapa('pausa')!r}, doc.{CAMPO_ETAPA})",
			},
			{
				"fieldname": CAMPO_PROXIMO_PASO,
				"label": "Próximo paso",
				"fieldtype": "Data",
				"insert_after": CAMPO_FECHA_RETOMAR,
				"description": "Si está vacío, el tablero usa la última Opportunity Activity.",
			},
			{
				"fieldname": CAMPO_FECHA_PROXIMO_PASO,
				"label": "Fecha del próximo paso",
				"fieldtype": "Date",
				"insert_after": CAMPO_PROXIMO_PASO,
			},
			{
				"fieldname": CAMPO_ORDEN_DE_VENTA,
				"label": "Orden de venta vinculada",
				"fieldtype": "Link",
				"options": "Sales Order",
				"insert_after": CAMPO_FECHA_PROXIMO_PASO,
				"read_only": 1,
				"description": "Orden existente con la que se cerró como ganada (si no se creó desde su cotización).",
			},
			{
				"fieldname": CAMPO_FACTURA_POS,
				"label": "Venta POS vinculada",
				"fieldtype": "Link",
				"options": "Sales Invoice",
				"insert_after": CAMPO_ORDEN_DE_VENTA,
				"read_only": 1,
				"no_copy": 1,
				# Una venta POS gana una sola oportunidad: el índice único lo garantiza aunque
				# dos peticiones la vinculen al mismo tiempo.
				"unique": 1,
				"description": "Factura de Punto de Venta con la que se cerró como ganada (el cliente compró sin orden de venta).",
			},
			# Respaldo de la migración a las etapas nuevas: solo se ven si la oportunidad se migró.
			*_campos_de_respaldo(),
		],
	}


def _campos_de_respaldo() -> list[dict]:
	depende = f"eval:doc.{CAMPO_MIGRADA_EL}"
	campos = [
		(CAMPO_MIGRADA_EL, "Etapa migrada el", "Datetime"),
		(CAMPO_ETAPA_ANTERIOR, "Etapa anterior (antes de migrar)", "Data"),
		(CAMPO_STATUS_ANTERIOR, "Status anterior (antes de migrar)", "Data"),
		(CAMPO_PROBABILIDAD_ANTERIOR, "Probabilidad anterior (antes de migrar)", "Float"),
		(CAMPO_MOTIVO_ANTERIOR, "Motivo de pérdida anterior (antes de migrar)", "Data"),
	]
	anterior = CAMPO_FACTURA_POS
	definiciones = []
	for fieldname, label, fieldtype in campos:
		definiciones.append(
			{
				"fieldname": fieldname,
				"label": label,
				"fieldtype": fieldtype,
				"insert_after": anterior,
				"read_only": 1,
				"no_copy": 1,
				"depends_on": depende,
			}
		)
		anterior = fieldname
	return definiciones


def crear_campos():
	"""Idempotente: create_custom_fields actualiza si el campo ya existe."""
	create_custom_fields(definicion_campos(), update=True)
