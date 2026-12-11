"""Venta facturada atribuida a asesores y su comisión (agregada en servidor).

Atribución (igual que el reporte de comisiones de Plus):
- Por la tabla Comisiones Asesor (``comisiones_asesor``) de la orden de venta de
  cada línea de la factura: Σ base_net_amount × distribución.
- Más las facturas que el asesor creó sin orden de venta (100%).
Las notas de crédito (montos negativos) restan.

Cuentan las ventas de **todas las empresas** con la misma moneda que la del tablero:
un asesor de Plus también vende por Grupo Creative, con su Sales Person de Umob o
con el de esa empresa (los dos son del mismo empleado), y esas ventas van a su meta.

El modelo de venta de cada factura es el «Modelo de Venta» de su orden
(``sales_model_1``); si la orden no lo tiene, el del Sales Person. Las facturas
sin orden toman el modelo por defecto del tablero.

SQL directo: es una agregación sobre las ventas del propio asesor (o de los
asesores de la tienda, para un jefe ya validado por la API). Solo se devuelven
los datos de esas facturas, que se abren luego en ERPNext con sus permisos normales.
"""

from collections import defaultdict

import frappe
from frappe.utils import cint, flt, getdate


def empresas_de_la_moneda(company: str) -> list[str]:
	"""Empresas con la misma moneda que ``company`` (sus montos base se pueden sumar)."""
	moneda = frappe.get_cached_value("Company", company, "default_currency")
	return frappe.get_all("Company", filters={"default_currency": moneda}, pluck="name") or [company]


# Casilla de Sales Invoice: la factura no suma al avance de la meta (sí se comisiona).
CAMPO_NO_SUMA_META = "custom_no_suma_a_meta"


def _columna_no_suma_meta() -> str:
	"""Expresión SQL de la casilla; 0 si el campo aún no existe (antes de bench migrate)."""
	if frappe.db.has_column("Sales Invoice", CAMPO_NO_SUMA_META):
		return f"ifnull(si.`{CAMPO_NO_SUMA_META}`, 0)"
	return "0"


def facturas_atribuidas(
	sales_persons: dict[str, str],
	usuario: str,
	company: str,
	desde,
	hasta,
	modelo_por_defecto: str,
	companias: list[str] | None = None,
) -> list[frappe._dict]:
	"""Una fila por factura y Sales Person (o por factura propia sin orden).

	``company`` es la del tablero: se suman sus ventas y las de las empresas con su moneda
	(o las de ``companias``, si se dan). Cada fila dice si cuenta para la meta
	(``cuenta_meta``): no cuenta si la factura tiene marcada la casilla «No suma a la meta».
	"""
	no_suma = _columna_no_suma_meta()
	if not company or not (sales_persons or usuario):
		return []
	companias = companias if companias is not None else empresas_de_la_moneda(company)
	if not companias:
		return []
	params = {
		"companias": tuple(companias),
		"desde": desde,
		"hasta": hasta,
		"sps": tuple(sales_persons) or ("",),
		"usuario": usuario or "",
	}
	por_orden = frappe.db.sql(
		"""
		select si.name, si.company, si.posting_date, si.customer_name, si.is_return,
			si.base_grand_total, si.outstanding_amount, {no_suma} as no_suma_meta,
			so.name as sales_order, so.sales_model_1 as modelo_orden,
			ca.asesor, ca.distribucion,
			sum(sii.base_net_amount) as neto
		from `tabSales Invoice` si
		join `tabSales Invoice Item` sii on sii.parent = si.name
		join `tabSales Order` so on so.name = sii.sales_order
		join `tabComisiones Asesores` ca
			on ca.parent = so.name and ca.parenttype = 'Sales Order'
		where si.docstatus = 1 and si.company in %(companias)s
			and si.posting_date between %(desde)s and %(hasta)s
			and ca.asesor in %(sps)s
		group by si.name, so.name, ca.name
		""".format(no_suma=no_suma),
		params,
		as_dict=True,
	)
	propias = frappe.db.sql(
		"""
		select si.name, si.company, si.posting_date, si.customer_name, si.is_return,
			si.base_grand_total, si.outstanding_amount, si.base_net_total as neto,
			{no_suma} as no_suma_meta
		from `tabSales Invoice` si
		where si.docstatus = 1 and si.company in %(companias)s
			and si.posting_date between %(desde)s and %(hasta)s
			and si.owner = %(usuario)s
			and not exists (
				select 1 from `tabSales Invoice Item` x
				where x.parent = si.name and ifnull(x.sales_order, '') != ''
			)
		""".format(no_suma=no_suma),
		params,
		as_dict=True,
	)
	tasas = _tasas_de_comision(list(sales_persons))
	sp_por_modelo = {}
	for sp, modelo in sales_persons.items():
		sp_por_modelo.setdefault(modelo, sp)

	filas = []
	for f in por_orden:
		modelo = f.modelo_orden or sales_persons.get(f.asesor) or modelo_por_defecto
		filas.append(_fila(f, modelo, f.asesor, flt(f.distribucion), tasas.get(f.asesor, 0)))
	for f in propias:
		sp = sp_por_modelo.get(modelo_por_defecto)
		filas.append(_fila(f, modelo_por_defecto, sp, 100, tasas.get(sp, 0), propia=True))
	return sorted(filas, key=lambda x: (x.fecha, x.name))


def ventas_en_otras_monedas(
	sales_persons: dict[str, str], usuario: str, company: str, desde, hasta, modelo_por_defecto: str
) -> list[frappe._dict]:
	"""Facturas del asesor en empresas de **otra moneda** que la del tablero (p. ej. las de
	Guatemala de una jefa de Panamá). No suman a su meta: se comisionan en su país.

	Cada fila trae además su moneda y su ``establecimiento_lista`` (para decir de qué país es).
	"""
	misma = set(empresas_de_la_moneda(company)) if company else set()
	monedas = {
		c.name: c.default_currency
		for c in frappe.get_all("Company", fields=["name", "default_currency"])
		if c.name not in misma
	}
	if not monedas:
		return []
	filas = facturas_atribuidas(sales_persons, usuario, company, desde, hasta, modelo_por_defecto, list(monedas))
	if not filas:
		return []
	tiendas = {}
	if frappe.db.has_column("Sales Invoice", "establecimiento_lista"):
		tiendas = dict(
			frappe.db.sql(
				"select name, establecimiento_lista from `tabSales Invoice` where name in %(n)s",
				{"n": tuple({f.name for f in filas})},
			)
		)
	for f in filas:
		f.moneda = monedas.get(f.empresa)
		f.establecimiento_lista = tiendas.get(f.name)
	return filas


def _fila(f, modelo, sales_person, distribucion, tasa, propia=False) -> frappe._dict:
	neto = flt(f.neto)
	atribuido = neto * distribucion / 100
	gran_total = flt(f.base_grand_total)
	# Parte cobrada sin IVA: neto × (total − saldo) ÷ total.
	cobrado = neto * (gran_total - flt(f.outstanding_amount)) / gran_total if gran_total else 0
	base = cobrado * distribucion / 100
	return frappe._dict(
		name=f.name,
		empresa=f.company,
		fecha=getdate(f.posting_date),
		cliente=f.customer_name,
		modelo=modelo,
		sales_order=f.get("sales_order"),
		sales_person=sales_person,
		propia=propia,
		cuenta_meta=not cint(f.get("no_suma_meta")),
		nota_de_credito=bool(f.is_return),
		distribucion=distribucion,
		neto=neto,
		gran_total=gran_total,
		saldo=flt(f.outstanding_amount),
		monto=atribuido,
		cobrado=cobrado,
		tasa=flt(tasa),
		comision=base * flt(tasa) / 100,
		comision_futura=(atribuido - base) * flt(tasa) / 100,
		por_cobrar=atribuido - base,
	)


def _tasas_de_comision(sales_persons: list[str]) -> dict[str, float]:
	if not sales_persons:
		return {}
	# get_all: solo la tasa de los Sales Person del propio asesor (o de su tienda, para un jefe).
	return {
		s.name: flt(s.commission_rate)
		for s in frappe.get_all(
			"Sales Person", filters={"name": ["in", sales_persons]}, fields=["name", "commission_rate"]
		)
	}


def facturado(sales_persons: dict[str, str], usuario: str, company: str, desde, hasta, modelo_por_defecto: str) -> dict:
	"""Total facturado del periodo para la meta y las facturas que lo forman (sin las marcadas
	«No suma a la meta»)."""
	filas = [f for f in facturas_atribuidas(sales_persons, usuario, company, desde, hasta, modelo_por_defecto) if f.cuenta_meta]
	return {"monto": sum(f.monto for f in filas), "facturas": sorted({f.name for f in filas}), "filas": filas}


def por_mes(filas: list) -> dict[tuple[str, str], float]:
	"""(YYYY-MM, modelo) -> monto atribuido."""
	totales = defaultdict(float)
	for f in filas:
		totales[(f.fecha.strftime("%Y-%m"), f.modelo)] += f.monto
	return totales


def ventas_de_tienda(establecimientos_lista: tuple[str, ...], desde, hasta) -> float:
	"""Venta sin IVA de toda la tienda en el periodo, para la meta anual del jefe de tienda.

	Igual que la consulta de metas de soporte: facturas enviadas con ``establecimiento_lista``
	de la tienda (de cualquier empresa), sin las marcadas «No calcular comisiones»; cada una
	× la distribución de cada fila de Comisiones Asesor de su orden (100 % si no tiene).
	Las notas de crédito restan.
	"""
	if not establecimientos_lista:
		return 0.0
	sin_comision = (
		"and ifnull(inv.no_calcular_comisiones, 0) = 0"
		if frappe.db.has_column("Sales Invoice", "no_calcular_comisiones")
		else ""
	)
	fila = frappe.db.sql(
		f"""
		select sum(sub.monto) from (
			select max(inv.base_net_total) * coalesce(max(tca.distribucion), 100) / 100 as monto
			from `tabSales Invoice` inv
			join `tabSales Invoice Item` tsi on tsi.parent = inv.name
			left join `tabSales Order` tso on tso.name = tsi.sales_order
			left join `tabComisiones Asesores` tca on tca.parent = tso.name
			where inv.docstatus = 1 {sin_comision}
				and inv.establecimiento_lista in %(lista)s
				and inv.posting_date between %(desde)s and %(hasta)s
			group by inv.name, tca.name
		) sub
		""",
		{"lista": tuple(establecimientos_lista), "desde": desde, "hasta": hasta},
	)
	return flt(fila[0][0]) if fila else 0.0
