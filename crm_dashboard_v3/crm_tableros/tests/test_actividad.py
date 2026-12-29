"""Pestaña «Actividad» de CRM Proyectos: conteos del mes y metas de la Tabla de metas.
Sin escribir en la base."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm_dashboard_v3.crm_tableros.common import actividad, metas
from crm_dashboard_v3.crm_tableros.common.contexto import Asesor, Contexto
from crm_dashboard_v3.crm_tableros.proyectos.config import PLUS, PROYECTOS, RETAIL, TABLERO

SP_RETAIL = "Asesor Retail Prueba - UM"
SP_PROYECTOS = "Asesor de Proyectos Retail Prueba - UM"
HOY = date(2026, 12, 16)


def _ctx(**campos):
	base = {
		"usuario": "jefe@prueba.test",
		"nombre": "Jefe",
		"desde": date(2026, 12, 1),
		"hasta": date(2026, 12, 31),
		"hoy": HOY,
		"company": "Umob S.A.",
		"establecimiento": PLUS,
	}
	base.update(campos)
	return Contexto(**base)


def _d(**campos):
	return frappe._dict(campos)


def _docs():
	return {
		"visitas": [
			_d(name="VL-1", usuario="a@x", tipo="Showroom", pidio_cotizacion="Si", cliente_compro="Si", resultado=None, seguimiento=None),
			_d(name="VL-2", usuario="a@x", tipo=None, pidio_cotizacion="No", cliente_compro="No", resultado=None, seguimiento=None),
			_d(name="VL-3", usuario="a@x", tipo="Prospección", resultado="Interesado", seguimiento=date(2026, 12, 10)),
			_d(name="VL-4", usuario="b@x", tipo="Prospección", resultado="Interesado", seguimiento=date(2026, 12, 20)),
		],
		"test_drives": [
			_d(name="TD-1", usuario="a@x", status="Autorizada"),
			_d(name="TD-2", usuario="a@x", status="Cancelado"),
		],
		"leads": [_d(name="L-1", usuario="a@x", status="Lead"), _d(name="L-2", usuario="b@x", status="Opportunity")],
		"actividades": [
			_d(name="OA-1", usuario="a@x", tipo="Llamada"),
			_d(name="OA-2", usuario="a@x", tipo="Llamada"),
			_d(name="OA-3", usuario="a@x", tipo="Chat"),
		],
	}


class TestMetricas(FrappeTestCase):
	def test_conteos_del_asesor(self):
		m = actividad.metricas(["a@x"], _docs(), HOY)
		# Visitas = showroom (sin tipo cuenta como showroom) + prospección.
		self.assertEqual(m["visitas"]["cantidad"], 3)
		self.assertEqual(m["visitas"]["showroom"]["nombres"], ["VL-1", "VL-2"])
		self.assertEqual(m["visitas"]["cotizaron"]["nombres"], ["VL-1"])
		self.assertEqual(m["visitas"]["compraron"]["nombres"], ["VL-1"])
		self.assertEqual(m["prospecciones"]["nombres"], ["VL-3"])
		self.assertEqual(m["prospecciones"]["seguimiento_pasado"]["nombres"], ["VL-3"])
		# El cancelado se muestra en su estado, pero no cuenta.
		self.assertEqual(m["test_drives"]["cantidad"], 1)
		self.assertEqual({g["valor"]: g["cantidad"] for g in m["test_drives"]["por_estado"]}, {"Autorizada": 1, "Cancelado": 1})
		self.assertEqual(m["leads"]["nombres"], ["L-1"])
		self.assertEqual([(g["valor"], g["cantidad"]) for g in m["actividades"]["por_tipo"]], [("Llamada", 2), ("Chat", 1)])

	def test_seguimiento_futuro_no_es_pasado(self):
		m = actividad.metricas(["b@x"], _docs(), HOY)
		self.assertEqual(m["prospecciones"]["seguimiento_pasado"]["cantidad"], 0)

	def test_sin_usuarios_no_consulta(self):
		with patch("frappe.get_all") as ga:
			docs = actividad.documentos([], date(2026, 12, 1), date(2026, 12, 31))
		ga.assert_not_called()
		self.assertEqual(docs["visitas"], [])

	def test_visitas_de_prueba_no_cuentan(self):
		def get_all(doctype, **kw):
			if doctype == "Visit Log":
				return [_d(name="VL-1", test_doc=0), _d(name="VL-2", test_doc=1)]
			return []

		with patch("frappe.get_all", side_effect=get_all):
			docs = actividad.documentos(["a@x"], date(2026, 12, 1), date(2026, 12, 31))
		self.assertEqual([v.name for v in docs["visitas"]], ["VL-1"])


class TestMetasDeActividad(FrappeTestCase):
	def test_vale_la_meta_abierta_mas_reciente_de_la_empresa_del_tablero(self):
		vieja = _d(name="M-1", asesor=SP_RETAIL, valor_deseado=90, date_from=date(2024, 3, 1), date_to=None)
		nueva = _d(name="M-2", asesor=SP_RETAIL, valor_deseado=70, date_from=date(2026, 1, 1), date_to=None)
		with patch.object(metas, "metas_vigentes", return_value=[nueva, vieja]) as mv:
			r = actividad.metas_de_actividad(TABLERO, [SP_RETAIL, SP_PROYECTOS], _ctx())
		self.assertEqual(r, {"visitas": 70, "test_drives": 70, "leads": 70, "actividades": 70})
		# Se filtra por la empresa (no las de Grupo Creative), no por la tienda escrita en la meta.
		self.assertEqual(mv.call_args.args[-1], "Umob S.A.")
		self.assertNotIn("establecimiento", mv.call_args.kwargs)
		self.assertEqual([tipo for _clave, tipo in TABLERO.metas_actividad], ["Visit Log", "Test Drive", "Lead", "Opportunity Activity"])


class TestConstruir(FrappeTestCase):
	def test_la_tienda_suma_las_metas_y_la_actividad_de_sus_asesores(self):
		asesores = [
			Asesor("EMP-A", "Ana", "a@x", {SP_RETAIL: RETAIL}),
			Asesor("EMP-B", "Beto", "b@x", {SP_PROYECTOS: PROYECTOS}),
		]
		meta = {"visitas": 70.0, "test_drives": 2.0, "leads": 15.0, "actividades": 80.0}
		vacio = {"visitas": [], "test_drives": [], "leads": [], "actividades": []}
		with (
			patch.object(actividad, "documentos", side_effect=[_docs(), vacio]),
			patch.object(actividad, "metas_de_actividad", return_value=meta),
		):
			r = actividad.construir(TABLERO, _ctx(), asesores, vista_tienda=True)["actividad"]
		tienda, ana, beto = r["tarjetas"]
		self.assertTrue(tienda["es_tienda"])
		self.assertEqual(tienda["metricas"]["visitas"]["cantidad"], 4)
		self.assertEqual(tienda["metricas"]["visitas"]["meta"], 140)
		self.assertEqual(ana["metricas"]["visitas"]["cantidad"], 3)
		self.assertEqual(ana["metricas"]["actividades"]["anterior"], 0)
		self.assertEqual(beto["metricas"]["leads"]["nombres"], ["L-2"])
		# Prospección no tiene tipo de meta: sin meta ni semáforo.
		self.assertNotIn("meta", ana["metricas"]["prospecciones"])
		self.assertIn("estado", ana["metricas"]["visitas"])
		self.assertEqual(r["mes_anterior"], "2026-11")
		# El detalle de abajo trae todos los documentos, con el nombre del asesor.
		self.assertEqual({x["asesor"] for x in r["filas"]["visitas"]}, {"Ana", "Beto"})

	def test_el_asesor_solo_ve_su_tarjeta(self):
		asesor = Asesor("EMP-A", "Ana", "a@x", {SP_RETAIL: RETAIL})
		with (
			patch.object(actividad, "documentos", return_value=_docs()),
			patch.object(actividad, "metas_de_actividad", return_value={}),
		):
			r = actividad.construir(TABLERO, _ctx(), [asesor], vista_tienda=False)["actividad"]
		self.assertEqual([t["nombre"] for t in r["tarjetas"]], ["Ana"])
		self.assertEqual(r["tarjetas"][0]["metricas"]["visitas"]["nombres"], ["VL-1", "VL-2", "VL-3"])


class TestFilas(FrappeTestCase):
	"""Detalle de documentos que se muestra bajo las tarjetas."""

	def test_filas_con_asesor_cliente_y_orden_por_fecha(self):
		docs = _docs()
		docs["actividades"] = [
			_d(name="OA-1", usuario="a@x", tipo="Llamada", fecha="2026-12-02 10:00:00", oportunidad="OPP-1", comentario="<p>Llamé  al cliente</p>"),
			_d(name="OA-2", usuario="b@x", tipo="Chat", fecha="2026-12-05 09:00:00", oportunidad=None, comentario="x" * 300),
		]
		with patch("frappe.get_all", return_value=[_d(name="OPP-1", customer_name="Cliente Uno", party_name="CUST-1")]) as ga:
			f = actividad.filas(docs, {"a@x": "Ana", "b@x": "Beto"})
		# Solo se consulta el cliente de las oportunidades ligadas.
		self.assertEqual(ga.call_args.kwargs["filters"], {"name": ["in", ["OPP-1"]]})
		oa2, oa1 = f["actividades"]
		self.assertEqual((oa1["name"], oa1["asesor"], oa1["cliente"], oa1["comentario"]), ("OA-1", "Ana", "Cliente Uno", "Llamé al cliente"))
		self.assertEqual((oa2["asesor"], oa2["cliente"]), ("Beto", ""))
		self.assertEqual(len(oa2["comentario"]), actividad.LARGO_TEXTO)
		self.assertTrue(oa2["comentario"].endswith("…"))

	def test_cada_numero_de_las_tarjetas_tiene_sus_filas(self):
		docs = _docs()
		f = actividad.filas(docs, {})
		m = actividad.metricas(["a@x", "b@x"], docs, HOY)
		por_tipo = {"visitas": "visitas", "prospecciones": "visitas", "test_drives": "test_drives", "leads": "leads", "actividades": "actividades"}
		for clave, origen in por_tipo.items():
			nombres = {x["name"] for x in f[origen]}
			self.assertLessEqual(set(m[clave]["nombres"]), nombres, clave)
		# Sin nombre de empleado, queda el usuario.
		self.assertIn(f["leads"][0]["asesor"], ("a@x", "b@x"))
