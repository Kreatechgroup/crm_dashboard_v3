"""Vista «Mi día» (o «Tienda» para el jefe) de CRM Retail (especificación Retail, §2 y §3).

Visitas y cotizaciones se filtran por los usuarios de los asesores (el de su empleado y el
«User» de sus Sales Person) y se leen con get_all: con el permiso «solo lo propio» un asesor
no vería las del usuario puesto en su Sales Person. Ese filtro es el que limita lo que se ve.

- Fila superior: meta del mes, facturado, ritmo esperado, etiqueta de estado,
  proyección al cierre, embudo del mes (Visit Log) y cierre (compras ÷ visitas).
- «Mi lista de hoy»: cotizaciones abiertas y vigentes con su semáforo por días sin contacto.
- «Cerrar el ciclo»: vencidas, borradores y cotizaciones con más de 14 días sin contacto.
- Visitas que pidieron cotización y todavía no tienen oportunidad.
- Vista de tienda: además, el resumen por asesor.

El facturado usa la misma regla que CRM Proyectos y el Consolidado Ventas Retail:
facturas del mes por la tabla Comisiones Asesor de su orden (× distribución) más las
que el asesor creó sin orden. Para la meta solo cuentan las de su tienda (empresa y marca);
la tienda suma todas sus facturas, también las que vende un asesor de otra tienda.
"""

from collections import defaultdict
from datetime import datetime, time

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_datetime, getdate

from crm_dashboard_v3.crm_tableros.common import consultas, metas, ventas
from crm_dashboard_v3.crm_tableros.common.formato import fecha_corta, ritmo, semaforo_dias
from crm_dashboard_v3.crm_tableros.retail.config import (
	CIERRE_INDUSTRIA,
	DIAS_CANDIDATAS_VISITA,
	DIAS_ROJO_MAX,
)

ORDEN_SEMAFORO = {"rojo": 0, "amarillo": 1, "verde": 2}
SI = "Si"


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------


def _rango(ctx) -> list:
	return [datetime.combine(ctx.desde, time.min), datetime.combine(ctx.hasta, time.max)]


def visitas_del_mes(usuarios: list[str], ctx) -> list:
	"""Visit Log enviados del mes atendidos por los asesores (``asesor`` = usuario)."""
	if not usuarios:
		return []
	return frappe.get_all(
		"Visit Log",
		filters={"docstatus": 1, "asesor": ["in", usuarios], "fecha_hora": ["between", _rango(ctx)]},
		fields=[
			"name",
			"asesor",
			"fecha_hora",
			"source",
			"establecimiento",
			"company",
			"pidio_cotizacion",
			"cliente_compro",
			"from_opportunity",
			"custom_tipo_tercero",
			"custom_empresa",
			"comentario",
		],
		order_by="fecha_hora desc",
		limit_page_length=0,
	)


def embudo_de_tienda(establecimiento: str, ctx) -> dict:
	"""Visitas, cotizaron y compraron de toda la tienda en el mes (para comparar el cierre).

	get_all: solo se devuelven tres conteos de la tienda, no visitas de otros asesores.
	"""
	filas = frappe.get_all(
		"Visit Log",
		filters={"docstatus": 1, "establecimiento": establecimiento, "fecha_hora": ["between", _rango(ctx)]},
		fields=["pidio_cotizacion", "cliente_compro", "count(name) as n"],
		group_by="pidio_cotizacion, cliente_compro",
	)
	return {
		"visitas": sum(int(f.n) for f in filas),
		"cotizaron": sum(int(f.n) for f in filas if f.pidio_cotizacion == SI),
		"compraron": sum(int(f.n) for f in filas if f.cliente_compro == SI),
	}


def cotizaciones_abiertas(usuarios: list[str], t, company: str | None, hoy) -> list:
	"""Cotizaciones enviadas, abiertas (status Open) y vigentes hoy, del modelo del tablero."""
	if not usuarios:
		return []
	filtros = {
		"docstatus": 1,
		"status": "Open",
		"owner": ["in", usuarios],
		"sales_model": ["in", list(t.sales_models)],
		"valid_till": [">=", hoy],
	}
	if company:
		filtros["company"] = company
	return frappe.get_all(
		"Quotation",
		filters=filtros,
		fields=[
			"name",
			"owner",
			"customer_name",
			"party_name",
			"base_grand_total",
			"transaction_date",
			"valid_till",
			"opportunity",
		],
		limit_page_length=0,
	)


def _filtros_ciclo(usuarios: list[str], company: str | None, tipo: str, hoy) -> dict:
	filtros = {"owner": ["in", usuarios]}
	if company:
		filtros["company"] = company
	if tipo == "vencidas":
		# Vencidas sin orden de venta: status Open o Expired (Ordered ya tiene orden).
		filtros.update({"docstatus": 1, "status": ["in", ["Open", "Expired"]], "valid_till": ["<", hoy]})
	else:
		filtros["docstatus"] = 0
	return filtros


def resumen_ciclo(usuarios: list[str], company: str | None, hoy) -> dict:
	"""Por asesor: conteo, monto y fecha de la más antigua de vencidas y borradores."""
	resultado = {"vencidas": {}, "borradores": {}}
	if not usuarios:
		return resultado
	for tipo in resultado:
		for f in frappe.get_all(
			"Quotation",
			filters=_filtros_ciclo(usuarios, company, tipo, hoy),
			fields=[
				"owner",
				"count(name) as cantidad",
				"sum(base_grand_total) as monto",
				"min(transaction_date) as desde",
			],
			group_by="owner",
			limit_page_length=0,
		):
			resultado[tipo][f.owner] = {
				"cantidad": int(f.cantidad or 0),
				"monto": flt(f.monto),
				"desde": str(f.desde) if f.desde else None,
			}
	return resultado


def lista_ciclo(usuarios: list[str], company: str | None, tipo: str, hoy) -> list:
	"""Cotizaciones vencidas o en borrador, las de mayor monto primero."""
	if not usuarios:
		return []
	return frappe.get_all(
		"Quotation",
		filters=_filtros_ciclo(usuarios, company, tipo, hoy),
		fields=[
			"name",
			"owner",
			"customer_name",
			"party_name",
			"base_grand_total",
			"transaction_date",
			"valid_till",
			"opportunity",
			"status",
		],
		order_by="base_grand_total desc",
		limit_page_length=0,
	)


def candidatas_de_visitas(visitas: list, t) -> dict[str, list]:
	"""Visita -> oportunidades del tablero del mismo asesor, creadas entre el día de la visita y
	``DIAS_CANDIDATAS_VISITA`` días después, sin visita ligada (para vincular en lugar de crear)."""
	if not visitas:
		return {}
	desde = min(getdate(v.fecha_hora) for v in visitas)
	hasta = add_days(max(getdate(v.fecha_hora) for v in visitas), DIAS_CANDIDATAS_VISITA)
	usuarios = list({v.asesor for v in visitas})
	oportunidades = frappe.get_all(
		"Opportunity",
		filters=[
			["Opportunity", "sales_model", "in", list(t.sales_models)],
			["Opportunity", "establecimiento_lista", "in", list(t.establecimientos)],
			["Opportunity", "creation", "between", [datetime.combine(desde, time.min), datetime.combine(hasta, time.max)]],
			["Opportunity", "custom_visit_log", "is", "not set"],
		],
		or_filters=[
			["Opportunity", "owner", "in", usuarios],
			["Opportunity", "asesor_comercial_user_id", "in", usuarios],
		],
		fields=["name", "customer_name", "party_name", "title", "creation", "owner", "asesor_comercial_user_id"],
		order_by="creation asc",
		limit_page_length=0,
	)
	resultado = defaultdict(list)
	for v in visitas:
		dia = getdate(v.fecha_hora)
		for o in oportunidades:
			if v.asesor in (o.owner, o.asesor_comercial_user_id) and dia <= getdate(o.creation) <= add_days(
				dia, DIAS_CANDIDATAS_VISITA
			):
				resultado[v.name].append(o)
	return resultado


def visita_de_cotizacion(q):
	"""Visita pendiente de una cotización sin oportunidad: del mismo asesor (``owner`` de la
	cotización), que pidió cotización, sin oportunidad, entre ``DIAS_CANDIDATAS_VISITA`` días
	antes de la cotización y su fecha. La más cercana a la cotización; None si no hay.

	Visit Log no guarda el cliente, por eso se busca por asesor y fecha.
	get_all: la cotización ya se verificó; solo se busca la visita de su asesor.
	"""
	if q.get("opportunity") or not q.get("transaction_date"):
		return None
	dia = getdate(q.transaction_date)
	visitas = frappe.get_all(
		"Visit Log",
		filters={
			"docstatus": 1,
			"asesor": q.owner,
			"pidio_cotizacion": SI,
			"from_opportunity": ["is", "not set"],
			"fecha_hora": [
				"between",
				[datetime.combine(add_days(dia, -DIAS_CANDIDATAS_VISITA), time.min), datetime.combine(dia, time.max)],
			],
		},
		fields=[
			"name",
			"asesor",
			"fecha_hora",
			"source",
			"establecimiento",
			"custom_tipo_tercero",
			"custom_empresa",
			"comentario",
		],
		order_by="fecha_hora desc",
		limit_page_length=1,
	)
	return visitas[0] if visitas else None


# Antigüedad de las cotizaciones vencidas en «Cerrar el ciclo» (días desde que vencieron).
GRUPOS_ANTIGUEDAD = (("menos_30", 29), ("30_90", 90))
GRUPO_MAS_ANTIGUO = "mas_90"


def grupo_antiguedad(dias_vencida: int) -> str:
	"""menos_30 (0–29 días), 30_90 (30–90) o mas_90 (más de 90)."""
	return next((clave for clave, tope in GRUPOS_ANTIGUEDAD if dias_vencida <= tope), GRUPO_MAS_ANTIGUO)


# ---------------------------------------------------------------------------
# Cálculos
# ---------------------------------------------------------------------------


def dias_sin_contacto(cotizacion, ultima_actividad, hoy) -> int:
	"""Hoy − la fecha más reciente entre la cotización y la última actividad de su oportunidad."""
	ultima = getdate(cotizacion.transaction_date)
	if ultima_actividad and ultima_actividad.get("created_on"):
		ultima = max(ultima, getdate(ultima_actividad.created_on))
	return max(0, (getdate(hoy) - ultima).days)


def proyeccion(facturado: float, ctx) -> float:
	"""Facturado ÷ días transcurridos × días del mes."""
	transcurridos = (ctx.dia_de_corte - ctx.desde).days + 1
	total = (ctx.hasta - ctx.desde).days + 1
	return facturado / transcurridos * total if transcurridos > 0 else 0


def estado_de(facturado: float, meta: float, ctx, ventas_propias: bool = False) -> dict:
	if ventas_propias:
		return {"clave": None, "color": None, "texto": _("Ventas propias · sin meta individual")}
	return ritmo(facturado, meta, ctx.fraccion_del_mes, ctx.dias_transcurridos)


def _embudo(visitas: list) -> dict:
	return {
		"visitas": len(visitas),
		"cotizaron": sum(1 for v in visitas if v.pidio_cotizacion == SI),
		"compraron": sum(1 for v in visitas if v.cliente_compro == SI),
	}


def _cierre(embudo: dict) -> float | None:
	return round(embudo["compraron"] / embudo["visitas"] * 100, 1) if embudo["visitas"] else None


def lista_de_hoy(cotizaciones: list, cfg, hoy, nombre_de: dict) -> tuple[list, list]:
	"""(vigentes por atender, más de 14 días sin contacto). Rojo primero y, dentro de cada
	color, más días arriba."""
	ultimas = consultas.ultimas_actividades(list({q.opportunity for q in cotizaciones if q.opportunity}))
	manana = add_days(getdate(hoy), 1)
	lista, viejas = [], []
	for q in cotizaciones:
		dias = dias_sin_contacto(q, ultimas.get(q.opportunity), hoy)
		fila = {
			"name": q.name,
			"cliente": q.customer_name or q.party_name,
			"monto": flt(q.base_grand_total),
			"dias": dias,
			"oportunidad": q.opportunity,
			"asesor": nombre_de.get(q.owner, ""),
			"usuario": q.owner,
			"valid_till": str(q.valid_till),
			"vence_manana": getdate(q.valid_till) == manana,
		}
		if dias > DIAS_ROJO_MAX:
			viejas.append(fila)
			continue
		fila["semaforo"] = semaforo_dias(dias, cfg.dias_verde_max, cfg.dias_amarillo_max)
		lista.append(fila)
	lista.sort(key=lambda f: (ORDEN_SEMAFORO[f["semaforo"]["clave"]], -f["dias"], -f["monto"]))
	viejas.sort(key=lambda f: -f["monto"])
	return lista, viejas


def fila_visita(v, candidatas: list, nombre_de: dict, hoy) -> dict:
	return {
		"name": v.name,
		"fecha_hora": str(v.fecha_hora),
		"cuando": f"{fecha_corta(v.fecha_hora, hoy)} · {get_datetime(v.fecha_hora).strftime('%H:%M')}",
		"asesor": nombre_de.get(v.asesor, ""),
		"source": v.source,
		"establecimiento": v.establecimiento,
		"tipo_tercero": v.custom_tipo_tercero,
		"tercero": v.custom_empresa,
		"comentario": v.comentario,
		"candidatas": [
			{
				"name": o.name,
				"cliente": o.customer_name or o.title or o.party_name,
				"creada": fecha_corta(o.creation, hoy),
			}
			for o in candidatas
		],
	}


def _usuarios(asesores: list) -> list[str]:
	"""Usuarios de los asesores: el de su empleado y el «User» de sus Sales Person."""
	return list(dict.fromkeys(u for a in asesores for u in a.usuarios))


def _nombres_por_usuario(asesores: list) -> dict[str, str]:
	"""Usuario -> nombre del asesor; si un usuario está en varios Sales Person, todos los nombres."""
	nombres = defaultdict(list)
	for a in asesores:
		for u in a.usuarios:
			if a.nombre not in nombres[u]:
				nombres[u].append(a.nombre)
	return {u: " / ".join(n) for u, n in nombres.items()}


# ---------------------------------------------------------------------------
# Respuesta
# ---------------------------------------------------------------------------


def construir(t, ctx, asesores: list, vista_tienda: bool, ocultos: list = ()) -> dict:
	"""``ocultos``: jefes de la tienda que el jefe que mira no ve (``Alcance.ocultos``); sus
	ventas suman al facturado de la tienda, sin sus facturas ni su detalle."""
	cfg = t.etapas
	hoy = ctx.hoy
	usuarios = _usuarios(asesores)
	nombre_de = _nombres_por_usuario(asesores)

	por_asesor = {}
	filas_asesores = []
	for a in asesores:
		# Para la meta no cuentan las facturas marcadas «No suma a la meta» ni las de otra tienda.
		filas = _filas(a, t, ctx)
		filas_asesores.extend(filas)
		facturas = [f for f in filas if f.cuenta_meta]
		meta = sum(metas.meta_por_modelo(a.sales_persons_de_meta, t.tipo_meta, ctx.desde, ctx.hasta, ctx.company).values())
		por_asesor[a.usuario] = {"facturado": sum(f.monto for f in facturas), "facturas": sorted({f.name for f in facturas}), "meta": meta}

	visitas = visitas_del_mes(usuarios, ctx)

	cotizaciones = cotizaciones_abiertas(usuarios, t, ctx.company, hoy)
	lista, viejas = lista_de_hoy(cotizaciones, cfg, hoy, nombre_de)
	ciclo = resumen_ciclo(usuarios, ctx.company, hoy)

	sin_oportunidad = [v for v in visitas if v.pidio_cotizacion == SI and not v.from_opportunity]
	candidatas = candidatas_de_visitas(sin_oportunidad, t)

	# Indicadores del alcance (un asesor o toda la tienda).
	facturado = sum(d["facturado"] for d in por_asesor.values())
	nombres_facturado = sorted({n for d in por_asesor.values() for n in d["facturas"]})
	if vista_tienda:
		# La tienda: todas sus facturas, las venda quien las venda (también un asesor de otra
		# tienda). De los jefes que no se ven suman los montos, no sus documentos.
		de_ocultos = [f for a in ocultos for f in _filas(a, t, ctx)]
		de_tienda = ventas.facturas_de_la_tienda(t, ctx.establecimiento, filas_asesores + de_ocultos, ctx.desde, ctx.hasta)
		facturado = sum(f.monto for f in de_tienda)
		sps_ocultos = {sp for a in ocultos for sp in a.sales_persons_de_ventas}
		nombres_facturado = sorted({f.name for f in de_tienda if f.sales_person not in sps_ocultos})
		meta_tienda = metas.meta_de_tienda(t, ctx.establecimiento, ctx.desde, ctx.hasta, ctx.company)
		meta = sum(meta_tienda.values()) if meta_tienda is not None else sum(d["meta"] for d in por_asesor.values())
		ventas_propias = False
	else:
		meta = sum(d["meta"] for d in por_asesor.values())
		ventas_propias = len(asesores) == 1 and asesores[0].ventas_propias
	embudo = _embudo(visitas)
	tienda = embudo_de_tienda(ctx.establecimiento, ctx) if ctx.establecimiento else None
	proy = proyeccion(facturado, ctx)

	def suma_ciclo(tipo, campo):
		return sum(v[campo] for u, v in ciclo[tipo].items() if u in usuarios)

	def ciclo_de(a, tipo):
		filas = [v for u, v in ciclo[tipo].items() if u in a.usuarios]
		return {"cantidad": sum(v["cantidad"] for v in filas), "monto": sum(v.get("monto", 0) for v in filas)}

	def mas_antigua(tipo):
		fechas = [v["desde"] for u, v in ciclo[tipo].items() if u in usuarios and v["desde"]]
		return min(fechas) if fechas else None

	resumen = []
	if vista_tienda:
		for a in asesores:
			d = por_asesor[a.usuario]
			e = _embudo([v for v in visitas if v.asesor in a.usuarios])
			suyas = [f for f in lista if f["usuario"] in a.usuarios]
			resumen.append(
				{
					"empleado": a.empleado,
					"nombre": a.nombre,
					"usuarios": a.usuarios,
					"ventas_propias": a.ventas_propias,
					"facturado": d["facturado"],
					"meta": d["meta"],
					"porcentaje": round(d["facturado"] / d["meta"] * 100) if d["meta"] else None,
					"estado": estado_de(d["facturado"], d["meta"], ctx, a.ventas_propias),
					"proyeccion": proyeccion(d["facturado"], ctx),
					"embudo": e,
					"cierre": _cierre(e),
					"lista": len(suyas),
					"rojas": sum(1 for f in suyas if f["semaforo"]["clave"] == "rojo"),
					"vencidas": ciclo_de(a, "vencidas"),
					"borradores": ciclo_de(a, "borradores")["cantidad"],
					"visitas_sin_oportunidad": sum(1 for v in sin_oportunidad if v.asesor in a.usuarios),
				}
			)

	return {
		"indicadores": {
			"meta": meta,
			"facturado": facturado,
			"porcentaje": round(facturado / meta * 100) if meta else None,
			"ritmo": round(ctx.fraccion_del_mes * 100),
			"estado": estado_de(facturado, meta, ctx, ventas_propias),
			"ventas_propias": ventas_propias,
			"proyeccion": proy,
			"proyeccion_porcentaje": round(proy / meta * 100) if meta else None,
			"falta_proyectado": max(0, meta - proy) if meta else None,
			"embudo": embudo,
			"cierre": _cierre(embudo),
			"cierre_tienda": _cierre(tienda) if tienda else None,
			"cierre_industria": list(CIERRE_INDUSTRIA),
			"dia": (ctx.dia_de_corte - ctx.desde).days + 1,
			"dias_mes": (ctx.hasta - ctx.desde).days + 1,
			# Registros que forman cada número (cada número abre su lista en ERPNext).
			"nombres": {
				"facturado": nombres_facturado,
				"visitas": [v.name for v in visitas],
				"cotizaron": [v.name for v in visitas if v.pidio_cotizacion == SI],
				"compraron": [v.name for v in visitas if v.cliente_compro == SI],
			},
		},
		"lista": lista,
		"semaforo_dias": {"verde": cfg.dias_verde_max, "amarillo": cfg.dias_amarillo_max, "rojo": DIAS_ROJO_MAX},
		"ciclo": {
			"vencidas": {
				"cantidad": suma_ciclo("vencidas", "cantidad"),
				"monto": suma_ciclo("vencidas", "monto"),
				"desde": mas_antigua("vencidas"),
			},
			"borradores": {"cantidad": suma_ciclo("borradores", "cantidad"), "desde": mas_antigua("borradores")},
			"viejas": {"cantidad": len(viejas), "monto": sum(f["monto"] for f in viejas)},
		},
		"visitas_sin_oportunidad": [fila_visita(v, candidatas.get(v.name, []), nombre_de, hoy) for v in sin_oportunidad],
		"resumen": resumen,
		"vista_tienda": vista_tienda,
	}


def _filas(a, t, ctx) -> list:
	"""Facturas del mes atribuidas al asesor; ``cuenta_meta`` según la tienda que se ve."""
	return ventas.facturas_atribuidas(
		a.sales_persons_de_ventas,
		a.usuario,
		ctx.company,
		ctx.desde,
		ctx.hasta,
		t.modelo_por_defecto,
		tiendas_meta=t.tiendas_de_meta(ctx.establecimiento),
	)


def detalle_ciclo(t, ctx, asesores: list, tipo: str) -> list:
	"""Filas de «Cerrar el ciclo» para actuar sobre cada una (renovar o perder, enviar o eliminar)."""
	usuarios = _usuarios(asesores)
	nombre_de = _nombres_por_usuario(asesores)
	if tipo == "viejas":
		_lista, viejas = lista_de_hoy(cotizaciones_abiertas(usuarios, t, ctx.company, ctx.hoy), t.etapas, ctx.hoy, nombre_de)
		return viejas
	if tipo not in ("vencidas", "borradores"):
		frappe.throw(_("Tipo desconocido: {0}").format(tipo))
	filas = []
	for q in lista_ciclo(usuarios, ctx.company, tipo, ctx.hoy):
		fila = {
			"name": q.name,
			"cliente": q.customer_name or q.party_name,
			"monto": flt(q.base_grand_total),
			"fecha": str(q.transaction_date) if q.transaction_date else None,
			"valid_till": str(q.valid_till) if q.valid_till else None,
			"oportunidad": q.opportunity,
			"asesor": nombre_de.get(q.owner, ""),
			"usuario": q.owner,
		}
		if tipo == "vencidas" and q.valid_till:
			fila["grupo"] = grupo_antiguedad((getdate(ctx.hoy) - getdate(q.valid_till)).days)
		filas.append(fila)
	return filas
