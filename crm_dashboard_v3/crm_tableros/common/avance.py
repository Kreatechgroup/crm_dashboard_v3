"""Avance de la meta del mes, comisión y bono por sobrecumplimiento (tarjeta «Lo que recibís»).

Común a CRM Proyectos y CRM Retail. Reglas (soporte, 2026-12-08):

- Facturado: el mismo de la meta (sin IVA, atribuido por Comisiones Asesor, sin las facturas
  marcadas «No suma a la meta»).
- Comisión: sobre lo **cobrado**, factura por factura con el % del Sales Person de cada una
  (``ventas._fila``); lo facturado aún sin cobrar queda como comisión por cobrar.
- Bono: comisión × % que el facturado pasa de la meta, con tope (``ConfigTablero.tope_bono``,
  100 % = el bono llega como máximo a la comisión, al doble de la meta).
- Meta combinada de todos los Sales Person del asesor, con el detalle por Sales Person.
"""

from frappe import _
from frappe.utils import flt


def _pct(parte: float, total: float) -> float | None:
	return parte / total * 100 if total else None


def resumen(facturado: float, meta: float, comision: float, tope_bono: float) -> dict:
	"""Cumplimiento, falta / excedente, bono y total. Sin meta no hay bono."""
	porcentaje = _pct(facturado, meta)
	sobre = max(0.0, porcentaje - 100) if porcentaje is not None else 0.0
	pct_bono = min(sobre, flt(tope_bono))
	bono = comision * pct_bono / 100
	return {
		"meta": meta,
		"facturado": facturado,
		"porcentaje": porcentaje,
		"doble_meta": meta * 2,
		"falta": max(0.0, meta - facturado),
		"excedente": max(0.0, facturado - meta) if meta else 0.0,
		"sobre_meta": sobre,
		"pct_bono": pct_bono,
		"tope_bono": flt(tope_bono),
		"comision": comision,
		"bono": bono,
		"total": comision + bono,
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
		return _("¡Vas a más de la mitad! Al pasar tu meta empiezas a ganar bono.")
	if r["sobre_meta"] < 1:
		return _("¡Llegaste a tu meta! Desde aquí cada venta sube tu bono.")
	if r["pct_bono"] >= r["tope_bono"] > 0:
		return _("¡Bono máximo! Pasaste tu meta por {0}%: bono = {1}% de tu comisión.").format(
			round(r["sobre_meta"]), round(r["pct_bono"])
		)
	fraccion = {25: _("una cuarta parte"), 50: _("la mitad"), 75: _("tres cuartas partes")}.get(round(r["sobre_meta"]))
	if fraccion:
		return _("Pasaste tu meta por {0} → bono = {0} de tu comisión.").format(fraccion)
	return _("Pasaste tu meta por {0}% → bono = {0}% de tu comisión.").format(round(r["sobre_meta"]))


def _vacio() -> dict:
	return {"meta": 0.0, "facturado": 0.0, "comision": 0.0, "por_cobrar": 0.0, "tasas": set()}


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
		d["comision"] += flt(f.comision)
		d["por_cobrar"] += flt(f.comision_futura)
		if f.tasa:
			d["tasas"].add(flt(f.tasa))

	meta = sum(d["meta"] for d in detalle.values())
	facturado = sum(d["facturado"] for d in detalle.values())
	if not meta and not facturado:
		return None
	r = resumen(facturado, meta, sum(d["comision"] for d in detalle.values()), tope_bono)
	r["comision_por_cobrar"] = sum(d["por_cobrar"] for d in detalle.values())
	r["mensaje"] = mensaje(r)
	r["por_sales_person"] = [
		{
			"sales_person": sp,
			"modelo": sales_persons.get(sp, ""),
			"tasas": sorted(d["tasas"]),
			"comision_por_cobrar": d["por_cobrar"],
			**resumen(d["facturado"], d["meta"], d["comision"], tope_bono),
		}
		for sp, d in detalle.items()
		if d["meta"] or d["facturado"]
	]
	return r
