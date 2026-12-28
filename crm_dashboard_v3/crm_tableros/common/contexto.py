"""Contexto de sesión: usuario -> empleado, Sales Person(s), empresa, establecimiento y periodo.

- Un asesor ve solo su información: todos sus Sales Person del tablero juntos
  (en Plus, el de Proyectos y el de Retail).
- Solo cuentan personas con empleado activo (Employee.status = Active): asesores, usuarios
  de sus Sales Person y quien abre el tablero como asesor.
- Si el tablero define ``puestos_asesor``, además el puesto del empleado debe ser de
  asesor (CRM Retail: «Asesor …» o «Jefe de Showroom …»).
- Un jefe (rol configurado en el tablero) ve la tienda completa y puede elegir
  a cada asesor. Un jefe global (``ConfigTablero.jefes_globales``) ve todas las
  tiendas del tablero; un jefe de tienda, solo aquellas donde tiene Sales Person.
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
	# Jefe de tienda que también vende: sus ventas cuentan, pero no tiene meta individual
	# (la meta de su Sales Person es la de la tienda).
	ventas_propias: bool = False
	# Otros usuarios que se asocian al asesor: el campo «User» de sus Sales Person cuando no es
	# el usuario de su empleado (como en CRM Proyectos, se asocia por Sales Person y por usuario).
	usuarios_extra: tuple[str, ...] = ()

	@property
	def usuarios(self) -> list[str]:
		"""Usuarios cuyos documentos (cotizaciones, oportunidades, visitas) son del asesor."""
		return list(dict.fromkeys([self.usuario, *self.usuarios_extra]))

	@property
	def sales_persons_de_meta(self) -> dict[str, str]:
		return {} if self.ventas_propias else self.sales_persons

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
	es_jefe_global: bool = False
	establecimientos: list[str] = field(default_factory=list)
	# Tiendas propias del jefe (las de su Sales Person de jefe o las de su rol). En otra tienda
	# no ve a los jefes de esa tienda.
	tiendas_propias: list[str] = field(default_factory=list)
	mensaje: str | None = None
	# Jefe global de un tablero con varias tiendas que todavía no elige cuál ver.
	pedir_establecimiento: bool = False
	# «User» de los Sales Person del asesor distintos de su usuario (ver Asesor.usuarios_extra).
	usuarios_extra: tuple[str, ...] = ()

	@property
	def fraccion_del_mes(self) -> float:
		"""Parte del periodo transcurrida (1 para meses cerrados)."""
		corte = min(self.hoy, self.hasta)
		total = (self.hasta - self.desde).days + 1
		return max(0, (corte - self.desde).days + 1) / total

	@property
	def dia_de_corte(self) -> date:
		return min(self.hoy, self.hasta)

	@property
	def dias_transcurridos(self) -> int:
		"""Días del periodo hasta hoy, contando el de hoy (todos para meses cerrados)."""
		return max(0, (self.dia_de_corte - self.desde).days + 1)

	def como_asesor(self) -> Asesor:
		return Asesor(
			self.empleado,
			self.nombre,
			self.usuario,
			dict(self.sales_persons),
			dict(self.otros_sales_persons),
			usuarios_extra=self.usuarios_extra,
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


def _empleados_del_usuario(usuario: str) -> list:
	"""Empleados ligados al usuario: primero los activos (un usuario puede tener más de uno)."""
	return frappe.get_all(
		"Employee",
		filters={"user_id": usuario},
		fields=["name", "employee_name", "status", "designation"],
		order_by="status asc, modified desc",
	)


def _sales_persons_del_usuario(usuario: str, empleados: list[str]) -> list:
	"""Todos los Sales Person activos del usuario: por ``user`` o por cualquiera de sus empleados.

	get_all: son los registros del propio usuario; los asesores no siempre tienen
	permiso de lectura sobre Sales Person y sin esto no podrían ver su tablero.
	"""
	or_filters = [["Sales Person", "user", "=", usuario]]
	if empleados:
		or_filters.append(["Sales Person", "employee", "in", empleados])
	return frappe.get_all(
		"Sales Person",
		filters={"enabled": 1, "is_group": 0},
		or_filters=or_filters,
		fields=["name", "company", "establecimiento", "user"],
		order_by="name asc",
	)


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


def obtener(t: ConfigTablero, mes: str | None = None, establecimiento: str | None = None, usuario=None) -> Contexto:
	usuario = usuario or frappe.session.user
	desde, hasta = periodo(mes)
	todos_los_empleados = _empleados_del_usuario(usuario)
	# Solo empleados activos: los Sales Person de un empleado inactivo o que ya salió no cuentan.
	empleados = [e for e in todos_los_empleados if e.status == ACTIVO]
	empleado = empleados[0] if empleados else None
	nombre = (empleado and empleado.employee_name) or frappe.utils.get_fullname(usuario)
	sps = _sales_persons_del_usuario(usuario, [e.name for e in empleados]) if empleados else []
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
		global_ = es_jefe_global(t, usuario)
		ctx.es_jefe_global = global_
		ctx.establecimientos = establecimientos_con_asesores(t)
		propios = [s.establecimiento for s in _del_tablero(t, sps)]
		por_rol = t.tiendas_por_rol(frappe.get_roles(usuario))
		ctx.tiendas_propias = list(dict.fromkeys([*tiendas_del_jefe(t, sps), *por_rol]))
		# Jefe de tienda que ve todas las tiendas y elige (como el jefe global).
		ve_todas = global_ or es_jefe_de_tienda(t, sps, t.tiendas_cuyo_jefe_ve_todas)
		if not ve_todas:
			ctx.establecimientos = [e for e in ctx.establecimientos if e in ctx.tiendas_propias]
			if not ctx.establecimientos:
				ctx.mensaje = _(
					"Tienes rol de jefe en {0}, pero ninguno de tus Sales Person activos es de {1}. "
					"Pide que se ligue tu Sales Person de jefe de tienda a tu empleado."
				).format(t.titulo, ", ".join(t.establecimientos))
				return ctx
		if establecimiento and establecimiento not in ctx.establecimientos:
			frappe.throw(_("{0} no atiende el establecimiento {1}.").format(t.titulo, establecimiento))
		if not establecimiento and ve_todas and t.pedir_establecimiento and len(ctx.establecimientos) > 1:
			ctx.pedir_establecimiento = True
			return ctx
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
			ctx.mensaje = (
				_("{0} es para asesores con empleado activo. Tu empleado no está activo ({1}).").format(
					t.titulo, ", ".join(f"{e.name}: {e.status}" for e in todos_los_empleados)
				)
				if todos_los_empleados
				else _mensaje_sin_sales_person(t, [], [])
			)
			return ctx
		if not any(t.es_puesto_de_asesor(e.designation) for e in empleados):
			ctx.mensaje = _("{0} es para asesores de venta. Tu puesto ({1}) no es de asesor.").format(
				t.titulo, ", ".join(e.designation or _("sin puesto") for e in empleados)
			)
			return ctx
		todos = sps
		otro = next((t.establecimientos_excluidos[s.establecimiento] for s in todos if s.establecimiento in t.establecimientos_excluidos), None)
		if otro:
			ctx.mensaje = _("{0} es para los asesores de {1}. Tú eres asesor de {2}: usa {3}.").format(
				t.titulo, ", ".join(t.establecimientos), ", ".join(otro.establecimientos), otro.titulo
			)
			return ctx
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
		ctx.usuarios_extra = tuple(
			usuarios_con_empleado_activo(
				s.user for s in sps if s.name in ctx.sales_persons and s.get("user") and s.user != usuario
			)
		)
	ctx.moneda = frappe.get_cached_value("Company", ctx.company, "default_currency") if ctx.company else None
	return ctx


ACTIVO = "Active"


def usuarios_con_empleado_activo(usuarios) -> list[str]:
	"""Los usuarios (en su orden, sin repetir) que tienen un empleado activo."""
	usuarios = list(dict.fromkeys(u for u in usuarios if u))
	if not usuarios:
		return []
	activos = set(
		frappe.get_all("Employee", filters={"user_id": ["in", usuarios], "status": ACTIVO}, pluck="user_id")
	)
	return [u for u in usuarios if u in activos]


def exigir_acceso(t: ConfigTablero, usuario: str | None = None):
	"""Las acciones de un tablero (guardar, perder, renovar…) solo para quien puede abrirlo:
	sus asesores y sus jefes. Así un asesor de otro tablero no actúa sobre este aunque el ERP
	le dé permiso sobre el documento. Se revisa una vez por petición."""
	usuario = usuario or frappe.session.user
	revisados = frappe.flags.setdefault("crm_tableros_acceso", set())
	if (t.clave, usuario) in revisados:
		return
	ctx = obtener(t, usuario=usuario)
	if ctx.mensaje:
		frappe.throw(ctx.mensaje, frappe.PermissionError, title=_("Sin acceso a {0}").format(t.titulo))
	revisados.add((t.clave, usuario))


def es_jefe(t: ConfigTablero, usuario: str) -> bool:
	return bool(set(frappe.get_roles(usuario)) & set(t.todos_los_roles_jefe))


def es_jefe_global(t: ConfigTablero, usuario: str) -> bool:
	return bool(set(frappe.get_roles(usuario)) & set(t.jefes_globales))


def es_jefe_de_tienda(t: ConfigTablero, sps: list, tiendas=None) -> bool:
	"""Tiene un Sales Person de jefe de tienda (p. ej. «Jefe de Showroom …») en el tablero
	(o en alguna de ``tiendas``, si se dan)."""
	return any(
		t.es_sales_person_de_jefe(s.name) and (tiendas is None or s.establecimiento in tiendas)
		for s in _del_tablero(t, sps)
	)


def tiendas_del_jefe(t: ConfigTablero, sps: list) -> list[str]:
	"""Establecimientos de un jefe de tienda: los de su Sales Person de jefe (p. ej. «Jefe de
	Showroom …») si tiene; si no, todos los de sus Sales Person del tablero."""
	del_tablero = _del_tablero(t, sps)
	texto = t.texto_sales_person_meta_tienda
	de_jefe = [s.establecimiento for s in del_tablero if texto and texto in s.name]
	return list(dict.fromkeys(de_jefe or [s.establecimiento for s in del_tablero]))


def establecimientos_con_asesores(t: ConfigTablero) -> list[str]:
	"""Establecimientos del tablero con al menos un Sales Person de un empleado activo."""
	sps = frappe.get_all(
		"Sales Person",
		filters={
			"enabled": 1,
			"is_group": 0,
			"establecimiento": ["in", list(t.establecimientos)],
			"employee": ["is", "set"],
		},
		fields=["establecimiento", "employee"],
	)
	activos = {
		e.name
		for e in frappe.get_all(
			"Employee",
			filters={"name": ["in", list({s.employee for s in sps}) or [""]], "status": ACTIVO},
			fields=["name", "designation"],
		)
		if t.es_puesto_de_asesor(e.designation)
	}
	return sorted({s.establecimiento for s in sps if s.employee in activos})


def asesores_de_tienda(t: ConfigTablero, establecimiento: str) -> list[Asesor]:
	"""Asesores con Sales Person en la tienda, empleado activo y usuario.

	Los jefes globales del tablero (por rol) no se cuentan como asesores aunque tengan
	Sales Person en la tienda. Los demás jefes tampoco, salvo que el tablero muestre
	sus ventas propias (``jefes_con_ventas_propias``): entonces aparecen sin meta.
	"""
	sps = frappe.get_all(
		"Sales Person",
		filters={"enabled": 1, "is_group": 0, "establecimiento": establecimiento, "employee": ["is", "set"]},
		fields=["name", "employee", "user"],
	)
	if not sps:
		return []
	empleados = [
		e
		for e in frappe.get_all(
			"Employee",
			filters={"name": ["in", list({s.employee for s in sps})], "status": ACTIVO, "user_id": ["is", "set"]},
			fields=["name", "employee_name", "user_id", "designation"],
		)
		if t.es_puesto_de_asesor(e.designation)
	]
	if not empleados:
		return []
	roles = frappe.get_all(
		"Has Role",
		filters={
			"parenttype": "User",
			"parent": ["in", [e.user_id for e in empleados] or [""]],
			"role": ["in", list(t.roles_jefe)],
		},
		fields=["parent", "role"],
	)
	globales = {r.parent for r in roles if r.role in t.jefes_globales}
	jefes = {r.parent for r in roles} - globales
	excluidos = globales if t.jefes_con_ventas_propias else globales | jefes
	otros = _otros_sales_persons([e.name for e in empleados], establecimiento)
	# Asesores de otro tablero (p. ej. Plus en CRM Retail) no son de esta tienda.
	de_otro_tablero = {
		e.user_id
		for e in empleados
		if any(s["employee"] == e.name and s["establecimiento"] in t.establecimientos_excluidos for s in otros)
	}
	# «User» de los Sales Person de cada asesor, solo si ese usuario tiene un empleado activo.
	extra = {}
	for s in sps:
		usuario_sp = s.get("user")
		empleado = next((e for e in empleados if e.name == s.employee), None)
		if usuario_sp and empleado and usuario_sp != empleado.user_id:
			extra.setdefault(s.employee, []).append(usuario_sp)
	extra_activos = usuarios_con_empleado_activo(u for lista in extra.values() for u in lista)
	de_la_tienda = {s.name for s in sps}
	# Un jefe de tienda solo aparece con ventas propias en la tienda de su Sales Person de jefe
	# (p. ej. Andrea, jefa de Panamá, no aparece en Guatemala aunque tenga ahí un Sales Person).
	texto_jefe = t.texto_sales_person_meta_tienda
	tiendas_de_jefe = {}
	if texto_jefe:
		for s in [*({**x, "establecimiento": establecimiento} for x in sps), *otros]:
			if texto_jefe in s["name"]:
				tiendas_de_jefe.setdefault(s["employee"], set()).add(s["establecimiento"])
	de_otra_tienda = {
		e.user_id for e in empleados if e.name in tiendas_de_jefe and establecimiento not in tiendas_de_jefe[e.name]
	}
	excluidos = excluidos | (de_otra_tienda & jefes) | (de_otro_tablero - globales - jefes)
	asesores = [
		Asesor(
			e.name,
			e.employee_name,
			e.user_id,
			{s.name: t.modelo_de_sales_person(s.name) for s in sps if s.employee == e.name},
			{
				s.name: t.modelo_de_sales_person(s.name)
				for s in otros
				if s.employee == e.name and s.name not in de_la_tienda
			},
			ventas_propias=e.user_id in jefes,
			usuarios_extra=tuple(u for u in extra_activos if u in extra.get(e.name, ())),
		)
		for e in empleados
		if e.user_id not in excluidos
	]
	return sorted(asesores, key=lambda a: a.nombre)


def _otros_sales_persons(empleados: list[str], establecimiento: str) -> list:
	"""Sales Person activos de esos empleados fuera del establecimiento (otras empresas).

	get_all: solo nombres de Sales Person de los asesores de la tienda, para atribuirles
	sus ventas; el jefe ya fue validado por la API.
	"""
	if not empleados:
		return []
	sps = frappe.get_all(
		"Sales Person",
		filters={"enabled": 1, "is_group": 0, "employee": ["in", empleados]},
		fields=["name", "employee", "establecimiento"],
	)
	# En Python: un establecimiento vacío (NULL) también es «otro».
	return [s for s in sps if s.establecimiento != establecimiento]
