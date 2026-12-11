"""Puntualidad del asesor en el Consolidado, leída del reporte «Puntualidad Asesores».

El reporte (Script Report de RR. HH.: Horario Asesor + Employee Checkin + Leave Application)
es la única fuente: aquí no se recalcula nada, solo se ejecuta con el empleado y el mes del
tablero y se toma su resumen y los días con incidencia. Si cambian sus reglas, el tablero
las toma solas.

El script se ejecuta como el usuario de la sesión, sin el chequeo de rol del reporte ni el
permiso «Reporte» de Employee Checkin: el alcance del tablero ya limita a qué empleado se
pide (el asesor solo a sí mismo) y el propio script limita por usuario (asesor: su empleado;
jefe: su marca y empresa). Abrir el reporte completo sí exige esos permisos (``puede_abrir``).
"""

from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import getdate

# Columnas de cada día con incidencia que se muestran en la tarjeta.
CAMPOS_DIA = (
	"fecha",
	"dia",
	"entrada_prog",
	"entrada_real",
	"min_tarde",
	"salida_prog",
	"salida_real",
	"min_temprano",
	"min_exceso",
	"incidencias",
)


def del_empleado(reporte: str, empleado: str, desde, hasta, hoy) -> dict | None:
	"""Resumen e incidencias de ``empleado`` entre ``desde`` y ``hasta`` (hasta hoy).

	None si el tablero no usa el reporte, no existe o el periodo aún no empieza.
	"""
	if not reporte or not empleado or getdate(desde) > getdate(hoy):
		return None
	if not frappe.db.exists("Report", reporte):
		return None
	hasta = min(getdate(hasta), getdate(hoy))
	filtros = {"from_date": str(getdate(desde)), "to_date": str(hasta), "employee": empleado}
	doc = frappe.get_doc("Report", reporte)
	try:
		res = doc.execute_script_report(filtros)
	except Exception:
		frappe.log_error(title=f"CRM tableros · reporte {reporte}", reference_doctype="Report", reference_name=reporte)
		return {"error": _("No se pudo leer la puntualidad. Avisa a sistemas.")}

	filas = [f for f in (_parte(res, 1) or []) if isinstance(f, dict) and f.get("employee") == empleado]
	return {
		"desde": filtros["from_date"],
		"hasta": filtros["to_date"],
		"dias": len(filas),
		"sin_horario": not filas,
		"resumen": _resumen(_parte(res, 4)) if filas else [],
		"incidencias": [{c: f.get(c) for c in CAMPOS_DIA} for f in filas if f.get("incidencias")],
		"puede_abrir": bool(doc.is_permitted() and frappe.has_permission("Employee Checkin", "report")),
		"url": f"/app/query-report/{quote(reporte)}?{urlencode(filtros)}",
	}


def _parte(res, i):
	return res[i] if isinstance(res, (list, tuple)) and len(res) > i else None


def _resumen(summary) -> list[dict]:
	"""El ``report_summary`` del reporte: etiqueta, valor, tipo e indicador (color)."""
	return [
		{
			"etiqueta": s.get("label"),
			"valor": s.get("value"),
			"tipo": s.get("datatype"),
			"indicador": (s.get("indicator") or "").lower(),
		}
		for s in summary or []
		if isinstance(s, dict) and s.get("label")
	]
