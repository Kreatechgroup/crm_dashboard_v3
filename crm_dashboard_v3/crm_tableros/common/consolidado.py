"""Vista Consolidado por asesor: una columna por modelo de venta del tablero y el Total.

En CRM Proyectos: Proyectos, Retail y Total de cada asesor de Plus; en CRM Retail: Retail.

Por asesor: meta, facturado, órdenes de venta, cotizado, cotizaciones vigentes y
oportunidades; las barras de facturado de los últimos meses; la comisión factura
por factura y los documentos vinculados (oportunidad → cotización → orden → factura).
"""

from collections import defaultdict

from frappe import _
from frappe.utils import add_months, flt, get_first_day, getdate

from crm_dashboard_v3.crm_tableros.common import avance, consultas, metas, puntualidad, ventas
from crm_dashboard_v3.crm_tableros.common.formato import etiqueta_mes_corta, ritmo

TOTAL = "Total"


def construir(t, ctx, asesores: list, vista_tienda: bool, ocultos: list = ()) -> dict:
	"""``vista_tienda``: jefe sin asesor elegido → tarjeta completa de la tienda (como la de
	un asesor, con los datos de todos) y debajo las tarjetas resumen de cada asesor.

	``ocultos``: jefes de la tienda que el jefe que mira no ve (``Alcance.ocultos``): sus
	montos suman a la tienda, pero sus documentos y su comisión no se muestran."""
	modelos = list(t.sales_models)
	inicio_hist = get_first_day(add_months(ctx.desde, -(t.meses_historico - 1)))
	meses = [add_months(inicio_hist, i) for i in range(t.meses_historico)]
	datos = {a.usuario: _datos_asesor(a, t, ctx, inicio_hist) for a in asesores}

	tarjetas = []
	if vista_tienda:
		de_ocultos = [_datos_asesor(a, t, ctx, inicio_hist) for a in ocultos]
		# Lo facturado de la tienda: todas sus facturas, las venda quien las venda.
		de_tienda = ventas.facturas_de_la_tienda(
			t, ctx.establecimiento, [f for d in [*datos.values(), *de_ocultos] for f in d["filas_hist"]], inicio_hist, ctx.hasta
		)
		nombre_de_sp = {sp: a.nombre for a in [*asesores, *ocultos] for sp in a.sales_persons_de_ventas}
		for f in de_tienda:
			f.asesor_nombre = nombre_de_sp.get(f.sales_person) or (_("Otra tienda") if f.sales_person else _("Sin asesor"))
		tienda = _tarjeta(
			_("Toda la tienda"), None, [*datos.values(), *de_ocultos], modelos, meses, ctx, detalle=True, de_tienda=de_tienda
		)
		if de_ocultos:
			sps_ocultos = {sp for a in ocultos for sp in a.sales_persons_de_ventas}
			visibles = [f for f in de_tienda if f.sales_person not in sps_ocultos]
			_sin_detalle_de_ocultos(
				tienda, _tarjeta("", None, list(datos.values()), modelos, meses, ctx, detalle=True, de_tienda=visibles)
			)
		meta_tienda = metas.meta_de_tienda(t, ctx.establecimiento, ctx.desde, ctx.hasta, ctx.company)
		if meta_tienda is not None:
			# La tienda tiene su propia meta (la del jefe de showroom), no la suma de los asesores.
			_poner_meta(tienda, modelos, meta_tienda, ctx)
		tarjetas.append(tienda)
	for a in asesores:
		tarjetas.append(
			_tarjeta(a.nombre, a.empleado, [datos[a.usuario]], modelos, meses, ctx, detalle=not vista_tienda)
		)
	return {"modelos": modelos, "total": TOTAL, "tarjetas": tarjetas, "vista_tienda": vista_tienda}


def _sin_detalle_de_ocultos(tienda: dict, visibles: dict) -> None:
	"""Deja en la tarjeta de la tienda los montos de todos, pero los documentos (los que abre
	cada número), la comisión y los documentos vinculados solo de los asesores visibles."""
	for modelo, col in tienda["columnas"].items():
		vis = visibles["columnas"][modelo]
		col["facturas"] = vis["facturas"]
		for clave, valor in col.items():
			if isinstance(valor, dict) and "nombres" in valor:
				valor["nombres"] = vis[clave]["nombres"]
	tienda["comision"] = visibles["comision"]
	tienda["documentos"] = visibles.get("documentos")


def _poner_meta(tarjeta: dict, modelos: list, meta: dict[str, float], ctx) -> None:
	for modelo in modelos + [TOTAL]:
		col = tarjeta["columnas"][modelo]
		m = sum(meta.values()) if modelo == TOTAL else meta.get(modelo, 0)
		col["meta"] = m
		col["porcentaje"] = round(col["facturado"] / m * 100) if m else 0
		col["estado"] = ritmo(col["facturado"], m, ctx.fraccion_del_mes, ctx.dias_transcurridos)
	tarjeta["estado"] = tarjeta["columnas"][TOTAL]["estado"]


def _datos_asesor(a, t, ctx, inicio_hist) -> dict:
	# Documentos del asesor: los de su usuario y los del «User» de sus Sales Person.
	usuarios = a.usuarios
	# Ventas: con los Sales Person del asesor en todas las empresas; meta: solo los del tablero.
	# Las facturas marcadas «No suma a la meta» se ven y se comisionan, pero no suman al avance.
	# Solo cuentan para su meta las facturas de su tienda (empresa y marca); las de otra tienda
	# se comisionan y se ven aparte.
	sps = a.sales_persons_de_ventas
	filas_hist = ventas.facturas_atribuidas(
		sps, a.usuario, ctx.company, inicio_hist, ctx.hasta, t.modelo_por_defecto,
		tiendas_meta=t.tiendas_de_meta(ctx.establecimiento),
	)
	ordenes = consultas.ordenes_del_periodo(
		list(sps), ventas.empresas_de_la_moneda(ctx.company), ctx.desde, ctx.hasta
	)
	for o in ordenes:
		o.modelo = o.sales_model_1 or sps.get(o.asesor) or t.modelo_por_defecto
		o.monto = flt(o.base_net_total) * flt(o.distribucion) / 100
	# En la tarjeta de la tienda cada documento dice de qué asesor es su parte.
	for fila in (*filas_hist, *ordenes):
		fila.asesor_nombre = a.nombre
	facturas_mes = [f for f in filas_hist if ctx.desde <= f.fecha <= ctx.hasta]
	vigentes = metas.metas_vigentes(list(a.sales_persons_de_meta), t.tipo_meta, ctx.desde, ctx.hasta, ctx.company)
	meta_anual = _meta_anual(a, t, ctx)
	av = avance.calcular(facturas_mes, vigentes, a.sales_persons, t.tope_bono)
	if av and a.ventas_propias and not av["meta"]:
		# El jefe de tienda no tiene meta individual: su meta es la de la tienda.
		av["mensaje"] = (
			_("Tu meta es la de la tienda (ver meta anual). Aquí, tu comisión por tus ventas propias.")
			if meta_anual
			else _("Tu meta es la de la tienda. Aquí, tu comisión por tus ventas propias.")
		)
	return {
		"meta": metas.meta_por_modelo(a.sales_persons_de_meta, t.tipo_meta, ctx.desde, ctx.hasta, ctx.company),
		# Barra de avance de la meta, comisión y bono del asesor (common/avance.py).
		"avance": av,
		# Jefe de tienda (sin meta propia): meta anual de la tienda contra sus ventas del año.
		"meta_anual": meta_anual,
		# Ventas del mes en otro país (otra moneda): se ven, pero no suman a la meta del tablero.
		"otras_monedas": _otras_monedas(
			ventas.ventas_en_otras_monedas(sps, a.usuario, ctx.company, ctx.desde, ctx.hasta, t.modelo_por_defecto),
			t,
		),
		# Puntualidad del mes, del reporte de RR. HH. (common/puntualidad.py).
		"puntualidad": puntualidad.del_empleado(t.reporte_puntualidad, a.empleado, ctx.desde, ctx.hasta, ctx.hoy),
		"facturas": facturas_mes,
		"filas_hist": filas_hist,
		"facturado_por_mes": ventas.por_mes([f for f in filas_hist if f.cuenta_meta]),
		"ordenes": ordenes,
		"cotizaciones_mes": consultas.cotizaciones_del_periodo(usuarios, t, ctx.company, ctx.desde, ctx.hasta),
		"cotizaciones_vigentes": consultas.cotizaciones_vigentes(usuarios, t, ctx.company, ctx.hoy),
		"abiertas": consultas.oportunidades_abiertas(usuarios, t, ctx.company),
		"creadas": consultas.oportunidades_creadas(usuarios, t, ctx.company, ctx.desde, ctx.hasta),
	}


def _meta_anual(a, t, ctx) -> dict | None:
	"""Solo para el jefe de la tienda que se ve (su Sales Person de jefe es de esa tienda)."""
	lista = t.establecimientos_de_facturas(ctx.establecimiento)
	if not (a.ventas_propias and lista and any(t.es_sales_person_de_jefe(sp) for sp in a.sales_persons)):
		return None
	anio = ctx.desde.year
	desde, hasta = getdate(f"{anio}-01-01"), min(getdate(f"{anio}-12-31"), ctx.hoy)
	meta = metas.meta_anual_de_tienda(t, ctx.establecimiento, anio, ctx.company)
	vendido = ventas.ventas_de_tienda(lista, desde, hasta)
	return {
		"anio": anio,
		"desde": str(desde),
		"hasta": str(hasta),
		"meta": meta,
		"vendido": vendido,
		"porcentaje": round(vendido / meta * 100, 1) if meta else None,
		"falta": max(0.0, meta - vendido),
	}


def _otras_monedas(filas: list, t) -> list[dict]:
	"""Ventas en otra moneda agrupadas por país (o empresa) y moneda, con su comisión."""
	grupos = {}
	for f in filas:
		lugar = t.pais_de_factura(f.establecimiento_lista) or f.empresa
		g = grupos.setdefault(
			(lugar, f.moneda),
			{"lugar": lugar, "moneda": f.moneda, "tiendas": set(), "facturado": 0.0, "cobrado": 0.0,
			 "comision": 0.0, "comision_por_cobrar": 0.0, "facturas": []},
		)
		if f.establecimiento_lista:
			g["tiendas"].add(f.establecimiento_lista)
		g["facturado"] += f.monto
		g["cobrado"] += f.monto - f.por_cobrar
		g["comision"] += f.comision
		g["comision_por_cobrar"] += f.comision_futura
		g["facturas"].append(
			{"name": f.name, "fecha": str(f.fecha), "cliente": f.cliente, "sales_person": f.sales_person,
			 "monto": f.monto, "por_cobrar": f.por_cobrar, "tasa": f.tasa}
		)
	return [{**g, "tiendas": sorted(g["tiendas"])} for g in grupos.values()]


def _suma(lista, campo="monto") -> float:
	return sum(flt(x.get(campo)) for x in lista)


def _tarjeta(nombre, empleado, datos: list[dict], modelos, meses, ctx, detalle: bool, de_tienda: list | None = None) -> dict:
	"""``de_tienda``: facturas de toda la tienda de los meses del histórico (tarjeta de la tienda):
	forman su facturado, sus barras y sus documentos; la comisión es la de sus asesores."""
	junta = defaultdict(list)
	for d in datos:
		for clave in ("facturas", "ordenes", "cotizaciones_mes", "cotizaciones_vigentes", "abiertas", "creadas"):
			junta[clave].extend(d[clave])
	# Facturas que forman el facturado (y los documentos): las de la tienda o las de los asesores.
	de_asesores = junta["facturas"]
	if de_tienda is not None:
		del_mes = [f for f in de_tienda if ctx.desde <= f.fecha <= ctx.hasta]
		facturas_meta = del_mes + [f for f in de_asesores if not f.cuenta_meta]
	else:
		facturas_meta = de_asesores
	# Un mismo usuario puede estar en los Sales Person de dos asesores: en la tienda cada
	# cotización u oportunidad se cuenta una vez (facturas y órdenes son filas por Sales Person).
	for clave in ("cotizaciones_mes", "cotizaciones_vigentes", "abiertas", "creadas"):
		junta[clave] = list({x.name: x for x in junta[clave]}.values())
	meta = defaultdict(float)
	por_mes = defaultdict(float)
	for d in datos:
		for modelo, monto in d["meta"].items():
			meta[modelo] += monto
		if de_tienda is None:
			for llave, monto in d["facturado_por_mes"].items():
				por_mes[llave] += monto
	if de_tienda is not None:
		por_mes = defaultdict(float, ventas.por_mes(de_tienda))

	def de(lista, modelo, campo="modelo"):
		return lista if modelo == TOTAL else [x for x in lista if x.get(campo) == modelo]

	columnas = {}
	for modelo in modelos + [TOTAL]:
		todas = de(facturas_meta, modelo)
		facturas = [x for x in todas if x.cuenta_meta]
		mantenimiento = [x for x in todas if x.get("no_cuenta_por") == "maintenance"]
		otras = [x for x in todas if not x.cuenta_meta and x.get("no_cuenta_por") != "maintenance"]
		ordenes = de(junta["ordenes"], modelo)
		cot_mes = de(junta["cotizaciones_mes"], modelo, "sales_model")
		cot_vig = de(junta["cotizaciones_vigentes"], modelo, "sales_model")
		abiertas = de(junta["abiertas"], modelo, "sales_model")
		creadas = de(junta["creadas"], modelo, "sales_model")
		m = sum(meta.values()) if modelo == TOTAL else meta.get(modelo, 0)
		f = _suma(facturas)
		columnas[modelo] = {
			"meta": m,
			"facturado": f,
			"porcentaje": round(f / m * 100) if m else 0,
			# Al filtrar «Solo Proyectos» o «Solo Retail», la etiqueta usa el avance de esa meta.
			"estado": ritmo(f, m, ctx.fraccion_del_mes, ctx.dias_transcurridos),
			"facturas": sorted({x.name for x in facturas}),
			# Facturas marcadas «No suma a la meta» o de otra tienda: se comisionan, no cuentan para el avance.
			"otras": {"monto": _suma(otras), "nombres": sorted({x.name for x in otras})},
			# Facturas de órdenes tipo Maintenance: se comisionan, no cuentan para ninguna meta.
			"mantenimiento": {"monto": _suma(mantenimiento), "nombres": sorted({x.name for x in mantenimiento})},
			"ordenes": {"monto": _suma(ordenes), "nombres": sorted({x.name for x in ordenes})},
			"cotizado": {"monto": _suma(cot_mes, "base_net_total"), "nombres": [x.name for x in cot_mes]},
			"vigentes": {"monto": _suma(cot_vig, "base_net_total"), "nombres": [x.name for x in cot_vig]},
			"abiertas": {"cantidad": len(abiertas), "nombres": [x.name for x in abiertas]},
			"creadas": {
				"cantidad": len(creadas),
				"nombres": [x.name for x in creadas],
				"ganadas": sum(1 for x in creadas if x.status == "Converted"),
				"perdidas": sum(1 for x in creadas if x.status == "Lost"),
			},
		}
	total = columnas[TOTAL]
	tarjeta = {
		"nombre": nombre,
		"empleado": empleado,
		"es_tienda": empleado is None,
		"estado": total["estado"],
		"columnas": columnas,
		"barras": [
			{
				"etiqueta": etiqueta_mes_corta(mes),
				"por_modelo": {modelo: por_mes.get((mes.strftime("%Y-%m"), modelo), 0) for modelo in modelos},
			}
			for mes in meses
		],
	}
	# La operación de comisión se ve en todas las tarjetas; el detalle por factura
	# y los documentos vinculados, en la del asesor elegido y en la de la tienda.
	tarjeta["comision"] = _comision(de_asesores, modelos, con_filas=detalle)
	tarjeta["detalle"] = detalle
	# La barra de avance es de cada asesor (en la tarjeta de la tienda no aplica).
	tarjeta["avance"] = datos[0].get("avance") if len(datos) == 1 and empleado else None
	tarjeta["puntualidad"] = datos[0].get("puntualidad") if len(datos) == 1 and empleado else None
	tarjeta["meta_anual"] = datos[0].get("meta_anual") if len(datos) == 1 and empleado else None
	tarjeta["otras_monedas"] = datos[0].get("otras_monedas") if len(datos) == 1 and empleado else None
	if detalle:
		tarjeta["documentos"] = _documentos({**junta, "facturas": facturas_meta})
	return tarjeta


def _comision(facturas, modelos, con_filas: bool) -> dict:
	resumen = {}
	for modelo in modelos + [TOTAL]:
		lista = facturas if modelo == TOTAL else [f for f in facturas if f.modelo == modelo]
		resumen[modelo] = {
			# Una factura repartida entre dos asesores es una sola factura.
			"cantidad": len({f.name for f in lista}),
			"atribuido": _suma(lista),
			"cobrado": sum(f.cobrado * f.distribucion / 100 for f in lista),
			"tasas": sorted({f.tasa for f in lista}),
			"comision": _suma(lista, "comision"),
			"futura": _suma(lista, "comision_futura"),
			"por_cobrar": _suma(lista, "por_cobrar"),
		}
	return {
		"resumen": resumen,
		"filas": [
			{
				"factura": f.name,
				"asesor": f.asesor_nombre,
				"fecha": str(f.fecha),
				"cliente": f.cliente,
				"modelo": f.modelo,
				"nota_de_credito": f.nota_de_credito,
				"propia": f.propia,
				"cuenta_meta": f.cuenta_meta,
				"no_cuenta_por": f.get("no_cuenta_por"),
				"tienda": f.get("establecimiento_lista"),
				"sales_person": f.sales_person,
				"neto": f.neto,
				"gran_total": f.gran_total,
				"saldo": f.saldo,
				"cobrado": f.cobrado,
				"distribucion": f.distribucion,
				"tasa": f.tasa,
				"comision": f.comision,
				"por_cobrar": f.por_cobrar,
				"futura": f.comision_futura,
			}
			for f in sorted(facturas, key=lambda x: -x.comision)
		]
		if con_filas
		else [],
	}


def _documentos(junta) -> dict:
	ordenes = junta["ordenes"]
	cadena = consultas.cadena_de_ordenes(
		list({o.name for o in ordenes} | {f.sales_order for f in junta["facturas"] if f.sales_order})
	)

	# Ventas POS (sin orden) con las que se ganó una oportunidad.
	oportunidad_de_pos = consultas.oportunidades_de_facturas_pos([f.name for f in junta["facturas"] if f.propia])

	def eslabones(orden):
		c = cadena.get(orden) or {}
		return c.get("oportunidad"), c.get("cotizacion"), c.get("facturas", [])

	facturas = []
	for f in junta["facturas"]:
		oportunidad, cotizacion, _facturas = eslabones(f.sales_order)
		if f.propia:
			oportunidad = oportunidad_de_pos.get(f.name)
		facturas.append(
			{
				"name": f.name,
				"asesor": f.asesor_nombre,
				"empresa": f.empresa,
				"fecha": str(f.fecha),
				"cliente": f.cliente,
				"monto": f.monto,
				"modelo": f.modelo,
				"distribucion": f.distribucion,
				"propia": f.propia,
				"cuenta_meta": f.cuenta_meta,
				"no_cuenta_por": f.get("no_cuenta_por"),
				"tienda": f.get("establecimiento_lista"),
				"sales_person": f.sales_person,
				"nota_de_credito": f.nota_de_credito,
				"oportunidad": oportunidad,
				"cotizacion": cotizacion,
				"orden": f.sales_order,
			}
		)
	filas_ordenes = []
	for o in ordenes:
		oportunidad, cotizacion, de_factura = eslabones(o.name)
		filas_ordenes.append(
			{
				"name": o.name,
				"asesor": o.asesor_nombre,
				"empresa": o.company,
				"fecha": str(getdate(o.transaction_date)),
				"cliente": o.customer_name,
				"monto": o.monto,
				"modelo": o.modelo,
				"distribucion": flt(o.distribucion),
				"facturado": flt(o.per_billed),
				"oportunidad": oportunidad,
				"cotizacion": cotizacion,
				"facturas": de_factura,
			}
		)

	def fila_cotizacion(q):
		return {
			"name": q.name,
			"fecha": str(getdate(q.transaction_date)),
			"cliente": q.customer_name or q.party_name,
			"monto": flt(q.base_net_total),
			"modelo": q.sales_model,
			"status": q.status,
			"valid_till": str(q.valid_till) if q.valid_till else None,
			"oportunidad": q.opportunity,
		}

	return {
		"facturas": facturas,
		"ordenes": filas_ordenes,
		"cotizaciones_mes": [fila_cotizacion(q) for q in junta["cotizaciones_mes"]],
		"cotizaciones_vigentes": [fila_cotizacion(q) for q in junta["cotizaciones_vigentes"]],
	}
