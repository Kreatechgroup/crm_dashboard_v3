"""Configuración del tablero CRM Proyectos: asesores de Plus con sus dos Sales Person.

Cada asesor de Plus tiene un Sales Person de Proyectos ("Asesor de Proyectos
Retail X - UM") y uno de Retail ("Asesor Retail X - UM"). El tablero junta las
oportunidades, metas y ventas de los dos; las oportunidades Retail de Plus usan
las mismas etapas que las de Proyectos.
"""

from crm_dashboard_v3.crm_tableros.common.etapas import ConfigModelo, Etapa
from crm_dashboard_v3.crm_tableros.common.tableros import ConfigTablero

PROYECTOS = "Proyectos"
RETAIL = "Retail"

# Venta POS (decisión del negocio): solo en 1 · Calificar, 2 · Requerimiento y diseño y
# En pausa. Con propuesta enviada o en negociación se gana con orden de venta.
ETAPAS = ConfigModelo(
	nombre="CRM Proyectos",
	etapas=(
		Etapa(
			"cal",
			"1 · Calificar",
			10,
			activa=True,
			requisitos=("cliente", "tipo", "origen"),
			texto_requisitos="cliente, tipo y origen",
			valor="1 · Calificar",
			acepta_venta_pos=True,
		),
		Etapa(
			"req",
			"2 · Requerimiento y diseño",
			25,
			activa=True,
			requisitos=("monto", "fecha_cierre", "proximo_paso"),
			texto_requisitos="presupuesto, fecha estimada y próximo paso",
			valor="2 · Requerimiento y diseño",
			acepta_venta_pos=True,
		),
		Etapa(
			"prop",
			"3 · Propuesta enviada",
			50,
			activa=True,
			requisitos=("cotizacion_enviada", "fecha_cierre", "proximo_paso"),
			texto_requisitos="cotización enviada ligada",
			valor="3 · Propuesta enviada",
			puede_ganar=True,
			actualiza_monto_con_cotizacion=True,
		),
		Etapa(
			"neg",
			"4 · Negociación",
			75,
			activa=True,
			requisitos=("monto", "fecha_cierre", "proximo_paso_vigente"),
			texto_requisitos="próximo paso con fecha vigente",
			valor="4 · Negociación",
			puede_ganar=True,
		),
		Etapa(
			"pausa",
			"En pausa",
			None,
			activa=False,
			requisitos=("fecha_retomar",),
			texto_requisitos="fecha para retomar",
			valor="En pausa",
			cuenta_pronostico=False,
			acepta_venta_pos=True,
		),
		Etapa(
			"ganada",
			"Ganada",
			100,
			activa=False,
			requisitos=("orden_de_venta",),
			texto_requisitos="orden de venta creada o venta POS vinculada",
			valor="Ganada",
			status="Converted",
		),
		Etapa(
			"perdida",
			"Perdida",
			0,
			activa=False,
			requisitos=("motivo_perdida",),
			texto_requisitos="motivo de pérdida",
			valor="Perdida",
			status="Lost",
			cuenta_pronostico=False,
		),
	),
	# Valores viejos de embudo_state_v2 (workflow 2019) → etapa. Se usan para leer las
	# oportunidades que aún no se migran y para la migración (especificación). Los valores
	# nuevos (Etapa.valor) se reconocen solos.
	mapa_valores={
		"Investigar al cliente": "cal",
		"Clasificar": "cal",
		"Presentar empresa": "cal",
		"Conocer": "cal",
		"Tomar requerimiento": "req",
		"Definir la solución": "req",
		"Presentar solución": "req",
		"Crear el diseño": "req",
		"Presentar diseño": "req",
		"Crear la cotización": "prop",
		"Presentar cotización": "prop",
		"Dar seguimiento": "neg",
		"Negociar": "neg",
		"Ganada": "ganada",
		"Perdida": "perdida",
		"Descartada": "perdida",
		"Llamar después": "pausa",
	},
	umbral_escalar=50000,
	dias_verde_max=7,
	dias_amarillo_max=14,
	motivos_perdida_excluidos=("Especificar motivo",),
	motivo_descartada="No calificó",
)

PLUS = "Plus Fontabella Importado"

TABLERO = ConfigTablero(
	clave="proyectos",
	titulo="CRM Proyectos",
	establecimientos=(PLUS,),
	sales_models=(PROYECTOS, RETAIL),
	# System Manager ve la tienda completa igual que el jefe de Plus.
	roles_jefe=("Jefe de Plus", "System Manager"),
	etapas=ETAPAS,
	tipo_meta="Monto de VENTA (Sales Invoice)",
	texto_sales_person_por_modelo=((PROYECTOS, "Proyectos"),),
	modelo_por_defecto=RETAIL,
	# Orígenes propios de las tiendas Abito.
	origenes_excluidos=(
		"ABITO Aniversario",
		"Private Sale ABITO PA",
		"THE LAB - Dream Plaza",
		"Walk In - Fachada Exterior Dream Plaza",
	),
	titulo_asesor="Mis proyectos · {0}",
	titulo_jefe_asesor="Proyectos de {0}",
	titulo_tienda="Proyectos · toda la tienda",
	# Para la meta cuentan las facturas de Plus (Umob: importado y servicios); las que un asesor
	# de Plus vende en otra tienda (p. ej. Abito) se le comisionan, pero cuentan para la meta de
	# esa tienda.
	facturas_de_tienda=((PLUS, (PLUS, "Plus Fontabella Servicios")),),
	# En «Creative Mobiliario» y «Creative.» (Grupo Creative S.A.) también facturan otras áreas:
	# cuentan solo las ventas de los asesores de Plus.
	facturas_de_asesores=((PLUS, ("Creative Mobiliario", "Creative.")),),
	# Pestaña «Actividad»: metas mensuales de la Tabla de metas (prospección no tiene tipo de meta).
	metas_actividad=(
		("visitas", "Visit Log"),
		("test_drives", "Test Drive"),
		("leads", "Lead"),
		("actividades", "Opportunity Activity"),
	),
)
