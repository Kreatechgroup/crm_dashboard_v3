"""Puntualidad del asesor en el Consolidado, leída del reporte de RR. HH. (common/puntualidad.py)."""

from datetime import date
from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from crm_dashboard_v3.crm_tableros.common import puntualidad

REPORTE = "Puntualidad Asesores"
EMP = "EMP/00211"
HOY = date(2026, 11, 20)


def _fila(fecha, incidencias="", employee=EMP, **extra):
	return {
		"fecha": fecha,
		"dia": "Martes",
		"employee": employee,
		"entrada_prog": "10:00",
		"entrada_real": "10:25",
		"min_tarde": 25,
		"salida_prog": "18:00",
		"salida_real": "18:00",
		"incidencias": incidencias,
		"marcajes": "IN 10:25 OUT 18:00",
		**extra,
	}


RESUMEN = [
	{"label": "Turnos programados", "value": 3, "datatype": "Int"},
	{"label": "% Puntualidad entrada", "value": 50.0, "datatype": "Percent", "indicator": "Red"},
]


def _reporte(filas=None, falla=False, permitido=True):
	doc = MagicMock()
	if falla:
		doc.execute_script_report.side_effect = Exception("Table 'tabHorario Asesor' doesn't exist")
	else:
		doc.execute_script_report.return_value = [[], filas or [], None, None, RESUMEN]
	doc.is_permitted.return_value = permitido
	return doc


class TestPuntualidad(FrappeTestCase):
	def _leer(self, doc, desde=date(2026, 11, 1), hasta=date(2026, 11, 30), existe=True, permiso=True):
		with (
			patch("frappe.db.exists", return_value=existe),
			patch("frappe.get_doc", return_value=doc),
			patch("frappe.has_permission", return_value=permiso),
			patch("frappe.log_error") as log,
		):
			res = puntualidad.del_empleado(REPORTE, EMP, desde, hasta, HOY)
		return res, log

	def test_sin_reporte_configurado_no_se_muestra(self):
		self.assertIsNone(puntualidad.del_empleado("", EMP, date(2026, 11, 1), date(2026, 11, 30), HOY))

	def test_sin_empleado_no_se_muestra(self):
		self.assertIsNone(puntualidad.del_empleado(REPORTE, None, date(2026, 11, 1), date(2026, 11, 30), HOY))

	def test_reporte_inexistente_no_se_muestra(self):
		res, _ = self._leer(_reporte(), existe=False)
		self.assertIsNone(res)

	def test_mes_que_aun_no_empieza_no_se_muestra(self):
		doc = _reporte()
		res, _ = self._leer(doc, desde=date(2026, 12, 1), hasta=date(2026, 12, 31))
		self.assertIsNone(res)
		doc.execute_script_report.assert_not_called()

	def test_pide_al_reporte_el_empleado_y_el_mes_hasta_hoy(self):
		doc = _reporte([_fila(date(2026, 11, 3), "Entrada tarde")])
		res, _ = self._leer(doc)
		doc.execute_script_report.assert_called_once_with(
			{"from_date": "2026-11-01", "to_date": "2026-11-20", "employee": EMP}
		)
		self.assertEqual((res["desde"], res["hasta"]), ("2026-11-01", "2026-11-20"))
		self.assertIn("employee=EMP%2F00211", res["url"])
		self.assertTrue(res["url"].startswith("/app/query-report/Puntualidad%20Asesores?"))

	def test_resumen_e_incidencias_del_asesor(self):
		filas = [
			_fila(date(2026, 11, 3), "Entrada tarde"),
			_fila(date(2026, 11, 4)),
			_fila(date(2026, 11, 5), "Ausencia"),
			# Otro asesor: nunca se muestra en la tarjeta de este.
			_fila(date(2026, 11, 3), "Ausencia", employee="EMP/00132"),
		]
		res, _ = self._leer(_reporte(filas))
		self.assertEqual(res["dias"], 3)
		self.assertFalse(res["sin_horario"])
		self.assertEqual([d["incidencias"] for d in res["incidencias"]], ["Entrada tarde", "Ausencia"])
		self.assertNotIn("marcajes", res["incidencias"][0])
		self.assertEqual(
			res["resumen"],
			[
				{"etiqueta": "Turnos programados", "valor": 3, "tipo": "Int", "indicador": ""},
				{"etiqueta": "% Puntualidad entrada", "valor": 50.0, "tipo": "Percent", "indicador": "red"},
			],
		)

	def test_sin_filas_es_sin_horario(self):
		res, _ = self._leer(_reporte([]))
		self.assertTrue(res["sin_horario"])
		self.assertEqual((res["resumen"], res["incidencias"]), ([], []))

	def test_error_del_reporte_no_rompe_el_tablero(self):
		res, log = self._leer(_reporte(falla=True))
		self.assertIn("error", res)
		log.assert_called_once()

	def test_abrir_el_reporte_exige_rol_y_permiso_de_reporte(self):
		filas = [_fila(date(2026, 11, 3))]
		self.assertTrue(self._leer(_reporte(filas))[0]["puede_abrir"])
		self.assertFalse(self._leer(_reporte(filas, permitido=False))[0]["puede_abrir"])
		self.assertFalse(self._leer(_reporte(filas), permiso=False)[0]["puede_abrir"])
