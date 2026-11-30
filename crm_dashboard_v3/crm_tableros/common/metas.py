"""Lectura de la Tabla de metas (reutilizable por Retail)."""

from collections import defaultdict

import frappe
from frappe.utils import flt


def metas_vigentes(sales_persons: list[str], tipo_de_meta: str, desde, hasta, company: str | None = None) -> list:
	"""Metas aprobadas y activas cuya vigencia se cruza con el periodo.

	Una meta que abarca varios meses aplica completa en cada mes.
	get_all: los asesores no tienen permiso de lectura sobre Tabla de metas y
	necesitan ver su propia meta; solo se consultan sus Sales Person.
	"""
	if not sales_persons:
		return []
	filtros = {
		"docstatus": 1,
		"disabled": 0,
		"asesor": ["in", sales_persons],
		"tipo_de_meta": tipo_de_meta,
		"date_from": ["<=", hasta],
	}
	if company:
		filtros["company"] = company
	metas = frappe.get_all(
		"Tabla de metas",
		filters=filtros,
		fields=["name", "asesor", "valor_deseado", "date_from", "date_to"],
	)
	# date_to vacío = vigente sin fecha de fin.
	return [m for m in metas if not m.date_to or m.date_to >= desde]


def meta_total(sales_persons: list[str], tipo_de_meta: str, desde, hasta, company: str | None = None) -> dict:
	metas = metas_vigentes(sales_persons, tipo_de_meta, desde, hasta, company)
	return {"monto": sum(flt(m.valor_deseado) for m in metas), "metas": [m.name for m in metas]}


def meta_por_modelo(
	sales_persons: dict[str, str], tipo_de_meta: str, desde, hasta, company: str | None = None
) -> dict[str, float]:
	"""Modelo de venta -> Σ metas de los Sales Person de ese modelo."""
	totales = defaultdict(float)
	for m in metas_vigentes(list(sales_persons), tipo_de_meta, desde, hasta, company):
		totales[sales_persons[m.asesor]] += flt(m.valor_deseado)
	return dict(totales)


def meta_de_tienda(t, establecimiento: str | None, desde, hasta, company: str | None = None) -> dict[str, float] | None:
	"""Meta propia de la tienda: la de sus Sales Person de jefe (``texto_sales_person_meta_tienda``).

	None si el tablero no la usa (la meta de la tienda es la suma de las de sus asesores).
	Todas sus metas son del modelo por defecto del tablero.
	get_all: nombres de Sales Person del establecimiento que el jefe ya puede ver.
	"""
	if not t.texto_sales_person_meta_tienda or not establecimiento:
		return None
	sps = frappe.get_all(
		"Sales Person",
		filters={
			"enabled": 1,
			"is_group": 0,
			"establecimiento": establecimiento,
			"name": ["like", f"%{t.texto_sales_person_meta_tienda}%"],
		},
		pluck="name",
	)
	monto = meta_total(sps, t.tipo_meta, desde, hasta, company)["monto"]
	return {t.modelo_por_defecto: monto}
