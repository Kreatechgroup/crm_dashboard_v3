"""Actividad comercial del mes (pestaña «Actividad»): visitas a showroom y prospecciones
(Visit Log), test drives, leads y actividades de oportunidades de cada asesor, contra sus
metas de la Tabla de metas (``ConfigTablero.metas_actividad``) y comparadas con el mes anterior.

- Visit Log: enviados, del asesor que atiende (``asesor``), por ``fecha_hora``; sin los
  marcados «Is Test». La meta «Visit Log» cuenta showroom y prospección.
- Test Drive: enviados, del asesor responsable (``asesor``), por ``date_time``; los
  cancelados o denegados se muestran, pero no cuentan para la meta.
- Lead: del dueño del lead (``lead_owner``), por fecha de creación.
- Opportunity Activity: creadas por el asesor (``owner``), por fecha de creación.

get_all: son los documentos de los propios asesores (usuarios ya validados por
common/alcance.py); los asesores no siempre tienen permiso de lectura sobre Visit Log, Test
Drive o la Tabla de metas. Cada número abre luego la lista de ERPNext con sus permisos normales.
"""

from collections import defaultdict
from datetime import datetime, time

import frappe
from frappe import _
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate

from crm_dashboard_v3.crm_tableros.common import metas
from crm_dashboard_v3.crm_tableros.common.formato import ritmo

SI = "Si"
PROSPECCION = "Prospección"
# Estados de Test Drive que no cuentan para la meta (el test drive no se hizo).
TEST_DRIVE_SIN_META = ("Cancelado", "Denegada")
SIN_DATO = "Sin dato"


def construir(t, ctx, asesores: list, vista_tienda: bool) -> dict:
	"""Una tarjeta por asesor elegido; en la vista de tienda, primero «Toda la tienda»."""
	inicio_ant = get_first_day(add_months(ctx.desde, -1))
	fin_ant = get_last_day(inicio_ant)
	usuarios = list(dict.fromkeys(u for a in asesores for u in a.usuarios))
	docs = documentos(usuarios, ctx.desde, ctx.hasta)
	docs_ant = documentos(usuarios, inicio_ant, fin_ant)
	por_asesor = [
		_tarjeta(a.nombre, a.empleado, a.usuarios, docs, docs_ant, metas_de_actividad(t, list(a.sales_persons), ctx), ctx)
		for a in asesores
	]
	tarjetas = []
	if vista_tienda:
		meta_tienda = defaultdict(float)
		for tarjeta in por_asesor:
			for clave, m in tarjeta["metricas"].items():
				if "meta" in m:
					meta_tienda[clave] += flt(m["meta"])
		tarjetas.append(_tarjeta(_("Toda la tienda"), None, usuarios, docs, docs_ant, meta_tienda, ctx))
	tarjetas.extend(por_asesor)
	return {
		"actividad": {
			"tarjetas": tarjetas,
			"vista_tienda": vista_tienda,
			"mes_anterior": inicio_ant.strftime("%Y-%m"),
		}
	}


def documentos(usuarios: list[str], desde, hasta) -> dict[str, list]:
	"""Documentos del periodo de los usuarios, por tipo."""
	if not usuarios:
		return {"visitas": [], "test_drives": [], "leads": [], "actividades": []}
	rango = [datetime.combine(getdate(desde), time.min), datetime.combine(getdate(hasta), time.max)]
	visitas = frappe.get_all(
		"Visit Log",
		filters={"docstatus": 1, "asesor": ["in", usuarios], "fecha_hora": ["between", rango]},
		fields=[
			"name",
			"asesor as usuario",
			"custom_tipo_de_visita as tipo",
			"pidio_cotizacion",
			"cliente_compro",
			"custom_resultado_visita as resultado",
			"custom_fecha_seguimiento as seguimiento",
			"test_doc",
		],
		limit_page_length=0,
	)
	test_drives = frappe.get_all(
		"Test Drive",
		filters={"docstatus": 1, "asesor": ["in", usuarios], "date_time": ["between", rango]},
		fields=["name", "asesor as usuario", "status"],
		limit_page_length=0,
	)
	leads = frappe.get_all(
		"Lead",
		filters={"lead_owner": ["in", usuarios], "creation": ["between", rango]},
		fields=["name", "lead_owner as usuario", "status"],
		limit_page_length=0,
	)
	actividades = frappe.get_all(
		"Opportunity Activity",
		filters={"owner": ["in", usuarios], "creation": ["between", rango]},
		fields=["name", "owner as usuario", "activity_type as tipo"],
		limit_page_length=0,
	)
	return {
		"visitas": [v for v in visitas if not v.test_doc],
		"test_drives": test_drives,
		"leads": leads,
		"actividades": actividades,
	}


def metas_de_actividad(t, sales_persons: list[str], ctx) -> dict[str, float]:
	"""Métrica -> meta del mes de los Sales Person del asesor en la empresa y tienda del tablero.

	Si un Sales Person tiene varias metas abiertas del mismo tipo, vale la de fecha de inicio
	más reciente (las viejas sin fecha de fin no se suman)."""
	resultado = {}
	for clave, tipo in t.metas_actividad:
		vigentes = metas.metas_vigentes(sales_persons, tipo, ctx.desde, ctx.hasta, ctx.company, ctx.establecimiento)
		ultima = {}
		for m in sorted(vigentes, key=lambda x: getdate(x.date_from)):
			ultima[m.asesor] = flt(m.valor_deseado)
		resultado[clave] = sum(ultima.values())
	return resultado


def _grupo(lista) -> dict:
	return {"cantidad": len(lista), "nombres": [x.name for x in lista]}


def _por_valor(lista, campo) -> list[dict]:
	grupos = defaultdict(list)
	for x in lista:
		grupos[x.get(campo) or SIN_DATO].append(x)
	return sorted(
		({"valor": valor, **_grupo(filas)} for valor, filas in grupos.items()), key=lambda g: (-g["cantidad"], g["valor"])
	)


def metricas(usuarios, docs: dict, hoy) -> dict:
	"""Conteos de los documentos de ``usuarios`` (sin meta)."""
	us = set(usuarios)
	visitas = [v for v in docs["visitas"] if v.usuario in us]
	prospecciones = [v for v in visitas if v.tipo == PROSPECCION]
	showroom = [v for v in visitas if v.tipo != PROSPECCION]
	test_drives = [x for x in docs["test_drives"] if x.usuario in us]
	hechos = [x for x in test_drives if x.status not in TEST_DRIVE_SIN_META]
	leads = [x for x in docs["leads"] if x.usuario in us]
	actividades = [x for x in docs["actividades"] if x.usuario in us]
	pasados = [v for v in prospecciones if v.seguimiento and getdate(v.seguimiento) < getdate(hoy)]
	return {
		"visitas": {
			**_grupo(visitas),
			"showroom": _grupo(showroom),
			"cotizaron": _grupo([v for v in showroom if v.pidio_cotizacion == SI]),
			"compraron": _grupo([v for v in showroom if v.cliente_compro == SI]),
		},
		"prospecciones": {
			**_grupo(prospecciones),
			"por_resultado": _por_valor(prospecciones, "resultado"),
			"seguimiento_pasado": _grupo(pasados),
		},
		"test_drives": {**_grupo(hechos), "por_estado": _por_valor(test_drives, "status")},
		"leads": {**_grupo(leads), "por_estado": _por_valor(leads, "status")},
		"actividades": {**_grupo(actividades), "por_tipo": _por_valor(actividades, "tipo")},
	}


def _tarjeta(nombre, empleado, usuarios, docs, docs_ant, meta: dict, ctx) -> dict:
	actual = metricas(usuarios, docs, ctx.hoy)
	anterior = metricas(usuarios, docs_ant, ctx.hoy)
	for clave, m in actual.items():
		m["anterior"] = anterior[clave]["cantidad"]
		if clave in meta:
			m["meta"] = meta[clave]
			m["porcentaje"] = round(m["cantidad"] / meta[clave] * 100) if meta[clave] else None
			m["estado"] = ritmo(m["cantidad"], meta[clave], ctx.fraccion_del_mes)
	return {"nombre": nombre, "empleado": empleado, "es_tienda": empleado is None, "metricas": actual}
