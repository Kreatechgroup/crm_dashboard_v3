"""Oportunidades por estado e histórico de los últimos meses (Proyectos y Retail juntos)."""

from collections import defaultdict

from frappe.utils import add_months, flt, get_first_day, getdate

from crm_dashboard_v3.crm_tableros.common import consultas, ventas
from crm_dashboard_v3.crm_tableros.common.formato import etiqueta_mes_corta

# Status de Opportunity -> grupo que se grafica.
ESTADOS = (
	("abierta", "Abierta", ("Open", "Replied")),
	("cotizada", "Cotizada", ("Quotation",)),
	("ganada", "Ganada", ("Converted",)),
	("perdida", "Perdida", ("Lost", "Closed")),
)


def _estado_de(status: str) -> str:
	return next((clave for clave, _t, lista in ESTADOS if status in lista), "abierta")


def construir(t, ctx, asesores: list, ocultos: list = (), vista_tienda: bool = False) -> dict:
	"""``ocultos``: jefes que el jefe que mira no ve; su facturado suma, sin sus facturas.

	``vista_tienda``: lo facturado es el de toda la tienda (``ventas.facturas_de_la_tienda``);
	si no, lo que cuenta para la meta de los asesores (solo las facturas de su tienda)."""
	usuarios = list(dict.fromkeys(u for a in asesores for u in a.usuarios))
	inicio = get_first_day(add_months(ctx.desde, -(t.meses_historico - 1)))
	meses = [add_months(inicio, i) for i in range(t.meses_historico)]
	llave = [m.strftime("%Y-%m") for m in meses]

	creadas = consultas.oportunidades_creadas(usuarios, t, ctx.company, inicio, ctx.hasta)
	conteo = defaultdict(lambda: defaultdict(list))
	for o in creadas:
		conteo[getdate(o.creation).strftime("%Y-%m")][_estado_de(o.status)].append(o.name)

	cotizado = defaultdict(float)
	cot_nombres = defaultdict(list)
	for q in consultas.cotizaciones_del_periodo(usuarios, t, ctx.company, inicio, ctx.hasta):
		mes = getdate(q.transaction_date).strftime("%Y-%m")
		cotizado[mes] += flt(q.base_net_total)
		cot_nombres[mes].append(q.name)

	facturado = defaultdict(float)
	fac_nombres = defaultdict(set)
	# Como la meta: sin las facturas marcadas «No suma a la meta» ni las de otra tienda.
	tiendas_meta = t.tiendas_de_meta(ctx.establecimiento)
	filas = []
	sps_ocultos = {sp for a in ocultos for sp in a.sales_persons_de_ventas}
	for a in [*asesores, *ocultos]:
		filas.extend(
			ventas.facturas_atribuidas(
				a.sales_persons_de_ventas, a.usuario, ctx.company, inicio, ctx.hasta, t.modelo_por_defecto,
				tiendas_meta=tiendas_meta,
			)
		)
	if vista_tienda:
		filas = ventas.facturas_de_la_tienda(t, ctx.establecimiento, filas, inicio, ctx.hasta)
	for f in filas:
		if not f.cuenta_meta:
			continue
		mes = f.fecha.strftime("%Y-%m")
		facturado[mes] += f.monto
		if f.sales_person not in sps_ocultos:
			fac_nombres[mes].add(f.name)

	ganadas = sum(len(conteo[m]["ganada"]) for m in llave)
	perdidas = sum(len(conteo[m]["perdida"]) for m in llave)
	actual = llave[-1]
	return {
		"estados": [{"clave": c, "titulo": titulo} for c, titulo, _l in ESTADOS],
		"mes_actual": {
			"total": sum(len(v) for v in conteo[actual].values()),
			"por_estado": {c: {"cantidad": len(conteo[actual][c]), "nombres": conteo[actual][c]} for c, *_r in ESTADOS},
		},
		"tasa_cierre": round(ganadas / (ganadas + perdidas) * 100) if ganadas + perdidas else None,
		"meses": [
			{
				"etiqueta": etiqueta_mes_corta(m),
				"oportunidades": {c: len(conteo[k][c]) for c, *_r in ESTADOS},
				"nombres_oportunidades": [n for c, *_r in ESTADOS for n in conteo[k][c]],
				"cotizado": cotizado[k],
				"nombres_cotizado": cot_nombres[k],
				"facturado": facturado[k],
				"nombres_facturado": sorted(fac_nombres[k]),
			}
			for m, k in zip(meses, llave)
		],
		"dia_de_corte": str(ctx.dia_de_corte),
	}
