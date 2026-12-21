"""Meta por tienda (empresa y marca): una factura cuenta para la meta de la tienda donde se
factura; el asesor que la vende en otra tienda la comisiona, pero no suma a su meta.
Sin escribir en la base."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm_dashboard_v3.crm_tableros.common import consolidado, ventas
from crm_dashboard_v3.crm_tableros.common.contexto import Contexto
from crm_dashboard_v3.crm_tableros.proyectos.config import PLUS, PROYECTOS, RETAIL
from crm_dashboard_v3.crm_tableros.proyectos.config import TABLERO as PROYECTOS_T
from crm_dashboard_v3.crm_tableros.retail.config import ABITO_GT, ABITO_PA
from crm_dashboard_v3.crm_tableros.retail.config import TABLERO as RETAIL_T

SP_PLUS = "Asesor de Proyectos Retail Prueba - UM"
DESDE, HASTA = date(2026, 12, 1), date(2026, 12, 31)


def _ctx(**campos):
	base = {
		"usuario": "asesora@prueba.test",
		"nombre": "Asesora",
		"desde": DESDE,
		"hasta": HASTA,
		"hoy": date(2026, 12, 16),
		"company": "Umob S.A.",
		"establecimiento": PLUS,
	}
	base.update(campos)
	return Contexto(**base)


def _sql_atribuidas(*tiendas, tipo_orden="Sales"):
	"""Una factura por tienda, todas de la asesora de Plus por Comisiones Asesor (100 %)."""

	def sql(query, params, as_dict=False):
		if "join `tabSales Order`" not in query:
			return []
		comun = dict(company="Umob S.A.", customer_name="Cliente", is_return=0, outstanding_amount=0,
			modelo_orden=PROYECTOS, tipo_orden=tipo_orden, asesor=SP_PLUS, distribucion=100, no_suma_meta=0, base_grand_total=112, neto=100)
		return [
			frappe._dict(name=f"SINV-{i}", posting_date=date(2026, 12, 5 + i), sales_order=f"SO-{i}", establecimiento_lista=t, **comun)
			for i, t in enumerate(tiendas, 1)
		]

	return sql


class TestTiendasDeMeta(FrappeTestCase):
	def test_cada_tienda_cuenta_su_empresa_y_marca(self):
		self.assertEqual(
			PROYECTOS_T.tiendas_de_meta(PLUS), (PLUS, "Plus Fontabella Servicios", "Creative Mobiliario", "Creative.")
		)
		self.assertEqual(RETAIL_T.tiendas_de_meta(ABITO_GT), ("Abito", "Abito Fontabella"))
		self.assertEqual(RETAIL_T.tiendas_de_meta(ABITO_PA), ("Grupo Creative",))
		# Una tienda sin facturas configuradas no filtra.
		self.assertIsNone(RETAIL_T.tiendas_de_meta("Otra tienda"))


class TestFacturaDeOtraTienda(FrappeTestCase):
	def _filas(self, *tiendas, tipo_orden="Sales"):
		with (
			patch.object(ventas, "empresas_de_la_moneda", return_value=["Umob S.A."]),
			patch.object(ventas, "_tasas_de_comision", return_value={SP_PLUS: 1}),
			patch.object(ventas, "_columna_no_suma_meta", return_value="0"),
			patch.object(ventas, "_columna_tienda", return_value="si.`establecimiento_lista`"),
			patch("frappe.db.sql", side_effect=_sql_atribuidas(*tiendas, tipo_orden=tipo_orden)),
		):
			return ventas.facturas_atribuidas(
				{SP_PLUS: PROYECTOS}, "asesora@prueba.test", "Umob S.A.", DESDE, HASTA, RETAIL,
				tiendas_meta=PROYECTOS_T.tiendas_de_meta(PLUS),
			)

	def test_asesor_de_plus_que_vende_en_abito_comisiona_pero_no_suma_a_su_meta(self):
		filas = self._filas(PLUS, "Abito Fontabella", "Creative Mobiliario", "Creative.", "Creative")
		por_tienda = {f.establecimiento_lista: f for f in filas}
		self.assertTrue(por_tienda[PLUS].cuenta_meta)
		self.assertTrue(por_tienda["Creative Mobiliario"].cuenta_meta)
		self.assertTrue(por_tienda["Creative."].cuenta_meta)
		self.assertEqual(por_tienda["Creative"].no_cuenta_por, "otra_tienda")
		abito = por_tienda["Abito Fontabella"]
		self.assertFalse(abito.cuenta_meta)
		self.assertEqual(abito.no_cuenta_por, "otra_tienda")
		# Se comisiona igual: 100 cobrado × 1 % = 1.
		self.assertAlmostEqual(abito.comision, 1)

	def test_el_avance_del_asesor_no_suma_la_de_otra_tienda_pero_si_la_comisiona(self):
		from crm_dashboard_v3.crm_tableros.common import avance

		filas = self._filas(PLUS, "Abito Fontabella")
		meta = [frappe._dict(asesor=SP_PLUS, valor_deseado=1000)]
		r = avance.calcular(filas, meta, {SP_PLUS: PROYECTOS}, 100)
		self.assertEqual(r["facturado"], 100)
		self.assertAlmostEqual(r["comision"], 2)


	def test_orden_maintenance_no_suma_a_la_meta_pero_se_comisiona(self):
		(fila,) = self._filas(PLUS, tipo_orden="Maintenance")
		self.assertFalse(fila.cuenta_meta)
		self.assertEqual(fila.no_cuenta_por, "maintenance")
		self.assertAlmostEqual(fila.comision, 1)
		# Tampoco suma a la tienda donde se factura.
		filas = ventas.facturas_de_la_tienda(RETAIL_T, "Otra tienda", [fila], DESDE, HASTA)
		self.assertEqual(filas, [])


class TestFacturasDeLaTienda(FrappeTestCase):
	def _fila_asesor(self, nombre, tienda, cuenta):
		return frappe._dict(name=nombre, fecha=date(2026, 12, 8), monto=100, modelo=PROYECTOS, cuenta_meta=cuenta,
			establecimiento_lista=tienda, sales_person=SP_PLUS)

	def test_la_tienda_suma_todas_sus_facturas_y_de_creative_mobiliario_solo_las_de_sus_asesores(self):
		de_tienda = [frappe._dict(name="SINV-ABITO-EN-PLUS", fecha=date(2026, 12, 9), monto=500, modelo=RETAIL,
			cuenta_meta=True, establecimiento_lista=PLUS, sales_person="Asesor Retail Abito - UM")]
		asesores = [
			self._fila_asesor("SINV-CM", "Creative Mobiliario", True),
			self._fila_asesor("SINV-PLUS", PLUS, True),  # ya viene en las de la tienda
			self._fila_asesor("SINV-EN-ABITO", "Abito Fontabella", False),
		]
		with patch.object(ventas, "filas_de_tienda", return_value=de_tienda) as ft:
			filas = ventas.facturas_de_la_tienda(PROYECTOS_T, PLUS, asesores, DESDE, HASTA)
		self.assertEqual(ft.call_args.args[0], (PLUS, "Plus Fontabella Servicios"))
		self.assertEqual([f.name for f in filas], ["SINV-ABITO-EN-PLUS", "SINV-CM"])

	def test_sin_facturas_de_tienda_configuradas_suma_las_de_los_asesores(self):
		asesores = [self._fila_asesor("SINV-1", PLUS, True), self._fila_asesor("SINV-2", "Otra", False)]
		filas = ventas.facturas_de_la_tienda(RETAIL_T, "Otra tienda", asesores, DESDE, HASTA)
		self.assertEqual([f.name for f in filas], ["SINV-1"])

	def test_filas_de_tienda_por_establecimiento_de_la_factura_y_distribucion(self):
		consultas = []

		def sql(query, params, as_dict=False):
			consultas.append((query, params))
			return [
				frappe._dict(name="SINV-1", company="Umob S.A.", posting_date=date(2026, 12, 3), customer_name="A", is_return=0,
					establecimiento_lista=ABITO_GT, sales_order="SO-1", modelo_orden=None, asesor="Asesor Retail X - UM",
					distribucion=50, neto=1000),
				frappe._dict(name="SINV-2", company="Umob S.A.", posting_date=date(2026, 12, 4), customer_name="B", is_return=1,
					establecimiento_lista=ABITO_GT, sales_order=None, modelo_orden=None, asesor=None, distribucion=100, neto=-200),
			]

		with (
			patch("frappe.db.has_column", return_value=True),
			patch.object(ventas, "_columna_no_suma_meta", return_value="ifnull(si.`custom_no_suma_a_meta`, 0)"),
			patch("frappe.db.sql", side_effect=sql),
		):
			filas = ventas.filas_de_tienda(("Abito", ABITO_GT), DESDE, HASTA, RETAIL_T.modelo_de_sales_person, RETAIL)
		query, params = consultas[0]
		self.assertIn("in %(lista)s", query)
		self.assertIn("custom_no_suma_a_meta", query)
		self.assertIn("no_calcular_comisiones", query)
		self.assertIn("order_type", query)
		self.assertEqual(params["sin_meta"], "Maintenance")
		self.assertEqual(params["lista"], ("Abito", ABITO_GT))
		self.assertEqual([(f.name, f.monto, f.propia) for f in filas], [("SINV-1", 500, False), ("SINV-2", -200, True)])
		self.assertEqual({f.modelo for f in filas}, {RETAIL})


class TestTarjetaDeLaTienda(FrappeTestCase):
	def test_facturado_de_la_tienda_y_comision_de_sus_asesores(self):
		def fila(nombre, monto, tienda, cuenta, sp=SP_PLUS, comision=0.0):
			return frappe._dict(name=nombre, fecha=date(2026, 12, 8), monto=monto, modelo=PROYECTOS, cuenta_meta=cuenta,
				no_cuenta_por=None if cuenta else "otra_tienda", establecimiento_lista=tienda, sales_person=sp,
				sales_order="SO-1", propia=False, cliente="C", empresa="Umob S.A.", distribucion=100, nota_de_credito=False,
				cobrado=monto, comision=comision, comision_futura=0, por_cobrar=0, tasa=1, neto=monto, gran_total=monto,
				saldo=0, asesor_nombre="Asesora")

		mant = fila("SINV-MANT", 50, PLUS, False, comision=0.5)
		mant.no_cuenta_por = "maintenance"
		de_asesores = [
			fila("SINV-PLUS", 100, PLUS, True, comision=1),
			fila("SINV-EN-ABITO", 300, "Abito Fontabella", False, comision=3),
			mant,
		]
		de_tienda = [fila("SINV-PLUS", 100, PLUS, True), fila("SINV-DE-OTRO", 700, PLUS, True, sp="Asesor Retail Abito - UM")]
		datos = {"meta": {PROYECTOS: 1000}, "facturas": de_asesores, "facturado_por_mes": {}, "ordenes": [],
			"cotizaciones_mes": [], "cotizaciones_vigentes": [], "abiertas": [], "creadas": []}
		with patch.object(consolidado, "_documentos", return_value={}) as docs:
			t = consolidado._tarjeta("Toda la tienda", None, [datos], [PROYECTOS, RETAIL], [], _ctx(), detalle=True, de_tienda=de_tienda)
		total = t["columnas"][consolidado.TOTAL]
		self.assertEqual(total["facturado"], 800)
		self.assertEqual(total["facturas"], ["SINV-DE-OTRO", "SINV-PLUS"])
		self.assertEqual(total["otras"], {"monto": 300, "nombres": ["SINV-EN-ABITO"]})
		# Maintenance va en su propio apartado, no en «No suman a la meta».
		self.assertEqual(total["mantenimiento"], {"monto": 50, "nombres": ["SINV-MANT"]})
		# La comisión es la de los asesores de la tienda (también otra tienda y Maintenance).
		self.assertEqual(t["comision"]["resumen"][consolidado.TOTAL]["comision"], 4.5)
		self.assertEqual(
			{f.name for f in docs.call_args.args[0]["facturas"]}, {"SINV-PLUS", "SINV-DE-OTRO", "SINV-EN-ABITO", "SINV-MANT"}
		)
