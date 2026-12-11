"""Barra de avance de la meta, comisión y bono por sobrecumplimiento (common/avance.py)."""

import frappe
from frappe.tests.utils import FrappeTestCase

from crm_dashboard_v3.crm_tableros.common import avance


def _fila(sp, monto, comision, modelo="Retail", cuenta_meta=True, tasa=1.25, futura=0.0):
	return frappe._dict(
		sales_person=sp,
		modelo=modelo,
		monto=monto,
		comision=comision,
		comision_futura=futura,
		tasa=tasa,
		cuenta_meta=cuenta_meta,
	)


def _meta(sp, valor):
	return frappe._dict(asesor=sp, valor_deseado=valor)


SP_PROY = "Asesor de Proyectos Retail X - UM"
SP_RET = "Asesor Retail X - UM"
SALES_PERSONS = {SP_PROY: "Proyectos", SP_RET: "Retail"}


class TestAvance(FrappeTestCase):
	# Ejemplos de la guía «Así se calcula tu comisión»: meta Q171,000, tasa 1.25 %, todo cobrado.
	def test_guia_venta_250000(self):
		r = avance.resumen(250000, 171000, 3125, 100)
		self.assertEqual((r["excedente"], r["excedente_valido"]), (79000, 79000))
		self.assertAlmostEqual(r["bono"], 987.5)
		self.assertAlmostEqual(r["total"], 4112.5)
		self.assertIn("vuelve a comisionar", avance.mensaje(r))

	def test_guia_doble_de_la_meta(self):
		r = avance.resumen(342000, 171000, 4275, 100)
		self.assertAlmostEqual(r["bono"], 2137.5)
		self.assertAlmostEqual(r["total"], 6412.5)
		self.assertTrue(r["al_tope"])

	def test_guia_arriba_del_doble_el_bono_queda_en_su_maximo(self):
		r = avance.resumen(400000, 171000, 5000, 100)
		self.assertEqual((r["excedente"], r["excedente_valido"]), (229000, 171000))
		self.assertAlmostEqual(r["bono"], 2137.5)
		self.assertAlmostEqual(r["bono_maximo"], 2137.5)
		self.assertAlmostEqual(r["total"], 7137.5)
		self.assertIn("máximo", avance.mensaje(r))

	def test_el_bono_se_libera_en_proporcion_a_lo_cobrado(self):
		# Abigail, dic. 2026: Q737,399.07 contra Q470,250; cobrado Q156,996.80 (comisión 1,962.46).
		r = avance.resumen(737399.07, 470250, 1962.46, 100, 7255.03)
		self.assertAlmostEqual(r["bono_mes"], 267149.07 * 0.0125, places=1)
		self.assertAlmostEqual(r["bono"], 710.97, places=1)
		self.assertAlmostEqual(r["bono"] + r["bono_por_cobrar"], r["bono_mes"])
		self.assertAlmostEqual(r["total_mes"], 9217.49 + r["bono_mes"])

	def test_bajo_la_meta_no_hay_bono(self):
		r = avance.resumen(100000, 171000, 1250, 100)
		self.assertEqual(r["bono"], 0)
		self.assertEqual(r["total"], 1250)
		self.assertEqual(r["falta"], 71000)

	def test_exacto_en_la_meta_no_hay_bono(self):
		r = avance.resumen(171000, 171000, 2137.5, 100)
		self.assertEqual((r["bono"], r["excedente"]), (0, 0))
		self.assertIn("Llegaste", avance.mensaje(r))

	def test_sin_meta_no_hay_bono_ni_porcentaje(self):
		r = avance.resumen(50000, 0, 500, 100)
		self.assertIsNone(r["porcentaje"])
		self.assertEqual(r["bono"], 0)
		self.assertIn("Sin meta", avance.mensaje(r))

	def test_meta_combinada_con_detalle_por_sales_person_y_tasas_individuales(self):
		filas = [
			_fila(SP_PROY, 200000, 2500, "Proyectos", tasa=1.25),
			_fila(SP_RET, 56500, 847.5, tasa=1.5),
		]
		metas = [_meta(SP_PROY, 100000), _meta(SP_RET, 71000)]
		r = avance.calcular(filas, metas, SALES_PERSONS, 100)
		self.assertEqual((r["meta"], r["facturado"]), (171000, 256500))
		self.assertAlmostEqual(r["comision"], 3347.5)
		# El bono sale de la meta combinada: excedente 85,500 de 256,500 vendidos, cada
		# factura con su tasa (= 85,500 × tasa promedio).
		self.assertAlmostEqual(r["bono"], 3347.5 * 85500 / 256500)
		por_sp = {s["sales_person"]: s for s in r["por_sales_person"]}
		self.assertEqual(por_sp[SP_PROY]["porcentaje"], 200)
		self.assertEqual(por_sp[SP_RET]["tasas"], [1.5])

	def test_no_suma_a_la_meta_no_cuenta_en_facturado_pero_si_en_comision(self):
		filas = [_fila(SP_RET, 1000, 12.5), _fila(SP_RET, 500, 6.25, cuenta_meta=False)]
		r = avance.calcular(filas, [_meta(SP_RET, 10000)], SALES_PERSONS, 100)
		self.assertEqual(r["facturado"], 1000)
		self.assertAlmostEqual(r["comision"], 18.75)

	def test_no_suma_a_la_meta_no_genera_bono(self):
		filas = [_fila(SP_RET, 1500, 18.75), _fila(SP_RET, 500, 6.25, cuenta_meta=False)]
		r = avance.calcular(filas, [_meta(SP_RET, 1000)], SALES_PERSONS, 100)
		# Excedente 500 × 1.25 % = 6.25; la factura que no suma no infla el bono.
		self.assertAlmostEqual(r["bono"], 6.25)

	def test_nota_de_credito_resta(self):
		filas = [_fila(SP_RET, 1000, 12.5), _fila(SP_RET, -200, -2.5)]
		r = avance.calcular(filas, [_meta(SP_RET, 10000)], SALES_PERSONS, 100)
		self.assertEqual(r["facturado"], 800)
		self.assertAlmostEqual(r["comision"], 10)

	def test_venta_de_otro_sales_person_suyo_va_al_del_mismo_modelo(self):
		# Sales Person del mismo asesor en otra empresa (otros_sales_persons).
		filas = [_fila("Asesor Retail X - CSA", 1000, 12.5)]
		r = avance.calcular(filas, [_meta(SP_RET, 10000)], SALES_PERSONS, 100)
		self.assertEqual([s["sales_person"] for s in r["por_sales_person"]], [SP_RET])
		self.assertEqual(r["por_sales_person"][0]["facturado"], 1000)

	def test_comision_por_cobrar_aparte(self):
		r = avance.calcular([_fila(SP_RET, 1000, 5, futura=7.5)], [_meta(SP_RET, 10000)], SALES_PERSONS, 100)
		self.assertEqual((r["comision"], r["comision_por_cobrar"]), (5, 7.5))

	def test_sin_meta_ni_ventas_no_hay_barra(self):
		self.assertIsNone(avance.calcular([], [], SALES_PERSONS, 100))
