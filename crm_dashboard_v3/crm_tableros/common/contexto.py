"""Contexto de sesión: usuario -> empleado, Sales Person(s), empresa, establecimiento y periodo.

- Un asesor ve solo su información: todos sus Sales Person activos juntos (en Plus, el de
  Proyectos, el de Retail y cualquier otro que se le cree después).
- Solo cuentan empleados activos (Employee.status = Active). Un Sales Person es del asesor si
  apunta a su empleado activo, o a su usuario cuando no tiene empleado.
- Un jefe (rol configurado en el tablero) ve la tienda completa y puede elegir
  a cada asesor.
"""

from dataclasses import dataclass, field
from datetime import date

import frappe
from frappe import _
from frappe.utils import add_months, get_first_day, get_last_day, getdate, nowdate

from crm_dashboard_v3.crm_tableros.common.formato import etiqueta_mes
from crm_dashboard_v3.crm_tableros.common.tableros import ConfigTablero

MESES_SELECCIONABLES = 6


@dataclass
class Asesor:
	empleado: str | None
	nombre: str
	usuario: str
	# Sales Person del asesor en el establecimiento: nombre -> modelo de venta.
	sales_persons: dict[str, str] = field(default_factory=dict)
	# Sales Person del mismo empleado en otras empresas o establecimientos (p. ej. Grupo
	# Creative): sus ventas cuentan para la meta del tablero, pero su meta no se suma
	# (es copia de la del establecimiento).
	otros_sales_persons: dict[str, str] = field(default_factory=dict)

	def sales_persons_de(self, modelo: str | None = None) -> list[str]:
		return [sp for sp, m in self.sales_persons.items() if modelo in (None, m)]

	@property
	def sales_persons_de_ventas(self) -> dict[str, str]:
		"""Sales Person cuyas ventas se atribuyen al asesor: los del tablero primero."""
		return {**self.sales_persons, **self.otros_sales_persons}


@dataclass
class Contexto:
	usuario: str
	nombre: str
	desde: date
	hasta: date
	hoy: date
	empleado: str | None = None
	company: str | None = None
	moneda: str | None = None
	establecimiento: str | None = None
	sales_persons: dict[str, str] = field(default_factory=dict)
	otros_sales_persons: dict[str, str] = field(default_factory=dict)
	es_jefe: bool = False
	establecimientos: list[str] = field(default_factory=list)
	mensaje: str | None = None

	@property
	def fraccion_del_mes(self) -> float:
		"""Parte del periodo transcurrida (1 para meses cerrados)."""
		corte = min(self.hoy, self.hasta)
		total = (self.hasta - self.desde).days + 1
		return max(0, (corte - self.desde).days + 1) / total

	@property
	def dia_de_corte(self) -> date:
		return min(self.hoy, self.hasta)

	def como_asesor(self) -> Asesor:
		return Asesor(
			self.empleado, self.nombre, self.usuario, dict(self.sales_persons), dict(self.otros_sales_persons)
		)


def periodo(mes: str | None = None) -> tuple[date, date]:
	"""Del día 1 al último día del mes (formato ``YYYY-MM``); por defecto el mes en curso."""
	hoy = getdate(nowdate())
	if not mes:
		return get_first_day(hoy), get_last_day(hoy)
	try:
		desde = getdate(f"{mes}-01")
	except Exception:
		frappe.throw(_("Mes inválido: {0}").format(mes))
	if desde > get_first_day(hoy):
		frappe.throw(_("No se puede consultar un mes futuro."))
	return desde, get_last_day(desde)


def meses_disponibles(cantidad: int = MESES_SELECCIONABLES) -> list[dict]:
	inicio = get_first_day(getdate(nowdate()))
	meses = []
	for i in range(cantidad):
		fecha = add_months(inicio, -i)
		meses.append({"valor": fecha.strftime("%Y-%m"), "etiqueta": etiqueta_mes(fecha)})
	return meses


ACTIVO = "Active"


def _empleados_del_usuario(usuario: str) -> list:
	"""Empleados ligados al usuario: primero los activos (un usuario puede tener más de uno)."""
	return frappe.get_all(
		"Employee",
		filters={"user_id": usuario},
		fields=["name", "employee_name", "status", "user_id"],
		order_by="status asc, modified desc",
	)


def _sales_persons_activos(empleados: list) -> list:
	"""Sales Person habilitados de esos empleados activos, con ``empleado`` = a quién pertenecen.

	Se toman todos, no solo los de Proyectos y Retail: un Sales Person que se cree después
	para el mismo asesor entra solo. Pertenece al empleado si apunta a él (``employee``), o a
	su usuario (``user``) cuando no tiene empleado. Uno que apunta a otro empleado (p. ej.
	inactivo) no cuenta aunque tenga el usuario.

	get_all: son los registros de los propios asesores; no siempre tienen permiso de lectura
	sobre Sales Person y sin esto no podrían ver su tablero (la vista de tienda ya validó al jefe).
	"""
	empleados = [e for e in empleados if e.get("status", ACTIVO) == ACTIVO]
	if not empleados:
		return []
	por_empleado = {e.name: e.name for e in empleados}
	por_usuario = {e.user_id: e.name for e in empleados if e.get("user_id")}
	or_filters = [["Sales Person", "employee", "in", list(por_empleado)]]
	if por_usuario:
		or_filters.append(["Sales Person", "user", "in", list(por_usuario)])
	sps = frappe.get_all(
		"Sales Person",
		filters={"enabled": 1, "is_group": 0},
		or_filters=or_filters,
		fields=["name", "company", "establecimiento", "employee", "user"],
		order_by="name asc",
	)
	resultado = []
	for s in sps:
		dueno = por_empleado.get(s.employee) if s.employee else por_usuario.get(s.user)
		if dueno:
			s.empleado = dueno
			resultado.append(s)
	return resultado


def _del_tablero(t: ConfigTablero, sps: list) -> list:
	return [s for s in sps if s.establecimiento in t.establecimientos]


def _mensaje_sin_sales_person(t: ConfigTablero, sps: list, empleados: list) -> str:
	"""Explica por qué el usuario no entra al tablero, con lo que sí se encontró."""
	tiendas = ", ".join(t.establecimientos)
	if sps:
		encontrados = "; ".join(f"{s.name} ({s.establecimiento or _('sin establecimiento')})" for s in sps)
		return _(
			"{0} es para los asesores de {1}. Tus Sales Person activos no tienen ese establecimiento: {2}. "
			"Si deberías verlo, pide que se corrija el establecimiento del Sales Person."
		).format(t.titulo, tiendas, encontrados)
	if empleados:
		return _(
			"{0} es para los asesores de {1}. No encontramos ningún Sales Person activo ligado a tu usuario "
			"ni a tu empleado ({2}). Pide que se ligue tu Sales Person a tu empleado."
		).format(t.titulo, tiendas, ", ".join(e.name for e in empleados))
	return _(
		"{0} es para los asesores de {1}. Tu usuario no está ligado a ningún empleado ni Sales Person."
	).format(t.titulo, tiendas)


def _mensaje_sin_empleado_activo(t: ConfigTablero, empleados: list) -> str:
	if not empleados:
		return _mensaje_sin_sales_person(t, [], [])
	return _(
		"{0} es para asesores con empleado activo. Tu empleado no está activo ({1}). "
		"Si deberías verlo, pide que se active tu empleado."
	).format(t.titulo, ", ".join(f"{e.name}: {e.status}" for e in empleados))


def obtener(t: ConfigTablero, mes: str | None = None, establecimiento: str | None = None, usuario=None) -> Contexto:
	usuario = usuario or frappe.session.user
	desde, hasta = periodo(mes)
	todos_los_empleados = _empleados_del_usuario(usuario)
	empleados = [e for e in todos_los_empleados if e.status == ACTIVO]
	empleado = empleados[0] if empleados else None
	nombre = (empleado and empleado.employee_name) or frappe.utils.get_fullname(usuario)
	sps = _sales_persons_activos(empleados)
	ctx = Contexto(
		usuario=usuario,
		nombre=nombre,
		desde=desde,
		hasta=hasta,
		hoy=getdate(nowdate()),
		empleado=empleado.name if empleado else None,
		es_jefe=es_jefe(t, usuario),
	)

	if ctx.es_jefe:
		ctx.establecimientos = establecimientos_con_asesores(t)
		if establecimiento and establecimiento not in ctx.establecimientos:
			frappe.throw(_("{0} no atiende el establecimiento {1}.").format(t.titulo, establecimiento))
		propios = [s.establecimiento for s in _del_tablero(t, sps)]
		ctx.establecimiento = establecimiento or next(
			(e for e in propios if e in ctx.establecimientos), next(iter(ctx.establecimientos), None)
		)
		if not ctx.establecimiento:
			ctx.mensaje = _("No hay asesores activos en {0}.").format(", ".join(t.establecimientos))
			return ctx
		ctx.company = frappe.db.get_value(
			"Sales Person", {"establecimiento": ctx.establecimiento, "enabled": 1, "is_group": 0}, "company"
		)
	else:
		if not empleados:
			ctx.mensaje = _mensaje_sin_empleado_activo(t, todos_los_empleados)
			return ctx
		todos = sps
		sps = _del_tablero(t, todos)
		if not sps:
			ctx.mensaje = _mensaje_sin_sales_person(t, todos, empleados)
			return ctx
		ctx.establecimiento = sps[0].establecimiento
		ctx.company = sps[0].company
		ctx.sales_persons = {
			s.name: t.modelo_de_sales_person(s.name)
			for s in sps
			if s.establecimiento == ctx.establecimiento and s.company == ctx.company
		}
		ctx.otros_sales_persons = {
			s.name: t.modelo_de_sales_person(s.name) for s in todos if s.name not in ctx.sales_persons
		}
	ctx.moneda = frappe.get_cached_value("Company", ctx.company, "default_currency") if ctx.company else None
	return ctx


def es_jefe(t: ConfigTablero, usuario: str) -> bool:
	return bool(set(frappe.get_roles(usuario)) & set(t.roles_jefe))


def _empleados_activos_de(sps: list) -> list:
	"""Empleados activos con usuario a los que apuntan esos Sales Person (por employee o por user)."""
	nombres = list({s.employee for s in sps if s.get("employee")})
	usuarios = list({s.user for s in sps if not s.get("employee") and s.get("user")})
	if not nombres and not usuarios:
		return []
	or_filters = []
	if nombres:
		or_filters.append(["Employee", "name", "in", nombres])
	if usuarios:
		or_filters.append(["Employee", "user_id", "in", usuarios])
	return frappe.get_all(
		"Employee",
		filters={"status": ACTIVO, "user_id": ["is", "set"]},
		or_filters=or_filters,
		fields=["name", "employee_name", "user_id", "status"],
	)


def _sales_persons_de_tiendas(establecimientos: list[str]) -> list:
	"""Sales Person habilitados de esos establecimientos que apuntan a un empleado o a un usuario."""
	return [
		s
		for s in frappe.get_all(
			"Sales Person",
			filters={"enabled": 1, "is_group": 0, "establecimiento": ["in", establecimientos]},
			fields=["name", "establecimiento", "employee", "user"],
		)
		if s.get("employee") or s.get("user")
	]


def establecimientos_con_asesores(t: ConfigTablero) -> list[str]:
	"""Establecimientos del tablero con al menos un Sales Person de un empleado activo."""
	empleados = _empleados_activos_de(_sales_persons_de_tiendas(list(t.establecimientos)))
	return sorted({s.establecimiento for s in _sales_persons_activos(empleados) if s.establecimiento in t.establecimientos})


def asesores_de_tienda(t: ConfigTablero, establecimiento: str) -> list[Asesor]:
	"""Asesores con empleado activo, usuario y al menos un Sales Person activo en la tienda.

	De cada asesor se toman todos sus Sales Person activos: los de la tienda (meta y ventas)
	y los de otras empresas o establecimientos (solo ventas). Los jefes del tablero (por rol)
	no se cuentan como asesores aunque tengan Sales Person en la tienda.
	"""
	empleados = _empleados_activos_de(_sales_persons_de_tiendas([establecimiento]))
	if not empleados:
		return []
	sps = _sales_persons_activos(empleados)
	jefes = set(
		frappe.get_all(
			"Has Role",
			filters={
				"parenttype": "User",
				"parent": ["in", [e.user_id for e in empleados]],
				"role": ["in", list(t.roles_jefe)],
			},
			pluck="parent",
		)
	)
	asesores = []
	for e in empleados:
		if e.user_id in jefes:
			continue
		propios = [s for s in sps if s.empleado == e.name]
		de_la_tienda = {s.name: t.modelo_de_sales_person(s.name) for s in propios if s.establecimiento == establecimiento}
		if not de_la_tienda:
			continue
		otros = {s.name: t.modelo_de_sales_person(s.name) for s in propios if s.name not in de_la_tienda}
		asesores.append(Asesor(e.name, e.employee_name, e.user_id, de_la_tienda, otros))
	return sorted(asesores, key=lambda a: a.nombre)
