"""Reglas de etapas, montos y semáforos (sin escribir en la base de datos)."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from crm_dashboard_v3.crm_tableros.common import etapas, formato, tableros
from crm_dashboard_v3.crm_tableros.common.contexto import Contexto
from crm_dashboard_v3.crm_tableros.common.etapas import CAMPO_ETAPA, CAMPO_FECHA_PROXIMO_PASO, CAMPO_PROXIMO_PASO
from crm_dashboard_v3.crm_tableros.proyectos.config import PROYECTOS, RETAIL, TABLERO

CFG = TABLERO.etapas
PLUS = TABLERO.establecimientos[0]


class RelacionadosFalsos:
	"""Sustituye a DatosRelacionados para probar requisitos sin documentos reales."""

	def __init__(self, proximo_contacto=None, cotizaciones=0, ordenes=0):
		self.ultima_actividad = (
			frappe._dict(activity_type="Llamada", next_contact_date=proximo_contacto) if proximo_contacto else None
		)
		self.cotizaciones_enviadas = [frappe._dict(name=f"QTN-{i}") for i in range(cotizaciones)]
		self.ordenes_de_venta = [f"SO-{i}" for i in range(ordenes)]
		self.monto_cotizacion = 0


def oportunidad(**campos):
	base = {
		"name": "OPTY-PRUEBA",
		"party_name": "LEAD-1",
		"tipo_de_oportunidad": "Mobiliario para oficina",
		"source": "Referencia",
		"status": "Open",
	}
	base.update(campos)
	return frappe._dict(base)


class TestConfiguracionEtapas(FrappeTestCase):
	def test_plus_junta_proyectos_y_retail(self):
		self.assertIs(tableros.tablero_de(PROYECTOS, PLUS), TABLERO)
		self.assertIs(tableros.tablero_de(RETAIL, PLUS), TABLERO)

	def test_fuera_de_plus_no_aplica(self):
		self.assertIsNone(tableros.tablero_de(RETAIL, "Establecimiento que no es de Plus"))
		self.assertIsNone(tableros.tablero_de(PROYECTOS, None))
		self.assertIsNone(tableros.tablero_de(None, PLUS))

	def test_modelo_de_cada_sales_person(self):
		self.assertEqual(TABLERO.modelo_de_sales_person("Asesor de Proyectos Retail Jimena Celis - UM"), PROYECTOS)
		self.assertEqual(TABLERO.modelo_de_sales_person("Asesor Retail Jimena Celis - UM"), RETAIL)

	def test_jefe_por_rol_de_plus_y_no_por_asociado(self):
		self.assertIn("Jefe de Plus", TABLERO.roles_jefe)
		self.assertNotIn("Asociado", TABLERO.roles_jefe)

	def test_probabilidades_por_etapa(self):
		esperado = {"cal": 10, "req": 25, "prop": 50, "neg": 75, "ganada": 100, "perdida": 0, "pausa": None}
		self.assertEqual({e.clave: e.probabilidad for e in CFG.etapas}, esperado)

	def test_status_coherente_de_etapas_de_cierre(self):
		self.assertEqual(CFG.etapa("ganada").status, "Converted")
		self.assertEqual(CFG.etapa("perdida").status, "Lost")
		self.assertFalse(CFG.etapa("pausa").cuenta_pronostico)

	def test_orden_de_etapas(self):
		self.assertEqual(CFG.siguiente("cal").clave, "req")
		self.assertEqual(CFG.siguiente("neg").clave, "ganada")
		self.assertIsNone(CFG.anterior("cal"))
		self.assertEqual(CFG.anterior("prop").clave, "req")

	def test_los_17_valores_se_agrupan_en_las_etapas(self):
		casos = {
			"Investigar al cliente": "cal",
			"Presentar diseño": "req",
			"Presentar cotización": "prop",
			"Negociar": "neg",
			"Descartada": "perdida",
			"Llamar después": "pausa",
		}
		for viejo, nuevo in casos.items():
			fila = oportunidad(embudo_state_v2=viejo)
			self.assertEqual(etapas.etapa_efectiva(fila, CFG).clave, nuevo, viejo)

	def test_el_valor_que_escribe_cada_etapa_vuelve_a_su_etapa(self):
		for etapa in CFG.etapas:
			self.assertTrue(etapa.valor, etapa.clave)
			self.assertEqual(CFG.por_valor(etapa.valor).clave, etapa.clave)

	def test_la_etapa_vive_en_embudo_state_v2(self):
		self.assertEqual(CAMPO_ETAPA, "embudo_state_v2")
		self.assertIsNone(CFG.por_valor("Valor que no existe"))

	def test_incoherencia_etapa_status(self):
		self.assertTrue(etapas.es_incoherente(oportunidad(embudo_state_v2="Ganada", status="Open"), CFG))
		self.assertFalse(etapas.es_incoherente(oportunidad(embudo_state_v2="Ganada", status="Converted"), CFG))
		self.assertFalse(etapas.es_incoherente(oportunidad(embudo_state_v2="Negociar"), CFG))


class TestRequisitos(FrappeTestCase):
	"""Criterio 1 (lógica): requisitos para entrar a «2 · Requerimiento y diseño»."""

	def test_requerimiento_sin_datos_lista_lo_que_falta(self):
		falta = etapas.faltantes(oportunidad(), CFG.etapa("req"), CFG, RelacionadosFalsos())
		self.assertEqual(len(falta), 3)

	def test_requerimiento_completo(self):
		op = oportunidad(presupuesto_declarado_por_el_cliente=1000, fecha_estimada_aprobacion=nowdate())
		rel = RelacionadosFalsos(proximo_contacto=add_days(nowdate(), 2))
		self.assertEqual(etapas.faltantes(op, CFG.etapa("req"), CFG, rel), [])

	def test_negociacion_exige_proximo_paso_vigente(self):
		op = oportunidad(opportunity_amount=1000, fecha_estimada_aprobacion=nowdate())
		vencido = RelacionadosFalsos(proximo_contacto=add_days(nowdate(), -1))
		vigente = RelacionadosFalsos(proximo_contacto=nowdate())
		self.assertEqual(len(etapas.faltantes(op, CFG.etapa("neg"), CFG, vencido)), 1)
		self.assertEqual(etapas.faltantes(op, CFG.etapa("neg"), CFG, vigente), [])

	def test_propuesta_exige_cotizacion_enviada(self):
		op = oportunidad(fecha_estimada_aprobacion=nowdate())
		rel = RelacionadosFalsos(proximo_contacto=nowdate())
		self.assertEqual(len(etapas.faltantes(op, CFG.etapa("prop"), CFG, rel)), 1)
		rel.cotizaciones_enviadas = [frappe._dict(name="QTN-1")]
		self.assertEqual(etapas.faltantes(op, CFG.etapa("prop"), CFG, rel), [])

	def test_ganada_exige_orden_de_venta(self):
		self.assertEqual(len(etapas.faltantes(oportunidad(), CFG.etapa("ganada"), CFG, RelacionadosFalsos())), 1)
		self.assertEqual(etapas.faltantes(oportunidad(), CFG.etapa("ganada"), CFG, RelacionadosFalsos(ordenes=1)), [])

	def test_ganada_con_orden_vinculada(self):
		op = oportunidad(**{etapas.CAMPO_ORDEN_DE_VENTA: "SO-PRUEBA"})
		with patch.object(etapas.frappe.db, "get_value", return_value=1):
			self.assertEqual(etapas.faltantes(op, CFG.etapa("ganada"), CFG, RelacionadosFalsos()), [])
		with patch.object(etapas.frappe.db, "get_value", return_value=0):
			self.assertEqual(len(etapas.faltantes(op, CFG.etapa("ganada"), CFG, RelacionadosFalsos())), 1)

	def test_motivo_generico_no_es_valido(self):
		generico = oportunidad(lost_reason="Especificar motivo")
		especifico = oportunidad(lost_reason="Oportunidad Duplicada")
		self.assertEqual(len(etapas.faltantes(generico, CFG.etapa("perdida"), CFG, RelacionadosFalsos())), 1)
		self.assertEqual(etapas.faltantes(especifico, CFG.etapa("perdida"), CFG, RelacionadosFalsos()), [])


class TestProximoPaso(FrappeTestCase):
	def test_campos_propios_tienen_prioridad(self):
		op = oportunidad(**{CAMPO_PROXIMO_PASO: "Presentar diseño", CAMPO_FECHA_PROXIMO_PASO: "2026-11-20"})
		actividad = frappe._dict(activity_type="Llamada", next_contact_date="2026-11-30")
		paso = etapas.proximo_paso_de(op, actividad)
		self.assertEqual(paso.texto, "Presentar diseño")
		self.assertEqual(paso.fecha, date(2026, 11, 20))

	def test_sin_campos_usa_la_ultima_actividad(self):
		actividad = frappe._dict(activity_type="Llamada", next_contact_date="2026-11-30")
		paso = etapas.proximo_paso_de(oportunidad(), actividad)
		self.assertIn("Llamada", paso.texto)
		self.assertEqual(paso.fecha, date(2026, 11, 30))

	def test_sin_nada_queda_vacio(self):
		paso = etapas.proximo_paso_de(oportunidad(), None)
		self.assertFalse(paso.texto)
		self.assertIsNone(paso.fecha)

	def test_negociacion_con_paso_propio_vencido_no_entra(self):
		op = oportunidad(
			opportunity_amount=1000,
			fecha_estimada_aprobacion=nowdate(),
			**{CAMPO_PROXIMO_PASO: "Llamar", CAMPO_FECHA_PROXIMO_PASO: add_days(nowdate(), -1)},
		)
		self.assertEqual(len(etapas.faltantes(op, CFG.etapa("neg"), CFG, RelacionadosFalsos())), 1)


class TestRetomarDesdePausa(FrappeTestCase):
	"""Al salir de «En pausa» no se salta ninguna etapa (QA 2026-11-16)."""

	def completa(self):
		return oportunidad(presupuesto_declarado_por_el_cliente=1000, fecha_estimada_aprobacion=nowdate())

	def test_sin_cotizacion_no_llega_a_negociacion(self):
		# Negociación no pide cotización, pero Propuesta enviada sí: se queda en 2.
		rel = RelacionadosFalsos(proximo_contacto=add_days(nowdate(), 2))
		self.assertEqual(etapas.etapa_para_retomar(self.completa(), CFG, rel).clave, "req")

	def test_con_cotizacion_y_paso_vigente_llega_a_negociacion(self):
		rel = RelacionadosFalsos(proximo_contacto=add_days(nowdate(), 2), cotizaciones=1)
		self.assertEqual(etapas.etapa_para_retomar(self.completa(), CFG, rel).clave, "neg")

	def test_con_cotizacion_y_paso_vencido_queda_en_propuesta(self):
		op = oportunidad(
			presupuesto_declarado_por_el_cliente=1000,
			fecha_estimada_aprobacion=nowdate(),
			**{CAMPO_PROXIMO_PASO: "Llamar", CAMPO_FECHA_PROXIMO_PASO: add_days(nowdate(), -1)},
		)
		rel = RelacionadosFalsos(cotizaciones=1)
		self.assertEqual(etapas.etapa_para_retomar(op, CFG, rel).clave, "prop")

	def test_sin_datos_vuelve_a_calificar(self):
		rel = RelacionadosFalsos(cotizaciones=1)
		self.assertEqual(etapas.etapa_para_retomar(oportunidad(), CFG, rel).clave, "cal")

	def test_monto_de_cotizacion_al_retomar_pasando_por_propuesta(self):
		pausa, req, neg = CFG.etapa("pausa"), CFG.etapa("req"), CFG.etapa("neg")
		self.assertTrue(etapas.cruza_etapa_de_cotizacion(pausa, neg, CFG))
		self.assertFalse(etapas.cruza_etapa_de_cotizacion(pausa, req, CFG))
		# Entre etapas activas solo cuenta el destino: 3 → 4 no vuelve a tomar el monto.
		self.assertFalse(etapas.cruza_etapa_de_cotizacion(CFG.etapa("prop"), neg, CFG))
		self.assertTrue(etapas.cruza_etapa_de_cotizacion(req, CFG.etapa("prop"), CFG))


class TestMontosYFormato(FrappeTestCase):
	def test_fecha_corta(self):
		self.assertEqual(formato.fecha_corta("2026-11-25", "2026-11-16"), "25 nov")
		self.assertEqual(formato.fecha_corta("2027-01-06", "2026-11-16"), "6 ene 2027")

	def test_monto_usa_cotizacion_cuando_el_historico_esta_en_cero(self):
		self.assertEqual(etapas.monto_de(oportunidad(opportunity_amount=0), CFG, 4500), 4500)
		self.assertEqual(etapas.monto_de(oportunidad(presupuesto_declarado_por_el_cliente=800), CFG, 4500), 800)
		self.assertEqual(etapas.monto_de(oportunidad(opportunity_amount=1200), CFG, 4500), 1200)

	def test_monto_en_otra_moneda_usa_la_tasa_de_la_oportunidad(self):
		usd = oportunidad(currency="USD", conversion_rate=7.63, presupuesto_declarado_por_el_cliente=1000)
		self.assertAlmostEqual(etapas.monto_de(usd, CFG, 0), 7630)
		# La cotización ya viene en moneda de la empresa (base_grand_total): no se vuelve a convertir.
		self.assertEqual(etapas.monto_de(oportunidad(currency="USD", conversion_rate=7.63), CFG, 4500), 4500)
		# Sin tasa (registros viejos) se toma 1.
		self.assertEqual(etapas.tasa_de(oportunidad(conversion_rate=0)), 1)

	def test_fecha_cierre(self):
		self.assertEqual(
			etapas.fecha_cierre_de(oportunidad(fecha_estimada_aprobacion="2026-11-20"), CFG), date(2026, 11, 20)
		)
		self.assertEqual(etapas.fecha_cierre_de(oportunidad(expected_closing="2026-12-01"), CFG), date(2026, 12, 1))
		self.assertIsNone(etapas.fecha_cierre_de(oportunidad(), CFG))

	def test_semaforo_de_dias_lleva_texto(self):
		self.assertEqual(formato.semaforo_dias(7, 7, 14)["clave"], "verde")
		self.assertEqual(formato.semaforo_dias(8, 7, 14)["clave"], "amarillo")
		self.assertEqual(formato.semaforo_dias(14, 7, 14)["clave"], "amarillo")
		self.assertEqual(formato.semaforo_dias(15, 7, 14)["clave"], "rojo")
		for dias in (0, 10, 30):
			self.assertTrue(formato.semaforo_dias(dias, 7, 14)["texto"])

	def test_ritmo(self):
		self.assertEqual(formato.ritmo(100, 100, 0.5)["clave"], "verde")
		self.assertEqual(formato.ritmo(50, 100, 0.5)["clave"], "verde")
		self.assertEqual(formato.ritmo(42, 100, 0.5)["clave"], "amarillo")
		self.assertEqual(formato.ritmo(10, 100, 0.5)["clave"], "rojo")
		# El mensaje es el del mockup, no el nombre del color.
		self.assertEqual(formato.ritmo(100, 100, 0.5)["texto"], "Llegó a meta")
		self.assertTrue(formato.ritmo(10, 100, 0.5)["texto"].startswith("No ha llegado a la meta"))
		self.assertEqual(formato.ritmo(10, 100, 0.5)["color"], "Rojo")

	def test_ritmo_a_inicio_de_mes_queda_en_gris(self):
		# Día 1 a 5: bajo el ritmo es gris con su porcentaje; en ritmo sigue verde.
		inicio = formato.ritmo(0, 70, 1 / 31, dias_transcurridos=1)
		self.assertEqual(inicio["clave"], "gris")
		self.assertEqual(inicio["texto"], "Inicio de mes · 0% de cumplimiento")
		self.assertEqual(formato.ritmo(1, 100, 5 / 31, dias_transcurridos=5)["clave"], "gris")
		self.assertEqual(formato.ritmo(20, 100, 5 / 31, dias_transcurridos=5)["clave"], "verde")
		# Desde el día 6 vuelve el semáforo normal.
		self.assertEqual(formato.ritmo(1, 100, 6 / 31, dias_transcurridos=6)["clave"], "rojo")
		self.assertEqual(formato.ritmo(0, 0, 1 / 31, dias_transcurridos=1)["texto"], "Sin meta registrada")

	def test_fraccion_del_mes(self):
		ctx = Contexto("u", "n", date(2026, 10, 1), date(2026, 10, 31), date(2026, 10, 31))
		self.assertEqual(ctx.fraccion_del_mes, 1)
		ctx.hoy = date(2026, 12, 5)
		self.assertEqual(ctx.fraccion_del_mes, 1)
		self.assertEqual(ctx.dias_transcurridos, 31)
		ctx.hoy = date(2026, 10, 3)
		self.assertEqual(ctx.dias_transcurridos, 3)
