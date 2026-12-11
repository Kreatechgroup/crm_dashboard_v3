"""Avance de la meta del mes, comisión y bono por sobrecumplimiento (tarjeta «Lo que recibís»).

Común a CRM Proyectos y CRM Retail. Reglas (guía «Así se calcula tu comisión», 2026-12-11):

- Facturado: el mismo de la meta (sin IVA, atribuido por Comisiones Asesor, sin las facturas
  marcadas «No suma a la meta»).
- Comisión normal: venta × tasa, sin techo, factura por factura con el % del Sales Person
  de cada una (``ventas._fila``). Se paga lo **cobrado**; lo demás queda por cobrar.
- Bono SC: mín(venta − meta, meta) × tasa. El excedente cuenta solo hasta el doble de la meta
  (``ConfigTablero.tope_bono`` = % de la meta que cuenta como excedente; 100 = hasta el doble).
  Se libera en proporción a lo cobrado: bono = comisión × excedente válido ÷ venta.
- Meta combinada de todos los Sales Person del asesor, con el detalle por Sales Person.
"""

from frappe import _
from frappe.utils import flt


def _pct(parte: float, total: float) -> float | None:
	return parte / total * 100 if total else None


def resumen(
	facturado: float,
	meta: float,
	comision: float,
	tope_bono: float,
	comision_por_cobrar: float = 0.0,
	comision_meta: float | None = None,
	por_cobrar_meta: float | None = None,
) -> dict:
	"""Cumplimiento, falta / excedente y bono. Sin meta no hay bono.

	``comision`` es la de lo cobrado; ``comision_por_cobrar``, la de lo facturado sin cobrar.
	``comision_meta`` / ``por_cobrar_meta``: las mismas, solo de las facturas que suman a la
	meta (el bono sale de ellas); por defecto, todas.
	"""
	comision_meta = comision if comision_meta is None else comision_meta
	por_cobrar_meta = flt(comision_por_cobrar) if por_cobrar_meta is None else por_cobrar_meta
	porcentaje = _pct(facturado, meta)
	excedente = max(0.0, facturado - meta) if meta else 0.0
	tope = meta * flt(tope_bono) / 100
	excedente_valido = min(excedente, tope)
	# Parte de la comisión que se paga como bono: excedente válido ÷ venta (= mín(venta − meta,
	# meta) × tasa, en proporción a lo cobrado y con la tasa de cada factura).
	pct_bono = excedente_valido / facturado * 100 if facturado > 0 else 0.0
	bono = comision_meta * pct_bono / 100
	bono_mes = (comision_meta + por_cobrar_meta) * pct_bono / 100
	comision_mes = comision + flt(comision_por_cobrar)
	# Tasa efectiva (promedio de las tasas de sus facturas): para el bono máximo con su meta.
	tasa = (comision_meta + por_cobrar_meta) / facturado * 100 if facturado > 0 else 0.0
	return {
		"meta": meta,
		"facturado": facturado,
		"porcentaje": porcentaje,
		"doble_meta": meta * 2,
		"falta": max(0.0, meta - facturado),
		"excedente": excedente,
		"excedente_valido": excedente_valido,
		"sobre_meta": max(0.0, porcentaje - 100) if porcentaje is not None else 0.0,
		"al_tope": bool(tope) and excedente >= tope,
		"pct_bono": pct_bono,
		"tope_bono": flt(tope_bono),
		"tasa": tasa,
		"comision": comision,
		"bono": bono,
		"total": comision + bono,
		"comision_por_cobrar": flt(comision_por_cobrar),
		"bono_por_cobrar": bono_mes - bono,
		"bono_mes": bono_mes,
		"bono_maximo": tope * tasa / 100,
		"total_mes": comision_mes + bono_mes,
	}


def mensaje(r: dict) -> str:
	"""Mensaje de motivación según el avance."""
	p = r["porcentaje"]
	if p is None:
		return _("Sin meta este mes: cada venta cobrada suma a tu comisión.")
	if r["facturado"] <= 0:
		return _("Arranca el mes: tu primera venta ya suma a tu comisión.")
	if p < 50:
		return _("Llevas {0}% de tu meta. Cada venta te acerca.").format(round(p))
	if p < 100:
		return _("¡Vas a más de la mitad! Lo que vendas arriba de tu meta comisiona doble.")
	if r["excedente"] <= 0:
		return _("¡Llegaste a tu meta! Desde aquí cada venta comisiona doble.")
	if r["al_tope"]:
		return _("¡Bono máximo! Llegaste al doble de tu meta; lo que vendas de más sigue sumando comisión normal.")
	return _("Pasaste tu meta: lo que vendes arriba de ella vuelve a comisionar con tu tasa.")


def _vacio() -> dict:
	return {
		"meta": 0.0,
		"facturado": 0.0,
		"comision": 0.0,
		"por_cobrar": 0.0,
		"comision_meta": 0.0,
		"por_cobrar_meta": 0.0,
		"tasas": set(),
	}


def calcular(filas: list, metas_vigentes: list, sales_persons: dict[str, str], tope_bono: float) -> dict | None:
	"""Avance del asesor: total combinado y detalle por Sales Person del tablero.

	- ``filas``: facturas atribuidas (``ventas.facturas_atribuidas``). Las marcadas «No suma a
	  la meta» no cuentan en el facturado, pero sí generan comisión.
	- ``metas_vigentes``: filas de Tabla de metas (``metas.metas_vigentes``) de sus Sales Person.
	- ``sales_persons``: Sales Person del asesor en el tablero → modelo. Las ventas de otros
	  Sales Person suyos (otra empresa) se suman al del tablero del mismo modelo.

	None si no hay meta ni ventas (no hay nada que mostrar).
	"""
	sp_de_modelo = {}
	for sp, modelo in sales_persons.items():
		sp_de_modelo.setdefault(modelo, sp)

	detalle = {sp: _vacio() for sp in sales_persons}
	for m in metas_vigentes:
		if m.asesor in detalle:
			detalle[m.asesor]["meta"] += flt(m.valor_deseado)
	for f in filas:
		sp = f.sales_person if f.sales_person in detalle else sp_de_modelo.get(f.modelo, f.sales_person or "")
		d = detalle.setdefault(sp, _vacio())
		if f.cuenta_meta:
			d["facturado"] += flt(f.monto)
			d["comision_meta"] += flt(f.comision)
			d["por_cobrar_meta"] += flt(f.comision_futura)
		d["comision"] += flt(f.comision)
		d["por_cobrar"] += flt(f.comision_futura)
		if f.tasa:
			d["tasas"].add(flt(f.tasa))

	meta = sum(d["meta"] for d in detalle.values())
	facturado = sum(d["facturado"] for d in detalle.values())
	if not meta and not facturado:
		return None
	r = resumen(
		facturado,
		meta,
		sum(d["comision"] for d in detalle.values()),
		tope_bono,
		sum(d["por_cobrar"] for d in detalle.values()),
		sum(d["comision_meta"] for d in detalle.values()),
		sum(d["por_cobrar_meta"] for d in detalle.values()),
	)
	r["mensaje"] = mensaje(r)
	r["por_sales_person"] = [
		{
			"sales_person": sp,
			"modelo": sales_persons.get(sp, ""),
			"tasas": sorted(d["tasas"]),
			**resumen(
				d["facturado"],
				d["meta"],
				d["comision"],
				tope_bono,
				d["por_cobrar"],
				d["comision_meta"],
				d["por_cobrar_meta"],
			),
		}
		for sp, d in detalle.items()
		if d["meta"] or d["facturado"]
	]
	return r
