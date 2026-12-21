"""Venta facturada atribuida a asesores y su comisión (agregada en servidor).

Atribución (igual que el reporte de comisiones de Plus):
- Por la tabla Comisiones Asesor (``comisiones_asesor``) de la orden de venta de
  cada línea de la factura: Σ base_net_amount × distribución.
- Más las facturas que el asesor creó sin orden de venta (100%).
Las notas de crédito (montos negativos) restan.

Meta: al asesor le cuentan las facturas de su tienda (empresa y marca, por
``establecimiento_lista``; ver ``ConfigTablero.tiendas_de_meta``). Las que vende en otra
tienda se le comisionan, pero cuentan para la meta de esa otra tienda (``filas_de_tienda``).
Las de órdenes de venta tipo Maintenance no cuentan para ninguna meta (ni del asesor ni de
la tienda), pero se comisionan y se ven aparte en el consolidado.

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
# Tienda (empresa y marca) de la factura.
CAMPO_TIENDA = "establecimiento_lista"
# Order Type de la orden de venta cuyas facturas no cuentan para ninguna meta (sí se comisionan).
ORDEN_SIN_META = "Maintenance"


def _columna_no_suma_meta() -> str:
	"""Expresión SQL de la casilla; 0 si el campo aún no existe (antes de bench migrate)."""
	if frappe.db.has_column("Sales Invoice", CAMPO_NO_SUMA_META):
		return f"ifnull(si.`{CAMPO_NO_SUMA_META}`, 0)"
	return "0"


def _columna_tienda() -> str:
	if frappe.db.has_column("Sales Invoice", CAMPO_TIENDA):
		return f"si.`{CAMPO_TIENDA}`"
	return "null"


def facturas_atribuidas(
	sales_persons: dict[str, str],
	usuario: str,
	company: str,
	desde,
	hasta,
	modelo_por_defecto: str,
	companias: list[str] | None = None,
	tiendas_meta: tuple[str, ...] | None = None,
) -> list[frappe._dict]:
	"""Una fila por factura y Sales Person (o por factura propia sin orden).

	``company`` es la del tablero: se suman sus ventas y las de las empresas con su moneda
	(o las de ``companias``, si se dan). Cada fila dice si cuenta para la meta
	(``cuenta_meta``): no cuenta si su orden de venta es tipo Maintenance, si la factura tiene
	marcada la casilla «No suma a la meta» ni si es de otra tienda (su ``establecimiento_lista`` no está en ``tiendas_meta``; None =
	sin filtro por tienda). Las que no cuentan se comisionan igual.
	"""
	no_suma = _columna_no_suma_meta()
	tienda = _columna_tienda()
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
			{tienda} as establecimiento_lista,
			so.name as sales_order, so.sales_model_1 as modelo_orden, so.order_type as tipo_orden,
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
		""".format(no_suma=no_suma, tienda=tienda),
		params,
		as_dict=True,
	)
	propias = frappe.db.sql(
		"""
		select si.name, si.company, si.posting_date, si.customer_name, si.is_return,
			si.base_grand_total, si.outstanding_amount, si.base_net_total as neto,
			{no_suma} as no_suma_meta, {tienda} as establecimiento_lista
		from `tabSales Invoice` si
		where si.docstatus = 1 and si.company in %(companias)s
			and si.posting_date between %(desde)s and %(hasta)s
			and si.owner = %(usuario)s
			and not exists (
				select 1 from `tabSales Invoice Item` x
				where x.parent = si.name and ifnull(x.sales_order, '') != ''
			)
		""".format(no_suma=no_suma, tienda=tienda),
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
		filas.append(_fila(f, modelo, f.asesor, flt(f.distribucion), tasas.get(f.asesor, 0), tiendas_meta=tiendas_meta))
	for f in propias:
		sp = sp_por_modelo.get(modelo_por_defecto)
		filas.append(_fila(f, modelo_por_defecto, sp, 100, tasas.get(sp, 0), propia=True, tiendas_meta=tiendas_meta))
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
	for f in filas:
		f.moneda = monedas.get(f.empresa)
	return filas


def _fila(f, modelo, sales_person, distribucion, tasa, propia=False, tiendas_meta=None) -> frappe._dict:
	neto = flt(f.neto)
	atribuido = neto * distribucion / 100
	gran_total = flt(f.base_grand_total)
	# Parte cobrada sin IVA: neto × (total − saldo) ÷ total.
	cobrado = neto * (gran_total - flt(f.outstanding_amount)) / gran_total if gran_total else 0
	base = cobrado * distribucion / 100
	mantenimiento = f.get("tipo_orden") == ORDEN_SIN_META
	marcada = bool(cint(f.get("no_suma_meta")))
	otra_tienda = tiendas_meta is not None and f.get("establecimiento_lista") not in tiendas_meta
	no_cuenta_por = (
		"maintenance" if mantenimiento else "marcada" if marcada else "otra_tienda" if otra_tienda else None
	)
	return frappe._dict(
		name=f.name,
		empresa=f.company,
		fecha=getdate(f.posting_date),
		cliente=f.customer_name,
		modelo=modelo,
		sales_order=f.get("sales_order"),
		sales_person=sales_person,
		propia=propia,
		establecimiento_lista=f.get("establecimiento_lista"),
		cuenta_meta=no_cuenta_por is None,
		# Por qué no cuenta: «maintenance» (orden tipo Maintenance), «marcada» (casilla
		# «No suma a la meta») u «otra_tienda».
		no_cuenta_por=no_cuenta_por,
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


def facturado(
	sales_persons: dict[str, str],
	usuario: str,
	company: str,
	desde,
	hasta,
	modelo_por_defecto: str,
	tiendas_meta: tuple[str, ...] | None = None,
) -> dict:
	"""Total facturado del periodo para la meta y las facturas que lo forman (sin las de órdenes
	Maintenance, las marcadas «No suma a la meta» ni las de otra tienda)."""
	filas = [
		f
		for f in facturas_atribuidas(
			sales_persons, usuario, company, desde, hasta, modelo_por_defecto, tiendas_meta=tiendas_meta
		)
		if f.cuenta_meta
	]
	return {"monto": sum(f.monto for f in filas), "facturas": sorted({f.name for f in filas}), "filas": filas}


def por_mes(filas: list) -> dict[tuple[str, str], float]:
	"""(YYYY-MM, modelo) -> monto atribuido."""
	totales = defaultdict(float)
	for f in filas:
		totales[(f.fecha.strftime("%Y-%m"), f.modelo)] += f.monto
	return totales


def filas_de_tienda(
	establecimientos_lista: tuple[str, ...], desde, hasta, modelo_de=None, modelo_por_defecto: str = ""
) -> list[frappe._dict]:
	"""Ventas de la tienda, las venda quien las venda: una fila por factura, orden de venta y
	fila de Comisiones Asesor (× su distribución; 100 % si no tiene orden o asesor).

	Facturas enviadas con ``establecimiento_lista`` de la tienda (de cualquier empresa), sin las
	marcadas «No calcular comisiones» ni «No suma a la meta» y sin las líneas de órdenes tipo
	Maintenance. Las notas de crédito restan.
	El modelo es el «Modelo de Venta» de la orden; si no tiene, el del Sales Person
	(``modelo_de``) o ``modelo_por_defecto``.

	SQL directo: agregación de las ventas de la tienda para el jefe ya validado por la API;
	cada factura se abre luego en ERPNext con sus permisos normales.
	"""
	if not establecimientos_lista or not frappe.db.has_column("Sales Invoice", CAMPO_TIENDA):
		return []
	sin_comision = (
		"and ifnull(si.no_calcular_comisiones, 0) = 0"
		if frappe.db.has_column("Sales Invoice", "no_calcular_comisiones")
		else ""
	)
	filas = frappe.db.sql(
		f"""
		select si.name, si.company, si.posting_date, si.customer_name, si.is_return,
			si.`{CAMPO_TIENDA}` as establecimiento_lista,
			sii.sales_order, max(so.sales_model_1) as modelo_orden,
			ca.asesor, coalesce(ca.distribucion, 100) as distribucion,
			sum(sii.base_net_amount) as neto
		from `tabSales Invoice` si
		join `tabSales Invoice Item` sii on sii.parent = si.name
		left join `tabSales Order` so on so.name = sii.sales_order
		left join `tabComisiones Asesores` ca on ca.parent = so.name and ca.parenttype = 'Sales Order'
		where si.docstatus = 1 {sin_comision} and {_columna_no_suma_meta()} = 0
			and ifnull(so.order_type, '') != %(sin_meta)s
			and si.`{CAMPO_TIENDA}` in %(lista)s
			and si.posting_date between %(desde)s and %(hasta)s
		group by si.name, sii.sales_order, ca.name
		""",
		{"lista": tuple(establecimientos_lista), "desde": desde, "hasta": hasta, "sin_meta": ORDEN_SIN_META},
		as_dict=True,
	)
	resultado = []
	for f in filas:
		modelo = f.modelo_orden or (modelo_de(f.asesor) if (modelo_de and f.asesor) else "") or modelo_por_defecto
		distribucion = flt(f.distribucion)
		resultado.append(
			frappe._dict(
				name=f.name,
				empresa=f.company,
				fecha=getdate(f.posting_date),
				cliente=f.customer_name,
				modelo=modelo,
				sales_order=f.sales_order,
				sales_person=f.asesor,
				propia=not f.sales_order,
				establecimiento_lista=f.establecimiento_lista,
				cuenta_meta=True,
				no_cuenta_por=None,
				nota_de_credito=bool(f.is_return),
				distribucion=distribucion,
				neto=flt(f.neto),
				monto=flt(f.neto) * distribucion / 100,
			)
		)
	return sorted(resultado, key=lambda x: (x.fecha, x.name))


def ventas_de_tienda(establecimientos_lista: tuple[str, ...], desde, hasta) -> float:
	"""Venta sin IVA de toda la tienda en el periodo (meta anual del jefe de tienda)."""
	return sum(f.monto for f in filas_de_tienda(establecimientos_lista, desde, hasta))


def facturas_de_la_tienda(t, establecimiento: str | None, filas_asesores: list, desde, hasta) -> list:
	"""Facturas que forman lo facturado de la tienda para su meta del mes: todas las de la tienda
	(``filas_de_tienda``) más, en las tiendas de ``facturas_de_asesores``, las de sus asesores
	(``filas_asesores``, ya atribuidas y del mismo periodo). Si el tablero no define las
	facturas de la tienda, la suma de lo que cuenta para la meta de sus asesores."""
	lista = t.establecimientos_de_facturas(establecimiento)
	if not lista:
		return [f for f in filas_asesores if f.cuenta_meta]
	de_asesores = t.establecimientos_de_asesores(establecimiento)
	extra = [
		f for f in filas_asesores if f.cuenta_meta and f.establecimiento_lista in de_asesores and desde <= f.fecha <= hasta
	]
	return filas_de_tienda(lista, desde, hasta, t.modelo_de_sales_person, t.modelo_por_defecto) + extra
