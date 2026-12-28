// Página CRM Retail (asesores de Abito GT y Abito PA) · diseño de «docs/CRM Dashboard Retail.html».
// Hereda la plantilla común crm_tableros.TableroBase y las vistas del mes compartidas con
// CRM Proyectos (histórico y consolidado). Todo el cálculo está en crm_tableros/retail.

const API_RETAIL = "crm_dashboard_v3.crm_tableros.retail.api.";
// Visitas sin oportunidad visibles antes de «Ver todas».
const VISITAS_VISIBLES = 8;
// «Cerrar el ciclo»: cotizaciones que se muestran por tanda («Ver 20 más»).
const CICLO_POR_TANDA = 20;

// Funciones de common.js que usa esta página. Si el navegador trae en caché un common.js
// viejo le faltará alguna: se avisa en la página en vez de dejarla en blanco.
const COMUNES_RETAIL = ["TableroBase", "VistasDelMes", "llamar", "abrir_lista", "confirmar", "plural", "titular_panel", "atrapar_foco"];

// Aviso de carga fallida: no depende de common.js ni de common.css (pueden ser los que fallaron).
function aviso_fallo_retail($contenedor, error) {
	console.error("CRM Retail: no se pudo cargar la página.", error);
	$contenedor.html(`
		<div class="alert alert-warning" role="alert" style="margin: 24px 0;">
			<p style="margin: 0 0 4px;"><strong>${__("No se pudo cargar CRM Retail.")}</strong></p>
			<p style="margin: 0;">${__("Recarga la página con Ctrl+Shift+R (Cmd+Shift+R en Mac). Si sigue fallando, avisa a soporte.")}</p>
		</div>`);
}

frappe.pages["crm-retail"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("CRM Retail"), single_column: true });
	try {
		const comunes = window.crm_tableros || {};
		const faltan = COMUNES_RETAIL.filter((nombre) => typeof comunes[nombre] !== "function");
		if (faltan.length) throw new Error(`common.js desactualizado o sin cargar; faltan: crm_tableros.${faltan.join(", crm_tableros.")}`);
		wrapper.tablero = new TableroRetail(page);
	} catch (error) {
		aviso_fallo_retail($(page.main), error);
	}
};

frappe.pages["crm-retail"].on_page_show = function (wrapper) {
	// Al volver del formulario de la orden de venta se recalcula todo.
	if (wrapper.tablero && wrapper.tablero.datos) wrapper.tablero.cargar();
};

// Se declara al cargar el script: con un common.js viejo no debe romper aquí (ver on_page_load).
const BaseRetail = (window.crm_tableros && crm_tableros.VistasDelMes ? crm_tableros.VistasDelMes : (B) => B)(
	(window.crm_tableros && crm_tableros.TableroBase) || class {}
);

class TableroRetail extends BaseRetail {
	constructor(page) {
		super(page, { metodo: API_RETAIL + "get_tablero", titulo: __("CRM Retail") });
		Object.assign(this.estado, {
			vista: "dia",
			filtro: "todas",
			// Panel lateral: {tipo: "cotizacion", name} | {tipo: "ciclo", ciclo} | {tipo: "visita", name}
			panel: null,
			af: { tipo: "", com: "", prox: "" },
			intento: null,
			act_ok: false,
			ganar: null,
			motivo: "",
			perdiendo: null,
			// Panel de la cotización: el motivo de pérdida aparece solo al elegir «Dar por perdida».
			perder_abierto: false,
			// Filtros de «Cerrar el ciclo»: antigüedad, asesor (usuario), búsqueda y cuántas se ven.
			cf: this.filtros_ciclo_vacios(),
			vf: this.visita_vacia(),
			todas_visitas: false,
			modo_cons: "",
			com_abierta: null,
			det: null,
		});
		this.historico = null;
		this.consolidado = null;
		this.cot = null;
		this.ciclo = null;
		this.origen_foco = null;
		this.enlazar_eventos();
		this.cargar();
	}

	filtros_ciclo_vacios() {
		return { grupo: "", usuario: "", buscar: "", visibles: CICLO_POR_TANDA };
	}

	visita_vacia() {
		return { modo: "nueva", opportunity_from: "Customer", party_name: "", monto: "", tipo: "", requerimiento: "", sel: "" };
	}

	// ------------------------------------------------------------------
	// Puntos de extensión de la plantilla
	// ------------------------------------------------------------------

	antes_de_cargar() {
		this.historico = null;
		this.consolidado = null;
		this.actividad = null;
	}

	despues_de_cargar() {
		if (this.estado.vista === "consolidado") this.cargar_consolidado();
		else if (this.estado.vista === "actividad") this.cargar_actividad();
		else this.cargar_historico();
		const p = this.estado.panel;
		if (p && p.tipo === "cotizacion") this.abrir_cotizacion(p.name);
		if (p && p.tipo === "ciclo") this.abrir_ciclo(p.ciclo, this.estado.cf.usuario);
		if (p && p.tipo === "visita" && !p.de_cotizacion && !this.datos.visitas_sin_oportunidad.some((v) => v.name === p.name)) this.cerrar_panel();
		if (p && p.tipo === "visita" && p.de_cotizacion) this.cerrar_panel();
	}

	al_cambiar_alcance() {
		Object.assign(this.estado, { panel: null, det: null, com_abierta: null, filtro: "todas", todas_visitas: false });
		this.cot = null;
		this.ciclo = null;
	}

	html_contenido() {
		const vistas = [
			["dia", this.datos.es_jefe && !this.datos.asesor ? __("Tienda") : __("Mi día")],
			["consolidado", __("Consolidado por asesor")],
			["actividad", __("Actividad")],
		]
			.map(
				([k, label]) =>
					`<button type="button" role="tab" class="crm-vista" aria-selected="${this.estado.vista === k}"
						data-accion="vista" data-valor="${k}">${this.e(label)}</button>`
			)
			.join("");
		const cuerpo =
			this.estado.vista === "consolidado"
				? `<section class="crm-consolidado crm-card">${this.html_cargando()}</section>`
				: this.estado.vista === "actividad"
				? `<section class="crm-actividad crm-card">${this.html_cargando()}</section>`
				: this.html_vista_dia();
		return `
			<div role="tablist" aria-label="${__("Vistas del tablero")}" class="crm-vistas">${vistas}</div>
			${this.html_ver()}
			${cuerpo}`;
	}

	despues_de_pintar() {
		if (this.estado.vista === "consolidado") {
			if (this.consolidado) this.pintar_consolidado();
		} else if (this.estado.vista === "actividad") {
			if (this.actividad) this.pintar_actividad();
		} else {
			this.pintar_panel();
		}
	}

	cargar_historico() {
		return crm_tableros.llamar(API_RETAIL + "get_historico", this.args(), { freeze: false }).then((h) => {
			this.historico = h;
			this.$body.find(".crm-historico").replaceWith(this.html_historico());
		});
	}

	cargar_consolidado(freeze = true) {
		return crm_tableros.llamar(API_RETAIL + "get_consolidado", this.args(), { freeze, mensaje: __("Calculando consolidado…") }).then((c) => {
			this.consolidado = c;
			this.pintar_consolidado();
		});
	}

	cargar_actividad() {
		return crm_tableros
			.llamar(API_RETAIL + "get_actividad", this.args(), { freeze: true, mensaje: __("Calculando actividad…") })
			.then((a) => {
				this.actividad = a;
				// Otro mes u otro asesor: conserva la métrica elegida, sin su filtro.
				if (this.estado.act) Object.assign(this.estado.act, { i: 0, sub: "", ampliada: false });
				this.pintar_actividad();
			});
	}

	// Si la primera carga o el pintado fallan, el aviso en lugar de una página en blanco.
	cargar() {
		return super.cargar().catch((error) => {
			if (error instanceof Error || !this.$body.children().length) aviso_fallo_retail(this.$body, error);
			throw error;
		});
	}

	refrescar_tras_accion(mensaje) {
		if (mensaje) frappe.show_alert({ message: mensaje, indicator: "green" });
		return this.cargar();
	}

	individual() {
		return this.es_alcance_individual();
	}

	// Estado del avance: Verde / Amarillo / Rojo con su texto; gris sin meta individual.
	tag_estado(est) {
		return est.clave ? this.tag(est, est.texto, true) : `<span class="crm-tag crm-tag-gris crm-tag-sm">${this.e(est.texto)}</span>`;
	}

	// ------------------------------------------------------------------
	// Vista Mi día / Tienda
	// ------------------------------------------------------------------

	html_vista_dia() {
		const d = this.datos;
		return `
			<section aria-label="${__("Indicadores")}" class="crm-kpis">${this.html_kpis()}</section>
			${d.vista_tienda ? `<section class="crm-card crm-ret-resumen">${this.html_resumen()}</section>` : ""}
			<div class="crm-ret-dia">
				<section class="crm-card crm-ret-lista" aria-label="${__("Lista de hoy")}">${this.html_lista_hoy()}</section>
				<div class="crm-ret-lateral">
					<section class="crm-card crm-ret-ciclo" aria-label="${__("Cerrar el ciclo")}">${this.html_ciclo()}</section>
					<section class="crm-card crm-ret-visitas" aria-label="${__("Visitas con cotización sin oportunidad")}">${this.html_visitas()}</section>
				</div>
			</div>
			<div class="crm-panel-fondo" data-accion="cerrar-panel" hidden></div>
			<aside class="crm-card crm-panel" role="dialog" aria-modal="true" aria-label="${__("Detalle")}" tabindex="-1" hidden></aside>
			${this.historico ? this.html_historico() : `<section class="crm-historico crm-card">${this.html_cargando()}</section>`}`;
	}

	html_kpis() {
		const d = this.datos;
		const k = d.indicadores;
		const propio = !d.es_jefe;
		const tienda = !this.individual();
		const titulo_meta = tienda ? __("Meta de la tienda") : propio ? __("Mi meta del mes") : __("Meta del mes");
		const con_meta = !!k.meta;
		const avance = con_meta ? Math.min(100, k.porcentaje) : 0;
		const tono = k.estado.clave || "gris";
		const pie_meta = con_meta
			? __("{0}% · ritmo esperado hoy {1}%", [k.porcentaje, k.ritmo])
			: __("Ventas propias del jefe de tienda; la meta está en la tienda.");
		const proy_titulo = !tienda && propio ? __("Si sigo así cierro en") : __("Al ritmo actual cierra en");
		const proy_valor = con_meta ? `${k.proyeccion_porcentaje}%` : this.dinero(k.proyeccion);
		// A inicio de mes la proyección queda en gris, igual que la meta (formato.ritmo).
		const proy_clave = !con_meta
			? ""
			: k.estado.clave === "gris"
			? "gris"
			: k.proyeccion_porcentaje >= 100
			? "verde"
			: k.proyeccion_porcentaje >= 80
			? "amarillo"
			: "rojo";
		const proy_tono = { verde: "crm-ret-verde", amarillo: "crm-ret-ambar", rojo: "crm-ret-rojo" }[proy_clave] || "";
		const proy_nota = !con_meta
			? __("proyección de sus ventas")
			: k.proyeccion_porcentaje >= 100
			? __("sobrecumplimiento")
			: __("faltarían {0}", [this.dinero(k.falta_proyectado)]);
		const e = k.embudo;
		const alto = (n) => Math.max(4, Math.round((46 * n) / Math.max(1, e.visitas)));
		const titulo_embudo = tienda ? __("Embudo de la tienda") : propio ? __("Mi embudo del mes") : __("Embudo del mes");
		const titulo_cierre = tienda ? __("Cierre de la tienda") : propio ? __("Mi cierre") : __("Cierre");
		const nota_cierre = [
			!tienda && k.cierre_tienda != null ? __("tienda: {0}%", [k.cierre_tienda]) : "",
			__("referencia industria: {0}–{1}%", k.cierre_industria),
		]
			.filter(Boolean)
			.join(" · ");
		return `
			<div class="crm-card crm-kpi-meta crm-kpi-ritmo-${this.e(tono)}">
				<div class="crm-ret-kpi-cab"><span class="crm-kpi-titulo crm-con-ayuda">${this.e(titulo_meta)}${
					con_meta ? this.ayuda(__("La línea negra de la barra es el ritmo esperado hoy: lo que debería llevarse facturado a esta fecha para cumplir la meta.")) : ""
				}</span>${this.tag_estado(k.estado)}</div>
				<div class="crm-kpi-fila">
					${this.num_erp(this.dinero(k.facturado), "Sales Invoice", "facturado", __("Ver las facturas del mes"), "crm-kpi-valor")}
					<span class="crm-kpi-de">${__("de")} ${this.e(con_meta ? this.dinero(k.meta) : __("sin meta individual"))}</span>
				</div>
				<div class="crm-barra" role="img" aria-label="${this.e(con_meta ? __("{0}% de la meta; ritmo esperado {1}%", [k.porcentaje, k.ritmo]) : pie_meta)}">
					<div class="crm-barra-avance crm-ret-barra-${this.e(tono)}" style="width:${avance}%"></div>
					${con_meta ? `<div class="crm-barra-ritmo" style="left:${k.ritmo}%" title="${__("Ritmo esperado hoy")}"></div>` : ""}
				</div>
				<div class="crm-kpi-pie">${this.e(pie_meta)}</div>
			</div>
			<div class="crm-card${proy_clave ? ` crm-kpi-ritmo-${proy_clave}` : ""}">
				<div class="crm-kpi-titulo">${this.e(proy_titulo)}</div>
				<div class="crm-kpi-valor ${proy_tono}">${this.e(proy_valor)}</div>
				<div class="crm-kpi-pie">${this.e(__("{0} al ritmo actual · {1}", [this.dinero(k.proyeccion), proy_nota]))}</div>
			</div>
			<div class="crm-card crm-ret-kpi-embudo">
				<div class="crm-kpi-titulo">${this.e(titulo_embudo)}</div>
				<div class="crm-ret-embudo" role="img" aria-label="${this.e(__("{0} visitas, {1} cotizaron, {2} compraron", [e.visitas, e.cotizaron, e.compraron]))}">
					<div>${this.num_erp(e.visitas, "Visit Log", "visitas", __("Ver las visitas"), "crm-num")}<span class="crm-ret-embudo-barra crm-ret-v" style="height:46px"></span><span>${__("visitas")}</span></div>
					<div>${this.num_erp(e.cotizaron, "Visit Log", "cotizaron", __("Ver las visitas que pidieron cotización"), "crm-num")}<span class="crm-ret-embudo-barra crm-ret-c" style="height:${alto(e.cotizaron)}px"></span><span>${__("cotizaron")}</span></div>
					<div>${this.num_erp(e.compraron, "Visit Log", "compraron", __("Ver las visitas con compra"), "crm-num")}<span class="crm-ret-embudo-barra crm-ret-b" style="height:${alto(e.compraron)}px"></span><span>${__("compraron")}</span></div>
				</div>
			</div>
			<div class="crm-card crm-ret-kpi-cierre">
				<div class="crm-kpi-titulo crm-con-ayuda">${this.e(titulo_cierre)}${this.ayuda(__("Cierre = compras ÷ visitas del mes."))}</div>
				${k.cierre == null ? `<div class="crm-kpi-valor">—</div>` : this.num_erp(k.cierre + "%", "Visit Log", "compraron", __("Ver las visitas con compra"), "crm-kpi-valor")}
				<div class="crm-kpi-pie">${this.e(nota_cierre)}</div>
			</div>`;
	}

	// Número de un indicador que abre en ERPNext la lista de los registros que lo forman.
	num_erp(texto, doctype, clave, ayuda, clase) {
		return `<button type="button" class="crm-ret-num ${clase}" data-accion="erp" data-doctype="${this.e(doctype)}" data-nombres="kpi:${this.e(clave)}"
			title="${this.e(ayuda)}" aria-label="${this.e(texto + " · " + ayuda)}">${this.e(texto)}</button>`;
	}

	nombres_de_vistas(clave) {
		if (clave.startsWith("kpi:")) return this.datos.indicadores.nombres[clave.slice(4)];
		return super.nombres_de_vistas(clave);
	}

	html_resumen() {
		// Conteo que abre su panel filtrado por ese asesor (o su día, si es la lista o las visitas).
		const celda = (texto, n, accion, valor, tono, usuarios) =>
			`<td class="crm-der crm-num ${tono}">${
				n
					? `<button type="button" class="crm-boton-texto crm-ret-num" data-accion="${accion}" data-valor="${this.e(valor)}"
						${usuarios ? `data-usuario="${this.e(usuarios.join(","))}"` : ""}>${this.e(texto)}</button>`
					: this.e(texto)
			}</td>`;
		const filas = this.datos.resumen
			.map(
				(r) => `
			<tr>
				<td class="crm-izq"><button type="button" class="crm-enlace crm-peso-600" data-accion="asesor" data-valor="${this.e(r.empleado)}">${this.e(
					r.ventas_propias ? __("{0} · ventas propias", [r.nombre]) : r.nombre
				)}</button></td>
				<td>${this.tag_estado(r.estado)}</td>
				<td class="crm-der crm-num">${this.e(this.dinero(r.facturado))} <span class="crm-sub">· ${this.e(r.porcentaje == null ? __("sin meta") : r.porcentaje + "%")}</span></td>
				${celda(r.lista + (r.rojas ? " · " + __("{0} rojas", [r.rojas]) : ""), r.lista, "asesor", r.empleado, r.rojas ? "crm-celda-ambar" : "crm-celda-ok")}
				${celda(r.vencidas.cantidad + " · " + this.dinero(r.vencidas.monto), r.vencidas.cantidad, "ciclo-asesor", "vencidas", "", r.usuarios)}
				${celda(r.borradores, r.borradores, "ciclo-asesor", "borradores", r.borradores ? "crm-celda-ambar" : "crm-celda-ok", r.usuarios)}
				${celda(r.visitas_sin_oportunidad, r.visitas_sin_oportunidad, "asesor", r.empleado, r.visitas_sin_oportunidad ? "crm-celda-ambar" : "crm-celda-ok")}
				<td class="crm-der crm-num">${this.e(r.meta ? Math.round((r.proyeccion / r.meta) * 100) + "%" : this.dinero(r.proyeccion))}</td>
				<td class="crm-der crm-num">${this.e(`${r.embudo.visitas} · ${r.embudo.cotizaron} · ${r.embudo.compraron}`)}</td>
				<td class="crm-der crm-num">${this.e(r.cierre == null ? "—" : r.cierre + "%")}</td>
			</tr>`
			)
			.join("");
		return `
			<div class="crm-card-titulo"><h2 class="crm-con-ayuda">${__("Resumen por asesor")}${this.ayuda(
				__(
					"Toca un nombre o un conteo para ver solo lo de ese asesor. Lista de hoy = cotizaciones vigentes por atender (rojas = 8 a 14 días sin contacto). Vencidas y borradores = lo que está en «Cerrar el ciclo»."
				)
			)}</h2></div>
			<div class="crm-scroll">
				<table class="crm-tabla crm-tabla-resumen">
					<thead><tr>
						<th class="crm-izq">${__("Asesor")}</th><th>${__("Estado")}</th><th class="crm-der">${__("Facturado vs meta")}</th>
						<th class="crm-der">${__("Lista de hoy")}</th><th class="crm-der">${__("Vencidas")}</th><th class="crm-der">${__("Borradores")}</th>
						<th class="crm-der">${__("Visitas sin oportunidad")}</th><th class="crm-der">${__("Proyección")}</th>
						<th class="crm-der">${__("Visitas · cotizaron · compraron")}</th><th class="crm-der">${__("Cierre")}</th>
					</tr></thead>
					<tbody>${filas}</tbody>
				</table>
			</div>`;
	}

	html_lista_hoy() {
		const d = this.datos;
		const titulo = !this.individual()
			? __("Lista de hoy de la tienda · todas las cotizaciones por atender")
			: !d.es_jefe
			? __("Mi lista de hoy · cotizaciones por atender")
			: __("Lista de hoy de {0}", [this.primer_nombre(this.nombre_alcance())]);
		const cuenta = { todas: d.lista.length, rojo: 0, amarillo: 0, verde: 0 };
		d.lista.forEach((q) => (cuenta[q.semaforo.clave] += 1));
		const etiquetas = { todas: __("Todas"), rojo: __("Rojo"), amarillo: __("Amarillo"), verde: __("Verde") };
		const filtros = Object.keys(etiquetas)
			.map(
				(k) => `<button type="button" class="crm-pildora crm-pildora-oscura crm-pildora-sm crm-ret-filtro-${k}" aria-pressed="${this.estado.filtro === k}"
					data-accion="filtro" data-valor="${k}">${this.e(etiquetas[k] + " · " + cuenta[k])}</button>`
			)
			.join("");
		const s = d.semaforo_dias;
		const lista = d.lista.filter((q) => this.estado.filtro === "todas" || q.semaforo.clave === this.estado.filtro);
		const accion_de = { rojo: __("Llamar"), amarillo: __("Mensaje"), verde: __("Ver") };
		const sel = this.estado.panel && this.estado.panel.tipo === "cotizacion" ? this.estado.panel.name : null;
		const filas = lista.length
			? lista
					.map(
						(q) => `
				<tr class="${[q.name === sel ? "crm-ret-fila-sel" : "", q.semaforo.clave === "rojo" ? "crm-ret-fila-rojo" : ""].filter(Boolean).join(" ")}">
					<td>${this.tag(q.semaforo, q.semaforo.texto, true)}</td>
					<td class="crm-izq"><strong>${this.e(q.cliente)}</strong>
						${q.oportunidad ? "" : `<span class="crm-ret-flag">${__("sin oportunidad")}</span>`}
						${q.vence_manana ? `<span class="crm-ret-flag crm-ret-flag-ambar">${__("vence mañana")}</span>` : ""}
						${this.individual() ? "" : `<span class="crm-ret-quien">${this.e(this.primer_nombre(q.asesor))}</span>`}</td>
					<td><a class="crm-mono crm-ret-enlace" target="_blank" rel="noopener" href="/app/quotation/${encodeURIComponent(q.name)}">${this.e(q.name)}</a></td>
					<td class="crm-der crm-num crm-nowrap">${this.e(this.dinero(q.monto))}</td>
					<td class="crm-der crm-num">${this.e(q.dias)}</td>
					<td class="crm-der"><button type="button" class="${q.semaforo.clave === "rojo" ? "crm-ret-boton-oscuro" : "crm-boton-blanco"} crm-ret-boton-fila"
						data-accion="cotizacion" data-name="${this.e(q.name)}">${this.e(accion_de[q.semaforo.clave])}</button></td>
				</tr>`
					)
					.join("")
			: `<tr><td colspan="6" class="crm-sub">${__("Sin cotizaciones por atender con este filtro.")}</td></tr>`;
		return `
			<div class="crm-card-titulo"><h2 class="crm-con-ayuda">${this.e(titulo)}${this.ayuda(
				__("Semáforo (días desde el último contacto): Verde 0 a {0} · Amarillo {1} a {2} · Rojo {3} a {4} · con más de {4} días pasa a «Cerrar el ciclo».", [
					s.verde,
					s.verde + 1,
					s.amarillo,
					s.amarillo + 1,
					s.rojo,
				])
			)}</h2></div>
			<div role="group" aria-label="${__("Filtrar por semáforo")}" class="crm-ret-filtros">${filtros}</div>
			<div class="crm-scroll">
				<table class="crm-tabla crm-ret-tabla-lista">
					<thead><tr><th>${__("Semáforo")}</th><th class="crm-izq">${__("Cliente")}</th><th>${__("Cotización")}</th><th class="crm-der">${__("Monto")}</th>
						<th class="crm-der">${__("Días")}</th><th class="crm-der">${d.es_jefe ? __("Acción") : __("Qué hago hoy")}</th></tr></thead>
					<tbody>${filas}</tbody>
				</table>
			</div>`;
	}

	html_ciclo() {
		const c = this.datos.ciclo;
		// Tono de cada pendiente: el de su urgencia si hay algo; verde si está al día.
		const item = (clave, titulo, sub, boton, hay, tono) => `
			<div class="crm-ret-ciclo-item crm-ret-ciclo-${hay ? tono : "verde"}">
				<div><strong>${this.e(titulo)}</strong><div class="crm-sub">${this.e(sub)}</div></div>
				${hay ? `<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="ciclo" data-valor="${clave}">${this.e(boton)}</button>` : ""}
			</div>`;
		const desde = (f) => (f ? " · " + __("desde {0}", [this.fecha(f)]) : "");
		return `
			<div class="crm-card-titulo"><h2>${__("Cerrar el ciclo")}</h2></div>
			${item(
				"vencidas",
				__("Cotizaciones vencidas"),
				c.vencidas.cantidad ? `${c.vencidas.cantidad} · ${this.dinero(c.vencidas.monto)}${desde(c.vencidas.desde)}` : __("Ninguna"),
				__("Renovar o perder"),
				c.vencidas.cantidad > 0,
				"rojo"
			)}
			${item(
				"borradores",
				__("Cotizaciones en borrador"),
				c.borradores.cantidad ? `${c.borradores.cantidad}${c.borradores.desde ? " · " + __("la más vieja de {0}", [this.fecha(c.borradores.desde)]) : ""}` : __("Ninguna"),
				__("Enviar o eliminar"),
				c.borradores.cantidad > 0,
				"amarillo"
			)}
			${item(
				"viejas",
				__("Más de {0} días sin contacto", [this.datos.semaforo_dias.rojo]),
				c.viejas.cantidad ? __("{0} · {1} · salieron de la lista", [c.viejas.cantidad, this.dinero(c.viejas.monto)]) : __("Ninguna"),
				__("Renovar o perder"),
				c.viejas.cantidad > 0,
				"gris"
			)}`;
	}

	html_visitas() {
		const v = this.datos.visitas_sin_oportunidad;
		const visibles = this.estado.todas_visitas ? v : v.slice(0, VISITAS_VISIBLES);
		const filas = visibles
			.map(
				(x) => `
			<div class="crm-ret-visita">
				<div class="crm-ret-visita-dato"><span class="crm-ret-visita-txt">${this.e(x.comentario || __("Sin comentario"))}</span>
					<span class="crm-sub"><a class="crm-mono crm-ret-enlace" target="_blank" rel="noopener" href="/app/visit-log/${encodeURIComponent(x.name)}">${this.e(x.name)}</a>
					· ${this.e(x.cuando)}${this.individual() ? "" : " · " + this.e(this.primer_nombre(x.asesor))}</span></div>
				<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="visita" data-name="${this.e(x.name)}">${__("Crear oportunidad")}</button>
			</div>`
			)
			.join("");
		const mas =
			v.length > VISITAS_VISIBLES
				? `<button type="button" class="crm-enlace" data-accion="todas-visitas">${this.e(
						this.estado.todas_visitas ? __("Mostrar menos") : __("Ver las {0}", [v.length])
				  )}</button>`
				: "";
		return `
			<div class="crm-card-titulo"><h2 class="crm-con-ayuda">${__("Visitas con cotización sin oportunidad")}${this.ayuda(
				this.individual() ? __("Un clic crea la oportunidad Retail ligada a la visita.") : __("De todos los asesores. Un clic crea la oportunidad Retail ligada a la visita.")
			)}</h2></div>
			${v.length ? filas + mas : `<p class="crm-sub">${__("Todas las visitas que pidieron cotización ya tienen oportunidad.")}</p>`}`;
	}

	// ------------------------------------------------------------------
	// Panel lateral
	// ------------------------------------------------------------------

	pintar_panel() {
		const $p = this.$body.find(".crm-panel");
		if (!$p.length) return;
		const p = this.estado.panel;
		let html = "";
		if (p && p.tipo === "cotizacion") html = this.cot ? this.html_cotizacion() : this.html_cerrar() + this.html_cargando();
		else if (p && p.tipo === "ciclo") html = this.html_panel_ciclo();
		else if (p) html = this.html_panel_visita();
		const estaba = !$p.prop("hidden");
		$p.html(html);
		$p.prop("hidden", !p);
		crm_tableros.titular_panel($p);
		this.$body.find(".crm-panel-fondo").prop("hidden", !p);
		if (p && !estaba) $p.trigger("focus");
		if (!p && estaba) this.devolver_foco();
	}

	recordar_origen($t) {
		if (this.$body.find(".crm-panel").prop("hidden")) this.origen_foco = $t[0];
	}

	devolver_foco() {
		const el = this.origen_foco;
		this.origen_foco = null;
		if (el && document.body.contains(el)) el.focus();
	}

	cerrar_panel() {
		this.estado.panel = null;
		this.cot = null;
		this.pintar_panel();
	}

	abrir_cotizacion(name) {
		this.estado.panel = { tipo: "cotizacion", name };
		Object.assign(this.estado, { af: { tipo: "", com: "", prox: "" }, intento: null, act_ok: false, ganar: null, motivo: "", perder_abierto: false });
		this.cot = null;
		this.pintar_panel();
		return crm_tableros.llamar(API_RETAIL + "get_cotizacion", { nombre: name }, { freeze: false }).then((c) => {
			this.cot = c;
			this.pintar_panel();
		});
	}

	abrir_ciclo(clave, usuario) {
		this.estado.panel = { tipo: "ciclo", ciclo: clave };
		Object.assign(this.estado, { perdiendo: null, motivo: "", intento: null, cf: { ...this.filtros_ciclo_vacios(), usuario: usuario || "" } });
		this.ciclo = null;
		this.pintar_panel();
		return crm_tableros.llamar(API_RETAIL + "get_ciclo", { tipo: clave, ...this.args() }, { freeze: false }).then((l) => {
			this.ciclo = l;
			this.pintar_panel();
		});
	}

	html_cerrar() {
		return `<button type="button" class="crm-enlace" data-accion="cerrar-panel">✕ ${__("Cerrar")}</button>`;
	}

	html_motivos() {
		return (this.datos.motivos || []).map((m) => `<option value="${this.e(m)}" ${m === this.estado.motivo ? "selected" : ""}>${this.e(m)}</option>`).join("");
	}

	html_cotizacion() {
		const c = this.cot;
		const af = this.estado.af;
		const prox = af.prox || c.proximo_contacto_sugerido;
		const falta = [];
		if (!af.tipo) falta.push(__("tipo"));
		if (!af.com.trim()) falta.push(__("comentario"));
		const hist = c.historial.length
			? c.historial
					.map(
						(h) => `
				<div class="crm-hist">
					<div class="crm-hist-cab"><strong>${this.e(h.tipo)}</strong><span>${this.e(this.fecha(h.fecha))}${h.autor ? " · " + this.e(h.autor) : ""}</span></div>
					<div class="crm-hist-txt">${this.e(h.comentario)}</div>
					<div class="crm-hist-extra">${h.proximo ? this.e(__("Próximo contacto: {0}", [this.fecha(h.proximo)])) : __("Sin próximo contacto")}</div>
				</div>`
					)
					.join("")
			: `<p class="crm-sub">${__("Sin actividades registradas.")}</p>`;
		const seguimiento =
			c.oportunidad && !c.cerrada
				? `
			<div class="crm-form">
				<label>${__("Tipo de actividad")} *<select class="crm-select" data-modelo="af.tipo"><option value="">${__("Elige el tipo")}</option>${c.opciones.tipos_actividad
					.map((t) => `<option value="${this.e(t)}" ${t === af.tipo ? "selected" : ""}>${this.e(t)}</option>`)
					.join("")}</select></label>
				<label>${__("Comentario")} *<textarea class="crm-textarea" rows="3" data-modelo="af.com" placeholder="${__("Qué se habló y qué quedó pendiente")}">${this.e(af.com)}</textarea></label>
				<label>${__("Próximo contacto")} *<input type="date" class="crm-input" data-modelo="af.prox" min="${this.e(this.datos.hoy)}" value="${this.e(prox)}"></label>
				${this.estado.intento === "act" && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
				${this.estado.act_ok ? `<div role="status" class="crm-ok">${__("Contacto registrado: el contador de días volvió a 0.")}</div>` : ""}
				<button type="button" class="crm-boton-morado crm-boton-grande crm-peso-600" data-accion="contacte">${__("Contacté al cliente")}</button>
			</div>`
				: c.oportunidad
				? ""
				: this.html_sin_oportunidad();
		const acciones = c.cerrada
			? `<div class="crm-aviso-gris">${this.e(__("La oportunidad ya está cerrada ({0}).", [c.etapa]))}</div>`
			: this.estado.ganar
			? this.html_ganar()
			: this.estado.perder_abierto
			? `
			<div class="crm-form crm-mt-10">
				<label>${__("Motivo de pérdida")} *<select class="crm-select" data-modelo="motivo"><option value="">${__("Elegir motivo…")}</option>${this.html_motivos()}</select></label>
				${this.estado.intento === "perder" && !this.estado.motivo ? `<div role="alert" class="crm-alerta">${__("Elige un motivo de pérdida.")}</div>` : ""}
				<div class="crm-acciones-fila">
					<button type="button" class="crm-boton-rojo crm-boton-mediano crm-flex-1" data-accion="perder">${__("Dar por perdida")}</button>
					<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="cancelar-perder">${__("Cancelar")}</button>
				</div>
			</div>`
			: `
			<div class="crm-ret-acciones-sec crm-mt-10">
				<button type="button" class="crm-ret-contorno crm-ret-contorno-verde" data-accion="ganar">${__("Ganada · crear orden")}</button>
				<button type="button" class="crm-ret-contorno crm-ret-contorno-rojo" data-accion="abrir-perder">${__("Dar por perdida…")}</button>
			</div>`;
		const op = c.oportunidad
			? `${__("Oportunidad")} <a class="crm-mono" target="_blank" rel="noopener" href="/app/opportunity/${encodeURIComponent(c.oportunidad)}">${this.e(c.oportunidad)}</a>${c.etapa ? " · " + this.e(c.etapa) : ""}`
			: this.e(__("Sin oportunidad"));
		return `
			${this.html_cerrar()}
			<div class="crm-ret-panel-cab">
				<h2>${this.e(c.contacto.consumidor_final ? c.contacto.nombre || __("Consumidor final") : c.cliente)}</h2>
				<div class="crm-sub">${this.e([c.name, this.dinero(c.monto), __("{0} días sin contacto", [c.dias]), c.asesor].filter(Boolean).join(" · "))}</div>
				<div class="crm-sub">${op}</div>
			</div>
			${this.html_contacto()}
			<h3 class="crm-hist-tit">${__("Registrar seguimiento")}</h3>
			${seguimiento}
			${acciones}
			<h3 class="crm-hist-tit">${this.e(__("Historial de contactos ({0})", [c.historial.length]))}</h3>
			${hist}`;
	}

	// Franja de contacto: nombre, teléfono y correo de la cotización, para llamar o escribir.
	html_contacto() {
		const k = this.cot.contacto;
		if (!k.telefono && !k.correo) {
			return `<div class="crm-ret-contacto crm-sub">${this.e(
				__("La cotización no tiene teléfono ni correo de contacto. Agrégalos en ERPNext.")
			)}</div>`;
		}
		const copiar = (valor, que) =>
			`<button type="button" class="crm-enlace crm-ret-enlace" data-accion="copiar" data-valor="${this.e(valor)}" aria-label="${this.e(__("Copiar {0}", [que]))}">${__("Copiar")}</button>`;
		const nombre = k.nombre && !k.consumidor_final ? `<span>${this.e(k.nombre)}</span>` : k.consumidor_final ? `<span>${__("Consumidor final")}</span>` : "";
		const tel = k.telefono
			? `<span class="crm-ret-contacto-dato"><a class="crm-num crm-ret-enlace" href="tel:${this.e(k.telefono.replace(/\s+/g, ""))}">${this.e(k.telefono)}</a>
				${copiar(k.telefono, __("teléfono"))}
				${k.whatsapp ? `<a class="crm-ret-enlace" href="https://wa.me/${this.e(k.whatsapp)}" target="_blank" rel="noopener">WhatsApp</a>` : ""}</span>`
			: "";
		const correo = k.correo
			? `<span class="crm-ret-contacto-dato"><a class="crm-ret-enlace" href="mailto:${this.e(k.correo)}">${this.e(k.correo)}</a>${copiar(k.correo, __("correo"))}</span>`
			: "";
		return `<div class="crm-ret-contacto" aria-label="${__("Contacto")}">${nombre}${tel}${correo}</div>`;
	}

	// Cotización sin oportunidad: se crea desde su visita (visita y oportunidad quedan ligadas).
	html_sin_oportunidad() {
		const c = this.cot;
		if (c.visita) {
			return `
			<div class="crm-aviso-gris">${this.e(
				__("Esta cotización no tiene oportunidad. Créala desde su visita {0} del {1} para poder registrar el contacto.", [c.visita.name, this.fecha(c.visita.fecha_hora)])
			)}</div>
			<button type="button" class="crm-boton-morado crm-boton-grande crm-peso-600 crm-mt-8" data-accion="ir-visita" data-name="${this.e(c.visita.name)}">${__("Ir a la visita")}</button>`;
		}
		const ventana = c.ventana_visita ? __("del {0} al {1}", [this.fecha(c.ventana_visita[0]), this.fecha(c.ventana_visita[1])]) : "";
		return `
			<div class="crm-aviso-gris">${this.e(
				__("Esta cotización no tiene oportunidad y no hay una visita pendiente que haya pedido cotización {0}. Crea la oportunidad en ERPNext.", [ventana]).replace(/\s+\./, ".")
			)}</div>
			<a class="crm-boton-blanco crm-boton-mediano crm-mt-8 crm-ret-boton-enlace" target="_blank" rel="noopener" href="/app/quotation/${encodeURIComponent(c.name)}">${__("Abrir la cotización en ERPNext")}</a>`;
	}

	html_ganar() {
		const c = this.cot;
		const g = this.estado.ganar;
		const ordenes = c.ordenes_del_cliente;
		const sin_op = !c.oportunidad;
		let cuerpo;
		if (g.modo === "nueva") {
			cuerpo = c.vigente
				? `<div class="crm-pila-8 crm-texto-chico">
					<div>${__("Cliente:")} <strong>${this.e(c.cliente)}</strong> · ${this.e(this.dinero(c.monto))}</div>
					<label class="crm-pila-4">${__("Fecha de entrega")} *<input type="date" class="crm-input" data-modelo="ganar.fecha" min="${this.e(this.datos.hoy)}" value="${this.e(
						g.fecha || ""
				  )}"></label>
				</div>`
				: `<div class="crm-aviso-gris">${__("La cotización está vencida: renuévala antes de crear la orden de venta, o vincula una orden existente.")}</div>`;
		} else {
			cuerpo = ordenes.length
				? ordenes
						.map(
							(o) => `
				<button type="button" class="crm-orden" data-accion="elegir-orden" data-valor="${this.e(o.name)}" aria-pressed="${g.orden === o.name}" ${o.ligada_a ? "disabled" : ""}>
					<span><strong class="crm-mono crm-bloque">${this.e(o.name)}</strong>${this.e(this.fecha(o.fecha))} · ${this.e(this.dinero(o.monto))} · ${this.e(o.status)}</span>
					<span class="crm-orden-nota">${this.e(o.ligada_a ? __("Ya ligada a {0}", [o.ligada_a]) : __("Sin oportunidad ligada"))}</span>
				</button>`
						)
						.join("")
				: `<div class="crm-aviso-gris">${__("Este cliente no tiene órdenes de venta recientes. Crea una nueva.")}</div>`;
		}
		const falta = g.modo === "nueva" ? (c.vigente && !g.fecha ? [__("fecha de entrega")] : []) : g.orden ? [] : [__("la orden de venta a vincular")];
		const vincular = sin_op
			? ""
			: `<button type="button" class="crm-ganar-modo" aria-pressed="${g.modo === "vincular"}" data-accion="modo-ganar" data-valor="vincular">${this.e(
					__("Vincular una existente ({0})", [ordenes.length])
			  )}</button>`;
		return `
			<div role="group" aria-label="${__("Ganada")}" class="crm-ganar">
				<div><div class="crm-ganar-tit">${__("Ganada")}</div>
					<div class="crm-pista">${__("Toda cotización ganada queda ligada a una orden de venta. Elige una opción.")}</div></div>
				<div class="crm-ganar-modos">
					<button type="button" class="crm-ganar-modo" aria-pressed="${g.modo === "nueva"}" data-accion="modo-ganar" data-valor="nueva">${__("Crear orden de venta")}</button>
					${vincular}
				</div>
				${sin_op ? `<div class="crm-pista">${__("Esta cotización no tiene oportunidad: solo se puede crear una orden nueva.")}</div>` : ""}
				${cuerpo}
				${g.intento && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
				<div class="crm-acciones-fila">
					<button type="button" class="crm-boton-verde crm-boton-mediano crm-flex-1" data-accion="confirmar-ganar" ${g.modo === "nueva" && !c.vigente ? "disabled" : ""}>${this.e(
						g.modo === "nueva" ? __("Crear orden de venta") : __("Vincular y marcar ganada")
					)}</button>
					<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="cancelar-ganar">${__("Cancelar")}</button>
				</div>
				${g.modo === "nueva" ? `<div class="crm-pista">${__("La orden se abre en el formulario para completar comisiones y entrega; al enviarla, la oportunidad queda Ganada.")}</div>` : ""}
			</div>`;
	}

	html_panel_ciclo() {
		const clave = this.estado.panel.ciclo;
		const titulos = {
			vencidas: __("Cotizaciones vencidas"),
			borradores: __("Cotizaciones en borrador"),
			viejas: __("Más de {0} días sin contacto", [this.datos.semaforo_dias.rojo]),
		};
		const ayuda = {
			vencidas: __("Para cada una: renovar crea una copia con nueva vigencia; perder la da por perdida con su motivo."),
			borradores: __("Para cada una: enviarla o eliminarla."),
			viejas: __("Salieron de la lista de hoy: renuévalas si siguen vivas o dalas por perdidas."),
		};
		if (!this.ciclo) return `${this.html_cerrar()}<h2>${this.e(titulos[clave])}</h2>${this.html_cargando()}`;
		return `
			${this.html_cerrar()}
			<h2 class="crm-con-ayuda">${this.e(titulos[clave])} <span class="crm-sub">(${this.ciclo.length} · ${this.e(
				this.dinero(this.ciclo.reduce((t, q) => t + q.monto, 0))
			)})</span>${this.ayuda(ayuda[clave])}</h2>
			${this.html_filtros_ciclo(clave)}
			<div class="crm-ret-ciclo-filas">${this.html_filas_ciclo(clave)}</div>`;
	}

	html_filtros_ciclo(clave) {
		const cf = this.estado.cf;
		const pildora = (campo, valor, texto) =>
			`<button type="button" class="crm-pildora crm-pildora-oscura crm-pildora-sm" aria-pressed="${cf[campo] === valor}"
				data-accion="filtro-ciclo" data-campo="${campo}" data-valor="${this.e(valor)}">${this.e(texto)}</button>`;
		const cuenta = (campo, valor) => this.ciclo.filter((q) => !valor || q[campo] === valor).length;
		const grupos =
			clave === "vencidas"
				? `<div role="group" aria-label="${__("Antigüedad")}" class="crm-ret-filtros">
					${pildora("grupo", "", __("Todas · {0}", [this.ciclo.length]))}
					${pildora("grupo", "menos_30", __("Menos de 30 días · {0}", [cuenta("grupo", "menos_30")]))}
					${pildora("grupo", "30_90", __("30 a 90 días · {0}", [cuenta("grupo", "30_90")]))}
					${pildora("grupo", "mas_90", __("Más de 90 días · {0}", [cuenta("grupo", "mas_90")]))}
				</div>`
				: "";
		const usuarios = [...new Map(this.ciclo.map((q) => [q.usuario, q.asesor])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
		const asesores =
			!this.individual() && usuarios.length > 1
				? `<div role="group" aria-label="${__("Asesor")}" class="crm-ret-filtros">
					${pildora("usuario", "", __("Todos los asesores"))}
					${usuarios.map(([u, n]) => pildora("usuario", u, `${this.primer_nombre(n)} · ${cuenta("usuario", u)}`)).join("")}
				</div>`
				: "";
		return `${grupos}${asesores}
			<label class="crm-ret-buscar">${__("Buscar")}
				<input type="search" class="crm-input" data-ciclo-buscar value="${this.e(cf.buscar)}" placeholder="${__("Cliente o número de cotización")}" autocomplete="off"></label>`;
	}

	// Filas de «Cerrar el ciclo» con los filtros, de mayor monto a menor y por tandas.
	ciclo_filtrado() {
		const cf = this.estado.cf;
		const texto = cf.buscar.trim().toLowerCase();
		return this.ciclo.filter(
			(q) =>
				(!cf.grupo || q.grupo === cf.grupo) &&
				(!cf.usuario || cf.usuario.split(",").includes(q.usuario)) &&
				(!texto || (q.cliente || "").toLowerCase().includes(texto) || q.name.toLowerCase().includes(texto))
		);
	}

	html_filas_ciclo(clave) {
		const todas = this.ciclo_filtrado();
		const visibles = todas.slice(0, this.estado.cf.visibles);
		const filas = visibles.length
			? visibles
					.map((q) => {
						const botones =
							clave === "borradores"
								? `<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="enviar-borrador" data-name="${this.e(q.name)}">${__("Enviar")}</button>
								<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="eliminar-borrador" data-name="${this.e(q.name)}">${__("Eliminar")}</button>`
								: `<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="renovar" data-name="${this.e(q.name)}">${__("Renovar")}</button>
								<button type="button" class="crm-boton-blanco crm-ret-boton-fila" data-accion="perder-ciclo" data-name="${this.e(q.name)}">${__("Perder")}</button>`;
						const form =
							this.estado.perdiendo === q.name
								? `<div class="crm-form crm-mt-8">
								<label>${__("Motivo de pérdida")} *<select class="crm-select" data-modelo="motivo"><option value="">${__("Elegir motivo…")}</option>${this.html_motivos()}</select></label>
								${this.estado.intento === "perder-ciclo" && !this.estado.motivo ? `<div role="alert" class="crm-alerta">${__("Elige un motivo de pérdida.")}</div>` : ""}
								<div class="crm-acciones-fila">
									<button type="button" class="crm-boton-rojo crm-boton-mediano" data-accion="confirmar-perder-ciclo" data-name="${this.e(q.name)}">${__("Dar por perdida")}</button>
									<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="cancelar-perder-ciclo">${__("Cancelar")}</button>
								</div></div>`
								: "";
						const detalle = [
							q.fecha ? this.fecha(q.fecha) : "",
							q.valid_till ? __("vence {0}", [this.fecha(q.valid_till)]) : "",
							q.dias != null ? __("{0} días sin contacto", [q.dias]) : "",
							this.individual() ? "" : q.asesor,
							q.oportunidad ? "" : __("sin oportunidad"),
						]
							.filter(Boolean)
							.join(" · ");
						return `
						<div class="crm-item crm-ret-ciclo-fila">
							<div class="crm-ret-ciclo-dato"><a class="crm-mono crm-ret-enlace" target="_blank" rel="noopener" href="/app/quotation/${encodeURIComponent(q.name)}"><strong>${this.e(q.name)}</strong></a>
								<span>${this.e(q.cliente)} · <strong>${this.e(this.dinero(q.monto))}</strong></span>
								<span class="crm-sub">${this.e(detalle)}</span></div>
							<div class="crm-acciones-fila">${botones}</div>
							${form}
						</div>`;
					})
					.join("")
			: `<p class="crm-sub">${this.ciclo.length ? __("Ninguna con estos filtros.") : __("Nada pendiente.")}</p>`;
		const resto = todas.length - visibles.length;
		const mas = resto
			? `<button type="button" class="crm-boton-blanco crm-boton-mediano crm-mt-8" data-accion="ciclo-mas">${this.e(
					__("Ver {0} más (de {1})", [Math.min(CICLO_POR_TANDA, resto), resto])
			  )}</button>`
			: "";
		const cuenta = todas.length !== this.ciclo.length ? `<p class="crm-sub" role="status">${this.e(__("{0} de {1}", [todas.length, this.ciclo.length]))}</p>` : "";
		return `${cuenta}${filas}${mas}`;
	}

	html_panel_visita() {
		const name = this.estado.panel.name;
		// La visita de una cotización sin oportunidad puede ser de otro mes: viene con la cotización.
		const de_cot = this.cot && this.cot.visita && this.cot.visita.name === name ? this.cot.visita : null;
		const v = this.datos.visitas_sin_oportunidad.find((x) => x.name === name) || de_cot;
		if (!v) return `${this.html_cerrar()}<p class="crm-sub">${__("La visita ya tiene oportunidad.")}</p>`;
		const f = this.estado.vf;
		const falta = [];
		if (f.modo === "nueva") {
			if (!f.party_name.trim()) falta.push(__("cliente o prospecto"));
			if (!(Number(f.monto) > 0)) falta.push(__("monto estimado"));
			if (!f.tipo) falta.push(__("tipo de oportunidad"));
		} else if (!f.sel) falta.push(__("la oportunidad a vincular"));
		const candidatas = v.candidatas
			.map(
				(o) => `
			<button type="button" class="crm-orden" data-accion="elegir-candidata" data-valor="${this.e(o.name)}" aria-pressed="${f.sel === o.name}">
				<span><strong class="crm-mono crm-bloque">${this.e(o.name)}</strong>${this.e(o.cliente)} · ${this.e(__("creada el {0}", [o.creada]))}</span>
				<span class="crm-orden-nota">${__("Sin visita ligada")}</span>
			</button>`
			)
			.join("");
		const tipos = (this.datos.tipos_oportunidad || []).map((t) => `<option value="${this.e(t)}" ${t === f.tipo ? "selected" : ""}>${this.e(t)}</option>`).join("");
		const cuerpo =
			f.modo === "nueva"
				? `
				<div class="crm-form">
					<label>${__("Tipo de tercero")}<select class="crm-select" data-modelo="vf.opportunity_from">
						<option value="Customer" ${f.opportunity_from === "Customer" ? "selected" : ""}>${__("Cliente")}</option>
						<option value="Lead" ${f.opportunity_from === "Lead" ? "selected" : ""}>${__("Prospecto")}</option></select></label>
					<label>${__("Cliente o prospecto")} *<input type="text" class="crm-input" data-modelo="vf.party_name" data-buscar="party" value="${this.e(f.party_name)}"
						placeholder="${__("Escribe para buscar")}" list="crm-ret-terceros" autocomplete="off"><datalist id="crm-ret-terceros"></datalist></label>
					<label>${__("Monto estimado")} *<input type="number" min="0" step="0.01" class="crm-input" data-modelo="vf.monto" value="${this.e(f.monto)}"></label>
					<label>${__("Tipo de oportunidad")} *<select class="crm-select" data-modelo="vf.tipo"><option value="">${__("Elige el tipo")}</option>${tipos}</select></label>
					<label>${__("Requerimiento")}<textarea class="crm-textarea" rows="2" data-modelo="vf.requerimiento" placeholder="${this.e(v.comentario || "")}">${this.e(f.requerimiento)}</textarea></label>
					<div class="crm-pista">${this.e(
						__("Modelo de venta: Retail · Fuente: {0} · Establecimiento: {1}. La oportunidad queda con la visita {2} y la visita con la oportunidad.", [
							v.source || "—",
							this.datos.nombre_establecimiento || v.establecimiento,
							v.name,
						])
					)}</div>
				</div>`
				: v.candidatas.length
				? `<div class="crm-pista crm-mb-6">${__("Oportunidades Retail del mismo asesor creadas entre el día de la visita y 3 días después, sin visita ligada")}</div>${candidatas}`
				: `<div class="crm-aviso-gris">${__("No hay oportunidades candidatas. Crea una nueva.")}</div>`;
		return `
			${this.html_cerrar()}
			<div class="crm-ret-panel-cab"><h2>${this.e(__("Visita {0}", [v.name]))}</h2>
				<div class="crm-sub">${this.e([v.cuando, v.asesor, v.source].filter(Boolean).join(" · "))}</div></div>
			<p class="crm-nota">${__("Toda visita que pidió cotización debe quedar ligada a una oportunidad Retail. Elige una opción.")}</p>
			<div class="crm-ganar-modos">
				<button type="button" class="crm-ganar-modo" aria-pressed="${f.modo === "nueva"}" data-accion="modo-visita" data-valor="nueva">${__("Crear nueva")}</button>
				<button type="button" class="crm-ganar-modo" aria-pressed="${f.modo === "vincular"}" data-accion="modo-visita" data-valor="vincular">${this.e(
					__("Vincular existente ({0})", [v.candidatas.length])
				)}</button>
			</div>
			${cuerpo}
			${this.estado.intento === "visita" && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
			<div class="crm-acciones-fila crm-mt-10">
				<button type="button" class="crm-boton-verde crm-boton-mediano crm-flex-1" data-accion="confirmar-visita">${this.e(
					f.modo === "nueva" ? __("Crear oportunidad y ligarla") : __("Vincular a esta visita")
				)}</button>
				<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="cerrar-panel">${__("Cancelar")}</button>
			</div>`;
	}

	// ------------------------------------------------------------------
	// Eventos y acciones
	// ------------------------------------------------------------------

	enlazar_eventos() {
		const $b = this.$body;
		$b.on("input change", "[data-modelo]", (ev) => {
			const $c = $(ev.currentTarget);
			const ruta = $c.attr("data-modelo").split(".");
			if (ruta.length === 1) this.estado[ruta[0]] = $c.val();
			else this.estado[ruta[0]][ruta[1]] = $c.val();
			if (ruta[0] === "af") this.estado.act_ok = false;
		});
		$b.on(
			"input",
			"[data-ciclo-buscar]",
			frappe.utils.debounce((ev) => {
				Object.assign(this.estado.cf, { buscar: ev.target.value || "", visibles: CICLO_POR_TANDA });
				this.$body.find(".crm-ret-ciclo-filas").html(this.html_filas_ciclo(this.estado.panel.ciclo));
			}, 250)
		);
		// Sugerencias de cliente o prospecto mientras se escribe (búsqueda de ERPNext, con permisos).
		$b.on("input", '[data-buscar="party"]', frappe.utils.debounce((ev) => this.sugerir_terceros(ev.target), 300));
		$b.on("keydown", (ev) => {
			if (ev.key === "Escape" && !this.$body.find(".crm-panel").prop("hidden")) this.cerrar_panel();
		});
	}

	sugerir_terceros(input) {
		const texto = (input.value || "").trim();
		if (texto.length < 2) return;
		frappe
			.call({ method: "frappe.desk.search.search_link", args: { doctype: this.estado.vf.opportunity_from, txt: texto, page_length: 10 }, freeze: false })
			.then((r) => {
				const resultados = r.message || r.results || [];
				this.$body
					.find("#crm-ret-terceros")
					.html(resultados.map((x) => `<option value="${this.e(x.value)}">${this.e(x.description || "")}</option>`).join(""));
			});
	}

	accion(nombre, $t) {
		const valor = $t.attr("data-valor");
		const name = $t.attr("data-name");
		if (["cotizacion", "ciclo", "visita", "ciclo-asesor"].includes(nombre)) this.recordar_origen($t);
		const acciones = {
			vista: () => {
				this.estado.vista = valor;
				this.pintar();
				if (valor === "consolidado" && !this.consolidado) this.cargar_consolidado();
				if (valor === "actividad" && !this.actividad) this.cargar_actividad();
				if (valor === "dia" && !this.historico) this.cargar_historico();
			},
			erp: () => crm_tableros.abrir_lista($t.attr("data-doctype"), this.nombres_de_vistas($t.attr("data-nombres")) || []),
			filtro: () => {
				this.estado.filtro = valor;
				this.$body.find(".crm-ret-lista").html(this.html_lista_hoy());
			},
			"todas-visitas": () => {
				this.estado.todas_visitas = !this.estado.todas_visitas;
				this.$body.find(".crm-ret-visitas").html(this.html_visitas());
			},
			"cerrar-panel": () => this.cerrar_panel(),
			cotizacion: () => this.abrir_cotizacion(name),
			ciclo: () => this.abrir_ciclo(valor),
			"ciclo-asesor": () => this.abrir_ciclo(valor, $t.attr("data-usuario")),
			"filtro-ciclo": () => {
				Object.assign(this.estado.cf, { [$t.attr("data-campo")]: valor, visibles: CICLO_POR_TANDA });
				this.pintar_panel();
			},
			"ciclo-mas": () => {
				this.estado.cf.visibles += CICLO_POR_TANDA;
				this.$body.find(".crm-ret-ciclo-filas").html(this.html_filas_ciclo(this.estado.panel.ciclo));
			},
			copiar: () => frappe.utils.copy_to_clipboard(valor),
			"ir-visita": () => {
				Object.assign(this.estado, { panel: { tipo: "visita", name, de_cotizacion: true }, vf: this.visita_vacia(), intento: null });
				this.pintar_panel();
			},
			"abrir-perder": () => {
				Object.assign(this.estado, { perder_abierto: true, motivo: "", intento: null });
				this.pintar_panel();
			},
			"cancelar-perder": () => {
				Object.assign(this.estado, { perder_abierto: false, motivo: "", intento: null });
				this.pintar_panel();
			},
			visita: () => {
				Object.assign(this.estado, { panel: { tipo: "visita", name }, vf: this.visita_vacia(), intento: null });
				this.pintar_panel();
			},
			contacte: () => this.contacte(),
			ganar: () => {
				this.estado.ganar = { modo: "nueva", fecha: "", orden: "", intento: false };
				this.pintar_panel();
			},
			"modo-ganar": () => {
				Object.assign(this.estado.ganar, { modo: valor, intento: false });
				this.pintar_panel();
			},
			"elegir-orden": () => {
				Object.assign(this.estado.ganar, { orden: valor, intento: false });
				this.pintar_panel();
			},
			"cancelar-ganar": () => {
				this.estado.ganar = null;
				this.pintar_panel();
			},
			"confirmar-ganar": () => this.confirmar_ganar(),
			perder: () => this.perder(this.cot.name, "perder"),
			renovar: () => this.renovar(name),
			"perder-ciclo": () => {
				Object.assign(this.estado, { perdiendo: name, motivo: "", intento: null });
				this.pintar_panel();
			},
			"cancelar-perder-ciclo": () => {
				this.estado.perdiendo = null;
				this.pintar_panel();
			},
			"confirmar-perder-ciclo": () => this.perder(name, "perder-ciclo"),
			"enviar-borrador": () =>
				crm_tableros.confirmar(__("¿Enviar la cotización {0}?", [name]), __("Sí, enviar"), () =>
					crm_tableros.llamar(API_RETAIL + "enviar_borrador", { cotizacion: name }).then(() => this.refrescar_tras_accion(__("Cotización {0} enviada.", [name])))
				),
			"eliminar-borrador": () =>
				crm_tableros.confirmar(__("¿Eliminar el borrador {0}? No se puede deshacer.", [name]), __("Sí, eliminar"), () =>
					crm_tableros.llamar(API_RETAIL + "eliminar_borrador", { cotizacion: name }).then(() => this.refrescar_tras_accion(__("Borrador {0} eliminado.", [name])))
				),
			"modo-visita": () => {
				this.estado.vf.modo = valor;
				this.estado.intento = null;
				this.pintar_panel();
			},
			"elegir-candidata": () => {
				this.estado.vf.sel = valor;
				this.pintar_panel();
			},
			"confirmar-visita": () => this.confirmar_visita(),
		};
		if (acciones[nombre]) acciones[nombre]();
		else this.accion_vistas(nombre, $t);
	}

	contacte() {
		const af = this.estado.af;
		if (!af.tipo || !af.com.trim()) {
			this.estado.intento = "act";
			this.pintar_panel();
			return;
		}
		crm_tableros
			.llamar(API_RETAIL + "registrar_seguimiento", {
				cotizacion: this.cot.name,
				activity_type: af.tipo,
				comment: af.com,
				next_contact_date: af.prox || this.cot.proximo_contacto_sugerido,
			})
			.then((r) => {
				const etapa = r && r.etapa ? " " + __("Etapa: {0}.", [r.etapa]) : "";
				frappe.show_alert({ message: __("Contacto registrado.") + etapa, indicator: "green" });
				const fila = this.datos.lista.find((q) => q.name === this.cot.name);
				if (fila) {
					fila.dias = 0;
					fila.semaforo = { clave: "verde", color: __("Verde"), texto: __("Verde") };
					this.$body.find(".crm-ret-lista").html(this.html_lista_hoy());
				}
				this.abrir_cotizacion(this.cot.name).then(() => {
					Object.assign(this.estado, { act_ok: true });
					this.pintar_panel();
				});
				this.recalcular_en_segundo_plano();
			});
	}

	// Indicadores, lista, «Cerrar el ciclo» y visitas recalculados sin congelar la pantalla
	// ni tocar el panel abierto.
	recalcular_en_segundo_plano() {
		return crm_tableros.llamar(this.opciones.metodo, this.args(), { freeze: false }).then((d) => {
			if (d.mensaje || d.pedir_establecimiento) return;
			this.datos = d;
			this.$body.find(".crm-kpis").html(this.html_kpis());
			this.$body.find(".crm-ret-resumen").html(d.vista_tienda ? this.html_resumen() : "");
			this.$body.find(".crm-ret-lista").html(this.html_lista_hoy());
			this.$body.find(".crm-ret-ciclo").html(this.html_ciclo());
			this.$body.find(".crm-ret-visitas").html(this.html_visitas());
		});
	}

	confirmar_ganar() {
		const g = this.estado.ganar;
		const cotizacion = this.cot.name;
		if (g.modo === "nueva") {
			if (!g.fecha) {
				g.intento = true;
				this.pintar_panel();
				return;
			}
			frappe.model
				.open_mapped_doc({ method: API_RETAIL + "orden_de_venta_para_cotizacion", source_name: cotizacion, args: { delivery_date: g.fecha } })
				.then((r) => {
					if (r && r.exc) return;
					this.estado.ganar = null;
					frappe.show_alert({ message: __("Completa la orden de venta y envíala para marcar la oportunidad como ganada."), indicator: "blue" }, 8);
				});
			return;
		}
		if (!g.orden) {
			g.intento = true;
			this.pintar_panel();
			return;
		}
		crm_tableros.llamar(API_RETAIL + "vincular_orden_de_venta", { cotizacion, sales_order: g.orden }).then(() => {
			this.estado.panel = null;
			this.cot = null;
			this.refrescar_tras_accion(__("Ganada con la orden de venta {0}.", [g.orden]));
		});
	}

	perder(cotizacion, intento) {
		if (!this.estado.motivo) {
			this.estado.intento = intento;
			this.pintar_panel();
			return;
		}
		crm_tableros.llamar(API_RETAIL + "perder_cotizacion", { cotizacion, motivo: this.estado.motivo }).then(() => {
			Object.assign(this.estado, { perdiendo: null, motivo: "", intento: null });
			if (intento === "perder") {
				this.estado.panel = null;
				this.cot = null;
			}
			this.refrescar_tras_accion(__("Cotización {0} dada por perdida.", [cotizacion]));
		});
	}

	renovar(cotizacion) {
		crm_tableros.confirmar(__("¿Crear una copia de {0} con nueva vigencia y enviarla?", [cotizacion]), __("Sí, renovar"), () =>
			crm_tableros.llamar(API_RETAIL + "renovar_cotizacion", { cotizacion }).then((nueva) => this.refrescar_tras_accion(__("Cotización renovada: {0}", [nueva])))
		);
	}

	confirmar_visita() {
		const f = this.estado.vf;
		const visita = this.estado.panel.name;
		const nueva = f.modo === "nueva";
		const completo = nueva ? f.party_name.trim() && Number(f.monto) > 0 && f.tipo : f.sel;
		if (!completo) {
			this.estado.intento = "visita";
			this.pintar_panel();
			return;
		}
		const llamada = nueva
			? crm_tableros.llamar(API_RETAIL + "crear_oportunidad_de_visita", {
					visita,
					opportunity_from: f.opportunity_from,
					party_name: f.party_name.trim(),
					opportunity_amount: Number(f.monto),
					tipo_de_oportunidad: f.tipo,
					requerimiento: f.requerimiento,
			  })
			: crm_tableros.llamar(API_RETAIL + "vincular_oportunidad_a_visita", { visita, oportunidad: f.sel });
		llamada.then((r) => {
			this.estado.panel = null;
			this.refrescar_tras_accion(nueva ? __("Oportunidad {0} creada y ligada a la visita.", [r.name]) : __("Visita ligada a {0}.", [r.name]));
		});
	}
}
