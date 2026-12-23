"""Registro de tableros CRM y a cuál pertenece cada oportunidad.

Un tablero define a quién atiende (establecimientos y modelos de venta), quién
lo ve como jefe (roles) y qué etapas usa. CRM Proyectos atiende a los asesores
de Plus con sus dos Sales Person (Proyectos y Retail); CRM Retail, a los
asesores de Abito Guatemala y Abito Panamá (solo modelo Retail).
"""

import importlib
from dataclasses import dataclass

from crm_dashboard_v3.crm_tableros.common.etapas import ConfigModelo

# Claves de los tableros con configuración propia (módulo crm_tableros.<clave>.config).
TABLEROS = ("proyectos", "retail")


@dataclass(frozen=True)
class ConfigTablero:
	clave: str
	titulo: str
	# Establecimientos (Sales Person.establecimiento y Opportunity.establecimiento_lista) que atiende.
	establecimientos: tuple[str, ...]
	# Modelos de venta (Opportunity.sales_model) que se juntan en el tablero.
	sales_models: tuple[str, ...]
	# Roles que ven la vista de tienda (todos los asesores y cada uno por separado).
	roles_jefe: tuple[str, ...]
	etapas: ConfigModelo
	tipo_meta: str
	# Modelo de cada Sales Person: el primero cuyo texto aparece en su nombre;
	# si ninguno aparece, ``modelo_por_defecto``.
	texto_sales_person_por_modelo: tuple[tuple[str, str], ...]
	modelo_por_defecto: str
	meses_historico: int = 6
	# Orígenes (Lead Source) de otros tableros que no se ofrecen al elegir el origen.
	origenes_excluidos: tuple[str, ...] = ()
	# Títulos de la página ({0} = nombre de la persona). Se traducen con _().
	titulo_asesor: str = "Mi tablero · {0}"
	titulo_jefe_asesor: str = "{0}"
	titulo_tienda: str = "Toda la tienda"
	# Roles de jefe que ven todos los establecimientos del tablero y nunca cuentan como
	# asesores. Vacío = todos los ``roles_jefe`` (CRM Proyectos). Los demás jefes (p. ej.
	# jefe de showroom) ven solo los establecimientos donde tienen Sales Person.
	roles_jefe_global: tuple[str, ...] = ()
	# Un jefe de tienda con Sales Person en la tienda aparece también como asesor con
	# «ventas propias» (sin meta individual: su meta es la de la tienda).
	jefes_con_ventas_propias: bool = False
	# Bono por sobrecumplimiento (common/avance.py): % de la meta que cuenta como excedente.
	# 100 = el excedente cuenta hasta el doble de la meta (bono máximo = meta × tasa).
	tope_bono: float = 100
	# Reporte de RR. HH. cuya puntualidad del asesor se muestra en el Consolidado
	# (common/puntualidad.py). Vacío = no se muestra.
	reporte_puntualidad: str = "Puntualidad Asesores"
	# Meta de la tienda: la de los Sales Person del establecimiento cuyo nombre contiene
	# este texto (p. ej. «Jefe de Showroom»). Vacío = suma de las metas de los asesores.
	texto_sales_person_meta_tienda: str = ""
	# Nombre visible de cada establecimiento y país (establecimiento -> (nombre, país)).
	nombres_establecimiento: tuple[tuple[str, str, str], ...] = ()
	# El jefe global elige el establecimiento antes de ver datos (no se toma uno por defecto).
	pedir_establecimiento: bool = False
	# El jefe de estas tiendas (Sales Person de jefe, ``texto_sales_person_meta_tienda``) ve
	# todas las tiendas y elige, como el jefe global (CRM Retail: el de Abito Guatemala). En una
	# tienda que no es la suya no ve a los jefes de esa tienda (ver ``Alcance.ocultos``).
	tiendas_cuyo_jefe_ve_todas: tuple[str, ...] = ()
	# Roles de otros tableros que ven tiendas de este como jefe: rol -> establecimientos
	# (p. ej. «Jefe de Plus» ve Abito Guatemala en CRM Retail). No los hace jefes en las listas
	# de asesores de la tienda.
	roles_jefe_de_tiendas: tuple[tuple[str, tuple[str, ...]], ...] = ()
	# Facturas de cada tienda: establecimiento -> valores de Sales Invoice.establecimiento_lista
	# (empresa y marca) cuyas ventas son de esa tienda, las venda quien las venda. Cuentan para
	# la meta del mes y la meta anual de la tienda y para la meta de sus asesores; las que un
	# asesor vende en otra tienda se le comisionan, pero cuentan para la meta de esa otra tienda.
	# Vacío = sin filtro por tienda (y sin meta anual).
	facturas_de_tienda: tuple[tuple[str, tuple[str, ...]], ...] = ()
	# Más valores de establecimiento_lista que cuentan para la meta (de los asesores y de la
	# tienda) solo cuando la venta es de un asesor de la tienda (p. ej. Plus: «Creative
	# Mobiliario», donde también facturan otras áreas de Grupo Creative).
	facturas_de_asesores: tuple[tuple[str, tuple[str, ...]], ...] = ()
	# Pestaña «Actividad»: métrica (visitas, test_drives, leads, actividades) -> «Tipo de Meta»
	# de la Tabla de metas con su meta mensual (common/actividad.py).
	metas_actividad: tuple[tuple[str, str], ...] = ()
	# Solo cuentan como asesores los empleados cuyo puesto (Employee.designation) empieza
	# con alguno de estos textos. Vacío = cualquier puesto. Los jefes globales no se filtran.
	puestos_asesor: tuple[str, ...] = ()
	# Claves de otros tableros cuyos asesores no usan este, aunque tengan Sales Person aquí
	# (p. ej. los de Plus tienen uno en Abito Fontabella por el árbol de comisiones, pero su
	# parte Retail ya está en CRM Proyectos). Se reconocen por tener un Sales Person activo
	# en un establecimiento de ese tablero. Los jefes (por rol) no se excluyen.
	excluir_asesores_de: tuple[str, ...] = ()

	@property
	def establecimientos_excluidos(self) -> dict[str, "ConfigTablero"]:
		"""Establecimiento -> tablero de los asesores que no usan este."""
		return {e: otro for otro in map(tablero, self.excluir_asesores_de) for e in otro.establecimientos}

	def incluye(self, sales_model: str | None, establecimiento: str | None) -> bool:
		return sales_model in self.sales_models and establecimiento in self.establecimientos

	@property
	def todos_los_roles_jefe(self) -> tuple[str, ...]:
		return tuple(dict.fromkeys([*self.roles_jefe, *(r for r, _e in self.roles_jefe_de_tiendas)]))

	def tiendas_por_rol(self, roles) -> list[str]:
		return [e for r, lista in self.roles_jefe_de_tiendas if r in roles for e in lista]

	@property
	def jefes_globales(self) -> tuple[str, ...]:
		return self.roles_jefe_global or self.roles_jefe

	def nombre_de_establecimiento(self, establecimiento: str | None) -> str:
		return next((n for e, n, _p in self.nombres_establecimiento if e == establecimiento), establecimiento or "")

	def pais_de_establecimiento(self, establecimiento: str | None) -> str:
		return next((p for e, _n, p in self.nombres_establecimiento if e == establecimiento), "")

	def establecimientos_de_facturas(self, establecimiento: str | None) -> tuple[str, ...]:
		return next((lista for e, lista in self.facturas_de_tienda if e == establecimiento), ())

	def establecimientos_de_asesores(self, establecimiento: str | None) -> tuple[str, ...]:
		return next((lista for e, lista in self.facturas_de_asesores if e == establecimiento), ())

	def tiendas_de_meta(self, establecimiento: str | None) -> tuple[str, ...] | None:
		"""Valores de establecimiento_lista que cuentan para la meta de un asesor de la tienda;
		None si el tablero no filtra por tienda."""
		lista = self.establecimientos_de_facturas(establecimiento) + self.establecimientos_de_asesores(establecimiento)
		return lista or None

	def pais_de_factura(self, establecimiento_lista: str | None) -> str:
		"""País de una factura por su ``establecimiento_lista`` (según ``facturas_de_tienda``)."""
		tienda = next((e for e, lista in self.facturas_de_tienda if establecimiento_lista in lista), None)
		return self.pais_de_establecimiento(tienda) if tienda else ""

	def es_sales_person_de_jefe(self, nombre: str | None) -> bool:
		return bool(self.texto_sales_person_meta_tienda) and self.texto_sales_person_meta_tienda in (nombre or "")

	def es_puesto_de_asesor(self, puesto: str | None) -> bool:
		if not self.puestos_asesor:
			return True
		puesto = (puesto or "").strip().casefold()
		return any(puesto.startswith(p.casefold()) for p in self.puestos_asesor)

	def modelo_de_sales_person(self, nombre: str) -> str:
		for modelo, texto in self.texto_sales_person_por_modelo:
			if texto in (nombre or ""):
				return modelo
		return self.modelo_por_defecto


def tablero(clave: str) -> ConfigTablero:
	if clave not in TABLEROS:
		raise KeyError(clave)
	return importlib.import_module(f"crm_dashboard_v3.crm_tableros.{clave}.config").TABLERO


def todos() -> list[ConfigTablero]:
	return [tablero(clave) for clave in TABLEROS]


def tablero_de(sales_model: str | None, establecimiento: str | None) -> ConfigTablero | None:
	"""Tablero que atiende la oportunidad, o None si ninguno la atiende todavía."""
	return next((t for t in todos() if t.incluye(sales_model, establecimiento)), None)


def tablero_de_oportunidad(doc) -> ConfigTablero | None:
	return tablero_de(doc.get("sales_model"), doc.get("establecimiento_lista"))


def valores_de_etapa(clave: str) -> list[str]:
	"""Valores de embudo_state_v2 que escriben los tableros para una etapa (p. ej. "pausa")."""
	valores = []
	for t in todos():
		etapa = t.etapas.etapa(clave)
		if etapa and etapa.valor not in valores:
			valores.append(etapa.valor)
	return valores
