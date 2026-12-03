"""ToDos automáticos de las oportunidades de los tableros (especificación §4.3, criterio 5).

1. Client Script «Opportunity-Client»: al guardar, ``assignUser`` crea un ToDo para el
   creador (y para el asesor comercial). En las oportunidades de un tablero deja de
   asignar; en las demás empresas sigue igual. ``shareUser`` no se toca.
2. Assignment Rule «Oportunidades de Proyectos Aura Rodriguez»: se desactiva.
3. Cierra (status «Closed») los ToDos abiertos de oportunidades de los tableros que
   creó esa asignación automática («Asignación para Opportunity…» o la regla). Los
   ToDos manuales y los de otras empresas no se tocan. Escritura directa, sin
   notificaciones; recalcula ``_assign`` de cada oportunidad.

Respaldos como archivos privados («respaldo_crm_tableros_todos_…»). Se ejecuta a mano:

    bench --site <sitio> execute crm_dashboard_v3.crm_tableros.migracion.todos.simular
    bench --site <sitio> execute crm_dashboard_v3.crm_tableros.migracion.todos.aplicar --kwargs "{'confirmar':True}"
    bench --site <sitio> execute crm_dashboard_v3.crm_tableros.migracion.todos.revertir --kwargs "{'confirmar':True}"
"""

import json
import re
from collections import Counter

import frappe

from crm_dashboard_v3.crm_tableros.common.tableros import todos as tableros
from crm_dashboard_v3.crm_tableros.migracion.scripts_erp import (
	CLIENT_SCRIPT,
	PREFIJO_RESPALDO,
	_respaldar,
	_ultimo_respaldo,
)

REGLA = "Oportunidades de Proyectos Aura Rodriguez"
TEXTO_ASIGNACION = "Asignaci_n para Opportunity"  # «_» = cualquier letra (Asignación / Asignacion)
MARCA = "// crm_tableros: ToDos"
RESPALDO_SCRIPT = f"todos_{CLIENT_SCRIPT}"
RESPALDO_REGLA = "todos_regla"
RESPALDO_CERRADOS = "todos_cerrados"
LOTE = 500

# Declaración de la función que crea la asignación en el Client Script.
PATRON_ASSIGN = re.compile(r"function assignUser\s*\(\s*as_to\s*,\s*description\s*,\s*date\s*,\s*priority\s*\)\s*\{")
ENVOLTURA = (
	"function assignUser(as_to, description, date, priority) {\n"
	"    " + MARCA + " · en las oportunidades de los tableros CRM no se asigna (crm_dashboard_v3).\n"
	"    frappe.call({\n"
	'        method: "crm_dashboard_v3.crm_tableros.common.api.es_de_tablero",\n'
	"        args: { nombre: cur_frm.doc.name },\n"
	"    }).then((r) => {\n"
	"        if (!r.message) _crm_assignUser(as_to, description, date, priority);\n"
	"    });\n"
	"}\n\n"
	"function _crm_assignUser(as_to, description, date, priority) {"
)


# ---------------------------------------------------------------------------
# Reglas puras
# ---------------------------------------------------------------------------


def script_nuevo(actual: str) -> str | None:
	"""Script con la asignación condicionada, o None si ya está aplicado o no se encontró."""
	if MARCA in actual or len(PATRON_ASSIGN.findall(actual)) != 1:
		return None
	return PATRON_ASSIGN.sub(lambda _m: ENVOLTURA, actual, count=1)


def script_original(actual: str) -> str | None:
	"""Quita la envoltura (deja el resto del script como esté), o None si no la tiene."""
	if ENVOLTURA not in actual:
		return None
	return actual.replace(ENVOLTURA, "function assignUser(as_to, description, date, priority) {", 1)


def asignados(allocated_to_abiertos: list[str]) -> str:
	"""Valor de ``_assign`` como lo deja Frappe (ToDo.update_in_reference): JSON, más reciente primero."""
	return json.dumps(list(reversed(allocated_to_abiertos)))


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


def _condicion_tableros() -> tuple[str, list]:
	"""SQL que dice si la oportunidad ``o`` es de algún tablero (desde ConfigTablero)."""
	partes, valores = [], []
	for t in tableros():
		est, mod = list(t.establecimientos), list(t.sales_models)
		partes.append(
			f"(o.establecimiento_lista in ({', '.join(['%s'] * len(est))}) "
			f"and o.sales_model in ({', '.join(['%s'] * len(mod))}))"
		)
		valores += est + mod
	return "(" + " or ".join(partes) + ")", valores


def a_cerrar() -> list[dict]:
	"""ToDos abiertos de oportunidades de los tableros creados por la asignación automática."""
	condicion, valores = _condicion_tableros()
	return frappe.db.sql(
		f"""
		select t.name, t.allocated_to, t.reference_name, o.establecimiento_lista
		from `tabToDo` t
		join `tabOpportunity` o on o.name = t.reference_name
		where t.reference_type = 'Opportunity' and t.status = 'Open'
			and (t.description like %s or t.assignment_rule = %s)
			and {condicion}
		order by t.name
		""",
		[f"%{TEXTO_ASIGNACION}%", REGLA, *valores],
		as_dict=True,
	)


def _recalcular_asignados(oportunidades: set[str]):
	for nombre in oportunidades:
		abiertos = frappe.get_all(
			"ToDo",
			filters={
				"reference_type": "Opportunity",
				"reference_name": nombre,
				"status": ("not in", ("Cancelled", "Closed")),
				"allocated_to": ("is", "set"),
			},
			pluck="allocated_to",
			order_by="creation asc",
		)
		frappe.db.set_value("Opportunity", nombre, "_assign", asignados(abiertos), update_modified=False)


def _todos_los_cerrados() -> list[str]:
	"""ToDos cerrados por aplicar(), sumando todas sus ejecuciones (un respaldo por ejecución)."""
	archivos = frappe.get_all(
		"File",
		filters={"file_name": ["like", f"{PREFIJO_RESPALDO}{RESPALDO_CERRADOS}_%"], "is_private": 1},
		pluck="name",
	)
	nombres = set()
	for archivo in archivos:
		nombres.update(json.loads(frappe.get_doc("File", archivo).get_content() or "[]"))
	return sorted(nombres)


def _cambiar_status(nombres: list[str], status: str):
	for i in range(0, len(nombres), LOTE):
		lote = nombres[i : i + LOTE]
		frappe.db.sql(
			f"update `tabToDo` set status = %s where name in ({', '.join(['%s'] * len(lote))})",
			[status, *lote],
		)


# ---------------------------------------------------------------------------
# Simular / aplicar / revertir
# ---------------------------------------------------------------------------


def simular():
	"""Reporte de lo que haría aplicar(), sin escribir nada."""
	script = frappe.db.get_value("Client Script", CLIENT_SCRIPT, "script") or ""
	if MARCA in script:
		estado = "ya no asigna en las oportunidades de los tableros."
	elif script_nuevo(script):
		estado = "se condicionaría assignUser (no asigna en oportunidades de los tableros)."
	else:
		estado = "NO se encontró la función assignUser; no se cambiaría."
	print(f"Client Script «{CLIENT_SCRIPT}»: {estado}")

	regla = frappe.db.get_value("Assignment Rule", REGLA, "disabled")
	if regla is None:
		print(f"Assignment Rule «{REGLA}»: no existe.")
	else:
		print(f"Assignment Rule «{REGLA}»: {'ya desactivada' if regla else 'se desactivaría'}.")

	filas = a_cerrar()
	print(f"ToDos que se cerrarían: {len(filas)} en {len({f.reference_name for f in filas})} oportunidades")
	print("Por establecimiento:")
	for est, n in Counter(f.establecimiento_lista for f in filas).most_common():
		print(f"  {n:>5}  {est}")
	print("Por usuario:")
	for usuario, n in Counter(f.allocated_to for f in filas).most_common():
		print(f"  {n:>5}  {usuario}")
	print("Simulación: no se escribió nada.")


def aplicar(confirmar: bool = False):
	if not confirmar:
		frappe.throw("Primero revisa simular(). Para aplicar, pasa confirmar=True.")
	cambios = []

	script = frappe.db.get_value("Client Script", CLIENT_SCRIPT, "script") or ""
	nuevo = script_nuevo(script)
	if nuevo:
		_respaldar(RESPALDO_SCRIPT, script)
		frappe.db.set_value("Client Script", CLIENT_SCRIPT, "script", nuevo)
		cambios.append(CLIENT_SCRIPT)

	if frappe.db.get_value("Assignment Rule", REGLA, "disabled") == 0:
		_respaldar(RESPALDO_REGLA, "0")
		regla = frappe.get_doc("Assignment Rule", REGLA)
		regla.disabled = 1
		regla.save(ignore_permissions=True)
		cambios.append(REGLA)

	filas = a_cerrar()
	if filas:
		nombres = [f.name for f in filas]
		_respaldar(RESPALDO_CERRADOS, json.dumps(nombres))
		_cambiar_status(nombres, "Closed")
		_recalcular_asignados({f.reference_name for f in filas})
		cambios.append(f"{len(nombres)} ToDos cerrados")

	frappe.clear_cache(doctype="Opportunity")
	frappe.db.commit()
	print(f"Aplicado: {cambios or 'nada (ya estaba aplicado)'}. Respaldos como archivos privados «respaldo_crm_tableros_todos_…».")


def revertir(confirmar: bool = False):
	if not confirmar:
		frappe.throw("Para revertir, pasa confirmar=True.")
	cambios = []

	script = frappe.db.get_value("Client Script", CLIENT_SCRIPT, "script") or ""
	original = script_original(script)
	if original is not None:
		frappe.db.set_value("Client Script", CLIENT_SCRIPT, "script", original)
		cambios.append(CLIENT_SCRIPT)

	if _ultimo_respaldo(RESPALDO_REGLA) == "0" and frappe.db.get_value("Assignment Rule", REGLA, "disabled") == 1:
		regla = frappe.get_doc("Assignment Rule", REGLA)
		regla.disabled = 0
		regla.save(ignore_permissions=True)
		cambios.append(REGLA)

	cerrados = _todos_los_cerrados()
	if cerrados:
		# Solo los que siguen cerrados (si alguien reabrió o borró uno, se respeta).
		siguen = frappe.get_all("ToDo", filters={"name": ("in", cerrados), "status": "Closed"}, fields=["name", "reference_name"])
		_cambiar_status([t.name for t in siguen], "Open")
		_recalcular_asignados({t.reference_name for t in siguen})
		cambios.append(f"{len(siguen)} ToDos reabiertos")

	frappe.clear_cache(doctype="Opportunity")
	frappe.db.commit()
	print(f"Revertido: {cambios or 'nada'}. Los archivos de respaldo se conservan.")
