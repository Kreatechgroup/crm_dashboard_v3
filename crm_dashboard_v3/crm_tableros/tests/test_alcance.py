"""Quién ve qué en CRM Proyectos, metas de los dos Sales Person y cálculo de comisión (sin escribir en la base)."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm_dashboard_v3.crm_tableros.common import alcance, contexto, metas, ventas
from crm_dashboard_v3.crm_tableros.common import api as api_comun
from crm_dashboard_v3.crm_tableros.common.contexto import Asesor, Contexto
from crm_dashboard_v3.crm_tableros.proyectos import api, embudo
from crm_dashboard_v3.crm_tableros.proyectos.config import PROYECTOS, RETAIL, TABLERO

SP_PROYECTOS = "Asesor de Proyectos Retail Prueba - UM"
SP_RETAIL = "Asesor Retail Prueba - UM"


def _ctx(es_jefe=False, **campos):
	base = {
		"usuario": "asesora@prueba.test",
		"nombre": "Asesora de prueba",
		"desde": date(2026, 10, 1),
		"hasta": date(2026, 10, 31),
		"hoy": date(2026, 10, 28),
		"empleado": "EMP-PRUEBA",
		"company": "Compañía de prueba",
		"establecimiento": TABLERO.establecimientos[0],
		"sales_persons": {SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL},
		"es_jefe": es_jefe,
	}
	base.update(campos)
	return Contexto(**base)


class TestAlcance(FrappeTestCase):
	def test_asesor_solo_se_ve_a_si_mismo(self):
		with patch.object(contexto, "obtener", return_value=_ctx()):
			a = alcance.obtener(TABLERO, None, "EMP-DE-OTRO-ASESOR", None)
		self.assertIsNone(a.base["asesor"])
		self.assertFalse(a.vista_tienda)
		self.assertEqual(a.base["titulo"], "Mis proyectos · Asesora de prueba")
		self.assertEqual([x.usuario for x in a.seleccion], ["asesora@prueba.test"])
		self.assertEqual(set(a.seleccion[0].sales_persons), {SP_PROYECTOS, SP_RETAIL})

	def test_jefe_no_puede_elegir_un_asesor_de_otra_tienda(self):
		asesores = [Asesor("EMP-1", "Asesor 1", "a1@prueba.test", {})]
		with (
			patch.object(contexto, "obtener", return_value=_ctx(es_jefe=True, sales_persons={})),
			patch.object(contexto, "asesores_de_tienda", return_value=asesores),
		):
			with self.assertRaises(frappe.ValidationError):
				alcance.obtener(TABLERO, None, "EMP-9", None)
			tienda = alcance.obtener(TABLERO)
			uno = alcance.obtener(TABLERO, None, "EMP-1", None)
		self.assertEqual(tienda.base["titulo"], "Proyectos · toda la tienda")
		self.assertTrue(tienda.vista_tienda)
		self.assertEqual(tienda.seleccion, asesores)
		self.assertEqual(uno.base["titulo"], "Proyectos de Asesor 1")
		self.assertFalse(uno.vista_tienda)

	def test_usuario_sin_sales_person_de_plus_ve_un_mensaje(self):
		with patch.object(contexto, "obtener", return_value=_ctx(mensaje="Sin Sales Person")):
			resultado = api.get_tablero()
		self.assertEqual(resultado["mensaje"], "Sin Sales Person")

	def test_get_contexto_devuelve_el_contexto_del_tablero(self):
		with patch.object(contexto, "obtener", return_value=_ctx()):
			base = api_comun.get_contexto("proyectos", None, "EMP-DE-OTRO-ASESOR")
		self.assertEqual(base["tablero"], "proyectos")
		self.assertFalse(base["es_jefe"])
		self.assertEqual(base["mes"], "2026-10")
		self.assertEqual(base["company"], "Compañía de prueba")
		self.assertEqual({s["name"] for s in base["sales_persons"]}, {SP_PROYECTOS, SP_RETAIL})
		self.assertEqual(base["modelos"], list(TABLERO.sales_models))

	def test_get_contexto_de_tablero_inexistente(self):
		with self.assertRaises(frappe.ValidationError):
			api_comun.get_contexto("no-existe")

	def test_rol_asociado_no_es_jefe(self):
		with patch("frappe.get_roles", return_value=["Asociado", "Employee"]):
			self.assertFalse(contexto.es_jefe(TABLERO, "alguien@prueba.test"))
		with patch("frappe.get_roles", return_value=["Jefe de Plus"]):
			self.assertTrue(contexto.es_jefe(TABLERO, "aura@prueba.test"))

	def test_system_manager_ve_la_tienda(self):
		with patch("frappe.get_roles", return_value=["System Manager"]):
			self.assertTrue(contexto.es_jefe(TABLERO, "admin@prueba.test"))

	def _obtener(self, sps, empleados=None):
		empleados = [frappe._dict(name="EMP-A", employee_name="Asesora", status="Active")] if empleados is None else empleados
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=empleados),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "es_jefe", return_value=False),
			patch("frappe.get_cached_value", return_value="GTQ"),
		):
			return contexto.obtener(TABLERO, usuario="asesora@prueba.test")

	def test_asesor_entra_con_sus_dos_sales_person_de_plus(self):
		plus = TABLERO.establecimientos[0]
		ctx = self._obtener(
			[
				frappe._dict(name=SP_PROYECTOS, company="Umob", establecimiento=plus),
				frappe._dict(name=SP_RETAIL, company="Umob", establecimiento=plus),
				frappe._dict(name="Asesor de Proyectos Retail Prueba", company="Otra", establecimiento="Otra tienda"),
			]
		)
		self.assertIsNone(ctx.mensaje)
		self.assertEqual(ctx.company, "Umob")
		self.assertEqual(ctx.sales_persons, {SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL})

	def test_mensaje_explica_que_sales_person_encontro(self):
		ctx = self._obtener([frappe._dict(name="Asesor Retail Prueba", company="Umob", establecimiento="Otra tienda")])
		self.assertIn("Asesor Retail Prueba", ctx.mensaje)
		self.assertIn("Otra tienda", ctx.mensaje)

	def test_mensaje_sin_sales_person_menciona_al_empleado(self):
		ctx = self._obtener([])
		self.assertIn("EMP-A", ctx.mensaje)

	def test_jefes_no_aparecen_como_asesores(self):
		def get_all(doctype, **kwargs):
			# Otros Sales Person de los asesores (fuera de la tienda): ninguno.
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return []
			return {
				"Sales Person": [
					frappe._dict(name=SP_PROYECTOS, employee="EMP-A"),
					frappe._dict(name=SP_RETAIL, employee="EMP-A"),
					frappe._dict(name="Gerente Retail Jefa - UM", employee="EMP-J"),
				],
				"Employee": [
					frappe._dict(name="EMP-A", employee_name="Asesora", user_id="asesora@prueba.test"),
					frappe._dict(name="EMP-J", employee_name="Jefa", user_id="jefa@prueba.test"),
				],
				"Has Role": [frappe._dict(parent="jefa@prueba.test", role="Jefe de Plus")],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, TABLERO.establecimientos[0])
		self.assertEqual([a.nombre for a in asesores], ["Asesora"])
		self.assertEqual(asesores[0].sales_persons, {SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL})


class TestMetaDeLosDosSalesPerson(FrappeTestCase):
	def test_meta_suma_proyectos_y_retail(self):
		filas = [
			frappe._dict(asesor=SP_PROYECTOS, valor_deseado=171000),
			frappe._dict(asesor=SP_RETAIL, valor_deseado=171000),
		]
		with patch.object(metas, "metas_vigentes", return_value=filas):
			por_modelo = metas.meta_por_modelo(
				{SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL}, TABLERO.tipo_meta, date(2026, 10, 1), date(2026, 10, 31)
			)
			with patch.object(ventas, "facturado", return_value={"monto": 0, "facturas": [], "filas": []}):
				asesor = Asesor("EMP-A", "Asesora", "asesora@prueba.test", {SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL})
				total = embudo.meta_y_facturado(asesor, TABLERO, _ctx())
		self.assertEqual(por_modelo, {PROYECTOS: 171000, RETAIL: 171000})
		self.assertEqual(total["meta"], 342000)


class TestComision(FrappeTestCase):
	def test_comision_sobre_lo_cobrado_sin_iva(self):
		factura = frappe._dict(
			name="SINV-1",
			posting_date="2026-10-05",
			customer_name="Cliente",
			is_return=0,
			base_grand_total=1120,
			outstanding_amount=560,
			neto=1000,
		)
		fila = ventas._fila(factura, PROYECTOS, SP_PROYECTOS, 100, 1.25)
		self.assertAlmostEqual(fila.monto, 1000)
		self.assertAlmostEqual(fila.cobrado, 500)
		self.assertAlmostEqual(fila.comision, 6.25)
		self.assertAlmostEqual(fila.comision_futura, 6.25)

	def test_distribucion_reparte_monto_y_comision(self):
		factura = frappe._dict(
			name="SINV-2",
			posting_date="2026-10-05",
			customer_name="Cliente",
			is_return=0,
			base_grand_total=1120,
			outstanding_amount=0,
			neto=1000,
		)
		fila = ventas._fila(factura, RETAIL, SP_RETAIL, 50, 1.25)
		self.assertAlmostEqual(fila.monto, 500)
		self.assertAlmostEqual(fila.comision, 6.25)
		self.assertAlmostEqual(fila.comision_futura, 0)


SP_OTRA_EMPRESA = "Asesor de Proyectos Retail Prueba"


class TestVentasEnOtrasEmpresas(FrappeTestCase):
	"""Las ventas del asesor por otras empresas (p. ej. Grupo Creative) cuentan para su meta."""

	def test_asesor_junta_sus_sales_person_de_otras_empresas(self):
		plus = TABLERO.establecimientos[0]
		sps = [
			frappe._dict(name=SP_PROYECTOS, company="Umob", establecimiento=plus),
			frappe._dict(name=SP_RETAIL, company="Umob", establecimiento=plus),
			frappe._dict(name=SP_OTRA_EMPRESA, company="Grupo", establecimiento="Otra tienda"),
		]
		with (
			patch.object(contexto, "_empleados_del_usuario", return_value=[frappe._dict(name="EMP-A", employee_name="Asesora", status="Active")]),
			patch.object(contexto, "_sales_persons_del_usuario", return_value=sps),
			patch.object(contexto, "es_jefe", return_value=False),
			patch("frappe.get_cached_value", return_value="GTQ"),
		):
			ctx = contexto.obtener(TABLERO, usuario="asesora@prueba.test")
		self.assertEqual(ctx.sales_persons, {SP_PROYECTOS: PROYECTOS, SP_RETAIL: RETAIL})
		self.assertEqual(ctx.otros_sales_persons, {SP_OTRA_EMPRESA: PROYECTOS})
		self.assertEqual(set(ctx.como_asesor().sales_persons_de_ventas), {SP_PROYECTOS, SP_RETAIL, SP_OTRA_EMPRESA})

	def test_la_meta_no_suma_la_copia_de_otra_empresa(self):
		asesor = Asesor(
			"EMP-A", "Asesora", "asesora@prueba.test", {SP_PROYECTOS: PROYECTOS}, {SP_OTRA_EMPRESA: PROYECTOS}
		)
		with (
			patch.object(metas, "meta_por_modelo", return_value={PROYECTOS: 171000}) as meta,
			patch.object(ventas, "facturado", return_value={"monto": 0, "facturas": [], "filas": []}) as facturado,
		):
			embudo.meta_y_facturado(asesor, TABLERO, _ctx())
		self.assertEqual(set(meta.call_args.args[0]), {SP_PROYECTOS})
		self.assertEqual(set(facturado.call_args.args[0]), {SP_PROYECTOS, SP_OTRA_EMPRESA})

	def test_las_facturas_se_buscan_en_las_empresas_de_la_misma_moneda(self):
		consultas = []

		def sql(query, params, as_dict=False):
			consultas.append((query, params))
			return []

		with (
			patch.object(ventas, "empresas_de_la_moneda", return_value=["Umob", "Grupo"]),
			patch.object(ventas, "_tasas_de_comision", return_value={}),
			# Sin consultar el esquema: frappe.db.sql está simulado.
			patch.object(ventas, "_columna_no_suma_meta", return_value="0"),
			patch.object(ventas, "_columna_tienda", return_value="null"),
			patch("frappe.db.sql", side_effect=sql),
		):
			ventas.facturas_atribuidas(
				{SP_PROYECTOS: PROYECTOS}, "asesora@prueba.test", "Umob", date(2026, 10, 1), date(2026, 10, 31), RETAIL
			)
		self.assertEqual(len(consultas), 2)
		for query, params in consultas:
			self.assertIn("si.company in %(companias)s", query)
			self.assertEqual(params["companias"], ("Umob", "Grupo"))

	def _facturas_con_casilla(self):
		"""SINV-1 normal y SINV-2 con la casilla «No suma a la meta» marcada."""

		def sql(query, params, as_dict=False):
			if "join `tabSales Order`" not in query:
				return []
			self.assertIn("custom_no_suma_a_meta", query)
			comun = dict(company="Umob", customer_name="A", is_return=0, outstanding_amount=0, modelo_orden=PROYECTOS,
				asesor=SP_PROYECTOS, distribucion=100)
			return [
				frappe._dict(name="SINV-1", posting_date=date(2026, 10, 5), base_grand_total=112, sales_order="SO-1", neto=100, no_suma_meta=0, **comun),
				frappe._dict(name="SINV-2", posting_date=date(2026, 10, 6), base_grand_total=56, sales_order="SO-2", neto=50, no_suma_meta=1, **comun),
			]

		with (
			patch.object(ventas, "empresas_de_la_moneda", return_value=["Umob"]),
			patch.object(ventas, "_tasas_de_comision", return_value={SP_PROYECTOS: 1}),
			patch.object(ventas, "_columna_no_suma_meta", return_value="ifnull(si.`custom_no_suma_a_meta`, 0)"),
			patch.object(ventas, "_columna_tienda", return_value="null"),
			patch("frappe.db.sql", side_effect=sql),
		):
			filas = ventas.facturas_atribuidas(
				{SP_PROYECTOS: PROYECTOS}, "asesora@prueba.test", "Umob", date(2026, 10, 1), date(2026, 10, 31), RETAIL
			)
			total = ventas.facturado(
				{SP_PROYECTOS: PROYECTOS}, "asesora@prueba.test", "Umob", date(2026, 10, 1), date(2026, 10, 31), RETAIL
			)
		return filas, total

	def test_factura_marcada_no_suma_a_la_meta(self):
		filas, total = self._facturas_con_casilla()
		self.assertEqual({f.name: f.cuenta_meta for f in filas}, {"SINV-1": True, "SINV-2": False})
		self.assertEqual(total["monto"], 100)
		self.assertEqual(total["facturas"], ["SINV-1"])

	def test_el_consolidado_muestra_las_marcadas_aparte_y_las_comisiona(self):
		from crm_dashboard_v3.crm_tableros.common import consolidado

		filas, _total = self._facturas_con_casilla()
		for f in filas:
			f.asesor_nombre = "Asesora"
		datos = {"meta": {PROYECTOS: 1000}, "facturas": filas, "facturado_por_mes": {}, "ordenes": [],
			"cotizaciones_mes": [], "cotizaciones_vigentes": [], "abiertas": [], "creadas": []}
		with patch.object(consolidado, "_documentos", return_value={}):
			t = consolidado._tarjeta("Asesora", "EMP-A", [datos], [PROYECTOS, RETAIL], [], _ctx(), detalle=True)
		total = t["columnas"][consolidado.TOTAL]
		self.assertEqual((total["facturado"], total["porcentaje"]), (100, 10))
		self.assertEqual(total["otras"], {"monto": 50, "nombres": ["SINV-2"]})
		self.assertEqual(t["comision"]["resumen"][consolidado.TOTAL]["cantidad"], 2)

	def test_la_tienda_trae_los_sales_person_de_otras_empresas_de_cada_asesor(self):
		plus = TABLERO.establecimientos[0]

		def get_all(doctype, **kwargs):
			if doctype == "Sales Person" and "establecimiento" in kwargs.get("fields", []):
				return [
					frappe._dict(name=SP_PROYECTOS, employee="EMP-A", establecimiento=plus),
					frappe._dict(name=SP_OTRA_EMPRESA, employee="EMP-A", establecimiento=None),
				]
			return {
				"Sales Person": [frappe._dict(name=SP_PROYECTOS, employee="EMP-A")],
				"Employee": [frappe._dict(name="EMP-A", employee_name="Asesora", user_id="asesora@prueba.test")],
				"Has Role": [],
			}[doctype]

		with patch("frappe.get_all", side_effect=get_all):
			asesores = contexto.asesores_de_tienda(TABLERO, plus)
		self.assertEqual(asesores[0].sales_persons, {SP_PROYECTOS: PROYECTOS})
		self.assertEqual(asesores[0].otros_sales_persons, {SP_OTRA_EMPRESA: PROYECTOS})


def _op(name, monto, modelo=PROYECTOS, usuario="asesora@prueba.test", dias=20):
	etapa = TABLERO.etapas.etapa("neg")
	return frappe._dict(
		name=name,
		cliente=name,
		monto=monto,
		modelo=modelo,
		asesor_usuario=usuario,
		asesor="Asesora",
		dias=dias,
		etapa=etapa,
		fecha_cierre=date(2026, 10, 30),
		proximo={"estado": "ok"},
		fecha_retomar=None,
	)


class TestEscalarCompletaLaMeta(FrappeTestCase):
	"""Mi día · Escalar al jefe: primero las oportunidades que completan la meta de su modelo."""

	def _avance(self, facturado_proyectos=100000, facturado_retail=0):
		filas = [frappe._dict(modelo=PROYECTOS, monto=facturado_proyectos), frappe._dict(modelo=RETAIL, monto=facturado_retail)]
		return {
			"asesora@prueba.test": embudo.avance_de_metas(
				{"meta_por_modelo": {PROYECTOS: 171000, RETAIL: 171000}, "filas": filas}
			)
		}

	def test_avance_calcula_lo_que_falta_de_cada_meta(self):
		avance = self._avance()["asesora@prueba.test"]
		self.assertEqual(avance[PROYECTOS]["falta"], 71000)
		self.assertEqual(avance[RETAIL]["falta"], 171000)

	def test_completa_la_meta_de_su_modelo(self):
		avance = self._avance()
		self.assertEqual(embudo.completa_la_meta(_op("A", 80000), avance), {"modelo": PROYECTOS, "falta": 71000})
		# El mismo monto no alcanza la meta de Retail, a la que le falta más.
		self.assertIsNone(embudo.completa_la_meta(_op("B", 80000, RETAIL), avance))

	def test_meta_ya_cumplida_no_marca(self):
		self.assertIsNone(embudo.completa_la_meta(_op("A", 500000), self._avance(facturado_proyectos=200000)))

	def test_las_que_completan_la_meta_van_primero(self):
		ops = [_op("Grande Retail", 150000, RETAIL), _op("Completa Proyectos", 75000), _op("Mediana Retail", 90000, RETAIL)]
		grupo = {"activas": ops, "pausa": [], "vencidas": []}
		mi_dia = embudo._mi_dia(grupo, TABLERO.etapas, _ctx(), False, self._avance())
		escalar = next(g for g in mi_dia if g["clave"] == "escalar")
		self.assertEqual([i["name"] for i in escalar["items"]], ["Completa Proyectos", "Grande Retail", "Mediana Retail"])
		self.assertEqual(escalar["items"][0]["completa_meta"]["modelo"], PROYECTOS)
		self.assertEqual(escalar["completan_meta"], 1)
		self.assertEqual({m["modelo"] for m in escalar["metas"]}, {PROYECTOS, RETAIL})


class TestConsolidadoPorModelo(FrappeTestCase):
	def test_el_estado_de_cada_modelo_usa_su_propia_meta(self):
		from crm_dashboard_v3.crm_tableros.common import consolidado

		def factura(modelo, monto):
			return frappe._dict(
				name=f"SINV-{modelo}", modelo=modelo, monto=monto, cobrado=monto, distribucion=100,
				tasa=1, comision=0, comision_futura=0, por_cobrar=0, cuenta_meta=True,
			)

		datos = {
			"meta": {PROYECTOS: 100000, RETAIL: 100000},
			"facturas": [factura(PROYECTOS, 120000), factura(RETAIL, 10000)],
			"facturado_por_mes": {},
			"ordenes": [],
			"cotizaciones_mes": [],
			"cotizaciones_vigentes": [],
			"abiertas": [],
			"creadas": [],
		}
		tarjeta = consolidado._tarjeta("Asesora", "EMP-A", [datos], [PROYECTOS, RETAIL], [], _ctx(hoy=date(2026, 11, 5)), detalle=False)
		self.assertEqual(tarjeta["columnas"][PROYECTOS]["estado"]["clave"], "verde")
		self.assertEqual(tarjeta["columnas"][RETAIL]["estado"]["clave"], "rojo")
		self.assertIn("10%", tarjeta["columnas"][RETAIL]["estado"]["texto"])
		self.assertEqual(tarjeta["estado"], tarjeta["columnas"]["Total"]["estado"])
