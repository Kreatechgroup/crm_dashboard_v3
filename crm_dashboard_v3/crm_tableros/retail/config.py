"""Configuración del tablero CRM Retail: asesores de Abito Guatemala y Abito Panamá.

- Abito GT: establecimiento «Abito Fontabella» (Umob S.A., quetzales).
- Abito PA: establecimiento «Grupo Creative» (Grupo Creative, S.A. / Panamá, dólares),
  la tienda Abito Dream Plaza.

Solo oportunidades con modelo Retail. Los asesores de Plus no usan este tablero: su
parte Retail ya está en CRM Proyectos (otro establecimiento).

Jefes: el jefe de showroom (rol Jefe de Abito) ve su tienda; el gerente de negocios
Retail y System Manager eligen la tienda. La meta de la tienda es la del Sales Person
«Jefe de Showroom …» del establecimiento; el jefe aparece además como asesor con sus
ventas propias, sin meta individual.
"""

from crm_dashboard_v3.crm_tableros.common.etapas import CAMPO_PRESUPUESTO, ConfigModelo, Etapa
from crm_dashboard_v3.crm_tableros.common.tableros import ConfigTablero

RETAIL = "Retail"
ABITO_GT = "Abito Fontabella"
ABITO_PA = "Grupo Creative"

# Cotizada → Seguimiento (máx. 14 días) → Ganada o Perdida + motivo (especificación Retail, §5).
# Obligatorios: monto > 0 (presupuesto declarado u opportunity_amount), expected_closing (por defecto hoy + 14 días) y motivo al perder.
ETAPAS = ConfigModelo(
	nombre="CRM Retail",
	etapas=(
		Etapa(
			"cot",
			"Cotizada",
			50,
			activa=True,
			requisitos=("cliente", "monto_estimado", "fecha_cierre_esperada"),
			texto_requisitos="cliente, monto estimado y fecha esperada de cierre",
			valor="Cotizada",
			puede_ganar=True,
			actualiza_monto_con_cotizacion=True,
		),
		Etapa(
			"seg",
			"Seguimiento",
			75,
			activa=True,
			requisitos=("monto_estimado", "fecha_cierre_esperada", "cotizacion_enviada"),
			texto_requisitos="cotización enviada, monto estimado y fecha esperada de cierre",
			valor="Seguimiento",
			puede_ganar=True,
		),
		Etapa(
			"ganada",
			"Ganada",
			100,
			activa=False,
			requisitos=("orden_de_venta",),
			texto_requisitos="orden de venta creada o vinculada",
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
	# Valores viejos de embudo_state_v2 (workflow 2019) → etapa Retail. Retail no tiene
	# etapas antes de la cotización ni pausa: lo anterior a cotizar se lee como Cotizada y
	# lo posterior (seguimiento, negociación, llamar después) como Seguimiento. Sirven para
	# leer las oportunidades de Abito que aún no se migran y para su migración.
	mapa_valores={
		"Investigar al cliente": "cot",
		"Clasificar": "cot",
		"Presentar empresa": "cot",
		"Conocer": "cot",
		"Tomar requerimiento": "cot",
		"Definir la solución": "cot",
		"Presentar solución": "cot",
		"Crear el diseño": "cot",
		"Presentar diseño": "cot",
		"Crear la cotización": "cot",
		"Presentar cotización": "cot",
		"Dar seguimiento": "seg",
		"Negociar": "seg",
		"Llamar después": "seg",
		"Ganada": "ganada",
		"Perdida": "perdida",
		"Descartada": "perdida",
	},
	umbral_escalar=0,
	# Semáforo de «Mi lista de hoy»: verde 0–3, amarillo 4–7, rojo 8–14 días sin contacto.
	dias_verde_max=3,
	dias_amarillo_max=7,
	motivos_perdida_excluidos=("Especificar motivo",),
	motivo_descartada="No calificó",
	# Presupuesto primero: es el que llenan los asesores en el formulario y en el CRM Dashboard V2.
	campos_monto=(CAMPO_PRESUPUESTO, "opportunity_amount"),
	campos_fecha_cierre=("expected_closing",),
	# Especificación Retail §5: monto > 0 y expected_closing obligatorios, por defecto hoy + 14.
	dias_cierre_por_defecto=14,
	monto_obligatorio_en_formulario=True,
)

# Más de estos días sin contacto: la cotización sale de la lista y pasa a «Cerrar el ciclo».
DIAS_ROJO_MAX = 14
# «Contacté al cliente»: próximo contacto en estos días.
DIAS_PROXIMO_CONTACTO = 3
# Visitas que pidieron cotización: oportunidades candidatas a vincular creadas entre el día
# de la visita y estos días después.
DIAS_CANDIDATAS_VISITA = 3
# Referencia de la industria para el cierre (compras ÷ visitas), en %.
CIERRE_INDUSTRIA = (8, 15)
# Código de país para el enlace de WhatsApp cuando el teléfono de la cotización es local
# (8 dígitos o menos), según la empresa de la cotización.
CODIGO_PAIS_POR_EMPRESA = {"Umob S.A.": "502", "Grupo Creative, S.A. / Panamá": "507"}
DIGITOS_TELEFONO_LOCAL = 8

TABLERO = ConfigTablero(
	clave="retail",
	titulo="CRM Retail",
	establecimientos=(ABITO_GT, ABITO_PA),
	sales_models=(RETAIL,),
	roles_jefe=("Jefe de Abito", "Gerente de negocios retail", "System Manager"),
	roles_jefe_global=("Gerente de negocios retail", "System Manager"),
	jefes_con_ventas_propias=True,
	texto_sales_person_meta_tienda="Jefe de Showroom",
	nombres_establecimiento=(
		(ABITO_GT, "Abito Fontabella", "Guatemala"),
		(ABITO_PA, "Abito Panamá · Dream Plaza", "Panamá"),
	),
	pedir_establecimiento=True,
	# El jefe de showroom de Guatemala ve también Panamá (sin la tarjeta de la jefa de Panamá);
	# la de Panamá ve solo su tienda.
	tiendas_cuyo_jefe_ve_todas=(ABITO_GT,),
	# La jefa de Plus ve Abito Guatemala completa.
	roles_jefe_de_tiendas=(("Jefe de Plus", (ABITO_GT,)),),
	# Facturas de cada tienda (empresa y marca): cuentan para la meta del mes y la meta anual
	# de la tienda y para la de sus asesores. Abito GT: «Abito» (Grupo Creative S.A.) y «Abito
	# Fontabella» (Umob); Abito PA: «Grupo Creative». Lo que un asesor vende en la otra tienda
	# se le comisiona, pero cuenta para la meta de esa tienda.
	facturas_de_tienda=(
		(ABITO_GT, ("Abito", "Abito Fontabella")),
		(ABITO_PA, ("Grupo Creative",)),
	),
	# Asesores de venta («Asesor de Ventas Retail», «Asesor Retail Panamá») y jefes de
	# showroom. Otros puestos con Sales Person o rol de asesor (p. ej. logística) no cuentan.
	puestos_asesor=("Asesor", "Jefe de Showroom"),
	# Los asesores de Plus no usan CRM Retail: su parte Retail ya está en CRM Proyectos.
	excluir_asesores_de=("proyectos",),
	etapas=ETAPAS,
	tipo_meta="Monto de VENTA (Sales Invoice)",
	texto_sales_person_por_modelo=(),
	modelo_por_defecto=RETAIL,
	titulo_asesor="Mi día · {0}",
	titulo_jefe_asesor="Día de {0}",
	titulo_tienda="{0} · toda la tienda",
	# Pestaña «Actividad»: metas mensuales de la Tabla de metas, como en CRM Proyectos.
	metas_actividad=(
		("visitas", "Visit Log"),
		("test_drives", "Test Drive"),
		("leads", "Lead"),
		("actividades", "Opportunity Activity"),
	),
)
