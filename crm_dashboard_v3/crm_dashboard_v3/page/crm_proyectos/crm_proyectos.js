// Página CRM Proyectos (asesores de Plus, Proyectos y Retail juntos) · diseño de docs/mockup.html.
// Hereda la plantilla común crm_tableros.TableroBase (public/js/crm_tableros/common.js):
// contexto, encabezado, mes, tienda, "Ver:" de jefes y mensaje de sin acceso.

const API_PROYECTOS = "crm_dashboard_v3.crm_tableros.proyectos.api.";
// Tarjetas visibles por columna del embudo antes de «Ver más».
const TARJETAS_POR_COLUMNA = 6;
// Pendientes visibles por grupo de Mi día antes de «Ver todas (N)»: 2 en escritorio (así el
// embudo entra en la primera pantalla) y 3 en móvil y tableta. El corte es el del CSS de Mi día.
const MI_DIA_ESCRITORIO = "(min-width: 1024px)";
const PENDIENTES_ESCRITORIO = 2;
const PENDIENTES_OTROS = 3;
// localStorage: si el usuario dejó abierta la leyenda de colores del embudo.
const CLAVE_AYUDA = "crm-proyectos:ayuda-abierta";

// Funciones de common.js que usa esta página. Si el navegador trae en caché un common.js
// viejo le faltará alguna: se avisa en la página en vez de dejarla en blanco.
const COMUNES_REQUERIDAS = ["TableroBase", "llamar", "llamar_en_linea", "abrir_lista", "confirmar", "cortar_lista", "plural"];

// Aviso de carga fallida. No depende de common.js ni de common.css (pueden ser los que
// fallaron): solo Frappe y el estilo .alert del escritorio. El error real va a la consola (F12).
function mostrar_fallo_de_carga($contenedor, error) {
	console.error("CRM Proyectos: no se pudo cargar la página.", error);
	$contenedor.html(`
		<div class="alert alert-warning" role="alert" style="margin: 24px 0;">
			<p style="margin: 0 0 4px;"><strong>${__("No se pudo cargar CRM Proyectos.")}</strong></p>
			<p style="margin: 0;">${__(
				"Recarga la página con Ctrl+Shift+R (Cmd+Shift+R en Mac). Si sigue fallando, avisa a soporte."
			)}</p>
		</div>`);
}

frappe.pages["crm-proyectos"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("CRM Proyectos"),
		single_column: true,
	});
	try {
		const comunes = window.crm_tableros || {};
		const faltan = COMUNES_REQUERIDAS.filter((nombre) => typeof comunes[nombre] !== "function");
		if (faltan.length) {
			throw new Error(`common.js desactualizado o sin cargar; faltan: crm_tableros.${faltan.join(", crm_tableros.")}`);
		}
		wrapper.tablero = new TableroProyectos(page);
	} catch (error) {
		mostrar_fallo_de_carga($(page.main), error);
	}
};

frappe.pages["crm-proyectos"].on_page_show = function (wrapper) {
	// Al volver de un formulario (cotización, orden de venta) se recalcula todo.
	if (wrapper.tablero && wrapper.tablero.datos) {
		wrapper.tablero.cargar();
	}
};

class TableroProyectos extends crm_tableros.TableroBase {
	constructor(page) {
		super(page, { metodo: API_PROYECTOS + "get_tablero", titulo: __("CRM Proyectos") });
		Object.assign(this.estado, {
			vista: "embudo",
			filtro_modelo: "",
			filtro_tipo: "",
			// Embudo: solo las tarjetas que piden acción y orden de cada columna (monto o urgencia).
			solo_accion: false,
			orden: "monto",
			// Columnas ampliadas con «Ver más», por clave; se mantienen al cambiar filtros.
			expandidas: {},
			// «Para entrar: …» por columna, a la vista solo con «Ver requisitos por etapa».
			ver_requisitos: false,
			// Leyenda de colores plegada; se recuerda si el usuario la dejó abierta.
			ayuda_abierta: this.leer_preferencia(CLAVE_AYUDA) === "1",
			ver_cerradas: false,
			lista: null,
			sel: null,
			tab: "datos",
			sec: null,
			intento: null,
			ganar: null,
			perdiendo: null,
			motivo_vencida: "",
			intento_vencida: false,
			af: this.actividad_vacia(),
			act_ok: false,
			df: { tipo: "", fecha: "", desc: "" },
			sec_vals: { retomar: "", motivo: "", detalle: "" },
			modo_cons: "",
			com_abierta: null,
			det: null,
		});
		this.historico = null;
		this.consolidado = null;
		this.op = null;
		// Elemento que abrió el panel: al cerrarlo, el foco vuelve ahí.
		this.origen_foco = null;
		// Guardados de campos en cola (uno a la vez sobre la oportunidad). El recálculo del
		// tablero va aparte: diferido, uno en curso a la vez y solo se aplica el más reciente.
		this.cola_guardado = Promise.resolve();
		this.turno_tablero = 0;
		this.temporizador_tablero = null;
		this.recalculo_en_curso = false;
		this.recalculo_pendiente = false;
		this.enlazar_eventos();
		this.cargar();
	}

	// Si la carga falla y la página quedaría vacía (primera carga) o se rompió el pintado en el
	// navegador (Error de JavaScript), se muestra el aviso. Un error del servidor con el tablero
	// ya pintado lo informa Frappe y el tablero se conserva. El error se propaga igual.
	cargar() {
		return super.cargar().catch((error) => {
			if (error instanceof Error || !this.$body.children().length) mostrar_fallo_de_carga(this.$body, error);
			throw error;
		});
	}

	actividad_vacia() {
		return { tipo: "", com: "", prox: "" };
	}

	texto_modelos() {
		return this.datos.modelos.join(__(" y "));
	}

	es_modelo_principal(modelo) {
		return modelo === this.datos.modelos[0];
	}

	// Ventas de otra empresa del asesor (p. ej. Grupo Creative), que también cuentan para la meta.
	es_otra_empresa(empresa) {
		return !!empresa && empresa !== this.datos.company;
	}

	// ------------------------------------------------------------------
	// Puntos de extensión de la plantilla
	// ------------------------------------------------------------------

	antes_de_cargar() {
		// La carga completa trae el tablero al día: el recálculo diferido sobra.
		this.cancelar_recalculo();
		this.historico = null;
		this.consolidado = null;
	}

	despues_de_cargar() {
		if (this.estado.sel) this.cargar_oportunidad(this.estado.sel, false);
		if (this.estado.vista === "consolidado") this.cargar_consolidado();
		else this.cargar_historico();
	}

	al_cambiar_alcance() {
		Object.assign(this.estado, { sel: null, lista: null, det: null, com_abierta: null, perdiendo: null });
		this.op = null;
	}

	html_contenido() {
		const vistas = [
			["embudo", __("Embudo · {0}", [this.texto_modelos()])],
			["consolidado", __("Consolidado por asesor · {0}", [this.texto_modelos()])],
		]
			.map(
				([k, label]) =>
					`<button type="button" role="tab" class="crm-vista" aria-selected="${this.estado.vista === k}"
						data-accion="vista" data-valor="${k}">${this.e(label)}</button>`
			)
			.join("");
		return `
			<div role="tablist" aria-label="${__("Vistas del tablero")}" class="crm-vistas">${vistas}</div>
			${this.html_ver()}
			${this.estado.vista === "consolidado" ? `<section class="crm-consolidado crm-card">${this.html_cargando()}</section>` : this.html_vista_embudo()}`;
	}

	despues_de_pintar() {
		if (this.estado.vista === "consolidado") {
			if (this.consolidado) this.pintar_consolidado();
		} else {
			this.pintar_panel();
		}
	}

	// ------------------------------------------------------------------
	// Carga de datos secundarios
	// ------------------------------------------------------------------

	cargar_historico() {
		return crm_tableros.llamar(API_PROYECTOS + "get_historico", this.args(), { freeze: false }).then((h) => {
			this.historico = h;
			this.$body.find(".crm-historico").replaceWith(this.html_historico());
		});
	}

	cargar_consolidado() {
		return crm_tableros
			.llamar(API_PROYECTOS + "get_consolidado", this.args(), { mensaje: __("Calculando consolidado…") })
			.then((c) => {
				this.consolidado = c;
				this.pintar_consolidado();
			});
	}

	cargar_oportunidad(nombre, reiniciar = true, tab = "datos", pagina = 0) {
		return crm_tableros
			.llamar(API_PROYECTOS + "get_oportunidad", { nombre, pagina_historial: pagina }, { freeze: false })
			.then((op) => {
				this.op = op;
				this.estado.sel = nombre;
				this.estado.lista = null;
				if (reiniciar) {
					this.estado.tab = tab;
					this.reiniciar_formularios();
				}
				this.pintar_panel();
				this.marcar_tarjeta();
			});
	}

	reiniciar_formularios() {
		Object.assign(this.estado, {
			sec: null,
			intento: null,
			ganar: null,
			af: this.actividad_vacia(),
			act_ok: false,
			df: { tipo: "", fecha: "", desc: "" },
			sec_vals: { retomar: "", motivo: "", detalle: "" },
		});
	}

	refrescar_tras_accion(mensaje) {
		if (mensaje) frappe.show_alert({ message: mensaje, indicator: "green" });
		return this.cargar().then(() => {
			// La acción cerró el panel (p. ej. ganada o perdida): el foco vuelve a quien lo abrió.
			if (!this.estado.sel && !this.estado.lista) this.devolver_foco();
		});
	}

	// ------------------------------------------------------------------
	// Vista Embudo
	// ------------------------------------------------------------------

	html_vista_embudo() {
		return `
			<section aria-label="${__("Indicadores")}" class="crm-kpis">${this.html_kpis()}</section>
			<div class="crm-principal">
				<div class="crm-avisos">${this.html_avisos()}</div>
				<section aria-label="${this.e(this.titulo_mi_dia())}" class="crm-card crm-mi-dia" aria-live="polite"></section>
				<section aria-label="${__("Embudo")}" class="crm-card crm-embudo">${this.html_embudo()}</section>
				<div class="crm-cerradas-wrap">${this.html_cerradas()}</div>
			</div>
			<div class="crm-panel-fondo" data-accion="cerrar-panel" hidden></div>
			<aside class="crm-card crm-panel" role="dialog" aria-modal="false" aria-label="${__("Detalle")}" tabindex="-1" hidden></aside>
			${this.historico ? this.html_historico() : `<section class="crm-historico crm-card">${this.html_cargando()}</section>`}`;
	}

	html_avisos() {
		return `${this.datos.resumen ? this.html_resumen() : ""}${this.html_incoherentes()}${this.html_revision_pos()}`;
	}

	// ------------------------------------------------------------------
	// Indicadores
	// ------------------------------------------------------------------

	html_kpis() {
		const d = this.datos;
		const k = d.kpis;
		const pr = k.pronostico;
		const avance = Math.min(100, k.meta.porcentaje);
		const etiqueta = this.es_alcance_individual() ? __("Facturado vs meta del mes") : __("Facturado vs meta de la tienda");
		const modelos = d.modelos.join(" + ");
		const aviso = pr.sin_fecha
			? `<div class="crm-aviso-mal">${this.e(__("{0} de {1} sin fecha estimada de aprobación: no entran al mes", [pr.sin_fecha, pr.activas]))}</div>`
			: `<div class="crm-aviso-ok">${__("Todas tienen fecha estimada de aprobación")}</div>`;
		const desglose = d.modelos
			.map((m) => {
				const x = k.meta.por_modelo[m] || { meta: 0, facturado: 0 };
				return __("{0} {1} de {2}", [m, this.dinero(x.facturado), this.dinero(x.meta)]);
			})
			.join(" · ");
		return `
			<div class="crm-card crm-kpi-meta crm-kpi-ritmo-${this.e(k.meta.ritmo.clave)}">
				<div class="crm-kpi-titulo">${this.e(etiqueta)}</div>
				<div class="crm-kpi-fila">
					<button type="button" class="crm-kpi-valor" data-accion="lista" data-valor="won">${this.e(this.dinero(k.meta.facturado))}</button>
					<span class="crm-kpi-de">${__("de")} ${this.e(this.dinero(k.meta.meta))}</span>
					${this.tag(k.meta.ritmo, k.meta.ritmo.texto)}
				</div>
				<div class="crm-barra" role="img" aria-label="${this.e(
					__("{0}% de la meta; ritmo esperado {1}%", [k.meta.porcentaje, k.meta.ritmo_esperado])
				)}">
					<div class="crm-barra-avance" style="width:${avance}%"></div>
					<div class="crm-barra-ritmo" style="left:${k.meta.ritmo_esperado}%" title="${__("Ritmo esperado hoy")}"></div>
				</div>
				<div class="crm-kpi-pie">${this.e(
					__("{0}% de la meta · {1} · {2} · la línea es el ritmo esperado hoy ({3}%)", [
						k.meta.porcentaje,
						crm_tableros.plural(k.meta.facturas.length, __("factura"), __("facturas")),
						modelos,
						k.meta.ritmo_esperado,
					])
				)}</div>
				<div class="crm-kpi-pie">${this.e(desglose)}</div>
			</div>
			<div class="crm-card crm-kpi-pronostico">
				<div class="crm-kpi-titulo">${this.e(__("Pronóstico de {0} · {1}", [this.mes_en_texto(), modelos]))}</div>
				${
					pr.mes_cerrado
						? `<div class="crm-kpi-valor crm-kpi-morado">—</div>
				<div class="crm-kpi-pie">${__("El mes ya cerró: el pronóstico solo aplica al mes en curso.")}</div>`
						: `<button type="button" class="crm-kpi-valor crm-kpi-morado" data-accion="lista" data-valor="mes">${this.e(this.dinero(pr.mes))}</button>`
				}
				<div class="crm-kpi-pie">${__("Todo el embudo:")} <button type="button" class="crm-boton-texto" data-accion="lista"
					data-valor="fc">${this.e(this.dinero(pr.total))}</button> ${__("ponderado")}</div>
				${aviso}
			</div>
			<div class="crm-card crm-kpi-vigentes">
				<div class="crm-kpi-titulo">${__("Propuestas vigentes")}</div>
				<button type="button" class="crm-kpi-valor" data-accion="lista" data-valor="vig">${this.e(this.dinero(k.vigentes.monto))}</button>
				<div class="crm-kpi-pie">${this.e(__("{0} en propuesta enviada o negociación", [k.vigentes.cantidad]))}</div>
			</div>
			<div class="crm-card crm-kpi-vencidas">
				<div class="crm-kpi-titulo">${__("Propuestas vencidas")}</div>
				<button type="button" class="crm-kpi-valor crm-kpi-rojo" data-accion="lista" data-valor="vencidas">${this.e(
					this.dinero(k.vencidas.monto)
				)}</button>
				<div class="crm-kpi-pie">${this.e(
					__("{0} por renovar o perder · en {1}", [k.vencidas.cantidad, this.titulo_mi_dia()])
				)}</div>
			</div>`;
	}

	html_resumen() {
		const r = this.datos.resumen;
		const celda = (n, tono, clave, i) =>
			`<td><button type="button" class="crm-boton-texto ${n ? tono : "crm-celda-ok"}" data-accion="erp" data-doctype="Opportunity"
				data-nombres="${clave}" data-fila="${i}">${this.e(n)}</button></td>`;
		const filas = r.filas
			.map(
				(x, i) => `
				<tr>
					<td><button type="button" class="crm-nombre-asesor" data-accion="asesor" data-valor="${this.e(x.empleado)}">${this.e(x.nombre)}</button></td>
					<td><strong>${this.e(this.dinero(x.meta.facturado))}</strong> <span class="crm-sub">· ${this.e(x.meta.porcentaje)}%</span></td>
					<td>${this.tag(x.meta.ritmo, x.meta.ritmo.texto)}</td>
					<td>${this.e(x.activas.cantidad)} · ${this.e(this.dinero(x.activas.monto))}</td>
					<td>${this.e(this.dinero(x.pronostico))}</td>
					<td class="crm-rojo-txt">${this.e(x.vencidas.cantidad)} · ${this.e(this.dinero(x.vencidas.monto))}</td>
					${celda(x.sin_actividad.cantidad, "crm-celda-ambar", "sin_actividad", i)}
					${celda(x.escalar.cantidad, "crm-celda-rojo", "escalar", i)}
					${celda(x.incoherentes.cantidad, "crm-celda-ambar", "incoherentes", i)}
				</tr>`
			)
			.join("");
		const t = r.total;
		return `
			<section aria-label="${__("Resumen por asesor")}" class="crm-card">
				<div class="crm-card-titulo">
					<h2>${__("Resumen por asesor")}</h2>
					<span class="crm-sub">${__("Toca un nombre para ver solo su información")}</span>
				</div>
				<p class="crm-nota"><strong>${__("Etapa ≠ status:")}</strong> ${__(
					"oportunidades con etapa Ganada o Perdida pero status abierto. No aparecen en el embudo y hay que corregirlas."
				)}</p>
				<div class="crm-scroll">
					<table class="crm-tabla crm-tabla-resumen">
						<thead><tr>
							<th>${__("Asesor")}</th><th>${__("Facturado vs meta")}</th><th>${__("Estado")}</th><th>${__("Embudo activo")}</th>
							<th>${__("Pronóstico")}</th><th>${__("Vencidas")}</th>
							<th>${this.e(__("Sin actividad +{0} d", [this.datos.dias_verde_max]))}</th><th>${__("Escalar")}</th><th>${__("Etapa ≠ status")}</th>
						</tr></thead>
						<tbody>
							${filas}
							<tr class="crm-fila-total">
								<td>${__("Tienda")}</td>
								<td><strong>${this.e(this.dinero(t.meta.facturado))}</strong> <span class="crm-sub">· ${this.e(t.meta.porcentaje)}%</span></td>
								<td>${this.tag(t.meta.ritmo, t.meta.ritmo.texto)}</td>
								<td>${this.e(t.activas.cantidad)} · ${this.e(this.dinero(t.activas.monto))}</td>
								<td>${this.e(this.dinero(t.pronostico))}</td>
								<td class="crm-rojo-txt">${this.e(t.vencidas.cantidad)} · ${this.e(this.dinero(t.vencidas.monto))}</td>
								<td>${this.e(t.sin_actividad.cantidad)}</td><td>${this.e(t.escalar.cantidad)}</td><td>${this.e(t.incoherentes.cantidad)}</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>`;
	}

	html_incoherentes() {
		const inc = this.datos.incoherentes;
		if (!inc.cantidad || this.datos.resumen) return "";
		return `
			<p class="crm-nota"><strong>${__("Etapa ≠ status:")}</strong>
				<button type="button" class="crm-boton-texto" data-accion="erp" data-doctype="Opportunity" data-nombres="incoherentes">${this.e(
					__("{0} con etapa Ganada o Perdida pero status abierto: no aparecen en el embudo, corrígelas.", [
						crm_tableros.plural(inc.cantidad, __("oportunidad"), __("oportunidades")),
					])
				)}</button></p>`;
	}

	// Ganadas con venta POS cancelada o devuelta: no se modifican, solo se avisan.
	html_revision_pos() {
		const rev = this.datos.revision_pos;
		if (!rev || !rev.cantidad) return "";
		return `
			<p class="crm-nota"><strong>${__("Para revisión:")}</strong>
				<button type="button" class="crm-boton-texto" data-accion="erp" data-doctype="Opportunity" data-nombres="revision_pos">${this.e(
					__("{0} con venta POS cancelada o devuelta después de ganar. No se modificaron; revísalas.", [
						crm_tableros.plural(rev.cantidad, __("oportunidad"), __("oportunidades")),
					])
				)}</button></p>`;
	}

	// Nombres de los registros que forman un número (para abrir la lista de ERPNext).
	nombres_de(clave, fila) {
		const d = this.datos;
		if (fila !== undefined && fila !== null && fila !== "") {
			const r = d.resumen.filas[Number(fila)];
			return { sin_actividad: r.sin_actividad.nombres, escalar: r.escalar.nombres, incoherentes: r.incoherentes.nombres }[clave] || [];
		}
		if (clave.startsWith("columna:")) {
			const col = this.todas_las_columnas().find((c) => c.clave === clave.slice(8));
			return col ? this.tarjetas_visibles(col).map((t) => t.name) : [];
		}
		if (clave.startsWith("hist:")) {
			const [, campo, i] = clave.split(":");
			return this.historico.meses[Number(i)][campo];
		}
		if (clave.startsWith("estado:")) return this.historico.mes_actual.por_estado[clave.slice(7)].nombres;
		if (clave.startsWith("cons:")) {
			const [, i, modelo, campo] = clave.split(":");
			const col = this.consolidado.tarjetas[Number(i)].columnas[modelo];
			return campo === "facturas" ? col.facturas : col[campo].nombres;
		}
		const k = d.kpis;
		return (
			{
				facturas: k.meta.facturas,
				pronostico_mes: k.pronostico.nombres_mes,
				pronostico_total: k.pronostico.nombres_total,
				vigentes: k.vigentes.nombres,
				vencidas: k.vencidas.nombres,
				incoherentes: d.incoherentes.nombres,
				revision_pos: d.revision_pos.nombres,
			}[clave] || []
		);
	}

	// ------------------------------------------------------------------
	// Embudo
	// ------------------------------------------------------------------

	todas_las_columnas() {
		return this.datos.columnas.concat(this.datos.cerradas);
	}

	tarjeta_por_nombre(nombre) {
		for (const c of this.todas_las_columnas()) {
			const t = c.tarjetas.find((x) => x.name === nombre);
			if (t) return t;
		}
		return null;
	}

	// «Solo las que piden acción» aplica a las columnas activas (no a En pausa ni cerradas).
	tarjetas_visibles(col, con_filtro_accion = true) {
		const { filtro_tipo, filtro_modelo, solo_accion } = this.estado;
		const activa = this.datos.columnas.includes(col);
		return col.tarjetas.filter(
			(t) =>
				(!filtro_tipo || t.tipo === filtro_tipo) &&
				(!filtro_modelo || t.modelo === filtro_modelo) &&
				(!con_filtro_accion || !solo_accion || !activa || this.pide_accion(t))
		);
	}

	// Pide acción: días sin moverse en rojo, o próximo paso vencido o sin definir (los mismos
	// umbrales de la especificación; solo cambia cómo se filtra y se ordena).
	pide_accion(t) {
		return t.semaforo.clave === "rojo" || t.proximo.estado !== "ok";
	}

	dias_vencido(t) {
		return t.proximo.estado === "vencido" && t.proximo.fecha ? Math.max(1, frappe.datetime.get_diff(this.datos.hoy, t.proximo.fecha)) : 0;
	}

	// Urgencia: primero el próximo paso vencido (más días vencido antes), luego sin próximo
	// paso, luego los días sin moverse; a igualdad, el monto mayor.
	ordenar_tarjetas(tarjetas) {
		const por_monto = (a, b) => b.monto - a.monto;
		if (this.estado.orden !== "urgencia") return tarjetas.slice().sort(por_monto);
		const nivel = (t) => (t.proximo.estado === "vencido" ? 2 : t.proximo.estado === "vacio" ? 1 : 0);
		return tarjetas
			.slice()
			.sort((a, b) => nivel(b) - nivel(a) || this.dias_vencido(b) - this.dias_vencido(a) || b.dias - a.dias || por_monto(a, b));
	}

	html_embudo() {
		const d = this.datos;
		const total_cerradas = d.cerradas.reduce((s, c) => s + this.tarjetas_visibles(c).length, 0);
		const opc_modelo = [["", this.texto_modelos()]]
			.concat(d.modelos.map((m) => [m, __("Solo {0}", [m])]))
			.map(([v, l]) => `<option value="${this.e(v)}" ${this.estado.filtro_modelo === v ? "selected" : ""}>${this.e(l)}</option>`)
			.join("");
		const opc_tipo = [`<option value="">${__("Todos")}</option>`]
			.concat(d.tipos.map((t) => `<option value="${this.e(t)}" ${this.estado.filtro_tipo === t ? "selected" : ""}>${this.e(t)}</option>`))
			.join("");
		const opc_orden = [
			["monto", __("Por monto")],
			["urgencia", __("Por urgencia")],
		]
			.map(([v, l]) => `<option value="${v}" ${this.estado.orden === v ? "selected" : ""}>${this.e(l)}</option>`)
			.join("");
		const ej = (clave, dias, texto) =>
			`<span class="crm-leyenda-item">${this.tag({ clave, texto: { verde: __("Verde"), amarillo: __("Amarillo"), rojo: __("Rojo") }[clave] }, dias + " d", true)}${this.e(texto)}</span>`;
		return `
			<div class="crm-embudo-cab">
				<h2>${__("Embudo")}</h2>
				<span class="crm-sub">${__("Toca una tarjeta para abrirla")}</span>
				<div class="crm-embudo-filtros">
					<label class="crm-campo-inline-sm">${__("Modelo")}<select class="crm-select" data-cambio="filtro_modelo">${opc_modelo}</select></label>
					<label class="crm-campo-inline-sm">${__("Tipo")}<select class="crm-select" data-cambio="filtro_tipo">${opc_tipo}</select></label>
					<label class="crm-campo-inline-sm">${__("Ordenar")}<select class="crm-select" data-cambio="orden">${opc_orden}</select></label>
					<button type="button" class="crm-boton-sec" data-accion="solo-accion" aria-pressed="${this.estado.solo_accion}">${__(
						"Solo las que piden acción"
					)}</button>
					<button type="button" class="crm-boton-sec" data-accion="ver-requisitos" aria-pressed="${this.estado.ver_requisitos}">${__(
						"Ver requisitos por etapa"
					)}</button>
					<button type="button" class="crm-boton-sec" data-accion="toggle-cerradas" aria-expanded="${this.estado.ver_cerradas}">${this.e(
						(this.estado.ver_cerradas ? __("Ocultar") : __("Ver")) + " " + __("en pausa y cerradas ({0})", [total_cerradas])
					)}</button>
				</div>
			</div>
			<details class="crm-ayuda" ${this.estado.ayuda_abierta ? "open" : ""}>
				<summary>${__("¿Qué significan los colores y «Para entrar»?")}</summary>
				<p class="crm-nota crm-leyenda">
					<strong>${__("Días sin moverse:")}</strong>
					${ej("verde", 3, __("verde, hasta {0}", [d.dias_verde_max]))}
					${ej("amarillo", d.dias_verde_max + 3, __("ámbar, de {0} a {1}", [d.dias_verde_max + 1, d.dias_amarillo_max]))}
					${ej("rojo", d.dias_amarillo_max + 6, __("rojo, más de {0}", [d.dias_amarillo_max]))}
					<span>${__(
						"· Próximo paso en rojo si no hay o si ya pasó · «Piden acción» = días o próximo paso en rojo · «Para entrar» = lo que exige cada etapa (se ven con «Ver requisitos por etapa»)"
					)}</span>
				</p>
			</details>
			<div class="crm-scroll crm-scroll-embudo">
				<div class="crm-columnas">${d.columnas.map((c) => this.html_columna(c)).join("")}</div>
			</div>`;
	}

	html_columna(col) {
		// Total y «N en rojo» cuentan todas las tarjetas (con filtros); el corte solo cambia cuántas se pintan.
		const tarjetas = this.tarjetas_en_orden(col);
		const total = tarjetas.reduce((s, t) => s + t.monto, 0);
		const rojas = this.tarjetas_visibles(col, false).filter((t) => this.pide_accion(t)).length;
		const corte = this.cortar_columna(col, tarjetas);
		// Posición de la etapa activa (1 a 4): franja superior en la rampa de morados (P3).
		const etapa = Math.min(Math.max(this.datos.columnas.indexOf(col), 0), 3) + 1;
		return `
			<div class="crm-columna crm-etapa-${etapa}">
				<div class="crm-columna-cab">
					<div class="crm-columna-tit"><strong>${this.e(col.titulo)}</strong>
						<span class="crm-columna-prob">${col.probabilidad == null ? __("sin prob.") : this.e(col.probabilidad + "%")}</span></div>
					<button type="button" class="crm-columna-total" data-accion="erp" data-doctype="Opportunity" data-nombres="columna:${this.e(col.clave)}">${this.e(
						crm_tableros.plural(tarjetas.length, __("oportunidad"), __("oportunidades"))
					)} · ${this.e(this.dinero(total))}</button>
					${rojas ? `<span class="crm-columna-rojas">${this.tag({ clave: "rojo" }, __("{0} en rojo", [rojas]), true)}</span>` : ""}
					${this.estado.ver_requisitos ? `<div class="crm-columna-req">${this.e(__("Para entrar: {0}", [col.requisitos]))}</div>` : ""}
				</div>
				${
					tarjetas.length
						? corte.visibles.map((t) => this.html_tarjeta(t)).join("") +
						  this.html_ver_mas(col, corte, { es: (t) => this.pide_accion(t), texto: (n) => __("{0} en rojo", [n]) })
						: `<div class="crm-vacia">${__("Sin oportunidades")}</div>`
				}
			</div>`;
	}

	// Orden en que se pintan: las columnas activas según «Ordenar»; En pausa y cerradas, como llegan.
	tarjetas_en_orden(col) {
		const tarjetas = this.tarjetas_visibles(col);
		return this.datos.columnas.includes(col) ? this.ordenar_tarjetas(tarjetas) : tarjetas;
	}

	// Primeras TARJETAS_POR_COLUMNA y el resto tras «Ver más». La tarjeta abierta en el panel
	// (estado.sel) se pinta aunque quede después del corte, para marcarla y devolverle el foco.
	cortar_columna(col, tarjetas) {
		return crm_tableros.cortar_lista(tarjetas, {
			limite: TARJETAS_POR_COLUMNA,
			ampliada: !!this.estado.expandidas[col.clave],
			fijar: (t) => t.name === this.estado.sel,
		});
	}

	// «Ver 25 más · 9 en rojo» o «Ver menos» al pie de una columna larga. Cuenta las urgentes
	// que quedan ocultas para no esconder trabajo pendiente.
	html_ver_mas(col, corte, urgentes) {
		if (!corte.cortable) return "";
		const ampliada = !!this.estado.expandidas[col.clave];
		const n_urgentes = ampliada ? 0 : corte.ocultas.filter(urgentes.es).length;
		const texto = ampliada ? __("Ver menos") : __("Ver {0} más", [corte.ocultas.length]);
		return `
			<button type="button" class="crm-columna-mas" data-accion="ampliar-columna" data-valor="${this.e(col.clave)}" aria-expanded="${ampliada}">
				<span>${this.e(texto)}${
			n_urgentes ? ` <span class="crm-columna-mas-rojas">· ${this.e(urgentes.texto(n_urgentes))}</span>` : ""
		}<span class="crm-sr"> · ${this.e(col.titulo)}</span></span>
			</button>`;
	}

	// Modelo (si no es el principal), asesor (en la vista de tienda) y tipo de oportunidad.
	quien_de(t) {
		const partes = [];
		if (!this.es_modelo_principal(t.modelo)) partes.push(t.modelo);
		if (t.asesor) partes.push(this.primer_nombre(t.asesor));
		if (t.tipo) partes.push(t.tipo);
		return partes.join(" · ");
	}

	html_tarjeta(t) {
		const p = t.proximo;
		// Vencido: cuántos días lleva (lo que decide el asesor) en lugar de la fecha.
		const texto_paso =
			p.estado === "vacio"
				? __("Sin próximo paso")
				: p.estado === "vencido"
				? __("Vencido hace {0} d:", [this.dias_vencido(t)]) + " " + p.texto
				: p.texto + " · " + this.fecha(p.fecha);
		const tarjeta = `
			<button type="button" class="crm-tarjeta" data-accion="abrir" data-name="${this.e(t.name)}" aria-current="${this.estado.sel === t.name}">
				<span class="crm-tarjeta-fila">
					<span class="crm-tarjeta-cliente">${this.e(t.cliente)}</span>
					${this.tag(t.semaforo, t.dias + " d", true)}
				</span>
				<span class="crm-tarjeta-fila">
					<span class="crm-tarjeta-monto">${t.monto > 0 ? this.e(this.dinero(t.monto)) : __("Sin monto")}</span>
					<span class="crm-tarjeta-quien ${this.es_modelo_principal(t.modelo) ? "" : "crm-tarjeta-quien-retail"}"
						title="${this.e(this.quien_de(t))}">${this.e(this.quien_de(t))}</span>
				</span>
				<span class="crm-tarjeta-paso ${p.estado === "ok" ? "" : "crm-tarjeta-paso-mal"}">${this.e(texto_paso)}</span>
			</button>`;
		if (!this.pide_accion(t)) return tarjeta;
		// Acción rápida: abre la pestaña de actividad con el tipo y la fecha ya puestos.
		return `
			<div class="crm-tarjeta-caja">
				${tarjeta}
				<button type="button" class="crm-tarjeta-accion" data-accion="registrar-contacto" data-name="${this.e(t.name)}"
					aria-label="${this.e(__("Registrar contacto con {0}", [t.cliente]))}">+ ${__("Registrar contacto")}</button>
			</div>`;
	}

	html_cerradas() {
		if (!this.estado.ver_cerradas) return "";
		const vacios = { pausa: __("Nada en pausa"), ganada: __("Aún no hay ganadas"), perdida: __("Aún no hay perdidas") };
		const cols = this.datos.cerradas
			.map((col) => {
				const tarjetas = this.tarjetas_en_orden(col);
				const total = tarjetas.reduce((s, t) => s + t.monto, 0);
				const corte = this.cortar_columna(col, tarjetas);
				return `
					<div class="crm-columna crm-columna-${this.e(col.clave)}">
						<div class="crm-columna-cab">
							<strong>${this.e(col.titulo)}</strong>
							<button type="button" class="crm-columna-total" data-accion="erp" data-doctype="Opportunity"
								data-nombres="columna:${this.e(col.clave)}">${this.e(tarjetas.length)} · ${this.e(this.dinero(total))}</button>
						</div>
						${
							tarjetas.length
								? corte.visibles
										.map(
											(t) => `
							<button type="button" class="crm-tarjeta" data-accion="abrir" data-name="${this.e(t.name)}" aria-current="${this.estado.sel === t.name}">
								<span class="crm-tarjeta-cliente crm-bloque">${this.e(t.cliente)}</span>
								<span class="crm-tarjeta-monto crm-bloque crm-mt-3">${t.monto > 0 ? this.e(this.dinero(t.monto)) : __("Sin monto")}</span>
								<span class="crm-tarjeta-extra ${t.revision ? "crm-tarjeta-revision" : ""}">${this.e(t.extra || t.etapa)}</span>
							</button>`
										)
										.join("") +
								  this.html_ver_mas(col, corte, { es: (t) => t.revision, texto: (n) => __("{0} para revisión", [n]) })
								: `<div class="crm-vacia">${vacios[col.clave] || __("Sin oportunidades")}</div>`
						}
					</div>`;
			})
			.join("");
		return `
			<section aria-label="${__("En pausa y cerradas")}" class="crm-card">
				<div class="crm-card-titulo"><h2>${__("En pausa y cerradas del mes")}</h2><span class="crm-sub">${__("No suman al pronóstico")}</span></div>
				<div class="crm-scroll crm-scroll-embudo"><div class="crm-columnas crm-columnas-3">${cols}</div></div>
			</section>`;
	}

	repintar_embudo() {
		this.$body.find(".crm-embudo").html(this.html_embudo());
		this.$body.find(".crm-cerradas-wrap").html(this.html_cerradas());
	}

	marcar_tarjeta() {
		const sel = this.estado.sel || "";
		const selector = `.crm-tarjeta[data-name="${CSS.escape(sel)}"]`;
		// Abierta desde Mi día o una lista y oculta tras «Ver más»: se vuelve a pintar el embudo,
		// que la muestra aunque quede después del corte.
		if (sel && !this.$body.find(selector).length && this.tarjeta_en_vista(sel)) this.repintar_embudo();
		this.$body.find(".crm-tarjeta").attr("aria-current", "false");
		this.$body.find(selector).attr("aria-current", "true");
	}

	// La tarjeta pasa los filtros y su columna está a la vista (sin contar el corte).
	tarjeta_en_vista(nombre) {
		if (!this.datos || !this.$body.find(".crm-embudo").length) return false;
		const cols = this.estado.ver_cerradas ? this.todas_las_columnas() : this.datos.columnas;
		return cols.some((c) => this.tarjetas_visibles(c).some((t) => t.name === nombre));
	}

	// «Ver más» / «Ver menos» de una columna. Al ampliar, el foco pasa a la primera tarjeta
	// que estaba oculta; al plegar, se queda en el botón.
	ampliar_columna(clave) {
		const col = this.todas_las_columnas().find((c) => c.clave === clave);
		if (!col) return;
		const ampliar = !this.estado.expandidas[clave];
		const primera = ampliar ? this.cortar_columna(col, this.tarjetas_en_orden(col)).ocultas[0] : null;
		if (ampliar) this.estado.expandidas[clave] = true;
		else delete this.estado.expandidas[clave];
		this.repintar_embudo();
		this.marcar_tarjeta();
		const $zona = this.$body.find(".crm-embudo, .crm-cerradas-wrap");
		const destino = primera
			? $zona.find(`.crm-tarjeta[data-name="${CSS.escape(primera.name)}"]`)[0]
			: $zona.find(`[data-accion="ampliar-columna"][data-valor="${CSS.escape(clave)}"]`)[0];
		if (destino) destino.focus();
	}

	// ------------------------------------------------------------------
	// Panel lateral: Mi día, lista o detalle de la oportunidad
	// ------------------------------------------------------------------

	titulo_mi_dia() {
		const d = this.datos;
		if (!d.es_jefe) return __("Mi día");
		return d.asesor ? __("Atención · {0}", [this.primer_nombre(this.nombre_alcance())]) : __("Atención de la tienda");
	}

	// Mi día va en su sección de todo el ancho; el detalle de una oportunidad y las
	// listas de cada indicador se abren en el panel deslizante de la derecha.
	pintar_panel() {
		// Mi día es aria-live: solo se vuelve a pintar si cambió.
		this.reemplazar_zona(this.$body.find(".crm-mi-dia"), this.html_mi_dia());
		const $p = this.$body.find(".crm-panel");
		if (!$p.length) return;
		const detalle = !!(this.estado.sel && this.op);
		const abierto = detalle || !!this.estado.lista;
		const estaba = !$p.prop("hidden");
		$p.html(detalle ? this.html_detalle() : abierto ? this.html_lista() : "");
		$p.prop("hidden", !abierto);
		this.$body.find(".crm-panel-fondo").prop("hidden", !abierto);
		if (abierto && !estaba) $p.trigger("focus");
		if (abierto) $p.scrollTop(estaba ? $p.scrollTop() : 0);
		if (estaba && !abierto) this.devolver_foco();
	}

	// Se recuerda solo al abrir el panel (no al navegar dentro de él).
	recordar_origen($t) {
		if (!this.$body.find(".crm-panel").prop("hidden")) return;
		this.origen_foco = {
			el: $t[0],
			accion: $t.attr("data-accion"),
			name: $t.attr("data-name") || "",
			valor: $t.attr("data-valor") || "",
		};
	}

	// Si el elemento se volvió a pintar, se busca su equivalente (la misma tarjeta o botón).
	devolver_foco() {
		const o = this.origen_foco;
		this.origen_foco = null;
		if (!o) return;
		let el = o.el && document.body.contains(o.el) ? o.el : null;
		if (!el) {
			const sel = o.name
				? `.crm-tarjeta[data-name="${CSS.escape(o.name)}"], [data-accion="${CSS.escape(o.accion)}"][data-name="${CSS.escape(o.name)}"]`
				: `[data-accion="${CSS.escape(o.accion)}"][data-valor="${CSS.escape(o.valor)}"]`;
			el = this.$body.find(sel).filter(":visible")[0];
		}
		if (el) el.focus();
	}

	cerrar_panel() {
		Object.assign(this.estado, { sel: null, lista: null });
		this.op = null;
		this.pintar_panel();
		this.marcar_tarjeta();
	}

	html_mi_dia() {
		const d = this.datos;
		const sub = !d.es_jefe
			? __("Lo que necesita atención, en orden de prioridad")
			: d.asesor
			? __("Lo que este asesor tiene pendiente, en orden de prioridad")
			: __("Pendientes de todos los asesores, en orden de prioridad");
		const POR_FILA = this.es_escritorio() ? PENDIENTES_ESCRITORIO : PENDIENTES_OTROS;
		const grupos = d.mi_dia
			.map((g) => {
				const ayuda = (g.ayuda_args || []).reduce(
					(txt, arg, i) => txt.replace(`{${i}}`, i === 0 ? this.dinero(arg) : arg),
					g.ayuda
				);
				const items = g.clave === "vencidas" ? this.html_vencidas(POR_FILA) : g.items.slice(0, POR_FILA).map((it) => this.html_item(it)).join("");
				const mas = g.cantidad > POR_FILA
					? `<button type="button" class="crm-enlace" data-accion="lista" data-valor="${this.e(g.clave)}">${this.e(__("Ver todas ({0})", [g.cantidad]))}</button>`
					: "";
				// Mismo tono que la pastilla: el de g.tono, o verde si el grupo está al día (P3).
				const tono = g.cantidad ? g.tono : "verde";
				return `
					<div class="crm-grupo crm-grupo-${this.e(tono)}">
						<div class="crm-grupo-cab">
							<span class="crm-badge crm-badge-${this.e(tono)}">${this.e(g.cantidad)}</span>
							<strong>${this.e(g.titulo)}</strong>
							<span class="crm-grupo-ayuda">· ${this.e(ayuda)}</span>
						</div>
						${this.html_avance_metas(g)}
						${g.cantidad ? `<div class="crm-grupo-items">${items}</div>${mas}` : `<div class="crm-al-dia">${__("Todo al día.")}</div>`}
					</div>`;
			})
			.join("");
		return `<h2>${this.e(this.titulo_mi_dia())}</h2><p class="crm-panel-sub">${this.e(sub)}</p>${grupos}`;
	}

	es_escritorio() {
		return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(MI_DIA_ESCRITORIO).matches;
	}

	// En «Escalar al jefe»: cuánto lleva y cuánto le falta de cada meta, y cuántas la completan.
	html_avance_metas(g) {
		if (g.clave !== "escalar" || (!g.metas && !g.completan_meta)) return "";
		const orden = (m) => this.datos.modelos.indexOf(m.modelo);
		const metas = (g.metas || [])
			.slice()
			.sort((a, b) => orden(a) - orden(b))
			.map((m) =>
				m.falta > 0
					? __("{0}: lleva {1} de {2} ({3}%) · faltan {4}", [m.modelo, this.dinero(m.facturado), this.dinero(m.meta), m.porcentaje, this.dinero(m.falta)])
					: __("{0}: meta cumplida ({1}%)", [m.modelo, m.porcentaje])
			);
		if (g.completan_meta) {
			metas.push(__("{0} completaría la meta: van primero", [crm_tableros.plural(g.completan_meta, __("oportunidad"), __("oportunidades"))]));
		}
		return metas.length ? `<p class="crm-grupo-metas">${metas.map((m) => this.e(m)).join(" · ")}</p>` : "";
	}

	html_item(it) {
		let valor = it.valor ? this.dinero(it.valor) : crm_tableros.plural(it.dias, __("día"), __("días"));
		if (it.valor && it.tab === "actividad") valor += ` · ${it.dias} d`;
		const meta = it.completa_meta
			? this.tag({ clave: "verde" }, __("Completa la meta de {0}", [it.completa_meta.modelo]), true)
			: "";
		return `
			<div class="crm-item ${it.completa_meta ? "crm-item-meta" : ""}">
				<button type="button" class="crm-item-boton" data-accion="abrir" data-name="${this.e(it.name)}" data-tab="${this.e(it.tab)}">
					<span><strong>${this.e(it.cliente)}</strong><span class="crm-item-sub">${this.e(it.sub)}</span>${meta}</span>
					<span class="crm-item-valor">${this.e(valor)}</span>
				</button>
			</div>`;
	}

	// ``limite``: en Mi día solo las primeras (las de mayor monto); en el panel, todas.
	html_vencidas(limite) {
		const lista = this.datos.vencidas.slice().sort((a, b) => b.monto - a.monto);
		return (limite ? lista.slice(0, limite) : lista)
			.map((v) => {
				const partes = [];
				if (!this.es_modelo_principal(v.modelo)) partes.push(v.modelo);
				if (v.asesor) partes.push(this.primer_nombre(v.asesor));
				partes.push(__("cotizada hace {0}", [crm_tableros.plural(v.dias_cotizada, __("día"), __("días"))]));
				const perdiendo = this.estado.perdiendo === v.name;
				const form = perdiendo
					? `
					<div class="crm-form crm-form-compacta">
						<label>${__("Motivo de pérdida")} *
							<select class="crm-select" data-modelo="motivo_vencida">
								<option value="">${__("Elige un motivo")}</option>
								${this.datos.motivos
									.map((m) => `<option value="${this.e(m)}" ${this.estado.motivo_vencida === m ? "selected" : ""}>${this.e(m)}</option>`)
									.join("")}
							</select>
						</label>
						${this.estado.intento_vencida && !this.estado.motivo_vencida ? `<div role="alert" class="crm-alerta">${__("Elige un motivo para darla por perdida.")}</div>` : ""}
						<div class="crm-acciones-fila">
							<button type="button" class="crm-boton-rojo" data-accion="confirmar-perder-cotizacion" data-name="${this.e(v.name)}">${__("Confirmar pérdida")}</button>
							<button type="button" class="crm-boton-blanco" data-accion="cancelar-perder-cotizacion">${__("Cancelar")}</button>
						</div>
					</div>`
					: "";
				return `
					<div class="crm-item">
						<a class="crm-item-boton" href="/app/quotation/${encodeURIComponent(v.name)}">
							<span><strong>${this.e(v.cliente)}</strong><span class="crm-item-sub">${this.e(partes.join(" · "))} · <span class="crm-mono">${this.e(
					v.name
				)}</span></span></span>
							<span class="crm-item-valor">${this.e(this.dinero(v.monto))}</span>
						</a>
						<div class="crm-acciones-fila">
							<button type="button" class="crm-boton-morado" data-accion="renovar" data-name="${this.e(v.name)}">${__("Renovar")}</button>
							<button type="button" class="crm-boton-blanco" data-accion="perder-cotizacion" data-name="${this.e(v.name)}">${__("Perder")}</button>
						</div>
						${form}
					</div>`;
			})
			.join("");
	}

	// Listas laterales que abre cada indicador.
	definicion_lista(clave) {
		const d = this.datos;
		const k = d.kpis;
		const mostrar = d.mostrar_asesor;
		const fila = (t, valor) => ({
			name: t.name,
			cliente: t.cliente,
			sub: [this.es_modelo_principal(t.modelo) ? "" : t.modelo, mostrar && t.asesor ? this.primer_nombre(t.asesor) : "", t.etapa, t.name]
				.filter(Boolean)
				.join(" · "),
			valor,
			doctype: "Opportunity",
		});
		const de_nombres = (nombres) => nombres.map((n) => this.tarjeta_por_nombre(n)).filter(Boolean);
		if (clave === "won") {
			return {
				titulo: __("Facturado en {0}", [this.mes_en_texto()]),
				sub: __("Facturas atribuidas por Comisiones Asesor de su orden de venta, o creadas por el asesor sin orden, en todas sus empresas"),
				doctype: "Sales Invoice",
				nombres: k.meta.facturas,
				filas: k.meta.filas.map((f) => ({
					name: f.name,
					cliente: f.cliente,
					sub: [
						mostrar ? this.primer_nombre(f.asesor) : "",
						f.name,
						this.fecha(f.fecha),
						f.modelo,
						this.es_otra_empresa(f.empresa) ? f.empresa : "",
						f.propia ? __("sin orden de venta (la creó el asesor)") : f.distribucion !== 100 ? __("{0}% de distribución", [f.distribucion]) : "",
						f.nota_de_credito ? __("nota de crédito") : "",
					]
						.filter(Boolean)
						.join(" · "),
					valor: this.dinero(f.monto),
					doctype: "Sales Invoice",
				})),
			};
		}
		if (clave === "vig") {
			return {
				titulo: __("Propuestas vigentes"),
				sub: __("Etapas 3 y 4 · Σ monto"),
				doctype: "Opportunity",
				nombres: k.vigentes.nombres,
				filas: de_nombres(k.vigentes.nombres).sort((a, b) => b.monto - a.monto).map((t) => fila(t, this.dinero(t.monto))),
			};
		}
		if (clave === "fc" || clave === "mes") {
			const nombres = clave === "fc" ? k.pronostico.nombres_total : k.pronostico.nombres_mes;
			return {
				titulo: clave === "fc" ? __("Pronóstico de todo el embudo") : __("Pronóstico de {0}", [this.mes_en_texto()]),
				sub: clave === "fc" ? __("Activas · monto × probabilidad de la etapa") : __("Solo las que tienen cierre en el mes"),
				doctype: "Opportunity",
				nombres,
				filas: de_nombres(nombres).sort((a, b) => b.ponderado - a.ponderado).map((t) => fila(t, this.dinero(t.ponderado))),
			};
		}
		const g = d.mi_dia.find((x) => x.clave === clave);
		// El KPI «Propuestas vencidas» abre esta misma lista (con Renovar y Perder).
		if (clave === "vencidas") {
			return {
				titulo: g ? g.titulo : __("Propuestas vencidas"),
				sub: g ? g.ayuda : __("Cotizaciones enviadas con la vigencia vencida y sin orden de venta"),
				doctype: "Quotation",
				nombres: k.vencidas.nombres,
				html: this.html_vencidas(),
				filas: [],
			};
		}
		if (!g) return null;
		return {
			titulo: g.titulo,
			sub: (g.ayuda_args || []).reduce((txt, arg, i) => txt.replace(`{${i}}`, i === 0 ? this.dinero(arg) : arg), g.ayuda),
			doctype: "Opportunity",
			nombres: g.nombres,
			filas: g.items.map((it) => ({
				name: it.name,
				cliente: it.cliente,
				sub: it.completa_meta ? it.sub + " · " + __("Completa la meta de {0}", [it.completa_meta.modelo]) : it.sub,
				valor: it.valor ? this.dinero(it.valor) + (it.tab === "actividad" ? ` · ${it.dias} d` : "") : crm_tableros.plural(it.dias, __("día"), __("días")),
				doctype: "Opportunity",
				tab: it.tab,
			})),
		};
	}

	html_lista() {
		const l = this.definicion_lista(this.estado.lista);
		if (!l) return "";
		const filas = l.html
			? l.html
			: l.filas.length
			? l.filas
					.map((r) =>
						r.doctype === "Opportunity"
							? `<button type="button" class="crm-lista-fila" data-accion="abrir" data-name="${this.e(r.name)}" data-tab="${this.e(r.tab || "datos")}">
									<span><strong>${this.e(r.cliente)}</strong><span class="crm-item-sub">${this.e(r.sub)}</span></span>
									<span class="crm-lista-valor">${this.e(r.valor)}</span></button>`
							: `<a class="crm-lista-fila" href="/app/${frappe.router.slug(r.doctype)}/${encodeURIComponent(r.name)}">
									<span><strong>${this.e(r.cliente)}</strong><span class="crm-item-sub">${this.e(r.sub)}</span></span>
									<span class="crm-lista-valor">${this.e(r.valor)}</span></a>`
					)
					.join("")
			: `<p class="crm-sub">${__("Sin registros todavía.")}</p>`;
		this.lista_actual = l;
		return `
			<button type="button" class="crm-enlace" data-accion="cerrar-panel">✕ ${__("Cerrar")}</button>
			<h2 class="crm-mt-6">${this.e(l.titulo)}</h2>
			<p class="crm-panel-sub">${this.e(l.sub)}</p>
			${filas}
			<button type="button" class="crm-enlace" data-accion="erp-lista">${__("Abrir en ERPNext")}</button>`;
	}

	// ------------------------------------------------------------------
	// Detalle de la oportunidad
	// ------------------------------------------------------------------

	html_detalle() {
		const op = this.op;
		const volver = this.estado.lista ? "← " + this.definicion_lista(this.estado.lista).titulo : "✕ " + __("Cerrar");
		const tabs = [
			["datos", __("Datos y etapa")],
			["actividad", __("Opportunity Activity ({0})", [op.historial_total])],
			["entregables", __("Entregables ({0})", [op.entregables.length])],
		]
			.map(
				([k, l]) =>
					`<button type="button" role="tab" class="crm-tab" aria-selected="${this.estado.tab === k}" data-accion="tab" data-valor="${k}">${this.e(l)}</button>`
			)
			.join("");
		const cuerpo =
			this.estado.tab === "actividad" ? this.html_tab_actividad() : this.estado.tab === "entregables" ? this.html_tab_entregables() : this.html_tab_datos();
		return `
			<button type="button" class="crm-enlace" data-accion="cerrar-detalle">${this.e(volver)}</button>
			<div class="crm-zona crm-zona-cab">${this.html_detalle_cab()}</div>
			<button type="button" class="crm-boton-acento" data-accion="tab" data-valor="actividad">${__("Opportunity Activity")}</button>
			<div role="tablist" aria-label="${__("Secciones de la oportunidad")}" class="crm-tabs">${tabs}</div>
			${cuerpo}`;
	}

	// Etapa, cliente, días sin moverse y avisos: se actualiza sola tras guardar un campo.
	html_detalle_cab() {
		const op = this.op;
		const prob = op.etapa.probabilidad == null ? __("sin prob.") : `${op.etapa.probabilidad}%`;
		return `
			<div class="crm-mt-6"><span class="crm-chip-etapa crm-chip-etapa-${this.e(op.etapa.clave)}">${this.e(op.etapa.titulo)} · ${this.e(prob)}</span></div>
			<div class="crm-op-nombre">${this.e(op.cliente)}</div>
			<div class="crm-op-meta">
				<a class="crm-mono" href="/app/opportunity/${encodeURIComponent(op.name)}">${this.e(op.name)}</a>
				${op.tipo_de_oportunidad ? " · " + this.e(op.tipo_de_oportunidad) : ""}
				· ${op.dias === 0 ? __("movida hoy") : this.e(__("{0} sin moverse", [crm_tableros.plural(op.dias, __("día"), __("días"))]))}
			</div>
			<div class="crm-op-meta">${__("Asesor:")} <strong>${this.e(op.asesor)}</strong> · ${__("Modelo:")} <strong>${this.e(op.modelo)}</strong></div>
			${op.incoherente ? `<div class="crm-alerta crm-mt-8">${this.e(__("Etapa {0} con status {1}: corrígela en el formulario.", [op.etapa.titulo, op.status]))}</div>` : ""}
			${
				op.revision_pos
					? `<div class="crm-alerta crm-mt-8">${this.e(
							__("Para revisión: {0}. La oportunidad no se modificó.", [op.revision_pos])
						)}</div>`
					: ""
			}`;
	}

	html_tab_datos() {
		const op = this.op;
		if (op.cerrada) {
			const txt =
				op.status === "Converted"
					? op.factura_pos && !op.ordenes_de_venta.length
						? __("Ganada con la venta POS {0} (sin orden de venta). Status Converted, probabilidad 100%.", [op.factura_pos])
						: __("Ganada con la orden de venta {0}. Status Converted, probabilidad 100%.", [op.ordenes_de_venta.join(", ") || "—"])
					: __("Perdida por «{0}». Status Lost, probabilidad 0%.", [op.lost_reason || "—"]);
			return `<p class="crm-op-resultado">${this.e(txt)}</p>`;
		}
		const pp = op.proximo_paso;
		const sig = op.siguiente;
		const mostrar_cot = sig && sig.clave === "prop";
		const cotizaciones = op.cotizaciones.filter((q) => !["Lost", "Cancelled"].includes(q.status));
		const caja_cot = mostrar_cot
			? `
			<div class="crm-caja-acento">
				<div class="crm-caja-acento-tit">${__("Para pasar a Propuesta enviada")}</div>
				${
					cotizaciones.length
						? cotizaciones
								.map(
									(q) =>
										`<div class="crm-texto-chico"><a class="crm-mono" href="/app/quotation/${encodeURIComponent(q.name)}">${this.e(q.name)}</a> · ${this.e(
											this.dinero(q.monto)
										)} · ${this.e(__("vigente hasta {0}", [this.fecha(q.valid_till)]))}</div>`
								)
								.join("")
						: `<div class="crm-texto-chico">${__("Aún no hay una cotización enviada (submit) ligada a esta oportunidad.")}</div>
							<button type="button" class="crm-boton-blanco" data-accion="crear-cotizacion">${__("Crear cotización desde la oportunidad")}</button>`
				}
				<div class="crm-pista">${__("El monto de la cotización reemplaza el monto estimado de la oportunidad.")}</div>
			</div>`
			: "";
		return `
			<div class="crm-form">
				${op.etapa.clave === "pausa" ? `<div class="crm-aviso-gris">${this.e(__("En pausa hasta el {0}. No cuenta en el pronóstico.", [this.fecha(op.fecha_retomar)]))}</div>` : ""}
				<label>${this.e(__("Presupuesto declarado por el cliente ({0})", [op.moneda || this.datos.moneda]))}
					<input type="number" min="0" step="0.01" class="crm-input" data-campo="presupuesto_declarado_por_el_cliente"
						value="${this.e(op.presupuesto_declarado_por_el_cliente || "")}">${this.html_estado_campo("presupuesto_declarado_por_el_cliente")}</label>
				${
					op.moneda && op.moneda !== this.datos.moneda
						? `<div class="crm-pista">${this.e(
								__("El tablero lo cuenta como {0} (tasa {1} de la oportunidad).", [this.dinero(op.monto), op.tasa])
						  )}</div>`
						: ""
				}
				<label>${__("Fecha estimada de aprobación")}
					<input type="date" class="crm-input" data-campo="fecha_estimada_aprobacion" value="${this.e(op.fecha_estimada_aprobacion || "")}">${this.html_estado_campo(
						"fecha_estimada_aprobacion"
					)}</label>
				<div class="crm-form-2">
					<label>${__("Próximo paso")}
						<input type="text" class="crm-input" data-campo="custom_proximo_paso" value="${this.e(pp.texto || "")}" placeholder="${__(
							"Ej.: enviar render"
						)}">${this.html_estado_campo("custom_proximo_paso")}</label>
					<label>${__("Fecha")}
						<input type="date" class="crm-input" data-campo="custom_fecha_proximo_paso" value="${this.e(pp.fecha || "")}">${this.html_estado_campo(
							"custom_fecha_proximo_paso"
						)}</label>
				</div>
				${pp.de_actividad && pp.fecha ? `<div class="crm-pista">${__("Tomado de la última Opportunity Activity.")}</div>` : ""}
				${caja_cot}
				<div class="crm-pista">${__("Los datos se guardan al cambiar cada campo.")}</div>
				<div class="crm-zona crm-zona-primaria">${this.html_primaria()}</div>
				${this.html_ganar_pos()}
				<div class="crm-zona crm-zona-otras">${this.html_otras_acciones()}</div>
			</div>`;
	}

	// Avance a la siguiente etapa (o Ganada): se actualiza sola tras guardar un campo.
	html_primaria() {
		const op = this.op;
		const sig = op.siguiente;
		let primaria = "";
		if (sig) {
			const es_ganada = sig.clave === "ganada";
			const label = es_ganada
				? __("Ganada · crear orden de venta")
				: op.etapa.clave === "pausa"
				? __("Retomar en {0}", [sig.titulo])
				: __("Avanzar a {0}", [sig.titulo]);
			const pista = es_ganada
				? __("La oportunidad queda Converted con probabilidad 100%.")
				: op.etapa.probabilidad != null && sig.probabilidad != null
				? __("La probabilidad pasa de {0}% a {1}%.", [op.etapa.probabilidad, sig.probabilidad])
				: "";
			primaria = `
				${this.estado.intento === "prim" && sig.faltantes.length ? `<div role="alert" class="crm-alerta">${this.e(__("Para avanzar falta: {0}", [sig.faltantes.join(", ")]))}</div>` : ""}
				<button type="button" class="${es_ganada ? "crm-boton-verde" : "crm-boton-morado"} crm-boton-grande" data-accion="primaria">${this.e(label)}</button>
				${es_ganada ? "" : this.html_requisitos(sig)}
				${es_ganada && this.estado.ganar ? this.html_ganar() : ""}
				<div class="crm-pista-centro">${this.e(pista)}</div>`;
		}
		return primaria;
	}

	// Lo que pide la siguiente etapa, con ✓ / ✗, antes de tocar «Avanzar a…» (el botón sigue
	// activo). Tocar un ✗ lleva al campo que lo completa, si está en el panel.
	html_requisitos(sig) {
		const requisitos = sig.requisitos || [];
		if (!requisitos.length) return "";
		const items = requisitos
			.map((r) => {
				const marca = r.cumple
					? `<span aria-hidden="true">✓</span><span class="crm-sr">${__("Listo:")}</span>`
					: `<span aria-hidden="true">✗</span><span class="crm-sr">${__("Falta:")}</span>`;
				const texto = `${marca} ${this.e(r.texto)}`;
				const destino = r.cumple ? null : this.destino_requisito(r.clave);
				return `<li class="${r.cumple ? "crm-req-ok" : "crm-req-falta"}">${
					destino ? `<button type="button" class="crm-req-ir" data-accion="ir-requisito" data-valor="${this.e(r.clave)}">${texto}</button>` : texto
				}</li>`;
			})
			.join("");
		return `
			<div class="crm-requisitos">
				<div class="crm-requisitos-tit">${this.e(__("Para avanzar a {0}:", [sig.titulo]))}</div>
				<ul>${items}</ul>
			</div>`;
	}

	// Selector del control del panel que completa un requisito (null si no está en el panel).
	destino_requisito(clave) {
		const pp = this.op.proximo_paso;
		const destinos = {
			monto: '[data-campo="presupuesto_declarado_por_el_cliente"]',
			fecha_cierre: '[data-campo="fecha_estimada_aprobacion"]',
			proximo_paso: pp.texto ? '[data-campo="custom_fecha_proximo_paso"]' : '[data-campo="custom_proximo_paso"]',
			proximo_paso_vigente: pp.texto ? '[data-campo="custom_fecha_proximo_paso"]' : '[data-campo="custom_proximo_paso"]',
		};
		if (clave === "cotizacion_enviada") {
			// El botón «Crear cotización» solo aparece si aún no hay cotizaciones abiertas.
			const abiertas = this.op.cotizaciones.filter((q) => !["Lost", "Cancelled"].includes(q.status));
			return abiertas.length ? null : '[data-accion="crear-cotizacion"]';
		}
		return destinos[clave] || null;
	}

	ir_a_requisito(clave) {
		const selector = this.destino_requisito(clave);
		const el = selector && this.$body.find(".crm-panel").find(selector)[0];
		if (!el) return;
		el.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
		el.focus({ preventScroll: true });
	}

	// «Guardando…» / «Guardado ✓» / error, junto a cada campo que se guarda solo.
	html_estado_campo(campo) {
		return `<span class="crm-guardado" id="crm-estado-${this.e(campo)}" data-estado-campo="${this.e(campo)}"></span>`;
	}

	// Ventas POS que se pueden elegir: las ya ligadas a otra oportunidad se listan deshabilitadas.
	facturas_pos_elegibles() {
		return this.op.facturas_pos.filter((f) => !f.ligada_a);
	}

	// Solo en las etapas que aceptan venta POS (1, 2 y En pausa; lo decide el servidor):
	// el cliente compró en caja. En 3 y 4 se gana con orden de venta.
	html_ganar_pos() {
		const op = this.op;
		if (!op.acepta_venta_pos || (op.siguiente && op.siguiente.clave === "ganada")) return "";
		if (this.estado.ganar) return this.html_ganar();
		return `
			<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="ganar-pos">${this.e(
				__("¿Compró en caja? Ganada con venta POS ({0})", [this.facturas_pos_elegibles().length])
			)}</button>`;
	}

	html_facturas_pos(g) {
		const facturas = this.op.facturas_pos;
		if (!facturas.length) {
			return `<div class="crm-aviso-gris">${__("No hay ventas POS de los últimos 6 meses del asesor ni del cliente sin orden de venta.")}</div>`;
		}
		return `
			<div>
				<div class="crm-pista crm-mb-6">${__("Ventas POS (sin orden de venta) del asesor o del cliente, últimos 6 meses. Primero las del mismo cliente.")}</div>
				${facturas
					.map((f) => {
						const detalle = [this.fecha(f.fecha), this.dinero(f.monto) + " " + __("sin IVA"), f.producto + (f.lineas > 1 ? " " + __("y {0} más", [f.lineas - 1]) : "")];
						if (this.es_otra_empresa(f.empresa)) detalle.push(f.empresa);
						const nota = f.ligada_a
							? __("Ya vinculada a {0}", [f.ligada_a])
							: [f.mismo_cliente ? __("Mismo cliente") : __("Otro cliente: {0}", [f.cliente]), f.creada_por ? __("creada por {0}", [f.creada_por]) : ""]
									.filter(Boolean)
									.join(" · ");
						return `
						<button type="button" class="crm-orden" data-accion="elegir-pos" data-valor="${this.e(f.name)}" aria-pressed="${g.factura === f.name}"
							${f.ligada_a ? "disabled" : ""}>
							<span><strong class="crm-bloque">${this.e(f.cliente)} · <span class="crm-mono">${this.e(f.name)}</span></strong>${this.e(detalle.join(" · "))}</span>
							<span class="crm-orden-nota">${this.e(nota)}</span>
						</button>`;
					})
					.join("")}
			</div>`;
	}

	html_ganar() {
		const op = this.op;
		const g = this.estado.ganar;
		const ordenes = op.ordenes_del_cliente;
		// Desde 1, 2 o En pausa solo se puede ganar con una venta POS; desde 4 · Negociación
		// solo con orden de venta (nueva o existente), sin opción POS.
		const solo_pos = !(op.siguiente && op.siguiente.clave === "ganada");
		let cuerpo;
		if (g.modo === "pos") {
			cuerpo = this.html_facturas_pos(g);
		} else if (g.modo === "nueva") {
			cuerpo = op.cotizacion_para_orden
				? `
				<div class="crm-pila-8 crm-texto-chico">
					<div>${__("Cliente:")} <strong>${this.e(op.cliente)}</strong></div>
					<div>${__("Desde la cotización vigente")} <span class="crm-mono">${this.e(op.cotizacion_para_orden)}</span> · ${__("monto")} <strong>${this.e(
						this.dinero(op.monto_cotizacion_para_orden)
					)}</strong></div>
					<label class="crm-pila-4">${__("Fecha de entrega")} *
						<input type="date" class="crm-input" data-modelo="ganar.fecha" min="${this.e(this.datos.hoy)}" value="${this.e(g.fecha || "")}"></label>
				</div>`
				: `<div class="crm-aviso-gris">${__("No hay una cotización enviada y vigente para crear la orden de venta. Renueva la cotización o vincula una orden existente.")}</div>`;
		} else {
			cuerpo = `
				<div>
					<div class="crm-pista crm-mb-6">${__("Órdenes de venta de este cliente de los últimos 6 meses")}</div>
					${
						ordenes.length
							? ordenes
									.map(
										(o) => `
						<button type="button" class="crm-orden" data-accion="elegir-orden" data-valor="${this.e(o.name)}" aria-pressed="${g.orden === o.name}"
							${o.ligada_a ? "disabled" : ""}>
							<span><strong class="crm-mono crm-bloque">${this.e(o.name)}</strong>${this.e(this.fecha(o.fecha))} · ${this.e(this.dinero(o.monto))} · ${this.e(o.status)}</span>
							<span class="crm-orden-nota">${this.e(o.ligada_a ? __("Ya ligada a {0}", [o.ligada_a]) : __("Sin oportunidad ligada"))}</span>
						</button>`
									)
									.join("")
							: `<div class="crm-aviso-gris">${__("Este cliente no tiene órdenes de venta recientes. Crea una nueva.")}</div>`
					}
				</div>`;
		}
		const falta =
			g.modo === "nueva"
				? op.cotizacion_para_orden && !g.fecha
					? [__("fecha de entrega")]
					: []
				: g.modo === "pos"
				? g.factura
					? []
					: [__("la venta POS a vincular")]
				: g.orden
				? []
				: [__("la orden de venta a vincular")];
		const modos = solo_pos
			? ""
			: `
				<div class="crm-ganar-modos">
					<button type="button" class="crm-ganar-modo" aria-pressed="${g.modo === "nueva"}" data-accion="modo-ganar" data-valor="nueva">${__("Crear nueva Sales Order")}</button>
					<button type="button" class="crm-ganar-modo" aria-pressed="${g.modo === "vincular"}" data-accion="modo-ganar" data-valor="vincular">${this.e(
						__("Vincular una existente ({0})", [ordenes.length])
					)}</button>
					${
						op.acepta_venta_pos
							? `<button type="button" class="crm-ganar-modo" aria-pressed="${g.modo === "pos"}" data-accion="modo-ganar" data-valor="pos">${this.e(
									__("Venta POS ({0})", [this.facturas_pos_elegibles().length])
							  )}</button>`
							: ""
					}
				</div>`;
		const ayuda = solo_pos
			? __("El cliente compró en caja (POS) sin orden de venta: elige la factura POS para ligarla y cerrar la oportunidad como ganada.")
			: op.acepta_venta_pos
			? __("Toda oportunidad ganada debe quedar ligada a una Sales Order o a una venta POS. Elige una opción.")
			: __("Toda oportunidad ganada debe quedar ligada a una Sales Order. Elige una opción.");
		const boton = g.modo === "nueva" ? __("Crear Sales Order") : g.modo === "pos" ? __("Vincular venta POS y marcar ganada") : __("Vincular y marcar ganada");
		return `
			<div role="group" aria-label="${__("Cerrar como ganada")}" class="crm-ganar">
				<div>
					<div class="crm-ganar-tit">${__("Cerrar como ganada")}</div>
					<div class="crm-pista">${this.e(ayuda)}</div>
				</div>
				${modos}
				${cuerpo}
				${g.intento && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
				<div class="crm-acciones-fila">
					<button type="button" class="crm-boton-verde crm-boton-mediano crm-flex-1" data-accion="confirmar-ganar"
						${g.modo === "nueva" && !op.cotizacion_para_orden ? "disabled" : ""}>${this.e(boton)}</button>
					<button type="button" class="crm-boton-blanco crm-boton-mediano" data-accion="cancelar-ganar">${__("Cancelar")}</button>
				</div>
				${g.modo === "nueva" ? `<div class="crm-pista">${__("La orden se abre en el formulario para que completes comisiones y entrega; al guardarla y enviarla, la oportunidad pasa sola a Ganada.")}</div>` : ""}
			</div>`;
	}

	opciones_secundarias() {
		const op = this.op;
		const lista = [];
		if (op.anterior) lista.push({ k: "regresar", d: op.anterior, label: __("Regresar a {0}", [op.anterior.titulo.replace(/^\d+ · /, "")]) });
		if (op.puede_pausar) lista.push({ k: "pausa", label: __("Poner en pausa") });
		lista.push({ k: "perder", label: __("Dar por perdida") });
		return lista;
	}

	// Lo que falta para confirmar una de "Otras acciones" (datos del formulario y bloqueos del workflow).
	faltantes_secundaria(sel) {
		const v = this.estado.sec_vals;
		const bloqueos = this.op.bloqueos;
		if (sel.k === "regresar") return sel.d.faltantes;
		if (sel.k === "pausa") return (v.retomar ? [] : [__("fecha para retomar")]).concat(bloqueos.pausa ? [bloqueos.pausa] : []);
		return (v.motivo ? [] : [__("motivo de pérdida")]).concat(bloqueos.perdida ? [bloqueos.perdida] : []);
	}

	html_otras_acciones() {
		const op = this.op;
		const opciones = this.opciones_secundarias();
		const sel = opciones.find((o) => o.k === this.estado.sec);
		const v = this.estado.sec_vals;
		let campos = "";
		const falta = sel ? this.faltantes_secundaria(sel) : [];
		if (sel) {
			if (sel.k === "regresar") {
				if (sel.d.clave === "cal") {
					campos += `<label>${__("Origen")} *<select class="crm-select" data-campo="source"><option value="">${__("Elige el origen")}</option>${op.opciones.origenes
						.map((o) => `<option value="${this.e(o)}" ${o === op.source ? "selected" : ""}>${this.e(o)}</option>`)
						.join("")}</select></label>`;
				}
			} else if (sel.k === "pausa") {
				campos += `<label>${__("Fecha para retomar")} *<input type="date" class="crm-input" data-modelo="sec_vals.retomar" min="${this.e(
					this.datos.hoy
				)}" value="${this.e(v.retomar)}"></label>`;
			} else {
				campos += `<label>${__("Motivo de pérdida")} *<select class="crm-select" data-modelo="sec_vals.motivo"><option value="">${__("Elige un motivo")}</option>${op.opciones.motivos
					.map((m) => `<option value="${this.e(m)}" ${m === v.motivo ? "selected" : ""}>${this.e(m)}</option>`)
					.join("")}</select></label>
					<label>${__("Detalle (opcional)")}<input type="text" class="crm-input" data-modelo="sec_vals.detalle" value="${this.e(v.detalle)}"></label>`;
			}
		}
		const confirmar = !sel
			? ""
			: `
				<div class="crm-pila-8 crm-mt-10">
					${campos}
					${this.estado.intento === "sec" && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
					<button type="button" class="crm-boton-confirmar ${sel.k === "perder" ? "crm-boton-confirmar-perder" : ""}" data-accion="confirmar-sec">${
						sel.k === "perder" ? __("Confirmar pérdida") : sel.k === "pausa" ? __("Confirmar pausa") : __("Confirmar regreso")
					}</button>
				</div>`;
		return `
			<div class="crm-otras">
				<div class="crm-otras-tit">${__("Otras acciones")}</div>
				<div class="crm-otras-botones">${opciones
					.map(
						(o) =>
							`<button type="button" class="crm-otra ${o.k === "perder" ? "crm-otra-perder" : ""}" aria-expanded="${this.estado.sec === o.k}"
								data-accion="sec" data-valor="${o.k}">${this.e(o.label)}</button>`
					)
					.join("")}</div>
				${confirmar}
			</div>`;
	}

	html_tab_actividad() {
		const op = this.op;
		const af = this.estado.af;
		const falta = [];
		if (!af.tipo) falta.push(__("tipo"));
		if (!af.com.trim()) falta.push(__("comentario"));
		if (!(af.prox || this.prox_por_defecto())) falta.push(__("próximo contacto"));
		const form = op.cerrada
			? ""
			: `
			<div class="crm-form">
				<label>${__("Tipo de actividad")} *<select class="crm-select" data-modelo="af.tipo"><option value="">${__("Elige el tipo")}</option>${op.opciones.tipos_actividad
					.map((t) => `<option value="${this.e(t)}" ${t === af.tipo ? "selected" : ""}>${this.e(t)}</option>`)
					.join("")}</select></label>
				<label>${__("Comentario")} *<textarea class="crm-textarea" rows="3" data-modelo="af.com" placeholder="${__("Qué se habló y qué quedó pendiente")}">${this.e(af.com)}</textarea></label>
				<label>${__("Próximo contacto")} *<input type="date" class="crm-input" data-modelo="af.prox" min="${this.e(this.datos.hoy)}"
					value="${this.e(af.prox || this.prox_por_defecto())}"></label>
				${this.estado.intento === "act" && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
				${this.estado.act_ok ? `<div role="status" class="crm-ok">${__("Actividad registrada. Los días sin moverse volvieron a 0.")}</div>` : ""}
				<button type="button" class="crm-boton-morado crm-boton-grande crm-peso-600" data-accion="guardar-actividad">${__("Guardar Opportunity Activity")}</button>
				<div class="crm-pista">${__("El próximo contacto pasa a ser el próximo paso de la oportunidad.")}</div>
			</div>`;
		const hist = op.historial.length
			? op.historial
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
		const mostradas = op.historial_pagina * op.historial_por_pagina + op.historial.length;
		const paginas =
			op.historial_total > op.historial_por_pagina
				? `<div class="crm-paginas">${this.e(__("Mostrando {0} de {1}", [mostradas, op.historial_total]))}
					${op.historial_pagina > 0 ? `<button type="button" class="crm-enlace" data-accion="historial" data-valor="${op.historial_pagina - 1}">${__("Más recientes")}</button>` : ""}
					${mostradas < op.historial_total ? `<button type="button" class="crm-enlace" data-accion="historial" data-valor="${op.historial_pagina + 1}">${__("Anteriores")}</button>` : ""}</div>`
				: "";
		return `${form}<h3 class="crm-hist-tit">${__("Historial")}</h3>${hist}${paginas}`;
	}

	prox_por_defecto() {
		return frappe.datetime.add_days(this.datos.hoy, 3);
	}

	html_tab_entregables() {
		const op = this.op;
		const df = this.estado.df;
		const falta = [];
		if (!df.tipo) falta.push(__("tipo"));
		if (!df.fecha) falta.push(__("fecha solicitada"));
		if (!df.desc.trim()) falta.push(__("descripción"));
		const tipos = op.opciones.tipos_entregable;
		const form = !tipos.length
			? `<p class="crm-sub crm-mt-14">${__("No hay tipos de entregable configurados (Tipo Entregable).")}</p>`
			: `
			<div class="crm-form">
				<label>${__("Tipo de entregable")} *<select class="crm-select" data-modelo="df.tipo"><option value="">${__("Elige el tipo")}</option>${tipos
					.map((t) => `<option value="${this.e(t)}" ${t === df.tipo ? "selected" : ""}>${this.e(t)}</option>`)
					.join("")}</select></label>
				<label>${__("Fecha solicitada")} *<input type="date" class="crm-input" data-modelo="df.fecha" min="${this.e(this.datos.hoy)}" value="${this.e(df.fecha)}"></label>
				<label>${__("Descripción")} *<textarea class="crm-textarea" rows="3" data-modelo="df.desc" placeholder="${__("Qué necesita el cliente")}">${this.e(df.desc)}</textarea></label>
				${this.estado.intento === "doc" && falta.length ? `<div role="alert" class="crm-alerta">${this.e(__("Falta: {0}", [falta.join(", ")]))}</div>` : ""}
				<button type="button" class="crm-boton-blanco crm-boton-grande crm-boton-delineado"
					data-accion="solicitar-entregable">${__("Solicitar entregable")}</button>
			</div>`;
		const lista = op.entregables.length
			? op.entregables
					.map(
						(d) => `
				<div class="crm-hist">
					<div class="crm-hist-cab"><a href="/app/documento-entregable/${encodeURIComponent(d.name)}"><strong>${this.e(d.tipo)}</strong></a>
						${this.tag({ clave: d.clave === "gris" ? "gris" : d.clave, texto: d.estado }, d.estado, true)}</div>
					<div class="crm-hist-txt">${this.e(d.descripcion)}</div>
				</div>`
					)
					.join("")
			: `<p class="crm-sub">${__("Aún no hay entregables solicitados.")}</p>`;
		return `${form}<h3 class="crm-hist-tit">${__("Entregables de esta oportunidad")}</h3>${lista}`;
	}

	// ------------------------------------------------------------------
	// Oportunidades por estado e histórico
	// ------------------------------------------------------------------

	html_historico() {
		const h = this.historico;
		if (!h || h.mensaje) return `<section class="crm-historico"></section>`;
		const actual = h.mes_actual;
		const quien = this.es_alcance_individual() ? this.nombre_alcance() : __("Toda la tienda");
		const segmentos = h.estados.map((s) => {
			const n = actual.por_estado[s.clave].cantidad;
			return { ...s, n, pct: actual.total ? Math.round((n / actual.total) * 100) : 0 };
		});
		const corte = this.fecha(h.dia_de_corte);
		const barra = segmentos
			.map((s) => `<div class="crm-c-${this.e(s.clave)}" style="width:${s.pct}%" title="${this.e(s.titulo + ": " + s.n)}"></div>`)
			.join("");
		const lista = segmentos
			.map(
				(s) => `
				<button type="button" class="crm-estado-fila" data-accion="erp" data-doctype="Opportunity" data-nombres="estado:${this.e(s.clave)}">
					<span class="crm-punto crm-c-${this.e(s.clave)}" aria-hidden="true"></span>
					<span>${this.e(s.titulo)}</span>
					<strong class="crm-num">${this.e(s.n)}</strong>
					<span class="crm-estado-pct">${this.e(s.pct)}%</span>
				</button>`
			)
			.join("");
		const leyenda = `<div class="crm-grafica-leyenda">${h.estados
			.map((s) => `<span><span class="crm-punto crm-c-${this.e(s.clave)}" aria-hidden="true"></span>${this.e(s.titulo)}</span>`)
			.join("")}</div>`;
		const grafica = (titulo, sub, valores, segs, campo_nombres, doctype, formato, con_leyenda) => {
			const max = Math.max(1, ...valores);
			const cols = h.meses
				.map((m, i) => {
					const alto = (valores[i] / max) * 120;
					return `
						<button type="button" class="crm-barra-col" data-accion="erp" data-doctype="${doctype}" data-nombres="hist:${campo_nombres}:${i}"
							title="${this.e(m.etiqueta + ": " + formato(valores[i]))}" aria-label="${this.e(m.etiqueta + ": " + formato(valores[i]))}">
							<span class="crm-barra-val">${this.e(formato(valores[i]))}</span>
							${segs(m, i, alto)}
						</button>`;
				})
				.join("");
			return `
				<div class="crm-grafica">
					<div class="crm-grafica-tit">${this.e(titulo)}</div>
					<div class="crm-grafica-sub">${this.e(sub)}</div>
					${con_leyenda ? leyenda : ""}
					<div class="crm-barras">${cols}</div>
					<div class="crm-meses">${h.meses.map((m) => `<div>${this.e(m.etiqueta)}</div>`).join("")}</div>
				</div>`;
		};
		const totales = h.meses.map((m) => Object.values(m.oportunidades).reduce((a, b) => a + b, 0));
		const apiladas = (m, i, alto) =>
			h.estados
				.slice()
				.reverse()
				.map((s) => {
					const v = m.oportunidades[s.clave];
					return `<span class="crm-barra-seg crm-c-${this.e(s.clave)}" style="height:${totales[i] ? Math.max(v ? 2 : 0, (v / totales[i]) * alto) : 0}px"></span>`;
				})
				.join("");
		const simple = (clase) => (m, i, alto) => `<span class="crm-barra-seg ${clase}" style="height:${Math.max(alto > 0 ? 2 : 0, alto)}px"></span>`;
		return `
			<section aria-label="${__("Oportunidades por estado e histórico")}" class="crm-historico crm-card">
				<div class="crm-historico-fila">
					<div class="crm-estados">
						<h2>${this.e(__("Oportunidades por estado · {0}", [this.texto_modelos()]))}</h2>
						<p class="crm-historico-sub">${this.e(
							__("{0} · creadas en {1} (al {2}) · {3}", [quien, this.mes_en_texto(), corte, crm_tableros.plural(actual.total, __("oportunidad"), __("oportunidades"))])
						)}</p>
						<p class="crm-nota">${__("Tasa de cierre de los últimos {0} meses:", [h.meses.length])} <strong>${
			h.tasa_cierre == null ? "—" : this.e(h.tasa_cierre + "%")
		}</strong> ${__("(ganadas ÷ ganadas + perdidas)")}</p>
						<div class="crm-barra-estados" role="img" aria-label="${this.e(segmentos.map((s) => s.titulo + " " + s.n).join(", "))}">${barra}</div>
						<div class="crm-estados-lista">${lista}</div>
					</div>
					<div class="crm-graficas-col">
						<h2>${this.e(__("Histórico · últimos {0} meses · {1}", [h.meses.length, this.texto_modelos()]))}</h2>
						<p class="crm-historico-sub">${this.e(__("Calculado para {0} · el mes en curso va al {1} · toca una barra para ver sus registros", [quien, corte]))}</p>
						<div class="crm-graficas">
							${grafica(__("Oportunidades creadas"), __("por mes, según su estado actual"), totales, apiladas, "nombres_oportunidades", "Opportunity", String, true)}
							${grafica(
								__("Monto cotizado"),
								__("cotizaciones enviadas por mes, sin IVA"),
								h.meses.map((m) => m.cotizado),
								simple("crm-c-cotizada"),
								"nombres_cotizado",
								"Quotation",
								(n) => this.compacto(n),
								false
							)}
							${grafica(
								__("Venta facturada"),
								__("Sales Person de {0}", [this.datos.modelos.join(" + ")]),
								h.meses.map((m) => m.facturado),
								simple("crm-c-ganada"),
								"nombres_facturado",
								"Sales Invoice",
								(n) => this.compacto(n),
								false
							)}
						</div>
					</div>
				</div>
			</section>`;
	}

	// ------------------------------------------------------------------
	// Consolidado por asesor
	// ------------------------------------------------------------------

	pintar_consolidado() {
		this.$body.find(".crm-consolidado").html(this.html_consolidado());
	}

	claves_cons() {
		const c = this.consolidado;
		return this.estado.modo_cons ? [this.estado.modo_cons] : c.modelos.concat([c.total]);
	}

	html_consolidado() {
		const c = this.consolidado;
		if (!c || c.mensaje) return "";
		const modos = [["", this.texto_modelos()]].concat(c.modelos.map((m) => [m, __("Solo {0}", [m])]));
		const nota = c.vista_tienda
			? `<strong>${__("Toda la tienda")}</strong> ${__(
					"suma a todos los asesores: toca un monto subrayado para ver sus documentos (cada uno dice de qué asesor es). Debajo, el resumen de cada asesor; «Ver como lo ve…» abre su consolidado tal como lo ve el asesor. Montos sin IVA."
			  )}`
			: `<strong>${__("Toca un monto subrayado")}</strong> ${__(
					"para ver sus documentos vinculados. Facturado = facturas del mes atribuidas por la tabla Comisiones Asesor de su orden de venta (o creadas por el asesor sin orden), no por el Sales Team. Montos sin IVA."
			  )}`;
		return `
			<div class="crm-cons-cab">
				<div>
					<h2>${__("Consolidado por asesor")}</h2>
					<p class="crm-sub crm-sub-pegado">${this.e(
						__("{0} · separado por el Sales Person de cada modelo de cada asesor", [this.subtitulo_mes()])
					)}</p>
				</div>
				<div role="group" aria-label="${__("Separar por modelo de venta")}" class="crm-cons-modos">${modos
					.map(
						([v, l]) =>
							`<button type="button" class="crm-pildora crm-pildora-oscura crm-pildora-sm" aria-pressed="${this.estado.modo_cons === v}"
								data-accion="modo-cons" data-valor="${this.e(v)}">${this.e(l)}</button>`
					)
					.join("")}</div>
			</div>
			<p class="crm-nota">${nota}</p>
			${c.vista_tienda ? this.html_cons_tienda() : `<div class="crm-cons-tarjetas">${c.tarjetas.map((t, i) => this.html_tarjeta_cons(t, i)).join("")}</div>
			${this.estado.det ? this.html_documentos() : ""}`}`;
	}

	// Vista de tienda: la tarjeta completa de la tienda (con sus documentos) y debajo el resumen de cada asesor.
	html_cons_tienda() {
		const [tienda, ...asesores] = this.consolidado.tarjetas;
		return `
			<div class="crm-cons-tarjetas crm-cons-tarjetas-una">${this.html_tarjeta_cons(tienda, 0)}</div>
			${this.estado.det ? this.html_documentos() : ""}
			<h3 class="crm-cons-subtit">${__("Resumen por asesor")}</h3>
			<div class="crm-cons-tarjetas">${asesores.map((t, i) => this.html_tarjeta_cons(t, i + 1)).join("")}</div>`;
	}

	subtitulo_mes() {
		const corte = this.texto_corte();
		return this.datos.etiqueta_mes + (corte ? " " + corte : "");
	}

	clase_modelo(k) {
		const c = this.consolidado;
		if (k === c.total) return "crm-th-total";
		return this.es_modelo_principal(k) ? "crm-th-proyectos" : "crm-th-retail";
	}

	html_tarjeta_cons(t, i) {
		const c = this.consolidado;
		const claves = this.claves_cons();
		const detalle = t.detalle;
		const celda = (k, campo, v, sub, doctype) => {
			const td = k === c.total ? "crm-td-total" : "";
			const contenido = `<strong>${this.e(v)}</strong><span>${this.e(sub || "")}</span>`;
			if (!campo) return `<td class="${td}"><div class="crm-celda-plana">${contenido}</div></td>`;
			if (detalle && ["facturas", "otras", "ordenes", "cotizado", "vigentes"].includes(campo)) {
				const on = this.estado.det && this.estado.det.tarjeta === i && this.estado.det.modelo === k && this.estado.det.tipo === campo;
				return `<td class="${td}"><button type="button" class="crm-celda" aria-pressed="${!!on}" title="${__("Ver los documentos")}"
					data-accion="documentos" data-tarjeta="${i}" data-modelo="${this.e(k)}" data-tipo="${campo}">${contenido}</button></td>`;
			}
			return `<td class="${td}"><button type="button" class="crm-celda" data-accion="erp" data-doctype="${doctype}"
				data-nombres="cons:${i}:${this.e(k)}:${campo}">${contenido}</button></td>`;
		};
		const filas = [
			[__("Meta del mes"), (k, x) => celda(k, null, this.dinero(x.meta))],
			[__("Facturado"), (k, x) => celda(k, "facturas", this.dinero(x.facturado), __("{0} · {1}%", [crm_tableros.plural(x.facturas.length, __("factura"), __("facturas")), x.porcentaje]), "Sales Invoice")],
			// Facturas de los otros Sales Person del asesor: se comisionan, no suman al avance.
			...(claves.some((k) => t.columnas[k].otras.nombres.length)
				? [
						[
							__("Otras ventas · no cuentan para la meta"),
							(k, x) => celda(k, "otras", this.dinero(x.otras.monto), crm_tableros.plural(x.otras.nombres.length, __("factura"), __("facturas")), "Sales Invoice"),
						],
				  ]
				: []),
			[__("Órdenes de venta del mes"), (k, x) => celda(k, "ordenes", this.dinero(x.ordenes.monto), crm_tableros.plural(x.ordenes.nombres.length, __("orden"), __("órdenes")), "Sales Order")],
			[__("Cotizado en el mes"), (k, x) => celda(k, "cotizado", this.dinero(x.cotizado.monto), crm_tableros.plural(x.cotizado.nombres.length, __("cotización"), __("cotizaciones")), "Quotation")],
			[__("Cotizaciones vigentes"), (k, x) => celda(k, "vigentes", this.dinero(x.vigentes.monto), crm_tableros.plural(x.vigentes.nombres.length, __("abierta"), __("abiertas")), "Quotation")],
			[__("Oportunidades abiertas"), (k, x) => celda(k, "abiertas", String(x.abiertas.cantidad), "", "Opportunity")],
			[
				__("Oportunidades creadas en {0}", [this.mes_en_texto()]),
				(k, x) => celda(k, "creadas", String(x.creadas.cantidad), __("{0} · {1}", [crm_tableros.plural(x.creadas.ganadas, __("ganada"), __("ganadas")), crm_tableros.plural(x.creadas.perdidas, __("perdida"), __("perdidas"))]), "Opportunity"),
			],
		];
		const cabeza = (primera) =>
			`<thead><tr><th>${this.e(primera)}</th>${claves.map((k) => `<th class="${this.clase_modelo(k)}">${this.e(k)}</th>`).join("")}</tr></thead>`;
		const tabla = `
			<div class="crm-scroll crm-mt-10">
				<table class="crm-tabla crm-tabla-cons">
					${cabeza(__("Indicador"))}
					<tbody>${filas.map(([l, f]) => `<tr><td>${this.e(l)}</td>${claves.map((k) => f(k, t.columnas[k])).join("")}</tr>`).join("")}</tbody>
				</table>
			</div>`;
		const abrir =
			c.vista_tienda && !t.es_tienda
				? `<button type="button" class="crm-cons-abrir" data-accion="asesor" data-valor="${this.e(t.empleado)}">${this.e(
						__("Ver como lo ve {0} →", [this.primer_nombre(t.nombre)])
				  )}</button>`
				: "";
		// Con «Solo Proyectos» o «Solo Retail», el avance es el de la meta de ese modelo.
		const modo = this.estado.modo_cons;
		const estado = modo ? t.columnas[modo].estado : t.estado;
		const texto_estado = modo ? __("{0}: {1}", [modo, estado.texto]) : estado.texto;
		return `
			<div class="crm-cons-tarjeta ${t.es_tienda ? "crm-cons-tarjeta-tienda" : ""}">
				<div class="crm-cons-tarjeta-cab"><strong>${this.e(t.nombre)}</strong>${this.tag(estado, texto_estado)}${abrir}</div>
				${tabla}
				${this.html_comision(t, i, cabeza)}
				${this.html_barras_cons(t)}
			</div>`;
	}

	html_comision(t, i, cabeza) {
		const claves = this.claves_cons();
		const r = t.comision.resumen;
		const tasa = (x) => (x.tasas.length ? x.tasas.map((v) => v + "%").join(" / ") : "—");
		const fila = (label, f, clase) =>
			`<tr class="${clase || ""}"><td>${this.e(label)}</td>${claves
				.map((k) => {
					const [v, sub] = f(r[k]);
					return `<td class="${k === this.consolidado.total && !clase ? "crm-td-total" : ""}"><div class="crm-celda-plana"><strong>${this.e(v)}</strong><span>${this.e(
						sub || ""
					)}</span></div></td>`;
				})
				.join("")}</tr>`;
		const mes = this.mes_en_texto();
		const resumen = `
			<div class="crm-scroll">
				<table class="crm-tabla crm-tabla-cons">
					${cabeza(__("Cálculo"))}
					<tbody>
						${fila(__("Facturas atribuidas en {0}", [mes]), (x) => [this.dinero(x.atribuido), __("{0} · neto × distribución", [crm_tableros.plural(x.cantidad, __("factura"), __("facturas"))])])}
						${fila(__("Cantidad pagada"), (x) => [this.dinero(x.cobrado), __("{0}% de lo facturado", [x.atribuido ? Math.round((x.cobrado / x.atribuido) * 100) : 0])])}
						${fila(__("× commission_rate del Sales Person"), (x) => [tasa(x), __("campo commission_rate")])}
						${fila(__("÷ 100 = Comisión"), (x) => [this.dinero(x.comision), ""], "crm-fila-comision")}
						${fila(__("Comisión futura (cuando el cliente pague)"), (x) => [this.dinero(x.futura), __("saldo pendiente sin IVA × tasa ÷ 100")], "crm-fila-futura")}
					</tbody>
				</table>
			</div>`;
		const abierta = this.estado.com_abierta === i;
		const filas_todas = t.comision.filas;
		let detalle = "";
		if (t.detalle) {
			const con_asesor = t.es_tienda;
			const columnas = con_asesor ? 12 : 11;
			const grupos = (this.estado.modo_cons ? [this.estado.modo_cons] : this.consolidado.modelos)
				.map((m) => {
					const lista = filas_todas.filter((f) => f.modelo === m);
					const com = lista.reduce((s, f) => s + f.comision, 0);
					const fut = lista.reduce((s, f) => s + f.futura, 0);
					const clase = this.es_modelo_principal(m) ? "crm-grupo-proyectos" : "crm-grupo-retail";
					return `
						<tr class="${clase}"><td colspan="${columnas}"><strong>${this.e(m)}</strong> <span class="crm-sub">· ${this.e(
						__("{0} · comisión {1} · comisión futura {2}", [crm_tableros.plural(lista.length, __("factura"), __("facturas")), this.dinero(com), this.dinero(fut)])
					)}</span></td></tr>
						${
							lista.length
								? lista
										.map(
											(f) => `
						<tr>
							<td class="crm-izq"><a class="crm-mono" href="/app/sales-invoice/${encodeURIComponent(f.factura)}"><strong>${this.e(f.factura)}</strong></a>
								<span class="crm-formula">${this.e(this.fecha(f.fecha))}${f.nota_de_credito ? " · " + __("nota de crédito") : ""}${f.propia ? " · " + __("sin orden") : ""}</span>
								${f.cuenta_meta ? "" : `<span class="crm-formula crm-cons-otra">${this.e(__("No cuenta para la meta · {0}", [f.sales_person]))}</span>`}</td>
							${con_asesor ? `<td class="crm-izq">${this.e(f.asesor)}</td>` : ""}
							<td class="crm-izq">${this.e(f.cliente)}</td>
							<td>${this.e(this.dinero(f.neto))}</td><td>${this.e(this.dinero(f.gran_total))}</td><td>${this.e(this.dinero(f.saldo))}</td>
							<td>${this.e(this.dinero(f.cobrado))}</td><td>${this.e(f.distribucion)}%</td><td>${this.e(f.tasa)}%</td>
							<td><strong class="${f.comision > 0 ? "crm-celda-ok" : ""}">${this.e(this.dinero(f.comision))}</strong>
								<span class="crm-formula">${this.e(this.dinero(f.cobrado) + (f.distribucion !== 100 ? ` × ${f.distribucion}%` : "") + ` × ${f.tasa} ÷ 100`)}</span></td>
							<td>${this.e(this.dinero(f.por_cobrar))}</td>
							<td><strong>${this.e(this.dinero(f.futura))}</strong><span class="crm-formula">${this.e(this.dinero(f.por_cobrar) + ` × ${f.tasa} ÷ 100`)}</span></td>
						</tr>`
										)
										.join("")
								: `<tr><td colspan="${columnas}" class="crm-izq crm-sub">${this.e(__("Sin facturas de {0}.", [m]))}</td></tr>`
						}`;
				})
				.join("");
			const cuantas = this.estado.modo_cons ? filas_todas.filter((f) => f.modelo === this.estado.modo_cons).length : filas_todas.length;
			detalle = `
				<button type="button" class="crm-boton-com" data-accion="toggle-comision" data-valor="${i}" aria-expanded="${abierta}">${this.e(
				__("{0} el cálculo factura por factura ({1})", [abierta ? __("Ocultar") : __("Ver"), cuantas])
			)}</button>
				${
					abierta
						? `<div class="crm-scroll crm-mt-8"><table class="crm-tabla crm-tabla-facturas">
							<thead><tr>
								<th class="crm-izq">${__("Factura")}</th>${con_asesor ? `<th class="crm-izq">${__("Asesor")}</th>` : ""}<th class="crm-izq">${__("Cliente")}</th><th>net_total</th><th>grand_total</th><th>outstanding</th>
								<th>${__("Pagado")}</th><th>${__("Distribución")}</th><th>${__("Tasa")}</th><th>${__("Comisión")}</th><th>${__("Por cobrar")}</th><th>${__("Comisión futura")}</th>
							</tr></thead>
							<tbody>${grupos}</tbody></table></div>`
						: ""
				}`;
		}
		return `
			<div class="crm-cons-seccion">
				<div class="crm-cons-seccion-tit">${this.e(__("Operación de comisión · {0}", [mes]))}</div>
				<p class="crm-nota crm-mt-4">${__("Por cada factura:")} <strong>${__("cantidad pagada × commission_rate del Sales Person ÷ 100")}</strong>. ${__(
			"Cantidad pagada = net_total × (grand_total − outstanding_amount) ÷ grand_total, para quitar el IVA del saldo pendiente. La factura se atribuye al asesor por la tabla"
		)} <strong>${__("Comisiones Asesor")}</strong> ${__("de su orden de venta, no por el Sales Team de la factura.")}</p>
				${resumen}
				${detalle}
			</div>`;
	}

	html_barras_cons(t) {
		const modelos = this.estado.modo_cons ? [this.estado.modo_cons] : this.consolidado.modelos;
		const totales = t.barras.map((b) => modelos.reduce((s, m) => s + (b.por_modelo[m] || 0), 0));
		const max = Math.max(1, ...totales);
		const cols = t.barras
			.map((b, i) => {
				const alto = (totales[i] / max) * 70;
				const segs = modelos
					.slice()
					.reverse()
					.map((m) => {
						const v = b.por_modelo[m] || 0;
						const clase = this.es_modelo_principal(m) ? "crm-c-proyectos" : "crm-c-retail";
						return `<span class="crm-barra-seg ${clase}" style="height:${totales[i] ? (v / totales[i]) * alto : 0}px"></span>`;
					})
					.join("");
				const tip = b.etiqueta + ": " + modelos.map((m) => m + " " + this.dinero(b.por_modelo[m] || 0)).join(" · ");
				return `<div class="crm-barra-col" title="${this.e(tip)}" role="img" aria-label="${this.e(tip)}">
					<span class="crm-barra-val">${this.e(this.compacto(totales[i]))}</span>${segs}</div>`;
			})
			.join("");
		const rango = t.barras.length ? `${t.barras[0].etiqueta.toLowerCase()} a ${t.barras[t.barras.length - 1].etiqueta.toLowerCase()}` : "";
		return `
			<div class="crm-mt-12">
				<div class="crm-grafica-tit-chica">${this.e(__("Facturado por mes · {0}", [rango]))}</div>
				<div class="crm-grafica-leyenda">${modelos
					.map((m) => `<span><span class="crm-punto ${this.es_modelo_principal(m) ? "crm-c-proyectos" : "crm-c-retail"}" aria-hidden="true"></span>${this.e(m)}</span>`)
					.join("")}</div>
				<div class="crm-barras crm-barras-bajas">${cols}</div>
				<div class="crm-meses">${t.barras.map((b) => `<div>${this.e(b.etiqueta)}</div>`).join("")}</div>
			</div>`;
	}

	// Documentos vinculados: oportunidad → cotización → orden de venta → factura.
	html_documentos() {
		const c = this.consolidado;
		const det = this.estado.det;
		const t = c.tarjetas[det.tarjeta];
		if (!t || !t.documentos) return "";
		const docs = t.documentos;
		const fuente = {
			facturas: docs.facturas.filter((x) => x.cuenta_meta),
			otras: docs.facturas.filter((x) => !x.cuenta_meta),
			ordenes: docs.ordenes,
			cotizado: docs.cotizaciones_mes,
			vigentes: docs.cotizaciones_vigentes,
		};
		const titulos = { facturas: __("Facturas"), otras: __("Otras ventas"), ordenes: __("Órdenes de venta"), cotizado: __("Cotizaciones del mes"), vigentes: __("Cotizaciones vigentes") };
		const ayudas = {
			facturas: __("Facturas del mes donde aparece uno de sus Sales Person de Proyectos o Retail en la tabla Comisiones Asesor de su orden de venta (con su % de distribución), en cualquier empresa, más las que creó el asesor sin orden de venta. Son las que cuentan para la meta."),
			otras: __("Facturas del mes de otros Sales Person del asesor (de su empleado o de su usuario). Se comisionan y se muestran para revisarlas, pero no cuentan para la meta."),
			ordenes: __("Órdenes de venta del mes separadas por su modelo de venta. Una orden cuenta para la meta cuando se factura."),
			cotizado: __("Cotizaciones enviadas en el mes, con su estado actual y la oportunidad de la que vienen."),
			vigentes: __("Cotizaciones abiertas y vigentes hoy: lo que todavía puede convertirse en orden."),
		};
		const del_modelo = (lista) => (det.modelo === c.total ? lista : lista.filter((x) => x.modelo === det.modelo));
		const ruta = { op: "opportunity", qt: "quotation", so: "sales-order", inv: "sales-invoice" };
		const chip = (nombre, tipo) =>
			nombre ? `<a class="crm-doc crm-doc-${tipo}" href="/app/${ruta[tipo]}/${encodeURIComponent(nombre)}">${this.e(nombre)}</a>` : "";
		const estados_cot = { Open: __("Abierta"), Expired: __("Vencida"), Ordered: __("Con orden de venta"), "Partially Ordered": __("Con orden parcial"), Lost: __("Perdida") };
		const tipo_doc = { facturas: "inv", otras: "inv", ordenes: "so", cotizado: "qt", vigentes: "qt" }[det.tipo];
		const fila = (x) => {
			let enlaces = "";
			let estado = "";
			let tono = "gris";
			let nota = "";
			if (det.tipo === "facturas" || det.tipo === "otras") {
				enlaces = chip(x.oportunidad, "op") + chip(x.cotizacion, "qt") + chip(x.orden, "so");
				estado = x.cuenta_meta ? __("Cuenta para la meta") : __("No cuenta para la meta");
				tono = x.cuenta_meta ? "verde" : "gris";
				nota = x.propia
					? __("Sin orden de venta: la creó el asesor")
					: __("Orden de venta {0}", [x.modelo]) + (x.distribucion !== 100 ? " · " + __("{0}% de distribución", [x.distribucion]) : "");
				if (!x.oportunidad) nota += " · " + __("sin oportunidad");
				if (this.es_otra_empresa(x.empresa)) nota += " · " + x.empresa;
				if (!x.cuenta_meta && x.sales_person) nota += " · " + x.sales_person;
				if (t.es_tienda) nota = x.asesor + " · " + nota;
			} else if (det.tipo === "ordenes") {
				enlaces = chip(x.oportunidad, "op") + chip(x.cotizacion, "qt") + x.facturas.map((f) => chip(f, "inv")).join("");
				estado = x.facturado >= 100 ? __("Facturada 100%") : x.facturado > 0 ? __("Facturada {0}%", [Math.round(x.facturado)]) : __("Sin facturar");
				tono = x.facturado >= 100 ? "verde" : "amarillo";
				nota = [x.oportunidad ? "" : __("Sin oportunidad ni cotización ligada"), this.es_otra_empresa(x.empresa) ? x.empresa : ""]
					.filter(Boolean)
					.join(" · ");
				if (t.es_tienda) nota = [x.asesor + (x.distribucion !== 100 ? " · " + __("{0}% de distribución", [x.distribucion]) : ""), nota].filter(Boolean).join(" · ");
			} else {
				enlaces = chip(x.oportunidad, "op");
				estado = estados_cot[x.status] || x.status;
				tono = x.status === "Ordered" ? "verde" : x.status === "Expired" ? "rojo" : "gris";
				nota = x.oportunidad ? "" : __("Sin oportunidad");
			}
			return `
				<tr>
					<td>${chip(x.name, tipo_doc)}</td>
					<td class="crm-nowrap">${this.e(this.fecha(x.fecha))}</td>
					<td>${this.e(x.cliente)}</td>
					<td class="crm-der crm-num crm-nowrap crm-peso-600">${this.e(this.dinero(x.monto))}</td>
					<td><div class="crm-enlaces">${enlaces || "—"}</div></td>
					<td>${this.tag({ clave: tono, texto: estado }, estado, true)}${nota ? `<span class="crm-doc-nota ${tono === "amarillo" ? "crm-doc-nota-mal" : ""}">${this.e(nota)}</span>` : ""}</td>
				</tr>`;
		};
		const lista = del_modelo(fuente[det.tipo]).slice().sort((a, b) => b.monto - a.monto);
		const suma = (l) => l.reduce((s, x) => s + x.monto, 0);
		const grupos = (det.modelo === c.total ? c.modelos : [det.modelo])
			.map((m) => {
				const filas = lista.filter((x) => x.modelo === m);
				const clase = this.es_modelo_principal(m) ? "crm-grupo-proyectos" : "crm-grupo-retail";
				return `
					<tr class="${clase}"><td colspan="6"><span class="crm-punto ${this.es_modelo_principal(m) ? "crm-c-proyectos" : "crm-c-retail"} crm-mr-6"></span><strong>${this.e(
					m
				)}</strong> <span class="crm-sub">· ${this.e(__("{0} · {1}", [crm_tableros.plural(filas.length, __("documento"), __("documentos")), this.dinero(suma(filas))]))}</span></td></tr>
					${filas.length ? filas.map(fila).join("") : `<tr><td colspan="6" class="crm-sub">${this.e(__("Sin documentos de {0}.", [m]))}</td></tr>`}`;
			})
			.join("");
		const modelos = [[c.total, __("{0} (separados)", [this.texto_modelos()])]].concat(c.modelos.map((m) => [m, __("Solo {0}", [m])]));
		const tabs = Object.keys(titulos)
			.filter((k) => k !== "otras" || fuente.otras.length)
			.map(
				(k) =>
					`<button type="button" role="tab" class="crm-pildora crm-pildora-oscura crm-pildora-sm" aria-selected="${det.tipo === k}" aria-pressed="${det.tipo === k}"
						data-accion="tipo-docs" data-valor="${k}">${this.e(titulos[k] + " (" + del_modelo(fuente[k]).length + ")")}</button>`
			)
			.join("");
		const total_txt =
			det.modelo === c.total
				? __("Total: {0} en {1} ({2}).", [
						this.dinero(suma(lista)),
						crm_tableros.plural(lista.length, __("documento"), __("documentos")),
						c.modelos.map((m) => m + " " + this.dinero(suma(lista.filter((x) => x.modelo === m)))).join(" · "),
				  ])
				: __("Total: {0} en {1}.", [this.dinero(suma(lista)), crm_tableros.plural(lista.length, __("documento"), __("documentos"))]);
		return `
			<div class="crm-docs">
				<div class="crm-docs-cab">
					<div>
						<h3>${this.e(__("Documentos vinculados · {0}", [t.nombre]))}</h3>
						<p>${__("Cada documento con la cadena que lo une al resto: oportunidad → cotización → orden de venta → factura.")}</p>
					</div>
					<button type="button" class="crm-cerrar" data-accion="cerrar-docs" aria-label="${__("Cerrar documentos")}">×</button>
				</div>
				<div role="group" aria-label="${__("Modelo de venta")}" class="crm-docs-filtros">
					<span class="crm-sub">${__("Mostrar:")}</span>
					${modelos
						.map(
							([v, l]) =>
								`<button type="button" class="crm-pildora crm-pildora-oscura crm-pildora-sm" aria-pressed="${det.modelo === v}"
									data-accion="modelo-docs" data-valor="${this.e(v)}">${this.e(l)}</button>`
						)
						.join("")}
				</div>
				<div role="tablist" aria-label="${__("Tipo de documento")}" class="crm-docs-filtros crm-mt-10">${tabs}</div>
				<p class="crm-docs-hint">${this.e(ayudas[det.tipo] + " " + total_txt)}</p>
				<div class="crm-scroll crm-mt-8">
					<table class="crm-tabla crm-tabla-docs">
						<thead><tr><th>${__("Documento")}</th><th>${__("Fecha")}</th><th>${__("Cliente")}</th><th class="crm-der">${__("Monto")}</th>
							<th>${__("Documentos vinculados")}</th><th>${__("Estado")}</th></tr></thead>
						<tbody>${grupos}</tbody>
					</table>
				</div>
			</div>`;
	}

	// ------------------------------------------------------------------
	// Eventos
	// ------------------------------------------------------------------

	// Los botones data-accion y los selects data-cambio los reparte la plantilla
	// (accion / cambio); aquí solo los campos que se guardan y los formularios.
	enlazar_eventos() {
		const $b = this.$body;
		$b.on("change", "[data-campo]", (ev) => {
			const $c = $(ev.currentTarget);
			this.guardar_campo($c.attr("data-campo"), $c.val());
		});
		// Valores de formularios que se conservan entre repintados del panel.
		$b.on("input change", "[data-modelo]", (ev) => {
			const $c = $(ev.currentTarget);
			const ruta = $c.attr("data-modelo").split(".");
			if (ruta.length === 1) this.estado[ruta[0]] = $c.val();
			else this.estado[ruta[0]][ruta[1]] = $c.val();
			if (ruta[0] === "af") this.estado.act_ok = false;
		});
		// «toggle» de <details> no burbujea: se escucha en captura. Al repintar el embudo la
		// leyenda conserva cómo la dejó el usuario.
		$b[0].addEventListener(
			"toggle",
			(ev) => {
				if (!ev.target.classList || !ev.target.classList.contains("crm-ayuda")) return;
				this.estado.ayuda_abierta = ev.target.open;
				this.guardar_preferencia(CLAVE_AYUDA, ev.target.open ? "1" : "0");
			},
			true
		);
		$b.on("keydown", (ev) => {
			if (ev.key === "Escape" && !this.$body.find(".crm-panel").prop("hidden")) this.cerrar_panel();
		});
		// Al cruzar el corte de escritorio, Mi día vuelve a pintarse con 2 o 3 pendientes por grupo.
		if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
			const mq = window.matchMedia(MI_DIA_ESCRITORIO);
			const al_cambiar = () => {
				if (this.datos && this.datos.mi_dia) this.reemplazar_zona(this.$body.find(".crm-mi-dia"), this.html_mi_dia());
			};
			if (typeof mq.addEventListener === "function") mq.addEventListener("change", al_cambiar);
			else if (typeof mq.addListener === "function") mq.addListener(al_cambiar);
		}
	}

	// Preferencias de comodidad en localStorage: si el navegador lo bloquea, se usa el valor por defecto.
	leer_preferencia(clave) {
		try {
			return window.localStorage.getItem(clave);
		} catch (e) {
			return null;
		}
	}

	guardar_preferencia(clave, valor) {
		try {
			window.localStorage.setItem(clave, valor);
		} catch (e) {
			// Sin almacenamiento la leyenda simplemente vuelve a salir plegada.
		}
	}

	cambio(clave, valor) {
		if (clave === "filtro_modelo" || clave === "filtro_tipo" || clave === "orden") {
			this.estado[clave] = valor;
			this.repintar_embudo();
			this.marcar_tarjeta();
		}
	}

	accion(nombre, $t) {
		const valor = $t.attr("data-valor");
		const name = $t.attr("data-name");
		if (nombre === "lista" || nombre === "abrir" || nombre === "registrar-contacto") this.recordar_origen($t);
		const acciones = {
			vista: () => {
				this.estado.vista = valor;
				this.pintar();
				if (valor === "consolidado" && !this.consolidado) this.cargar_consolidado();
				if (valor === "embudo" && !this.historico) this.cargar_historico();
			},
			erp: () => crm_tableros.abrir_lista($t.attr("data-doctype"), this.nombres_de($t.attr("data-nombres"), $t.attr("data-fila"))),
			"erp-lista": () => this.lista_actual && crm_tableros.abrir_lista(this.lista_actual.doctype, this.lista_actual.nombres),
			lista: () => {
				Object.assign(this.estado, { lista: valor, sel: null });
				this.op = null;
				this.pintar_panel();
				this.marcar_tarjeta();
			},
			"cerrar-lista": () => {
				this.estado.lista = null;
				this.pintar_panel();
			},
			"cerrar-panel": () => this.cerrar_panel(),
			abrir: () => {
				const lista = this.estado.lista;
				this.cargar_oportunidad(name, true, $t.attr("data-tab") || "datos").then(() => {
					// Al volver desde el detalle se regresa a la lista de la que vino.
					this.estado.lista = lista;
					this.pintar_panel();
				});
			},
			"cerrar-detalle": () => {
				this.estado.sel = null;
				this.op = null;
				this.pintar_panel();
				this.marcar_tarjeta();
			},
			tab: () => {
				this.estado.tab = valor;
				this.estado.intento = null;
				this.pintar_panel();
			},
			"solo-accion": () => {
				this.estado.solo_accion = !this.estado.solo_accion;
				this.repintar_embudo();
				this.marcar_tarjeta();
			},
			"ver-requisitos": () => {
				this.estado.ver_requisitos = !this.estado.ver_requisitos;
				this.repintar_embudo();
				this.marcar_tarjeta();
				// El embudo se pinta de nuevo: el foco vuelve al botón (ya con su aria-pressed nuevo).
				const boton = this.$body.find('[data-accion="ver-requisitos"]')[0];
				if (boton) boton.focus();
			},
			"registrar-contacto": () => this.registrar_contacto(name),
			"ampliar-columna": () => this.ampliar_columna(valor),
			"toggle-cerradas": () => {
				this.estado.ver_cerradas = !this.estado.ver_cerradas;
				this.repintar_embudo();
				this.marcar_tarjeta();
			},
			historial: () => this.cargar_oportunidad(this.op.name, false, "actividad", Number(valor)),
			primaria: () => this.primaria(),
			"ir-requisito": () => this.ir_a_requisito(valor),
			"modo-ganar": () => {
				Object.assign(this.estado.ganar, { modo: valor, intento: false });
				this.pintar_panel();
			},
			"ganar-pos": () => {
				this.estado.ganar = { modo: "pos", fecha: "", orden: "", factura: "", intento: false };
				this.pintar_panel();
			},
			"elegir-pos": () => {
				Object.assign(this.estado.ganar, { factura: valor, intento: false });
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
			sec: () => {
				this.estado.sec = this.estado.sec === valor ? null : valor;
				this.estado.intento = null;
				this.pintar_panel();
			},
			"confirmar-sec": () => this.confirmar_secundaria(),
			"crear-cotizacion": () =>
				frappe.model.open_mapped_doc({ method: "erpnext.crm.doctype.opportunity.opportunity.make_quotation", source_name: this.op.name }),
			"guardar-actividad": () => this.guardar_actividad(),
			"solicitar-entregable": () => this.solicitar_entregable(),
			renovar: () => this.renovar(name),
			"perder-cotizacion": () => {
				Object.assign(this.estado, { perdiendo: name, motivo_vencida: "", intento_vencida: false });
				this.pintar_panel();
			},
			"cancelar-perder-cotizacion": () => {
				this.estado.perdiendo = null;
				this.pintar_panel();
			},
			"confirmar-perder-cotizacion": () => this.perder_cotizacion(name),
			"modo-cons": () => {
				this.estado.modo_cons = valor;
				this.pintar_consolidado();
			},
			"toggle-comision": () => {
				this.estado.com_abierta = this.estado.com_abierta === Number(valor) ? null : Number(valor);
				this.pintar_consolidado();
			},
			documentos: () => {
				this.estado.det = { tarjeta: Number($t.attr("data-tarjeta")), modelo: $t.attr("data-modelo"), tipo: $t.attr("data-tipo") };
				this.pintar_consolidado();
				const $d = this.$body.find(".crm-docs");
				if ($d.length) $d[0].scrollIntoView({ behavior: "smooth", block: "start" });
			},
			"modelo-docs": () => {
				this.estado.det.modelo = valor;
				this.pintar_consolidado();
			},
			"tipo-docs": () => {
				this.estado.det.tipo = valor;
				this.pintar_consolidado();
			},
			"cerrar-docs": () => {
				this.estado.det = null;
				this.pintar_consolidado();
			},
		};
		if (acciones[nombre]) acciones[nombre]();
	}

	// ------------------------------------------------------------------
	// Acciones sobre la oportunidad
	// ------------------------------------------------------------------

	primaria() {
		// Si se acaba de cambiar un campo, se espera su guardado y los datos nuevos.
		this.esperar_guardado().then(() => this.op && this.primaria_lista());
	}

	primaria_lista() {
		const sig = this.op.siguiente;
		if (!sig) return;
		if (sig.faltantes.length && sig.clave !== "ganada") {
			this.estado.intento = "prim";
			this.pintar_panel();
			return;
		}
		if (sig.clave === "ganada") {
			this.estado.ganar = this.estado.ganar || { modo: this.op.cotizacion_para_orden ? "nueva" : "vincular", fecha: "", orden: "", factura: "", intento: false };
			this.pintar_panel();
			return;
		}
		this.mover(sig.clave);
	}

	confirmar_ganar() {
		const g = this.estado.ganar;
		if (g.modo === "nueva") {
			if (!g.fecha) {
				g.intento = true;
				this.pintar_panel();
				return;
			}
			frappe.model
				.open_mapped_doc({
					method: API_PROYECTOS + "orden_de_venta_para_oportunidad",
					source_name: this.op.name,
					args: { delivery_date: g.fecha },
				})
				.then((r) => {
					if (r && r.exc) return;
					this.estado.ganar = null;
					frappe.show_alert({ message: __("Completa la orden de venta y envíala para marcar la oportunidad como ganada."), indicator: "blue" }, 8);
				});
			return;
		}
		if (g.modo === "pos") {
			if (!g.factura) {
				g.intento = true;
				this.pintar_panel();
				return;
			}
			crm_tableros.llamar(API_PROYECTOS + "vincular_factura_pos", { nombre: this.op.name, factura: g.factura }).then(() => {
				this.estado.ganar = null;
				this.estado.sel = null;
				this.op = null;
				this.refrescar_tras_accion(__("Ganada con la venta POS {0}.", [g.factura]));
			});
			return;
		}
		if (!g.orden) {
			g.intento = true;
			this.pintar_panel();
			return;
		}
		crm_tableros.llamar(API_PROYECTOS + "vincular_orden_de_venta", { nombre: this.op.name, sales_order: g.orden }).then(() => {
			this.estado.ganar = null;
			this.estado.sel = null;
			this.op = null;
			this.refrescar_tras_accion(__("Ganada con la orden de venta {0}.", [g.orden]));
		});
	}

	confirmar_secundaria() {
		this.esperar_guardado().then(() => this.op && this.confirmar_secundaria_lista());
	}

	confirmar_secundaria_lista() {
		const sel = this.opciones_secundarias().find((o) => o.k === this.estado.sec);
		if (!sel) return;
		const v = this.estado.sec_vals;
		if (this.faltantes_secundaria(sel).length) {
			this.estado.intento = "sec";
			this.pintar_panel();
			return;
		}
		if (sel.k === "regresar") this.mover(sel.d.clave);
		else if (sel.k === "pausa") this.mover("pausa", { fecha_retomar: v.retomar });
		else this.mover("perdida", { motivo: v.motivo, detalle: v.detalle });
	}

	mover(etapa, extra = {}) {
		return crm_tableros.llamar(API_PROYECTOS + "mover_etapa", { nombre: this.op.name, etapa, ...extra }).then((r) => {
			this.reiniciar_formularios();
			if (["Lost", "Converted"].includes(r.status)) {
				this.estado.sel = null;
				this.op = null;
			}
			const prob = r.probability == null ? "" : " · " + __("probabilidad {0}%", [r.probability]);
			return this.refrescar_tras_accion(__("Etapa: {0}", [r.etapa]) + prob);
		});
	}

	// Guarda un campo en segundo plano: sin congelar la pantalla ni volver a pintar el panel
	// (el foco y el scroll se quedan donde están). Junto al campo se ve «Guardando…»,
	// «Guardado ✓» o el error. Después se actualizan solo las partes que cambian.
	guardar_campo(campo, valor) {
		if (!this.op) return;
		const nombre = this.op.name;
		const vigente = () => this.op && this.op.name === nombre;
		this.estado_campo(campo, "guardando");
		// En cola: dos campos seguidos (con Tab) no se guardan a la vez sobre la misma oportunidad.
		this.cola_guardado = this.cola_guardado
			.then(() => crm_tableros.llamar_en_linea(API_PROYECTOS + "guardar_datos", { nombre, datos: { [campo]: valor } }))
			.then(
				() => {
					if (vigente()) {
						this.marcar_guardado(campo, valor);
						this.estado_campo(campo, "ok");
					}
					// El tablero se recalcula fuera de la cola: «Avanzar a…» solo espera la oportunidad.
					this.programar_recalculo();
					return this.refrescar_oportunidad(nombre);
				},
				(error) => {
					if (!vigente()) return;
					this.restaurar_campo(campo, valor);
					this.estado_campo(campo, "error", `${error} ${__("Se restauró el valor guardado.")}`);
				}
			)
			.catch(() => {});
	}

	// El valor guardado de cada control es su valor por defecto (el que pintó el servidor);
	// tras guardar bien se actualiza, para poder volver a él si un guardado posterior falla.
	control_campo(campo) {
		return this.$body.find(`.crm-panel [data-campo="${CSS.escape(campo)}"]`)[0];
	}

	marcar_guardado(campo, valor) {
		const el = this.control_campo(campo);
		if (!el) return;
		if (el.tagName === "SELECT") Array.from(el.options).forEach((o) => (o.defaultSelected = o.value === valor));
		else el.defaultValue = valor;
	}

	// Tras un error el control vuelve al valor del servidor: así lo que se ve, la lista de
	// lo que falta y «Avanzar a…» coinciden con lo guardado. Si ya se escribió otra cosa, no se toca.
	restaurar_campo(campo, valor) {
		const el = this.control_campo(campo);
		if (!el || el.value !== valor) return;
		if (el.tagName === "SELECT") {
			const o = Array.from(el.options).find((x) => x.defaultSelected);
			el.value = o ? o.value : "";
		} else {
			el.value = el.defaultValue;
		}
	}

	// Lo que hay que esperar antes de avanzar de etapa: guardados en curso y los datos nuevos
	// de la oportunidad (no el recálculo del tablero).
	esperar_guardado() {
		return this.cola_guardado;
	}

	estado_campo(campo, tipo, error) {
		const $e = this.$body.find(`.crm-panel [data-estado-campo="${CSS.escape(campo)}"]`);
		const $c = this.$body.find(`.crm-panel [data-campo="${CSS.escape(campo)}"]`);
		const textos = { guardando: __("Guardando…"), ok: __("Guardado ✓"), error };
		$e.attr({ class: `crm-guardado crm-guardado-${tipo}`, role: tipo === "error" ? "alert" : "status" }).text(textos[tipo]);
		$c.attr("aria-invalid", tipo === "error" ? "true" : null).attr("aria-describedby", $e.attr("id"));
		clearTimeout($e.data("temporizador"));
		if (tipo === "ok") {
			$e.data(
				"temporizador",
				setTimeout(() => $e.filter(".crm-guardado-ok").text(""), 4000)
			);
		}
	}

	// Datos nuevos de la oportunidad abierta; en el panel solo se repintan sus zonas que cambian.
	refrescar_oportunidad(nombre) {
		return crm_tableros.llamar(API_PROYECTOS + "get_oportunidad", { nombre }, { freeze: false }).then((op) => {
			if (!this.op || this.op.name !== nombre || this.estado.sel !== nombre) return;
			this.op = op;
			this.actualizar_detalle();
		});
	}

	actualizar_detalle() {
		const $p = this.$body.find(".crm-panel");
		this.reemplazar_zona($p.find(".crm-zona-cab"), this.html_detalle_cab());
		if (this.estado.tab === "datos" && !this.op.cerrada) {
			this.reemplazar_zona($p.find(".crm-zona-primaria"), this.html_primaria());
			this.reemplazar_zona($p.find(".crm-zona-otras"), this.html_otras_acciones());
		}
	}

	// KPI, avisos, Mi día y embudo recalculados sin congelar la pantalla ni tocar el panel.
	// Se pide ~800 ms después del último guardado (varios campos seguidos = un solo recálculo).
	programar_recalculo() {
		clearTimeout(this.temporizador_tablero);
		this.temporizador_tablero = setTimeout(() => this.recalcular_tablero(), 800);
	}

	// Un solo pedido en curso: si se pide otro mientras tanto, se reprograma para cuando termine.
	recalcular_tablero() {
		this.temporizador_tablero = null;
		if (this.recalculo_en_curso) {
			this.recalculo_pendiente = true;
			return;
		}
		this.recalculo_en_curso = true;
		const turno = this.turno_tablero;
		const terminar = () => {
			this.recalculo_en_curso = false;
			if (this.recalculo_pendiente) {
				this.recalculo_pendiente = false;
				this.programar_recalculo();
			}
		};
		crm_tableros
			.llamar(this.opciones.metodo, this.args(), { freeze: false })
			.then((d) => {
				// Una carga completa empezada después (acción, mes, Actualizar) manda sobre este resultado.
				if (turno !== this.turno_tablero || d.mensaje || this.estado.vista !== "embudo") return;
				this.datos = d;
				this.repintar_sin_panel();
			})
			.then(terminar, terminar);
	}

	// Descarta el recálculo programado, el reprogramado y el resultado del que esté en curso.
	cancelar_recalculo() {
		clearTimeout(this.temporizador_tablero);
		this.temporizador_tablero = null;
		this.recalculo_pendiente = false;
		this.turno_tablero++;
	}

	repintar_sin_panel() {
		const $b = this.$body;
		this.reemplazar_zona($b.find(".crm-kpis"), this.html_kpis());
		this.reemplazar_zona($b.find(".crm-avisos"), this.html_avisos());
		this.reemplazar_zona($b.find(".crm-mi-dia"), this.html_mi_dia());
		const $scroll = $b.find(".crm-embudo .crm-scroll");
		const izquierda = $scroll.scrollLeft();
		this.reemplazar_zona($b.find(".crm-embudo"), this.html_embudo());
		$b.find(".crm-embudo .crm-scroll").scrollLeft(izquierda);
		this.reemplazar_zona($b.find(".crm-cerradas-wrap"), this.html_cerradas());
		this.marcar_tarjeta();
	}

	// Cambia el contenido de una zona solo si cambió (así Mi día, que es aria-live, no se
	// vuelve a anunciar) y, si el foco estaba dentro, lo pone en el control equivalente.
	reemplazar_zona($zona, html) {
		if (!$zona.length || $zona.data("html") === html) return;
		const activo = document.activeElement;
		let selector = "";
		if (activo && $zona[0].contains(activo)) {
			selector = ["data-accion", "data-valor", "data-name", "data-campo", "data-modelo", "data-cambio"]
				.filter((a) => activo.hasAttribute(a))
				.map((a) => `[${a}="${CSS.escape(activo.getAttribute(a))}"]`)
				.join("");
		}
		$zona.html(html).data("html", html);
		if (selector) {
			const el = $zona.find(selector)[0];
			if (el) el.focus();
		}
	}

	guardar_actividad() {
		const af = this.estado.af;
		const prox = af.prox || this.prox_por_defecto();
		if (!af.tipo || !af.com.trim() || !prox) {
			this.estado.intento = "act";
			this.pintar_panel();
			return;
		}
		this.quitar_aviso_faltan();
		crm_tableros
			.llamar(API_PROYECTOS + "registrar_actividad", { nombre: this.op.name, activity_type: af.tipo, comment: af.com, next_contact_date: prox })
			.then(() => {
				Object.assign(this.estado, { af: this.actividad_vacia(), act_ok: true, intento: null, tab: "actividad" });
				// cargar() vuelve a pedir la oportunidad abierta sin reiniciar el panel.
				this.cargar();
			});
	}

	// Acción rápida de la tarjeta: la pestaña de actividad con el tipo de la última actividad
	// (o el primero) y el próximo contacto por defecto; el foco queda en el comentario.
	registrar_contacto(nombre) {
		this.cargar_oportunidad(nombre, true, "actividad").then(() => {
			const tipos = this.op.opciones.tipos_actividad;
			const ultimo = this.op.historial.length ? this.op.historial[0].tipo : "";
			Object.assign(this.estado.af, { tipo: tipos.includes(ultimo) ? ultimo : tipos[0] || "", prox: this.prox_por_defecto() });
			this.pintar_panel();
			this.$body.find('.crm-panel [data-modelo="af.com"]').trigger("focus");
		});
	}

	// Si un intento anterior dejó el aviso «Falta: …» y ya está completo, se quita antes de guardar.
	quitar_aviso_faltan() {
		if (!this.estado.intento) return;
		this.estado.intento = null;
		this.pintar_panel();
	}

	solicitar_entregable() {
		const df = this.estado.df;
		if (!df.tipo || !df.fecha || !df.desc.trim()) {
			this.estado.intento = "doc";
			this.pintar_panel();
			return;
		}
		this.quitar_aviso_faltan();
		crm_tableros
			.llamar(API_PROYECTOS + "solicitar_entregable", { nombre: this.op.name, tipo_entregable: df.tipo, fecha: df.fecha, descripcion: df.desc })
			.then(() => {
				Object.assign(this.estado, { df: { tipo: "", fecha: "", desc: "" }, intento: null });
				frappe.show_alert({ message: __("Entregable solicitado"), indicator: "green" });
				this.cargar_oportunidad(this.op.name, false);
			});
	}

	renovar(cotizacion) {
		crm_tableros.confirmar(__("¿Crear una copia de {0} con nueva vigencia y enviarla?", [cotizacion]), __("Sí, renovar"), () =>
			crm_tableros
				.llamar(API_PROYECTOS + "renovar_cotizacion", { cotizacion })
				.then((nueva) => this.refrescar_tras_accion(__("Cotización renovada: {0}", [nueva])))
		);
	}

	perder_cotizacion(cotizacion) {
		if (!this.estado.motivo_vencida) {
			this.estado.intento_vencida = true;
			this.pintar_panel();
			return;
		}
		crm_tableros
			.llamar(API_PROYECTOS + "perder_cotizacion", { cotizacion, motivo: this.estado.motivo_vencida })
			.then(() => {
				Object.assign(this.estado, { perdiendo: null, motivo_vencida: "", intento_vencida: false });
				this.refrescar_tras_accion(__("Cotización dada por perdida"));
			});
	}
}
