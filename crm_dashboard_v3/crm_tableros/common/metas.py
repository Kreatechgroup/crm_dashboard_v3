"""Lectura de la Tabla de metas (reutilizable por Retail)."""

from collections import defaultdict

import frappe
from frappe.utils import flt, get_first_day, get_last_day, getdate

# Tabla de metas: establecimiento de la meta (un mismo Sales Person de jefe puede tener metas
# de varias tiendas, p. ej. Abito Fontabella y Abito Nogales de Cayalá).
CAMPO_ESTABLECIMIENTO_META = "custom_establecimiento"


def metas_vigentes(
	sales_persons: list[str],
	tipo_de_meta: str,
	desde,
	hasta,
	company: str | None = None,
	establecimiento: str | None = None,
) -> list:
	"""Metas aprobadas y activas cuya vigencia se cruza con el periodo.

	Una meta que abarca varios meses aplica completa en cada mes. ``establecimiento``: solo
	las metas de esa tienda (si la Tabla de metas tiene el campo).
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
	if establecimiento and frappe.db.has_column("Tabla de metas", CAMPO_ESTABLECIMIENTO_META):
		filtros[CAMPO_ESTABLECIMIENTO_META] = establecimiento
	metas = frappe.get_all(
		"Tabla de metas",
		filters=filtros,
		fields=["name", "asesor", "valor_deseado", "date_from", "date_to"],
	)
	# date_to vacío = vigente sin fecha de fin.
	return [m for m in metas if not m.date_to or m.date_to >= desde]


def meta_total(
	sales_persons: list[str],
	tipo_de_meta: str,
	desde,
	hasta,
	company: str | None = None,
	establecimiento: str | None = None,
) -> dict:
	metas = metas_vigentes(sales_persons, tipo_de_meta, desde, hasta, company, establecimiento)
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
	monto = meta_total(_sales_persons_de_jefe(t, establecimiento), t.tipo_meta, desde, hasta, company, establecimiento)
	return {t.modelo_por_defecto: monto["monto"]}


def _sales_persons_de_jefe(t, establecimiento: str) -> list[str]:
	return frappe.get_all(
		"Sales Person",
		filters={
			"enabled": 1,
			"is_group": 0,
			"establecimiento": establecimiento,
			"name": ["like", f"%{t.texto_sales_person_meta_tienda}%"],
		},
		pluck="name",
	)


def meta_anual_de_tienda(t, establecimiento: str | None, anio: int, company: str | None = None) -> float:
	"""Suma de las metas mensuales de la tienda en el año (la de sus Sales Person de jefe).

	Como en el mes, una meta que abarca varios meses aplica completa en cada uno.
	"""
	if not t.texto_sales_person_meta_tienda or not establecimiento:
		return 0.0
	inicio = getdate(f"{anio}-01-01")
	metas = metas_vigentes(
		_sales_persons_de_jefe(t, establecimiento), t.tipo_meta, inicio, getdate(f"{anio}-12-31"), company, establecimiento
	)
	total = 0.0
	for mes in range(1, 13):
		desde = get_first_day(getdate(f"{anio}-{mes:02d}-01"))
		hasta = get_last_day(desde)
		total += sum(
			flt(m.valor_deseado)
			for m in metas
			if getdate(m.date_from) <= hasta and (not m.date_to or getdate(m.date_to) >= desde)
		)
	return total
