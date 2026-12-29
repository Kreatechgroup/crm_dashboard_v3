"""CRM Retail: criterios de aceptación de la especificación Retail (§6) y reglas propias.

1. El asesor ve su mes en curso sin configurar nada, con su nombre (no su correo ni su puesto).
2. El facturado de Marielos de octubre coincide con el reporte de comisiones (Consolidado
   Ventas Retail) del mismo periodo.
3. Una cotización con 8 días sin contacto sale en rojo; con 15 ya no está en la lista
   sino en «Cerrar el ciclo».
4. No se puede dar por perdida una cotización sin elegir motivo.
5. «Crear oportunidad» deja la visita y la oportunidad ligadas en los dos sentidos.
6. La página carga en menos de 3 segundos con un mes de datos.

También la pestaña «Actividad» (la misma de CRM Proyectos, con las metas de Abito).

Las pruebas que leen datos reales del sitio de pruebas (2 y 6) se saltan si no existen;
las demás no escriben en la base.
"""

import time
from datetime import date
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, get_first_day, getdate, nowdate

from crm_dashboard_v3.crm_tableros.common import actividad, alcance, contexto, metas, ventas
from crm_dashboard_v3.crm_tableros.common.contexto import Contexto
from crm_dashboard_v3.crm_tableros.common.etapas import etapa_efectiva
from crm_dashboard_v3.crm_tableros.common.tableros import tablero_de
from crm_dashboard_v3.crm_tableros.retail import api, dia
from crm_dashboard_v3.crm_tableros.retail.config import ABITO_GT, ABITO_PA, RETAIL, TABLERO

SP_ASESORA = "Asesor Retail Prueba - UM"
SP_JEFE_PA = "Jefe de Showroom PA Prueba"
SP_JEFE_GT = "Jefe de Showroom Comercial Prueba - UM"
MARIELOS_SP = "Asesor Retail María Moreira - UM"
MARIELOS = "mmoreira@abitolatam.com"


def _ctx(es_jefe=False, **campos):
	hoy = getdate(nowdate())
	base = {
		"usuario": "asesora@prueba.test",
		"nombre": "Asesora de prueba",
		"desde": get_first_day(hoy),
		"hasta": add_days(get_first_day(hoy), 29),
		"hoy": hoy,
		"empleado": "EMP-PRUEBA",
		"company": "Umob S.A.",
		"establecimiento": ABITO_GT,
		"sales_persons": {SP_ASESORA: RETAIL},
		"es_jefe": es_jefe,
	}
	base.update(campos)
	return Contexto(**base)


def _cot(name, dias_cotizacion, opportunity="OPTY-1", valid_till=None, owner="asesora@prueba.test", monto=1000):
	hoy = getdate(nowdate())
	return frappe._dict(
		name=name,
		owner=owner,
		customer_name=f"Cliente {name}",
		party_name=None,
		base_grand_total=monto,
		transaction_date=add_days(hoy, -dias_cotizacion),
		valid_till=valid_till or add_days(hoy, 30),
		opportunity=opportunity,
	)


class TestConfiguracionRetail(FrappeTestCase):
	def test_las_oportunidades_retail_de_abito_son_de_crm_retail(self):
		self.assertEqual(tablero_de(RETAIL, ABITO_GT), TABLERO)
		self.assertEqual(tablero_de(RETAIL, ABITO_PA), TABLERO)
		# Proyectos de Abito y Retail de Plus no son de este tablero.
		self.assertNotEqual(tablero_de("Proyectos", ABITO_GT), TABLERO)
		self.assertNotEqual(tablero_de(RETAIL, "Plus Fontabella Importado"), TABLERO)

	def test_etapas_cotizada_seguimiento_ganada_perdida(self):
		self.assertEqual([e.titulo for e in TABLERO.etapas.etapas], ["Cotizada", "Seguimiento", "Ganada", "Perdida"])
		self.assertEqual(TABLERO.etapas.por_status("Converted").titulo, "Ganada")
		self.assertEqual(TABLERO.etapas.por_status("Lost").titulo, "Perdida")
		# Los valores viejos de embudo_state_v2 se leen como etapas Retail.
		self.assertEqual(etapa_efectiva({"embudo_state_v2": "Presentar cotización"}, TABLERO.etapas).titulo, "Cotizada")
		self.assertEqual(etapa_efectiva({"embudo_state_v2": "Dar seguimiento"}, TABLERO.etapas).titulo, "Seguimiento")

	def test_seguimiento_exige_monto_fecha_y_cotizacion(self):
		from crm_dashboard_v3.crm_tableros.common import etapas

		rel = MagicMock(cotizaciones_enviadas=[], ultima_actividad=None)
		doc = frappe._dict(opportunity_amount=0, expected_closing=None)
		falta = etapas.faltantes(doc, TABLERO.etapas.etapa("seg"), TABLERO.etapas, rel)
		self.assertEqual(len(falta), 3)
		doc = frappe._dict(opportunity_amount=500, expected_closing="2026-12-15")
		rel.cotizaciones_enviadas = [frappe._dict(name="QTN-1")]
		self.assertEqual(etapas.faltantes(doc, TABLERO.etapas.etapa("seg"), TABLERO.etapas, rel), [])


class TestAlcanceRetail(FrappeTestCase):
	def test_asesor_ve_su_mes_en_curso_con_su_nombre(self):
		"""Criterio 1: sin configurar nada, el mes en curso y su nombre (no correo ni puesto)."""
		empleados = [frappe._dict(name="EMP-A", employee_name="Marielos Moreira", status="Active", designation="Asesor de Ventas Retail")]
		sps = [frappe._dict(name=SP_ASESORA, company="Umob S.A.", establecimiento=ABITO_GT)]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "es_jefe", return_value=False),
			patch("frappe.get_cached_value", return_value="GTQ"),
		):
			ctx = contexto.obtener(TABLERO, usuario="asesora@prueba.test")
		self.assertEqual(ctx.desde, get_first_day(getdate(nowdate())))
		with patch.object(contexto, "obtener", return_value=ctx):
			a = alcance.obtener(TABLERO)
		self.assertEqual(a.base["titulo"], "Mi día · Marielos Moreira")
		self.assertNotIn("@", a.base["titulo"])
		self.assertNotIn("Asesor Retail", a.base["titulo"])
		self.assertEqual(a.base["mes"], getdate(nowdate()).strftime("%Y-%m"))

	def _jefe(self, roles, sps):
		empleados = [frappe._dict(name="EMP-J", employee_name="Jefa", status="Active", designation="Jefe de Showroom Comercial")]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "establecimientos_con_asesores", return_value=[ABITO_PA, ABITO_GT]),
			patch("frappe.get_roles", return_value=roles),
			patch("frappe.db.get_value", return_value="Grupo Creative, S.A. / Panamá"),
			patch("frappe.get_cached_value", return_value="USD"),
		):
			return contexto.obtener(TABLERO, usuario="jefa@prueba.test")

	def test_jefe_de_showroom_de_guatemala_elige_el_pais_y_la_de_panama_no(self):
		# Douglas (jefe de showroom de Abito GT) ve las dos tiendas y elige.
		ctx = self._jefe(["Jefe de Abito"], [frappe._dict(name=SP_JEFE_GT, company="Umob S.A.", establecimiento=ABITO_GT)])
		self.assertTrue(ctx.es_jefe)
		self.assertEqual(set(ctx.establecimientos), {ABITO_PA, ABITO_GT})
		self.assertTrue(ctx.pedir_establecimiento)
		self.assertEqual(ctx.tiendas_propias, [ABITO_GT])
		# Andrea (jefa de Panamá, con Sales Person de asesora en GT): solo Panamá, sin elegir.
		sps = [
			frappe._dict(name="Asesor Retail Prueba - UM", company="Umob S.A.", establecimiento=ABITO_GT),
			frappe._dict(name=SP_JEFE_PA, company="Grupo Creative, S.A. / Panamá", establecimiento=ABITO_PA),
		]
		ctx = self._jefe(["Jefe de Abito"], sps)
		self.assertEqual(ctx.establecimientos, [ABITO_PA])
		self.assertFalse(ctx.pedir_establecimiento)

	def test_jefe_de_showroom_entra_a_la_tienda_que_elige(self):
		sps = [frappe._dict(name=SP_JEFE_GT, company="Umob S.A.", establecimiento=ABITO_GT)]
		empleados = [frappe._dict(name="EMP-J", employee_name="Jefe", status="Active", designation="Jefe de Showroom Comercial")]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "establecimientos_con_asesores", return_value=[ABITO_PA, ABITO_GT]),
			patch("frappe.get_roles", return_value=["Jefe de Abito"]),
			patch("frappe.db.get_value", return_value="Grupo Creative, S.A. / Panamá"),
			patch("frappe.get_cached_value", return_value="USD"),
		):
			ctx = contexto.obtener(TABLERO, establecimiento=ABITO_PA, usuario="jefe@prueba.test")
		self.assertFalse(ctx.pedir_establecimiento)
		self.assertEqual(ctx.establecimiento, ABITO_PA)

	def test_jefe_de_plus_ve_solo_abito_guatemala(self):
		# Aura (rol «Jefe de Plus», sin Sales Person en Abito): Abito GT completa, no Panamá.
		ctx = self._jefe(["Jefe de Plus", "Asesor de ventas retail"], [])
		self.assertTrue(ctx.es_jefe)
		self.assertEqual(ctx.establecimientos, [ABITO_GT])
		self.assertEqual(ctx.tiendas_propias, [ABITO_GT])
		self.assertFalse(ctx.pedir_establecimiento)

	def _alcance_de_tienda(self, ctx, asesor=None):
		douglas = contexto.Asesor("EMP-D", "Douglas", "d@x", {SP_JEFE_GT: RETAIL}, ventas_propias=True)
		andrea = contexto.Asesor("EMP-A", "Andrea", "a@x", {SP_JEFE_PA: RETAIL}, ventas_propias=True)
		asesora = contexto.Asesor("EMP-X", "Asesora", "x@x", {SP_ASESORA: RETAIL})
		with (
			patch.object(contexto, "obtener", return_value=ctx),
			patch.object(contexto, "asesores_de_tienda", return_value=[andrea, asesora] if ctx.establecimiento == ABITO_PA else [douglas, asesora]),
		):
			return alcance.obtener(TABLERO, asesor=asesor)

	def test_jefe_en_otra_tienda_no_ve_al_jefe_de_esa_tienda(self):
		ctx = _ctx(es_jefe=True)
		ctx.establecimiento, ctx.tiendas_propias = ABITO_PA, [ABITO_GT]
		a = self._alcance_de_tienda(ctx)
		self.assertEqual([x["nombre"] for x in a.base["asesores"]], ["Asesora"])
		self.assertEqual([x.nombre for x in a.seleccion], ["Asesora"])
		# Sus ventas siguen en la tienda.
		self.assertEqual([x.nombre for x in a.ocultos], ["Andrea"])
		with self.assertRaises(frappe.ValidationError):
			self._alcance_de_tienda(ctx, asesor="EMP-A")
		# En su propia tienda sí ve al jefe; el gerente ve a todos.
		ctx.establecimiento = ABITO_GT
		self.assertEqual(len(self._alcance_de_tienda(ctx).base["asesores"]), 2)
		ctx.establecimiento, ctx.es_jefe_global = ABITO_PA, True
		self.assertEqual(self._alcance_de_tienda(ctx).ocultos, [])

	def test_la_tienda_suma_al_jefe_oculto_sin_mostrar_sus_documentos(self):
		from crm_dashboard_v3.crm_tableros.common import consolidado

		visible = {"columnas": {"Retail": {"facturas": ["SINV-X"], "otras": {"monto": 0, "nombres": []}, "ordenes": {"monto": 10, "nombres": ["SO-X"]}}}, "comision": {"total": 1}, "documentos": ["x"]}
		tienda = {"columnas": {"Retail": {"facturado": 30, "facturas": ["SINV-A", "SINV-X"], "otras": {"monto": 0, "nombres": []}, "ordenes": {"monto": 30, "nombres": ["SO-A", "SO-X"]}}}, "comision": {"total": 3}, "documentos": ["a", "x"]}
		consolidado._sin_detalle_de_ocultos(tienda, visible)
		col = tienda["columnas"]["Retail"]
		self.assertEqual((col["facturado"], col["ordenes"]["monto"]), (30, 30))
		self.assertEqual((col["facturas"], col["ordenes"]["nombres"]), (["SINV-X"], ["SO-X"]))
		self.assertEqual((tienda["comision"], tienda["documentos"]), ({"total": 1}, ["x"]))

	def test_jefe_de_abito_sin_sales_person_de_jefe_ve_solo_su_tienda(self):
		# Rol «Jefe de Abito» sin Sales Person «Jefe de Showroom …»: solo sus tiendas, sin elegir.
		sps = [frappe._dict(name="Asesor Retail Prueba - UM", company="Umob S.A.", establecimiento=ABITO_GT)]
		ctx = self._jefe(["Jefe de Abito"], sps)
		self.assertEqual(ctx.establecimientos, [ABITO_GT])
		self.assertFalse(ctx.pedir_establecimiento)
		self.assertEqual(ctx.establecimiento, ABITO_GT)

	def test_gerente_elige_la_tienda_antes_de_ver_datos(self):
		ctx = self._jefe(["Gerente de negocios retail"], [])
		self.assertTrue(ctx.pedir_establecimiento)
		self.assertIsNone(ctx.establecimiento)
		with patch.object(contexto, "obtener", return_value=ctx):
			resultado = api.get_tablero()
		self.assertTrue(resultado["pedir_establecimiento"])
		self.assertNotIn("lista", resultado)
		self.assertEqual({t["nombre"] for t in resultado["tiendas"]}, {"Abito Fontabella", "Abito Panamá · Dream Plaza"})

	def test_jefe_de_tienda_aparece_con_ventas_propias_y_el_gerente_no(self):
		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return []
			return {
				"Sales Person": [
					frappe._dict(name="Asesor Retail PA Tania", employee="EMP-T"),
					frappe._dict(name=SP_JEFE_PA, employee="EMP-J"),
					frappe._dict(name="Gerente de Negocios Retail PA Prueba", employee="EMP-G"),
				],
				"Employee": [
					frappe._dict(name="EMP-T", employee_name="Tania", user_id="tania@prueba.test", designation="Asesor de Ventas Retail"),
					frappe._dict(name="EMP-J", employee_name="Andrea", user_id="andrea@prueba.test", designation="Jefe de Showroom Comercial"),
					frappe._dict(name="EMP-G", employee_name="Antonio", user_id="antonio@prueba.test", designation="Gerente de Negocios Retail"),
				],
				"Has Role": [
					frappe._dict(parent="andrea@prueba.test", role="Jefe de Abito"),
					frappe._dict(parent="antonio@prueba.test", role="Gerente de negocios retail"),
					frappe._dict(parent="antonio@prueba.test", role="Jefe de Abito"),
				],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, ABITO_PA)
		self.assertEqual([a.nombre for a in asesores], ["Andrea", "Tania"])
		andrea = asesores[0]
		self.assertTrue(andrea.ventas_propias)
		self.assertEqual(andrea.sales_persons_de_meta, {})
		self.assertEqual(set(andrea.sales_persons_de_ventas), {SP_JEFE_PA})
		self.assertFalse(asesores[1].ventas_propias)

	def _helen_y_jorge(self, flopez_activo):
		"""Helen y Jorge tienen flopez@ como «User» de su Sales Person."""

		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return []
			if doctype == "Employee" and kwargs.get("pluck") == "user_id":
				return ["flopez@prueba.test"] if flopez_activo else []
			return {
				"Sales Person": [
					frappe._dict(name="Asesor Retail Helen - UM", employee="EMP-H", user="flopez@prueba.test"),
					frappe._dict(name="Asesor Retail Jorge - UM", employee="EMP-J", user="flopez@prueba.test"),
				],
				"Employee": [
					frappe._dict(name="EMP-H", employee_name="Helen", user_id="helen@prueba.test", designation="Asesor de Ventas Retail"),
					frappe._dict(name="EMP-J", employee_name="Jorge", user_id="jorge@prueba.test", designation="Asesor de Ventas Retail"),
				],
				"Has Role": [],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			return contexto.asesores_de_tienda(TABLERO, ABITO_GT)

	def test_asesor_se_asocia_por_su_usuario_y_el_user_de_su_sales_person(self):
		"""Como en CRM Proyectos: Sales Person y usuario."""
		helen, jorge = self._helen_y_jorge(flopez_activo=True)
		self.assertEqual(helen.usuarios, ["helen@prueba.test", "flopez@prueba.test"])
		self.assertEqual(jorge.usuarios, ["jorge@prueba.test", "flopez@prueba.test"])
		self.assertEqual(dia._usuarios([helen, jorge]), ["helen@prueba.test", "flopez@prueba.test", "jorge@prueba.test"])
		self.assertEqual(dia._nombres_por_usuario([helen, jorge])["flopez@prueba.test"], "Helen / Jorge")

	def test_el_user_del_sales_person_sin_empleado_activo_no_se_asocia(self):
		"""Solo personas con empleado activo: flopez@ salió de la empresa (Left)."""
		helen, jorge = self._helen_y_jorge(flopez_activo=False)
		self.assertEqual(helen.usuarios, ["helen@prueba.test"])
		self.assertEqual(jorge.usuarios, ["jorge@prueba.test"])

	def test_sin_empleado_activo_no_entra_como_asesor(self):
		empleados = [frappe._dict(name="EMP-X", employee_name="Ex asesor", status="Left", designation="Asesor de Ventas Retail")]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario") as sps,
			patch.object(contexto, "es_jefe", return_value=False),
		):
			ctx = contexto.obtener(TABLERO, usuario="ex@prueba.test")
		self.assertIn("no está activo", ctx.mensaje)
		sps.assert_not_called()

	def test_tiendas_solo_con_empleados_activos(self):
		def get_all(doctype, **kwargs):
			if doctype == "Sales Person":
				return [
					frappe._dict(establecimiento=ABITO_GT, employee="EMP-A"),
					frappe._dict(establecimiento=ABITO_PA, employee="EMP-L"),
				]
			# El filtro status = Active lo aplica la consulta: solo vuelve EMP-A.
			return [frappe._dict(name="EMP-A", designation="Asesor de Ventas Retail")]

		with patch("frappe.get_all", side_effect=get_all):
			self.assertEqual(contexto.establecimientos_con_asesores(TABLERO), [ABITO_GT])

	def test_jefa_de_panama_no_aparece_en_guatemala(self):
		"""Andrea tiene un Sales Person en Abito Fontabella, pero su Sales Person de jefa es de Panamá."""

		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return [frappe._dict(name=SP_JEFE_PA, employee="EMP-J", establecimiento=ABITO_PA)]
			return {
				"Sales Person": [
					frappe._dict(name="Asesor Retail Marielos - UM", employee="EMP-M"),
					frappe._dict(name="Asesor Retail Andrea - UM", employee="EMP-J"),
				],
				"Employee": [
					frappe._dict(name="EMP-M", employee_name="Marielos", user_id="marielos@prueba.test", designation="Asesor de Ventas Retail"),
					frappe._dict(name="EMP-J", employee_name="Andrea", user_id="andrea@prueba.test", designation="Jefe de Showroom Comercial"),
				],
				"Has Role": [frappe._dict(parent="andrea@prueba.test", role="Jefe de Abito")],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, ABITO_GT)
		self.assertEqual([a.nombre for a in asesores], ["Marielos"])

	def test_solo_puestos_de_asesor_cuentan_en_la_tienda(self):
		"""Un empleado de otra área con Sales Person «Asesor Retail …» no es asesor del tablero."""

		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return []
			return {
				"Sales Person": [
					frappe._dict(name="Asesor Retail Marielos - UM", employee="EMP-M"),
					frappe._dict(name="Asesor Retail Logistica - UM", employee="EMP-L"),
				],
				"Employee": [
					frappe._dict(name="EMP-M", employee_name="Marielos", user_id="marielos@prueba.test", designation="Asesor de Ventas Retail"),
					frappe._dict(name="EMP-L", employee_name="Coordinadora", user_id="logistica@prueba.test", designation="Coordinadora de Importaciones y Producto"),
				],
				"Has Role": [],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, ABITO_GT)
		self.assertEqual([a.nombre for a in asesores], ["Marielos"])

	def test_puesto_que_no_es_de_asesor_no_entra(self):
		empleados = [frappe._dict(name="EMP-L", employee_name="Coordinadora", status="Active", designation="Coordinadora de Importaciones y Producto")]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=[]),
			patch.object(contexto, "es_jefe", return_value=False),
		):
			ctx = contexto.obtener(TABLERO, usuario="logistica@prueba.test")
		self.assertIn("no es de asesor", ctx.mensaje)
		self.assertTrue(TABLERO.es_puesto_de_asesor("Asesor Retail Panamá"))
		self.assertTrue(TABLERO.es_puesto_de_asesor("jefe de showroom comercial"))
		self.assertFalse(TABLERO.es_puesto_de_asesor(None))

	def test_los_motivos_no_dependen_del_permiso_de_lectura_del_catalogo(self):
		"""Los asesores de Abito no pueden leer «Quotation Lost Reason»: el tablero igual debe abrir."""
		from crm_dashboard_v3.crm_tableros.common import acciones

		with (
			patch("frappe.get_list", side_effect=frappe.PermissionError),
			patch("frappe.get_all", return_value=["Precio", "Especificar motivo"]),
		):
			self.assertEqual(acciones.motivos_de_perdida_cotizacion(TABLERO.etapas), ["Precio"])

	def test_meta_de_la_tienda_es_la_del_jefe_de_showroom(self):
		with (
			patch("frappe.get_all", return_value=[SP_JEFE_PA]) as get_all,
			patch.object(metas, "meta_total", return_value={"monto": 110000, "metas": ["M-1"]}) as meta_total,
		):
			meta = metas.meta_de_tienda(TABLERO, ABITO_PA, date(2026, 10, 1), date(2026, 10, 31))
		self.assertEqual(meta, {RETAIL: 110000})
		self.assertEqual(get_all.call_args.kwargs["filters"]["name"], ["like", "%Jefe de Showroom%"])
		# Solo las metas de esa tienda (el jefe de GT tiene también las de Nogales de Cayalá).
		self.assertEqual(meta_total.call_args.args[-1], ABITO_PA)

	def test_meta_anual_suma_cada_mes_y_una_meta_de_varios_meses_aplica_en_cada_uno(self):
		vigentes = [
			frappe._dict(valor_deseado=546000, date_from=date(2026, 1, 1), date_to=date(2026, 2, 28)),
			frappe._dict(valor_deseado=624000, date_from=date(2026, 3, 1), date_to=date(2026, 3, 31)),
			frappe._dict(valor_deseado=1404000, date_from=date(2026, 12, 1), date_to=date(2026, 12, 31)),
		]
		with (
			patch("frappe.get_all", return_value=["Jefe de Showroom Comercial Prueba - UM"]),
			patch.object(metas, "metas_vigentes", return_value=vigentes) as mv,
		):
			total = metas.meta_anual_de_tienda(TABLERO, ABITO_GT, 2026, "Umob S.A.")
		self.assertEqual(total, 546000 * 2 + 624000 + 1404000)
		self.assertEqual(mv.call_args.args[-1], ABITO_GT)

	def test_meta_anual_solo_en_la_tarjeta_del_jefe_de_la_tienda(self):
		from crm_dashboard_v3.crm_tableros.common import consolidado

		ctx = _ctx(es_jefe=True, desde=date(2026, 12, 1), hasta=date(2026, 12, 31), hoy=date(2026, 12, 11))
		jefe = contexto.Asesor("EMP-D", "Douglas", "d@x", {"Jefe de Showroom Comercial Douglas - UM": RETAIL}, ventas_propias=True)
		# Andrea en Guatemala: es jefa (de Panamá) pero aquí solo tiene Sales Person de asesora.
		otra = contexto.Asesor("EMP-A", "Andrea", "a@x", {"Asesor Retail Andrea - UM": RETAIL}, ventas_propias=True)
		asesor = contexto.Asesor("EMP-X", "Asesor", "x@x", {SP_ASESORA: RETAIL})
		with (
			patch.object(metas, "meta_anual_de_tienda", return_value=8935500),
			patch.object(ventas, "ventas_de_tienda", return_value=6000000) as vt,
		):
			m = consolidado._meta_anual(jefe, TABLERO, ctx)
			self.assertIsNone(consolidado._meta_anual(otra, TABLERO, ctx))
			self.assertIsNone(consolidado._meta_anual(asesor, TABLERO, ctx))
		self.assertEqual((m["anio"], m["meta"], m["vendido"]), (2026, 8935500, 6000000))
		self.assertEqual(m["falta"], 2935500)
		self.assertEqual(m["hasta"], "2026-12-11")
		self.assertEqual(vt.call_args.args[0], ("Abito", "Abito Fontabella"))

	def test_ventas_de_otro_pais_se_agrupan_por_pais_y_no_suman_a_la_meta(self):
		from crm_dashboard_v3.crm_tableros.common import consolidado

		def fila(nombre, monto, por_cobrar, comision, futura, tienda="Abito Fontabella"):
			return frappe._dict(
				name=nombre, fecha=date(2026, 12, 8), cliente="Cliente", sales_person="Asesor Retail Andrea - UM",
				monto=monto, por_cobrar=por_cobrar, tasa=1.25, comision=comision, comision_futura=futura,
				moneda="GTQ", empresa="Umob S.A.", establecimiento_lista=tienda,
			)

		grupos = consolidado._otras_monedas(
			[fila("SINV-1", 21921.43, 21921.43, 0, 274.02), fila("SINV-2", 302683.04, 302683.04, 0, 3783.54)], TABLERO
		)
		self.assertEqual(len(grupos), 1)
		g = grupos[0]
		self.assertEqual((g["lugar"], g["moneda"], g["tiendas"]), ("Guatemala", "GTQ", ["Abito Fontabella"]))
		self.assertAlmostEqual(g["facturado"], 324604.47, 2)
		self.assertAlmostEqual(g["cobrado"], 0, 2)
		self.assertAlmostEqual(g["comision_por_cobrar"], 4057.56, 2)
		self.assertEqual([f["name"] for f in g["facturas"]], ["SINV-1", "SINV-2"])
		# Sin país conocido, se nombra por la empresa.
		self.assertEqual(consolidado._otras_monedas([fila("SINV-3", 10, 0, 0.1, 0, tienda=None)], TABLERO)[0]["lugar"], "Umob S.A.")

	def test_otras_monedas_solo_busca_en_empresas_de_otra_moneda(self):
		empresas = [
			frappe._dict(name="Umob S.A.", default_currency="GTQ"),
			frappe._dict(name="Grupo Creative, S.A. / Panamá", default_currency="USD"),
		]
		with (
			patch.object(ventas, "empresas_de_la_moneda", return_value=["Grupo Creative, S.A. / Panamá"]),
			patch("frappe.get_all", return_value=empresas),
			patch.object(ventas, "facturas_atribuidas", return_value=[]) as fa,
		):
			filas = ventas.ventas_en_otras_monedas({"SP": RETAIL}, "a@x", "Grupo Creative, S.A. / Panamá", date(2026, 12, 1), date(2026, 12, 31), RETAIL)
		self.assertEqual(filas, [])
		self.assertEqual(fa.call_args.args[-1], ["Umob S.A."])

	def test_pais_de_factura(self):
		self.assertEqual(TABLERO.pais_de_factura("Abito"), "Guatemala")
		self.assertEqual(TABLERO.pais_de_factura("Grupo Creative"), "Panamá")
		self.assertEqual(TABLERO.pais_de_factura("Otra"), "")


class TestListaDeHoy(FrappeTestCase):
	def _lista(self, cotizaciones, actividades=None):
		with patch(
			"crm_dashboard_v3.crm_tableros.common.consultas.ultimas_actividades", return_value=actividades or {}
		):
			return dia.lista_de_hoy(cotizaciones, TABLERO.etapas, getdate(nowdate()), {"asesora@prueba.test": "Asesora"})

	def test_8_dias_rojo_y_15_dias_pasa_a_cerrar_el_ciclo(self):
		"""Criterio 3."""
		lista, viejas = self._lista([_cot("QTN-8", 8), _cot("QTN-15", 15, opportunity="OPTY-2")])
		self.assertEqual([q["name"] for q in lista], ["QTN-8"])
		self.assertEqual(lista[0]["semaforo"]["clave"], "rojo")
		self.assertEqual(lista[0]["semaforo"]["texto"], "Rojo")
		self.assertEqual([q["name"] for q in viejas], ["QTN-15"])

	def test_semaforo_y_orden(self):
		lista, _v = self._lista(
			[_cot("V", 2, "O1"), _cot("A4", 4, "O2"), _cot("R14", 14, "O3"), _cot("A7", 7, "O4"), _cot("R9", 9, "O5")]
		)
		self.assertEqual([q["name"] for q in lista], ["R14", "R9", "A7", "A4", "V"])
		self.assertEqual([q["semaforo"]["clave"] for q in lista], ["rojo", "rojo", "amarillo", "amarillo", "verde"])

	def test_la_ultima_actividad_reinicia_los_dias(self):
		hoy = getdate(nowdate())
		lista, viejas = self._lista([_cot("QTN-20", 20, "OPTY-9")], {"OPTY-9": frappe._dict(created_on=add_days(hoy, -1))})
		self.assertEqual(viejas, [])
		self.assertEqual(lista[0]["dias"], 1)
		self.assertEqual(lista[0]["semaforo"]["clave"], "verde")

	def test_etiquetas_vence_manana_y_sin_oportunidad(self):
		hoy = getdate(nowdate())
		lista, _v = self._lista([_cot("QTN-S", 1, opportunity=None, valid_till=add_days(hoy, 1))])
		self.assertTrue(lista[0]["vence_manana"])
		self.assertIsNone(lista[0]["oportunidad"])


class TestIndicadores(FrappeTestCase):
	def test_proyeccion_al_cierre(self):
		ctx = _ctx(desde=date(2026, 10, 1), hasta=date(2026, 10, 31), hoy=date(2026, 10, 10))
		self.assertAlmostEqual(dia.proyeccion(1000, ctx), 3100)

	def test_estado_con_texto_y_ventas_propias(self):
		ctx = _ctx(desde=date(2026, 10, 1), hasta=date(2026, 10, 31), hoy=date(2026, 10, 31))
		self.assertEqual(dia.estado_de(100, 100, ctx)["texto"], "Llegó a meta")
		propio = dia.estado_de(100, 0, ctx, ventas_propias=True)
		self.assertIsNone(propio["clave"])
		self.assertIn("sin meta individual", propio["texto"])


class TestLecturaPorUsuariosDelSalesPerson(FrappeTestCase):
	def _doc(self, owner):
		doc = MagicMock(owner=owner)
		doc.check_permission.side_effect = frappe.PermissionError
		return doc

	def test_lee_lo_que_creo_el_user_de_su_sales_person(self):
		ctx = _ctx(usuario="jorge@prueba.test", usuarios_extra=("flopez@prueba.test",))
		with patch.object(contexto, "obtener", return_value=ctx):
			api._verificar(self._doc("flopez@prueba.test"), "read")
			with self.assertRaises(frappe.PermissionError):
				api._verificar(self._doc("otro@prueba.test"), "read")
			# Escribir sigue dependiendo solo del permiso del ERP.
			with self.assertRaises(frappe.PermissionError):
				api._verificar(self._doc("flopez@prueba.test"), "write")


class TestPerderSinMotivo(FrappeTestCase):
	def test_no_se_puede_perder_sin_motivo(self):
		"""Criterio 4: ni vacío ni «Especificar motivo»; se rechaza antes de tocar la cotización."""
		from crm_dashboard_v3.crm_tableros.common import acciones

		for motivo in ("", None, "Especificar motivo"):
			with self.assertRaises(frappe.ValidationError):
				acciones.perder_cotizacion("QTN-NO-EXISTE", TABLERO, motivo, sin_oportunidad=True)


class TestVisitaYOportunidad(FrappeTestCase):
	def _visita(self):
		visita = MagicMock(
			docstatus=1,
			company="Umob S.A.",
			source="Walk In",
			establecimiento=ABITO_GT,
			asesor="asesora@prueba.test",
			comentario="Busca sillas",
			from_opportunity=None,
		)
		visita.name = "VL-1"
		visita.get.side_effect = lambda campo, default=None: getattr(visita, campo, default)
		return visita

	def test_crear_oportunidad_liga_la_visita_en_los_dos_sentidos(self):
		"""Criterio 5 (sin escribir: el guardado se simula)."""
		visita = self._visita()
		creada = {}

		def get_doc(datos, *args):
			if isinstance(datos, str):
				return visita
			op = MagicMock()
			op.name = "OPTY-NUEVA"
			op.set.side_effect = lambda campo, valor: creada.update({campo: valor})
			creada["datos"] = datos
			return op

		with patch("frappe.get_doc", side_effect=get_doc), patch("frappe.has_permission", return_value=True):
			r = api.crear_oportunidad_de_visita("VL-1", "Customer", "CLI-1", 1500, "Sillas")
		self.assertEqual(r["name"], "OPTY-NUEVA")
		self.assertEqual(creada["custom_visit_log"], "VL-1")
		self.assertEqual(visita.from_opportunity, "OPTY-NUEVA")
		visita.save.assert_called_once()
		d = creada["datos"]
		self.assertEqual(d["sales_model"], RETAIL)
		self.assertEqual(d["source"], "Walk In")
		self.assertEqual(d["establecimiento_lista"], ABITO_GT)
		self.assertEqual(d["requerimiento"], "Busca sillas")
		self.assertEqual(getdate(d["expected_closing"]), add_days(getdate(nowdate()), 14))

	def test_crear_oportunidad_exige_cliente_monto_y_tipo(self):
		with patch("frappe.get_doc", return_value=self._visita()):
			with self.assertRaises(frappe.ValidationError):
				api.crear_oportunidad_de_visita("VL-1", "Customer", "", 0, "")

	def test_no_se_liga_una_visita_que_ya_tiene_oportunidad(self):
		visita = self._visita()
		visita.from_opportunity = "OPTY-OTRA"
		with patch("frappe.get_doc", return_value=visita):
			with self.assertRaises(frappe.ValidationError):
				api.vincular_oportunidad_a_visita("VL-1", "OPTY-1")


class TestDatosRealesDelSitio(FrappeTestCase):
	"""Lectura del sitio de pruebas (copia de producción). Se saltan si faltan los datos."""

	def test_facturado_de_marielos_de_octubre_coincide_con_el_consolidado(self):
		"""Criterio 2. El consolidado es una foto del día en que se envió: si después se cambió el
		Sales Person en Comisiones Asesor de una orden (queda en su Version), esa factura se
		descuenta de la comparación. En la copia de pruebas es SO-08688 (SINV-15120), corregida
		el 5 nov, después del consolidado del 1 nov."""
		nombre = f"{MARIELOS_SP}-2026-10-31"
		consolidado = frappe.db.get_value(
			"Consolidado Ventas Retail",
			{"name": nombre, "docstatus": 1},
			["total_sin_iva", "total_facturas", "modified"],
			as_dict=True,
		)
		if not consolidado:
			self.skipTest(f"No existe el Consolidado Ventas Retail {nombre} en este sitio.")
		filas = ventas.facturas_atribuidas(
			{MARIELOS_SP: RETAIL}, MARIELOS, "Umob S.A.", date(2026, 10, 1), date(2026, 10, 31), RETAIL
		)
		ordenes = list({f.sales_order for f in filas if f.sales_order})
		cambiadas = set(
			frappe.get_all(
				"Version",
				filters={
					"ref_doctype": "Sales Order",
					"docname": ["in", ordenes or [""]],
					"creation": [">", consolidado.modified],
					"data": ["like", "%comisiones_asesor%"],
				},
				pluck="docname",
			)
		)
		comparables = [f for f in filas if f.sales_order not in cambiadas]
		self.assertAlmostEqual(sum(f.monto for f in comparables), flt(consolidado.total_sin_iva), places=0)
		self.assertEqual(len({f.name for f in comparables}), consolidado.total_facturas)

	def test_la_pagina_carga_en_menos_de_3_segundos(self):
		"""Criterio 6: la vista de tienda de Abito Fontabella con octubre completo."""
		if not frappe.db.exists("Sales Person", {"establecimiento": ABITO_GT, "enabled": 1}):
			self.skipTest("El sitio no tiene asesores de Abito Fontabella.")
		with patch("frappe.get_roles", return_value=["System Manager"]):
			inicio = time.perf_counter()
			resultado = api.get_tablero(mes="2026-10", establecimiento=ABITO_GT)
			tablero = time.perf_counter() - inicio
			inicio = time.perf_counter()
			api.get_consolidado(mes="2026-10", establecimiento=ABITO_GT)
			consolidado = time.perf_counter() - inicio
		self.assertIn("lista", resultado)
		self.assertLess(tablero, 3, f"get_tablero tardó {tablero:.2f} s")
		self.assertLess(consolidado, 3, f"get_consolidado tardó {consolidado:.2f} s")


	def test_actividad_de_la_tienda_con_noviembre(self):
		"""Pestaña «Actividad»: Abito Fontabella con noviembre completo, primero «Toda la tienda»."""
		if not frappe.db.exists("Sales Person", {"establecimiento": ABITO_GT, "enabled": 1}):
			self.skipTest("El sitio no tiene asesores de Abito Fontabella.")
		with patch("frappe.get_roles", return_value=["System Manager"]):
			inicio = time.perf_counter()
			resultado = api.get_actividad(mes="2026-11", establecimiento=ABITO_GT)
			tarda = time.perf_counter() - inicio
		tarjetas = resultado["actividad"]["tarjetas"]
		self.assertEqual(tarjetas[0]["nombre"], "Toda la tienda")
		self.assertEqual(set(tarjetas[0]["metricas"]), {"visitas", "prospecciones", "test_drives", "leads", "actividades"})
		self.assertLess(tarda, 3, f"get_actividad tardó {tarda:.2f} s")

	def test_metas_de_actividad_de_marielos(self):
		if not frappe.db.exists("Tabla de metas", {"asesor": MARIELOS_SP, "tipo_de_meta": "Visit Log", "docstatus": 1}):
			self.skipTest("El sitio no tiene metas de actividad de María Moreira.")
		ctx = _ctx(desde=date(2026, 11, 1), hasta=date(2026, 11, 30), sales_persons={MARIELOS_SP: RETAIL})
		meta = actividad.metas_de_actividad(TABLERO, [MARIELOS_SP], ctx)
		self.assertTrue({"visitas", "test_drives", "leads", "actividades"} <= set(meta))

	def test_metas_de_actividad_de_panama_sin_tienda_en_la_meta(self):
		"""En Abito PA las metas de actividad no traen establecimiento: igual cuentan."""
		sp = "Asesor Retail PA Tania Ivonne Reyes Robles"
		if not frappe.db.exists("Tabla de metas", {"asesor": sp, "tipo_de_meta": "Visit Log", "docstatus": 1, "disabled": 0}):
			self.skipTest("El sitio no tiene metas de actividad de Tania Reyes.")
		ctx = _ctx(
			desde=date(2026, 11, 1),
			hasta=date(2026, 11, 30),
			company="Grupo Creative, S.A. / Panamá",
			establecimiento=ABITO_PA,
			sales_persons={sp: RETAIL},
		)
		self.assertGreater(actividad.metas_de_actividad(TABLERO, [sp], ctx)["visitas"], 0)


class TestActividadRetail(FrappeTestCase):
	def test_usa_las_metas_de_actividad_como_proyectos(self):
		self.assertEqual(
			dict(TABLERO.metas_actividad),
			{"visitas": "Visit Log", "test_drives": "Test Drive", "leads": "Lead", "actividades": "Opportunity Activity"},
		)

	def test_solo_cuenta_los_asesores_visibles(self):
		"""Los jefes que el jefe que mira no ve (``ocultos``) no entran en la actividad."""
		visible, oculto = MagicMock(name="visible"), MagicMock(name="oculto")
		a = MagicMock(sin_datos=False, base={"titulo": "CRM Retail"}, tablero=TABLERO, ctx=_ctx(es_jefe=True))
		a.seleccion, a.vista_tienda, a.ocultos = [visible], True, [oculto]
		with patch.object(alcance, "obtener", return_value=a), patch.object(
			actividad, "construir", return_value={"actividad": {}}
		) as construir:
			resultado = api.get_actividad(mes="2026-11")
		construir.assert_called_once_with(TABLERO, a.ctx, [visible], True)
		self.assertEqual(resultado, {"titulo": "CRM Retail", "actividad": {}})

	def test_sin_datos_devuelve_solo_la_base(self):
		a = MagicMock(sin_datos=True, base={"mensaje": "Sin Sales Person"})
		with patch.object(alcance, "obtener", return_value=a):
			self.assertEqual(api.get_actividad(), {"mensaje": "Sin Sales Person"})


class TestPanelesRetail(FrappeTestCase):
	"""Datos del servidor para los paneles: visita de una cotización sin oportunidad,
	antigüedad de las vencidas y contacto de la cotización."""

	def test_visita_de_cotizacion_sin_oportunidad_es_del_mismo_asesor_y_de_su_ventana(self):
		q = frappe._dict(name="QTN-1", owner="marielos@prueba.test", transaction_date=date(2026, 11, 5), opportunity=None)
		visita = frappe._dict(name="VL-1", asesor="marielos@prueba.test", fecha_hora="2026-11-04 10:00:00")
		with patch("frappe.get_all", return_value=[visita]) as get_all:
			self.assertEqual(dia.visita_de_cotizacion(q).name, "VL-1")
		filtros = get_all.call_args.kwargs["filters"]
		self.assertEqual(filtros["asesor"], "marielos@prueba.test")
		self.assertEqual(filtros["pidio_cotizacion"], "Si")
		self.assertEqual(filtros["from_opportunity"], ["is", "not set"])
		desde, hasta = filtros["fecha_hora"][1]
		self.assertEqual(getdate(desde), date(2026, 11, 2))
		self.assertEqual(getdate(hasta), date(2026, 11, 5))

	def test_cotizacion_con_oportunidad_no_busca_visita(self):
		q = frappe._dict(name="QTN-2", owner="m@prueba.test", transaction_date=date(2026, 11, 5), opportunity="OPTY-1")
		with patch("frappe.get_all") as get_all:
			self.assertIsNone(dia.visita_de_cotizacion(q))
		get_all.assert_not_called()

	def test_antiguedad_de_las_vencidas(self):
		self.assertEqual(dia.grupo_antiguedad(0), "menos_30")
		self.assertEqual(dia.grupo_antiguedad(29), "menos_30")
		self.assertEqual(dia.grupo_antiguedad(30), "30_90")
		self.assertEqual(dia.grupo_antiguedad(90), "30_90")
		self.assertEqual(dia.grupo_antiguedad(91), "mas_90")

	def test_vencidas_llevan_su_grupo_y_su_usuario(self):
		ctx = _ctx(hoy=date(2026, 11, 30))
		asesor = MagicMock(usuarios=["m@prueba.test"], nombre="Marielos")
		filas = [
			frappe._dict(name="QTN-A", owner="m@prueba.test", customer_name="A", base_grand_total=10, transaction_date=date(2026, 8, 1), valid_till=date(2026, 8, 15), opportunity=None),
			frappe._dict(name="QTN-B", owner="m@prueba.test", customer_name="B", base_grand_total=5, transaction_date=date(2026, 11, 10), valid_till=date(2026, 11, 20), opportunity=None),
		]
		with patch.object(dia, "lista_ciclo", return_value=filas):
			resultado = dia.detalle_ciclo(TABLERO, ctx, [asesor], "vencidas")
		self.assertEqual([(f["name"], f["grupo"], f["usuario"]) for f in resultado], [("QTN-A", "mas_90", "m@prueba.test"), ("QTN-B", "menos_30", "m@prueba.test")])

	def test_contacto_de_la_cotizacion(self):
		q = frappe._dict(customer_name="CF", contact_display="Ana López", contact_mobile="+502 5555-0000", contact_email="ana@prueba.test")
		k = api._contacto(q)
		self.assertTrue(k["consumidor_final"])
		self.assertEqual(k["nombre"], "Ana López")
		self.assertEqual(k["whatsapp"], "50255550000")
		self.assertEqual(k["correo"], "ana@prueba.test")
		local = api._contacto(frappe._dict(customer_name="ARTIS S.A.", contact_mobile="5516 9197", company="Umob S.A."))
		self.assertFalse(local["consumidor_final"])
		self.assertEqual(local["whatsapp"], "50255169197")


class _OportunidadFalsa(frappe._dict):
	"""Oportunidad en memoria para correr el hook validate sin escribir en la base."""

	doctype = "Opportunity"

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.flags = frappe._dict()

	def set(self, campo, valor):
		self[campo] = valor

	def is_new(self):
		return True

	def get_doc_before_save(self):
		return None


def _guardado_desde(cmd, doctype="Opportunity", name="new-opportunity-abc"):
	doc = frappe.as_json({"doctype": doctype, "name": name})
	return patch.object(frappe.local, "form_dict", frappe._dict(cmd=cmd, doc=doc))


FORMULARIO = "frappe.desk.form.save.savedocs"


class TestValidacionesRetail(FrappeTestCase):
	"""Especificación Retail §5: monto > 0, expected_closing (por defecto hoy + 14), motivo al
	perder y etapa ↔ status. El hook nunca bloquea a los scripts del ERP."""

	def _op(self, etapa="Cotizada", **campos):
		base = {
			"name": "OPTY-PRUEBA",
			"sales_model": RETAIL,
			"establecimiento_lista": ABITO_GT,
			"embudo_state_v2": etapa,
			"status": "Open",
			"opportunity_amount": 0,
			"expected_closing": None,
		}
		base.update(campos)
		return _OportunidadFalsa(base)

	def _validar(self, doc):
		from crm_dashboard_v3.crm_tableros.common import eventos

		eventos.validar_oportunidad(doc)
		return doc

	def test_cierre_por_defecto_hoy_mas_14_sin_bloquear(self):
		with _guardado_desde("gclik"):
			doc = self._validar(self._op())
		self.assertEqual(getdate(doc.expected_closing), getdate(add_days(nowdate(), 14)))
		self.assertEqual(doc.probability, 50)

	def test_no_pisa_la_fecha_de_cierre_que_ya_tiene(self):
		fecha = add_days(nowdate(), 40)
		with _guardado_desde("gclik"):
			doc = self._validar(self._op(expected_closing=fecha, opportunity_amount=500))
		self.assertEqual(getdate(doc.expected_closing), getdate(fecha))

	def test_monto_cero_desde_su_formulario_no_se_guarda(self):
		for cmd in (FORMULARIO, "frappe.model.workflow.apply_workflow"):
			with _guardado_desde(cmd), self.assertRaises(frappe.ValidationError):
				self._validar(self._op())

	def test_con_monto_desde_su_formulario_se_guarda(self):
		with _guardado_desde(FORMULARIO):
			doc = self._validar(self._op(opportunity_amount=1500))
		self.assertTrue(doc.expected_closing)

	def test_presupuesto_declarado_cuenta_como_monto_desde_su_formulario(self):
		# Los asesores de Abito llenan el presupuesto y dejan opportunity_amount en cero.
		with _guardado_desde(FORMULARIO):
			doc = self._validar(self._op(presupuesto_declarado_por_el_cliente=2465))
		self.assertTrue(doc.expected_closing)

	def test_monto_cero_desde_un_script_o_desde_otro_documento_se_guarda(self):
		for contexto in (_guardado_desde("gclik"), _guardado_desde(FORMULARIO, doctype="Quotation", name="QTN-1")):
			with contexto:
				self._validar(self._op())

	def test_etapa_cerrada_no_exige_monto_ni_fecha(self):
		with _guardado_desde(FORMULARIO):
			doc = self._validar(self._op("Perdida", lost_reason="Precio"))
		self.assertEqual(doc.status, "Lost")
		self.assertFalse(doc.expected_closing)

	def test_especificar_motivo_no_es_motivo_de_perdida(self):
		with _guardado_desde("gclik"), self.assertRaises(frappe.ValidationError):
			self._validar(self._op("Perdida", lost_reason="Especificar motivo"))

	def test_perdida_pone_lost_y_cero_por_ciento(self):
		with _guardado_desde("gclik"):
			doc = self._validar(self._op("Perdida", lost_reason="Precio"))
		self.assertEqual((doc.status, doc.probability), ("Lost", 0))

	def test_proyectos_no_pone_fecha_ni_exige_monto_al_guardar(self):
		from crm_dashboard_v3.crm_tableros.proyectos.config import TABLERO as PROYECTOS

		with _guardado_desde(FORMULARIO):
			doc = self._validar(
				self._op("1 · Calificar", establecimiento_lista=PROYECTOS.establecimientos[0], sales_model="Proyectos")
			)
		self.assertFalse(doc.expected_closing)


class TestMigracionRetail(FrappeTestCase):
	"""Migración de las abiertas de Abito (fase 2), con las mismas reglas que la de Plus."""

	def _cambio(self, valor, status="Open", lost_reason=None, tiene_orden=False):
		from crm_dashboard_v3.crm_tableros.migracion import etapas_tablero

		fila = frappe._dict(name="OPTY-1", status=status, probability=0, lost_reason=lost_reason, embudo_state_v2=valor)
		return etapas_tablero.cambio_para(fila, TABLERO, tiene_orden)

	def test_valores_viejos_pasan_a_cotizada_o_seguimiento(self):
		for viejo, nuevo, prob in (
			("Presentar cotización", "Cotizada", 50),
			("Investigar al cliente", "Cotizada", 50),
			("Dar seguimiento", "Seguimiento", 75),
			("Negociar", "Seguimiento", 75),
			("Llamar después", "Seguimiento", 75),
		):
			cambio = self._cambio(viejo, status="Quotation")
			self.assertEqual(cambio["valores"]["embudo_state_v2"], nuevo, viejo)
			self.assertEqual(cambio["valores"]["probability"], prob, viejo)

	def test_ganada_abierta_con_orden_pasa_a_converted_y_sin_orden_a_revision(self):
		from crm_dashboard_v3.crm_tableros.migracion import etapas_tablero

		self.assertEqual(self._cambio("Ganada", "Quotation", tiene_orden=True)["valores"]["status"], "Converted")
		self.assertEqual(self._cambio("Ganada", "Quotation")["caso"], etapas_tablero.REVISAR)

	def test_descartada_pasa_a_perdida_con_no_califico(self):
		valores = self._cambio("Descartada", "Quotation")["valores"]
		self.assertEqual((valores["embudo_state_v2"], valores["status"], valores["lost_reason"]), ("Perdida", "Lost", "No calificó"))


PLUS = "Plus Fontabella Importado"


class TestAccesoPorTablero(FrappeTestCase):
	"""Los asesores de Plus no usan CRM Retail (su parte Retail está en CRM Proyectos) y los de
	Abito no usan CRM Proyectos, aunque los roles del ERP se crucen."""

	def _obtener(self, t, sps, usuario="asesor@prueba.test"):
		empleados = [frappe._dict(name="EMP-A", employee_name="Asesor", status="Active", designation="Asesor de Ventas Retail")]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "es_jefe", return_value=False),
			patch("frappe.get_cached_value", return_value="GTQ"),
		):
			return contexto.obtener(t, usuario=usuario)

	def test_asesor_de_plus_no_entra_a_crm_retail(self):
		"""Jimena tiene un Sales Person en Abito Fontabella (árbol de comisiones), pero es de Plus."""
		sps = [
			frappe._dict(name="Asesor Retail Jimena Celis - UM", company="Umob S.A.", establecimiento=PLUS),
			frappe._dict(name="Asesor Retail Jimena Celis (Árbol de Comisiones Abito) - UM", company="Umob S.A.", establecimiento=ABITO_GT),
		]
		ctx = self._obtener(TABLERO, sps)
		self.assertIn("CRM Proyectos", ctx.mensaje)
		self.assertEqual(ctx.sales_persons, {})

	def test_asesor_de_abito_no_entra_a_crm_proyectos(self):
		from crm_dashboard_v3.crm_tableros.proyectos.config import TABLERO as PROYECTOS

		sps = [frappe._dict(name="Asesor Retail Marielos - UM", company="Umob S.A.", establecimiento=ABITO_GT)]
		ctx = self._obtener(PROYECTOS, sps)
		self.assertIn(PLUS, ctx.mensaje)
		self.assertEqual(ctx.sales_persons, {})

	def test_asesor_de_abito_si_entra_a_crm_retail(self):
		sps = [frappe._dict(name="Asesor Retail Marielos - UM", company="Umob S.A.", establecimiento=ABITO_GT)]
		ctx = self._obtener(TABLERO, sps)
		self.assertIsNone(ctx.mensaje)
		self.assertEqual(list(ctx.sales_persons), ["Asesor Retail Marielos - UM"])

	def test_asesor_de_plus_no_aparece_en_la_tienda_de_abito(self):
		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return [frappe._dict(name="Asesor Retail Jimena Celis - UM", employee="EMP-P", establecimiento=PLUS)]
			return {
				"Sales Person": [
					frappe._dict(name="Asesor Retail Marielos - UM", employee="EMP-M"),
					frappe._dict(name="Asesor Retail Jimena (Árbol de Comisiones Abito) - UM", employee="EMP-P"),
				],
				"Employee": [
					frappe._dict(name="EMP-M", employee_name="Marielos", user_id="marielos@prueba.test", designation="Asesor de Ventas Retail"),
					frappe._dict(name="EMP-P", employee_name="Jimena", user_id="jimena@prueba.test", designation="Asesor de Ventas Retail"),
				],
				"Has Role": [],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, ABITO_GT)
		self.assertEqual([a.nombre for a in asesores], ["Marielos"])

	def test_las_acciones_exigen_poder_abrir_el_tablero(self):
		frappe.flags.pop("crm_tableros_acceso", None)
		sin_acceso = MagicMock(mensaje="CRM Retail es para los asesores de Abito.")
		with patch.object(contexto, "obtener", return_value=sin_acceso), self.assertRaises(frappe.PermissionError):
			contexto.exigir_acceso(TABLERO, usuario="jimena@prueba.test")
		con_acceso = MagicMock(mensaje=None)
		with patch.object(contexto, "obtener", return_value=con_acceso) as obtener:
			contexto.exigir_acceso(TABLERO, usuario="marielos@prueba.test")
			contexto.exigir_acceso(TABLERO, usuario="marielos@prueba.test")
		self.assertEqual(obtener.call_count, 1)  # una vez por petición
		frappe.flags.pop("crm_tableros_acceso", None)
