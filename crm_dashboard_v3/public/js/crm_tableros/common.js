// Plantilla de UI común de los tableros CRM (Proyectos y, después, Retail).
// Solo formato, navegación y el esqueleto de la página: los cálculos viven en el servidor.

frappe.provide("crm_tableros");

crm_tableros.esc = (texto) => frappe.utils.escape_html(texto == null ? "" : String(texto));

crm_tableros.dinero = (monto, moneda) => format_currency(monto || 0, moneda, 2);

crm_tableros.plural = (n, singular, plural) => `${n} ${n === 1 ? singular : plural}`;

// Documentos de la tabla de «Actividad» antes de «Ver más».
crm_tableros.FILAS_ACTIVIDAD = 15;

// Lista larga mostrada por partes: las primeras `limite` en el orden recibido y el resto
// detrás de «Ver más». Si solo sobran `holgura` o menos, se muestran todas (no tiene
// sentido un «Ver 1 más»). Las que cumplen `fijar` (p. ej. la tarjeta abierta en el panel)
// se muestran aunque queden después del corte, en su orden.
crm_tableros.cortar_lista = (items, { limite = 6, holgura = 2, ampliada = false, fijar = () => false } = {}) => {
	// cortable: la lista es lo bastante larga para llevar el botón «Ver más» / «Ver menos».
	const cortable = items.length > limite + holgura;
	if (ampliada || !cortable) return { visibles: items.slice(), ocultas: [], cortable };
	const visibles = items.slice(0, limite);
	const ocultas = [];
	items.slice(limite).forEach((x) => (fijar(x) ? visibles : ocultas).push(x));
	return { visibles, ocultas, cortable };
};

// Confirmación con botones en texto propio («Sí, renovar» / «Cancelar»): frappe.confirm
// usa la traducción de Frappe de «Yes», que en español sale «Si» sin tilde.
crm_tableros.confirmar = (mensaje, etiqueta, accion) => {
	const d = new frappe.ui.Dialog({
		title: __("Confirmar"),
		primary_action_label: etiqueta,
		primary_action: () => {
			d.hide();
			accion();
		},
		secondary_action_label: __("Cancelar"),
		secondary_action: () => d.hide(),
	});
	d.$body.append($("<p>").text(mensaje));
	d.show();
};

// Cada número del tablero abre la lista de ERPNext con los registros que lo forman.
// Contador para los id de las burbujas de ayuda (aria-describedby).
crm_tableros.ayudas = 0;

crm_tableros.abrir_lista = (doctype, nombres) => {
	if (!nombres || !nombres.length) {
		frappe.show_alert({ message: __("No hay registros que mostrar."), indicator: "orange" });
		return;
	}
	frappe.route_options = { name: ["in", nombres] };
	frappe.set_route("List", doctype, "List");
};

// Panel lateral como diálogo modal: su nombre accesible es su primer título (h2).
crm_tableros.titular_panel = ($panel) => {
	const $h = $panel.find("h2").first();
	if ($h.length) {
		$h.attr("id", "crm-panel-titulo");
		$panel.attr("aria-labelledby", "crm-panel-titulo").removeAttr("aria-label");
	} else {
		$panel.removeAttr("aria-labelledby").attr("aria-label", __("Detalle"));
	}
};

// Con el panel abierto, Tab y Shift+Tab dan la vuelta dentro de él (el fondo está bloqueado).
crm_tableros.atrapar_foco = (ev, panel) => {
	const enfocables = Array.from(
		panel.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')
	).filter((el) => el.offsetParent !== null);
	if (!enfocables.length) {
		ev.preventDefault();
		panel.focus();
		return;
	}
	const primero = enfocables[0];
	const ultimo = enfocables[enfocables.length - 1];
	const dentro = panel.contains(document.activeElement);
	if (ev.shiftKey && (document.activeElement === primero || document.activeElement === panel || !dentro)) {
		ev.preventDefault();
		ultimo.focus();
	} else if (!ev.shiftKey && (document.activeElement === ultimo || !dentro)) {
		ev.preventDefault();
		primero.focus();
	}
};

crm_tableros.llamar = (method, args, opciones = {}) =>
	frappe
		.call({ method, args, freeze: opciones.freeze !== false, freeze_message: opciones.mensaje })
		.then((r) => r.message);

// Llamada en segundo plano: sin congelar la pantalla ni abrir el diálogo de error de Frappe.
// Si falla, la promesa se rechaza con el texto del error para mostrarlo junto al control.
crm_tableros.llamar_en_linea = (method, args) =>
	new Promise((resolve, reject) => {
		const fallo = (r) => reject(crm_tableros.texto_de_error(r));
		const peticion = frappe.call({ method, args, freeze: false, silent: true, callback: (r) => resolve(r.message), error: fallo });
		if (peticion && peticion.fail) peticion.fail(fallo);
	});

crm_tableros.texto_de_error = (r) => {
	const datos = r && r.responseJSON ? r.responseJSON : r;
	let mensajes = [];
	try {
		mensajes = JSON.parse((datos && datos._server_messages) || "[]").map((m) => {
			const x = JSON.parse(m);
			return x.message || x;
		});
	} catch (e) {
		mensajes = [];
	}
	// DOMParser no ejecuta scripts ni carga imágenes (un <img onerror> del mensaje no corre).
	const parser = new DOMParser();
	const texto = mensajes
		.map((m) => parser.parseFromString(String(m), "text/html").body.textContent)
		.join(" ")
		.trim();
	return texto || __("No se pudo guardar. Revisa la conexión e intenta de nuevo.");
};

crm_tableros.API_COMUN = "crm_dashboard_v3.crm_tableros.common.api.";
crm_tableros.MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

// Contexto de sesión sin datos del tablero (usuario, empleado, Sales Person, empresa, jefe, mes).
crm_tableros.get_contexto = (tablero, args = {}) =>
	crm_tableros.llamar(crm_tableros.API_COMUN + "get_contexto", { tablero, ...args }, { freeze: false });

/**
 * Esqueleto de un tablero.
 *
 * El método principal del servidor (opciones.metodo) devuelve los datos base del
 * alcance (common/alcance.py: título, mes, tienda, jefe, asesores…) más los propios
 * del tablero. La plantilla pinta el encabezado, el mensaje de sin acceso y el
 * selector "Ver:" de los jefes; cada tablero implementa:
 *   - html_contenido()          lo que va debajo del encabezado
 *   - despues_de_pintar()       ajustes tras pintar (opcional)
 *   - antes_de_cargar()         limpiar datos secundarios (opcional)
 *   - despues_de_cargar(datos)  pedir datos secundarios (opcional)
 *   - al_cambiar_alcance()      limpiar selección al cambiar de asesor/tienda/mes (opcional)
 *   - accion(nombre, $boton)    botones con data-accion propios
 *   - cambio(clave, valor)      selects con data-cambio propios
 */
crm_tableros.TableroBase = class TableroBase {
	constructor(page, opciones) {
		this.page = page;
		this.opciones = opciones;
		this.estado = { mes: null, asesor: null, establecimiento: null };
		this.datos = null;
		this.page.set_secondary_action(__("Actualizar"), () => this.cargar(), "refresh");
		this.$body = $('<div class="crm"></div>').appendTo(this.page.main);
		this.enlazar_eventos_base();
		// Una factura enviada o cancelada (common/eventos.avisar_tableros_venta): si el Consolidado
		// está a la vista, se recalcula (barra de avance incluida) sin congelar la pantalla.
		// Varias seguidas, una vez.
		this.al_facturar = frappe.utils.debounce(() => this.actualizar_en_vivo(), 3000);
		frappe.realtime.on("crm_tableros_venta", () => {
			if (this.datos && this.$body.is(":visible")) this.al_facturar();
		});
	}

	actualizar_en_vivo() {
		if (this.estado.vista === "consolidado" && this.consolidado && this.cargar_consolidado) {
			return this.cargar_consolidado(false);
		}
	}

	// ------------------------------------------------------------------
	// Formato
	// ------------------------------------------------------------------

	e(texto) {
		return crm_tableros.esc(texto);
	}

	dinero(monto) {
		return crm_tableros.dinero(monto, this.datos.moneda);
	}

	compacto(n) {
		if (Math.abs(n) >= 1000000) return (n / 1000000).toFixed(1) + " M";
		if (Math.abs(n) >= 1000) return Math.round(n / 1000) + "k";
		return String(Math.round(n));
	}

	// Por qué una factura no suma a la meta (``no_cuenta_por`` de common/ventas.py).
	no_cuenta_texto(f) {
		if (f.no_cuenta_por === "maintenance") return __("Mantenimiento: no cuenta para la meta");
		return f.no_cuenta_por === "otra_tienda"
			? __("No suma a esta meta: vendida en {0} (cuenta para la meta de esa tienda)", [f.tienda || __("otra tienda")])
			: __("No suma a la meta (marcada en la factura)");
	}

	// "16 oct" (con año si no es el actual).
	fecha(valor) {
		if (!valor) return "";
		const [y, m, d] = String(valor).slice(0, 10).split("-");
		const anio = String(new Date().getFullYear());
		return `${Number(d)} ${crm_tableros.MESES_CORTOS[Number(m) - 1]}${y !== anio ? " " + y : ""}`;
	}

	// Pastilla de estado: siempre color + texto (Verde / Amarillo / Rojo).
	tag(sem, texto, chica) {
		const color = sem.color || sem.texto;
		const extra = color && color !== texto ? `<span class="crm-sr"> · ${this.e(color)}</span>` : "";
		return `<span class="crm-tag crm-tag-${this.e(sem.clave)} ${chica ? "crm-tag-sm" : ""}">${this.e(texto)}${extra}</span>`;
	}

	html_cargando() {
		return `<p class="crm-cargando">${__("Cargando…")}</p>`;
	}

	// ------------------------------------------------------------------
	// Alcance: quién mira y a quién
	// ------------------------------------------------------------------

	args() {
		const { mes, asesor, establecimiento } = this.estado;
		return { mes, asesor, establecimiento };
	}

	// Asesor viendo lo suyo, o jefe con un asesor elegido.
	es_alcance_individual() {
		return !this.datos.es_jefe || !!this.datos.asesor;
	}

	nombre_alcance() {
		if (!this.datos.es_jefe) return this.datos.nombre_usuario;
		const a = this.datos.asesores.find((x) => x.empleado === this.datos.asesor);
		return a ? a.nombre : __("Toda la tienda");
	}

	primer_nombre(nombre) {
		return (nombre || "").split(" ")[0];
	}

	mes_en_texto() {
		return this.datos.etiqueta_mes.split(" ")[0].toLowerCase();
	}

	// "al 28 oct" solo en el mes en curso.
	texto_corte() {
		const d = this.datos;
		return d.dia_de_corte && d.mes === d.dia_de_corte.slice(0, 7) ? __("al {0}", [this.fecha(d.dia_de_corte)]) : "";
	}

	// ------------------------------------------------------------------
	// Carga y pintado
	// ------------------------------------------------------------------

	cargar() {
		this.antes_de_cargar();
		return crm_tableros
			.llamar(this.opciones.metodo, this.args(), { mensaje: this.opciones.mensaje_carga || __("Calculando tablero…") })
			.then((d) => {
				this.datos = d;
				this.estado.mes = d.mes;
				this.estado.establecimiento = d.establecimiento;
				this.page.set_title(d.tablero_titulo || this.opciones.titulo);
				this.pintar();
				if (!d.mensaje && !d.pedir_establecimiento) this.despues_de_cargar(d);
			});
	}

	pintar() {
		const d = this.datos;
		if (d.mensaje) {
			this.$body.html(`
				${this.html_encabezado()}
				<div class="crm-vacio-total"><h2>${this.e(d.titulo)}</h2><p>${this.e(d.mensaje)}</p></div>`);
			return;
		}
		if (d.pedir_establecimiento) {
			this.$body.html(this.html_encabezado() + this.html_elegir_tienda());
			return;
		}
		this.$body.html(this.html_encabezado() + this.html_contenido());
		this.despues_de_pintar();
	}

	html_encabezado() {
		const d = this.datos;
		const meses = (d.meses || [])
			.map((m) => `<option value="${this.e(m.valor)}" ${m.valor === d.mes ? "selected" : ""}>${this.e(m.etiqueta)}</option>`)
			.join("");
		// País (cada tienda del tablero es de un país): botones, distintos del selector de mes.
		// Mientras se pide elegir, la pantalla central ya ofrece los países.
		const paises =
			d.es_jefe && d.establecimientos && d.establecimientos.length > 1 && !d.pedir_establecimiento
				? `<div role="group" aria-label="${__("País")}" class="crm-pais">
						<span class="crm-pais-label">${__("País")}</span>
						${this.tiendas()
							.map(
								(x) => `<button type="button" class="crm-pais-opcion" aria-pressed="${x.valor === d.establecimiento}"
									data-accion="elegir-tienda" data-valor="${this.e(x.valor)}" title="${this.e(x.nombre)}">${this.e(x.pais || x.nombre)}</button>`
							)
							.join("")}
					</div>`
				: "";
		return `
			<div class="crm-encabezado">
				<div>
					<h1>${this.e(d.titulo)}</h1>
					<p>${this.e(this.subtitulo())}</p>
				</div>
				<div class="crm-encabezado-filtros">
					${paises}
					<label class="crm-campo-inline">${__("Mes")}<select class="crm-select" data-cambio="mes">${meses}</select></label>
				</div>
			</div>`;
	}

	// Tiendas que puede ver el jefe, con su nombre visible (p. ej. «Abito Panamá · Dream Plaza»).
	tiendas() {
		const d = this.datos;
		return d.tiendas && d.tiendas.length ? d.tiendas : (d.establecimientos || []).map((x) => ({ valor: x, nombre: x, pais: "" }));
	}

	// Jefe global con varias tiendas: elige cuál ver antes de cargar datos.
	html_elegir_tienda() {
		const botones = this.tiendas()
			.map(
				(x) => `
				<button type="button" class="crm-tienda-opcion" data-accion="elegir-tienda" data-valor="${this.e(x.valor)}">
					<strong>${this.e(x.pais || x.nombre)}</strong>
					<span>${this.e(x.nombre)}</span>
				</button>`
			)
			.join("");
		return `
			<section class="crm-card crm-elegir-tienda" aria-label="${__("Elegir tienda")}">
				<h2>${__("¿Qué tienda quieres ver?")}</h2>
				<p class="crm-sub">${__("Después puedes cambiar de tienda con el selector «País» o enfocarte en un asesor.")}</p>
				<div class="crm-tienda-opciones">${botones}</div>
			</section>`;
	}

	// Explicación de cómo funciona un apartado: un «i» junto al título. Se muestra al pasar el
	// cursor por el título o el «i», o al enfocarlo con el teclado o tocarlo en el celular.
	ayuda(texto) {
		const id = `crm-ayuda-${++crm_tableros.ayudas}`;
		return `<button type="button" class="crm-ayuda-i" aria-label="${__("Cómo funciona")}" aria-describedby="${id}"><span aria-hidden="true">i</span><span class="crm-ayuda-burbuja" role="tooltip" id="${id}" aria-hidden="true">${this.e(
			texto
		)}</span></button>`;
	}

	subtitulo() {
		const d = this.datos;
		if (!d.subtitulo) return "";
		const corte = this.texto_corte();
		const sesion = d.es_jefe ? " · " + __("sesión: {0}", [d.nombre_usuario]) : "";
		return d.subtitulo + (corte ? " · " + corte : "") + sesion;
	}

	// Botones "Ver:" (Toda la tienda + cada asesor), solo para jefes.
	html_ver() {
		const d = this.datos;
		if (!d.es_jefe) return "";
		const opciones = [[null, __("Toda la tienda")]].concat(
			d.asesores.map((a) => [a.empleado, a.ventas_propias ? __("{0} · ventas propias", [a.nombre]) : a.nombre])
		);
		return `
			<div role="group" aria-label="${__("Qué ver")}" class="crm-ver">
				<span class="crm-ver-label">${__("Ver:")}</span>
				${opciones
					.map(
						([v, label]) =>
							`<button type="button" class="crm-pildora" aria-pressed="${(d.asesor || null) === v}"
								data-accion="asesor" data-valor="${this.e(v || "")}">${this.e(label)}</button>`
					)
					.join("")}
			</div>`;
	}

	// ------------------------------------------------------------------
	// Eventos
	// ------------------------------------------------------------------

	enlazar_eventos_base() {
		this.$body.on("keydown", (ev) => {
			if (ev.key !== "Tab") return;
			const $p = this.$body.find(".crm-panel");
			if ($p.length && !$p.prop("hidden")) crm_tableros.atrapar_foco(ev, $p[0]);
		});
		this.$body.on("click", "button[data-accion]", (ev) => {
			ev.preventDefault();
			const $t = $(ev.currentTarget);
			const nombre = $t.attr("data-accion");
			if (nombre === "asesor") this.elegir_asesor($t.attr("data-valor"));
			else if (nombre === "elegir-tienda") {
				Object.assign(this.estado, { establecimiento: $t.attr("data-valor") || null, asesor: null });
				this.al_cambiar_alcance();
				this.cargar();
			} else this.accion(nombre, $t);
		});
		// Toda la tarjeta de «Actividad» elige su métrica (sus botones ya lo hacen por su cuenta).
		this.$body.on("click", ".crm-act-card", (ev) => {
			if ($(ev.target).closest("button, a").length) return;
			this.elegir_actividad($(ev.currentTarget).attr("data-ref"));
		});
		this.$body.on("change", "[data-cambio]", (ev) => {
			const $t = $(ev.currentTarget);
			const clave = $t.attr("data-cambio");
			const valor = $t.val();
			if (clave === "mes") {
				this.estado.mes = valor || null;
				this.al_cambiar_alcance();
				this.cargar();
			} else {
				this.cambio(clave, valor);
			}
		});
	}

	elegir_asesor(empleado) {
		this.estado.asesor = empleado || null;
		this.al_cambiar_alcance();
		this.cargar();
	}

	// ------------------------------------------------------------------
	// Puntos de extensión (cada tablero los redefine)
	// ------------------------------------------------------------------

	html_contenido() {
		return "";
	}

	despues_de_pintar() {}

	antes_de_cargar() {}

	despues_de_cargar() {}

	al_cambiar_alcance() {}

	accion() {}

	cambio() {}
};


// ----------------------------------------------------------------------
// Vistas del mes compartidas por los tableros: «Oportunidades por estado e histórico» y
// «Consolidado por asesor» (common/historico.py y common/consolidado.py). Cada tablero las
// agrega a su clase con crm_tableros.VistasDelMes(crm_tableros.TableroBase); el tablero
// guarda en this.historico y this.consolidado lo que devuelve el servidor.
// ----------------------------------------------------------------------
crm_tableros.VistasDelMes = (Base) =>
	class extends Base {
		texto_modelos() {
			return this.datos.modelos.join(__(" y "));
		}

		// Proyectos va en morado y Retail en azul, en los dos tableros.
		es_modelo_principal(modelo) {
			return modelo === "Proyectos";
		}

		// Un solo modelo (CRM Retail): sin columna Total ni filtros por modelo, que repetirían lo mismo.
		un_modelo() {
			return this.datos.modelos.length === 1;
		}

		// Ventas de otra empresa del asesor (p. ej. Grupo Creative), que también cuentan para la meta.
		es_otra_empresa(empresa) {
			return !!empresa && empresa !== this.datos.company;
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
						<div class="crm-grafica-tit crm-con-ayuda">${this.e(titulo)}${this.ayuda(sub)}</div>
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
							<p class="crm-nota crm-con-ayuda">${__("Tasa de cierre de los últimos {0} meses:", [h.meses.length])} <strong>${
				h.tasa_cierre == null ? "—" : this.e(h.tasa_cierre + "%")
			}</strong>${this.ayuda(__("Ganadas ÷ (ganadas + perdidas) de las oportunidades creadas en esos meses."))}</p>
							<div class="crm-barra-estados" role="img" aria-label="${this.e(segmentos.map((s) => s.titulo + " " + s.n).join(", "))}">${barra}</div>
							<div class="crm-estados-lista">${lista}</div>
						</div>
						<div class="crm-graficas-col">
							<h2 class="crm-con-ayuda">${this.e(__("Histórico · últimos {0} meses · {1}", [h.meses.length, this.texto_modelos()]))}${this.ayuda(
								__("Toca una barra para ver sus registros en ERPNext. El mes en curso va hasta la fecha de corte.")
							)}</h2>
							<p class="crm-historico-sub">${this.e(__("Calculado para {0} · el mes en curso va al {1}", [quien, corte]))}</p>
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
			if (this.un_modelo()) return c.modelos.slice();
			return this.estado.modo_cons ? [this.estado.modo_cons] : c.modelos.concat([c.total]);
		}

		html_consolidado() {
			const c = this.consolidado;
			if (!c || c.mensaje) return "";
			const modos = [["", this.texto_modelos()]].concat(c.modelos.map((m) => [m, __("Solo {0}", [m])]));
			const nota = c.vista_tienda
				? __(
						"Toda la tienda suma a todos los asesores: toca un monto subrayado para ver sus documentos (cada uno dice de qué asesor es). Debajo, el resumen de cada asesor; «Ver como lo ve…» abre su consolidado tal como lo ve el asesor. Montos sin IVA."
				  )
				: __(
						"Toca un monto subrayado para ver sus documentos vinculados. Facturado = facturas del mes de su tienda (empresa y marca) atribuidas por la tabla Comisiones Asesor de su orden de venta (o creadas por el asesor sin orden), no por el Sales Team. En la tienda, todas sus facturas, las venda quien las venda. Lo que un asesor vende en otra tienda se le comisiona, pero cuenta para la meta de esa tienda. Las facturas de órdenes tipo Maintenance se comisionan, pero no cuentan para ninguna meta. Montos sin IVA."
				  );
			return `
				<div class="crm-cons-cab">
					<div>
						<h2 class="crm-con-ayuda">${__("Consolidado por asesor")}${this.ayuda(nota)}</h2>
						<p class="crm-sub crm-sub-pegado">${this.e(
							this.un_modelo()
								? __("{0} · ventas {1} de cada asesor", [this.subtitulo_mes(), this.texto_modelos()])
								: __("{0} · separado por el Sales Person de cada modelo de cada asesor", [this.subtitulo_mes()])
						)}</p>
					</div>
					<div role="group" aria-label="${__("Separar por modelo de venta")}" class="crm-cons-modos" ${this.un_modelo() ? "hidden" : ""}>${modos
						.map(
							([v, l]) =>
								`<button type="button" class="crm-pildora crm-pildora-oscura crm-pildora-sm" aria-pressed="${this.estado.modo_cons === v}"
									data-accion="modo-cons" data-valor="${this.e(v)}">${this.e(l)}</button>`
						)
						.join("")}</div>
				</div>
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
				if (detalle && ["facturas", "otras", "mantenimiento", "ordenes", "cotizado", "vigentes"].includes(campo)) {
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
				// Facturas de otra tienda o marcadas «No suma a la meta»: se comisionan, no suman al avance.
			...(claves.some((k) => t.columnas[k].otras.nombres.length)
				? [
						[
							__("No suman a la meta (otra tienda o marcadas)"),
							(k, x) => celda(k, "otras", this.dinero(x.otras.monto), crm_tableros.plural(x.otras.nombres.length, __("factura"), __("facturas")), "Sales Invoice"),
						],
				  ]
				: []),
				// Facturas de órdenes tipo Maintenance: se comisionan, no cuentan para ninguna meta.
			...(claves.some((k) => t.columnas[k].mantenimiento.nombres.length)
				? [
						[
							__("Mantenimiento (no cuenta para la meta)"),
							(k, x) => celda(k, "mantenimiento", this.dinero(x.mantenimiento.monto), crm_tableros.plural(x.mantenimiento.nombres.length, __("factura"), __("facturas")), "Sales Invoice"),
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
			const estado = modo && !this.un_modelo() ? t.columnas[modo].estado : t.estado;
			const texto_estado = modo && !this.un_modelo() ? __("{0}: {1}", [modo, estado.texto]) : estado.texto;
			return `
				<div class="crm-cons-tarjeta ${t.es_tienda ? "crm-cons-tarjeta-tienda" : ""}">
					<div class="crm-cons-tarjeta-cab"><strong>${this.e(t.nombre)}</strong>${this.tag(estado, texto_estado)}${abrir}</div>
					${t.meta_anual ? crm_tableros.html_meta_anual(t.meta_anual, (m) => this.dinero(m)) : ""}
					${t.avance ? crm_tableros.html_avance(t.avance, t.nombre, (m) => this.dinero(m)) : ""}
					${t.otras_monedas && t.otras_monedas.length ? crm_tableros.html_otras_monedas(t.otras_monedas, t.nombre) : ""}
					${t.puntualidad ? crm_tableros.html_puntualidad(t.puntualidad, t.nombre) : ""}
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
								<td class="crm-izq"><a class="crm-mono" target="_blank" rel="noopener" href="/app/sales-invoice/${encodeURIComponent(f.factura)}"><strong>${this.e(f.factura)}</strong></a>
									<span class="crm-formula">${this.e(this.fecha(f.fecha))}${f.nota_de_credito ? " · " + __("nota de crédito") : ""}${f.propia ? " · " + __("sin orden") : ""}</span>
								${f.cuenta_meta ? "" : `<span class="crm-formula crm-cons-otra">${this.e(this.no_cuenta_texto(f))}</span>`}</td>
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
					<div class="crm-cons-seccion-tit crm-con-ayuda">${this.e(__("Operación de comisión · {0}", [mes]))}${this.ayuda(
						__(
							"Por cada factura: cantidad pagada × commission_rate del Sales Person ÷ 100. Cantidad pagada = net_total × (grand_total − outstanding_amount) ÷ grand_total, para quitar el IVA del saldo pendiente. La factura se atribuye al asesor por la tabla Comisiones Asesor de su orden de venta, no por el Sales Team de la factura."
						)
					)}</div>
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
				otras: docs.facturas.filter((x) => !x.cuenta_meta && x.no_cuenta_por !== "maintenance"),
				mantenimiento: docs.facturas.filter((x) => x.no_cuenta_por === "maintenance"),
				ordenes: docs.ordenes,
				cotizado: docs.cotizaciones_mes,
				vigentes: docs.cotizaciones_vigentes,
			};
			const titulos = { facturas: __("Facturas"), otras: __("No suman a la meta"), mantenimiento: __("Mantenimiento"), ordenes: __("Órdenes de venta"), cotizado: __("Cotizaciones del mes"), vigentes: __("Cotizaciones vigentes") };
			const ayudas = {
				facturas: __("Facturas del mes de la tienda (empresa y marca) atribuidas al asesor por la tabla Comisiones Asesor de su orden de venta (con su % de distribución), más las que creó sin orden de venta. En la tienda, todas sus facturas, las venda quien las venda. Son las que cuentan para la meta."),
				otras: __("Facturas del mes vendidas en otra tienda (cuentan para la meta de esa tienda) o con la casilla «No suma a la meta» marcada. Se comisionan, pero no cuentan para esta meta."),
				mantenimiento: __("Facturas del mes de órdenes de venta tipo Maintenance. No cuentan para la meta del asesor ni de la tienda, pero sí se comisionan."),
				ordenes: __("Órdenes de venta del mes separadas por su modelo de venta. Una orden cuenta para la meta cuando se factura."),
				cotizado: __("Cotizaciones enviadas en el mes, con su estado actual y la oportunidad de la que vienen."),
				vigentes: __("Cotizaciones abiertas y vigentes hoy: lo que todavía puede convertirse en orden."),
			};
			const del_modelo = (lista) => (det.modelo === c.total ? lista : lista.filter((x) => x.modelo === det.modelo));
			const ruta = { op: "opportunity", qt: "quotation", so: "sales-order", inv: "sales-invoice" };
			const chip = (nombre, tipo) =>
				nombre ? `<a class="crm-doc crm-doc-${tipo}" target="_blank" rel="noopener" href="/app/${ruta[tipo]}/${encodeURIComponent(nombre)}">${this.e(nombre)}</a>` : "";
			const estados_cot = { Open: __("Abierta"), Expired: __("Vencida"), Ordered: __("Con orden de venta"), "Partially Ordered": __("Con orden parcial"), Lost: __("Perdida") };
			const tipo_doc = { facturas: "inv", otras: "inv", mantenimiento: "inv", ordenes: "so", cotizado: "qt", vigentes: "qt" }[det.tipo];
			const fila = (x) => {
				let enlaces = "";
				let estado = "";
				let tono = "gris";
				let nota = "";
				if (["facturas", "otras", "mantenimiento"].includes(det.tipo)) {
					enlaces = chip(x.oportunidad, "op") + chip(x.cotizacion, "qt") + chip(x.orden, "so");
					estado = x.cuenta_meta ? __("Cuenta para la meta") : this.no_cuenta_texto(x);
					tono = x.cuenta_meta ? "verde" : "gris";
					nota = x.propia
						? __("Sin orden de venta: la creó el asesor")
						: __("Orden de venta {0}", [x.modelo]) + (x.distribucion !== 100 ? " · " + __("{0}% de distribución", [x.distribucion]) : "");
					if (!x.oportunidad) nota += " · " + __("sin oportunidad");
					if (this.es_otra_empresa(x.empresa)) nota += " · " + x.empresa;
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
				.filter((k) => !["otras", "mantenimiento"].includes(k) || fuente[k].length)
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
					<div role="group" aria-label="${__("Modelo de venta")}" class="crm-docs-filtros" ${this.un_modelo() ? "hidden" : ""}>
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
		// Actividad del mes (common/actividad.py): visitas, prospecciones, test drives, leads
		// y actividades contra sus metas de la Tabla de metas.
		// ------------------------------------------------------------------

		pintar_actividad() {
			this.$body.find(".crm-actividad").html(this.html_actividad());
		}

		metricas_actividad() {
			return [
				{ clave: "visitas", titulo: __("Visitas (Visit Log)"), doctype: "Visit Log", filas: "visitas", unidad: [__("visita"), __("visitas")] },
				{ clave: "prospecciones", titulo: __("Prospecciones"), doctype: "Visit Log", filas: "visitas", unidad: [__("prospección"), __("prospecciones")] },
				{ clave: "test_drives", titulo: __("Test drives"), doctype: "Test Drive", filas: "test_drives", unidad: [__("test drive"), __("test drives")] },
				{ clave: "leads", titulo: __("Leads"), doctype: "Lead", filas: "leads", unidad: [__("lead"), __("leads")] },
				{ clave: "actividades", titulo: __("Actividades de oportunidades"), doctype: "Opportunity Activity", filas: "actividades", unidad: [__("actividad"), __("actividades")] },
			];
		}

		// Métrica cuyo detalle se ve bajo las tarjetas: tarjeta i (0 = la de arriba; en la tienda,
		// 1.. = cada asesor de la tabla), métrica y subgrupo opcional ("showroom", "por_tipo:2"…).
		seleccion_actividad() {
			const tarjetas = this.actividad.actividad.tarjetas;
			const sel = this.estado.act || {};
			const def = this.metricas_actividad().find((d) => d.clave === sel.clave);
			if (!def || !(sel.i < tarjetas.length) || (sel.sub && !this.grupo_actividad(tarjetas[sel.i].metricas[sel.clave], sel.sub))) {
				this.estado.act = { i: 0, clave: "visitas", sub: "" };
			}
			return this.estado.act;
		}

		grupo_actividad(m, sub) {
			if (!sub) return m;
			const [campo, j] = sub.split(":");
			return j !== undefined ? (m[campo] || [])[Number(j)] : m[campo];
		}

		texto_subgrupo_actividad(m, sub) {
			const [campo, j] = sub.split(":");
			if (j !== undefined) return m[campo][Number(j)].valor;
			return {
				showroom: __("Showroom"),
				cotizaron: __("Pidieron cotización"),
				compraron: __("Compraron"),
				seguimiento_pasado: __("Con fecha de seguimiento ya pasada"),
			}[campo];
		}

		html_actividad() {
			const act = this.actividad;
			if (!act || act.mensaje) return "";
			const datos = act.actividad;
			const [principal, ...asesores] = datos.tarjetas;
			const nota = __(
				"Del mes de {0}, contra las metas mensuales de la Tabla de metas (Visit Log, Test Drive, Lead y Opportunity Activity). Visitas = Visit Log enviados que atendió el asesor (showroom y prospección, sin los de prueba). Test drives = enviados del asesor responsable, sin cancelados ni denegados. Leads = creados con el asesor como dueño. Actividades = las que registró en sus oportunidades. Toca una tarjeta o uno de sus números para ver abajo sus documentos.",
				[this.mes_en_texto()]
			);
			return `
				<div class="crm-cons-cab">
					<div>
						<h2 class="crm-con-ayuda">${this.e(principal.es_tienda ? __("Actividad de toda la tienda") : __("Actividad de {0}", [principal.nombre]))}${this.ayuda(nota)}</h2>
						<p class="crm-sub crm-sub-pegado">${this.e(__("{0} · comparada con el mes anterior", [this.mes_en_texto()]))}</p>
					</div>
				</div>
				<section class="crm-kpis" aria-label="${__("Actividad del mes")}">
					${this.metricas_actividad().map((m) => this.html_metrica_actividad(principal, 0, m)).join("")}
				</section>
				${datos.vista_tienda && asesores.length ? this.html_actividad_por_asesor(asesores) : ""}
				${this.html_actividad_detalle()}`;
		}

		html_metrica_actividad(tarjeta, i, def) {
			const m = tarjeta.metricas[def.clave];
			const sel = this.seleccion_actividad();
			const elegida = sel.i === i && sel.clave === def.clave;
			const boton = (texto, sub, clase = "crm-boton-texto") =>
				`<button type="button" class="${clase}" data-accion="act-detalle" data-ref="${i}:${def.clave}${sub}"
					aria-pressed="${elegida && sel.sub === sub.slice(1)}">${this.e(texto)}</button>`;
			const con_meta = m.meta !== undefined;
			const desglose = (lista, campo) =>
				lista.length ? lista.map((g, j) => boton(__("{0}: {1}", [g.valor, g.cantidad]), `:${campo}:${j}`)).join(" · ") : `<span class="crm-sub">${__("Sin registros")}</span>`;
			let detalle = "";
			if (def.clave === "visitas") {
				detalle = [
					boton(__("Showroom: {0}", [m.showroom.cantidad]), ":showroom"),
					boton(__("Pidieron cotización: {0}", [m.cotizaron.cantidad]), ":cotizaron"),
					boton(__("Compraron: {0}", [m.compraron.cantidad]), ":compraron"),
				].join(" · ");
			} else if (def.clave === "prospecciones") {
				detalle =
					desglose(m.por_resultado, "por_resultado") +
					(m.seguimiento_pasado.cantidad
						? `<div class="crm-aviso-mal">${boton(__("{0} con fecha de seguimiento ya pasada", [m.seguimiento_pasado.cantidad]), ":seguimiento_pasado")}</div>`
						: "");
			} else if (def.clave === "actividades") {
				detalle = desglose(m.por_tipo, "por_tipo");
			} else {
				detalle = desglose(m.por_estado, "por_estado");
			}
			const avance = con_meta && m.meta ? Math.min(100, Math.round((m.cantidad / m.meta) * 100)) : 0;
			return `
				<div class="crm-card crm-act-card ${elegida ? "crm-act-sel" : ""} ${con_meta && m.estado ? "crm-kpi-ritmo-" + this.e(m.estado.clave) : ""}"
					data-ref="${i}:${def.clave}">
					<div class="crm-kpi-titulo">${boton(def.titulo, "", "crm-act-titulo")}</div>
					<div class="crm-kpi-fila">
						${boton(String(m.cantidad), "", "crm-kpi-valor")}
						${con_meta && m.meta ? `<span class="crm-kpi-de">${__("de")} ${this.e(m.meta)}</span>` : ""}
						${con_meta && m.estado ? this.tag(m.estado, m.estado.texto, true) : ""}
					</div>
					${
						con_meta && m.meta
							? `<div class="crm-barra" role="img" aria-label="${this.e(__("{0}% de la meta", [m.porcentaje]))}"><div class="crm-barra-avance" style="width:${avance}%"></div></div>`
							: ""
					}
					<div class="crm-kpi-pie">${this.e(
						(con_meta ? "" : __("Sin tipo de meta en la Tabla de metas") + " · ") + __("Mes anterior: {0}", [m.anterior])
					)}</div>
					<div class="crm-kpi-pie">${detalle}</div>
				</div>`;
		}

		html_actividad_por_asesor(asesores) {
			const defs = this.metricas_actividad();
			const sel = this.seleccion_actividad();
			const celda = (t, i, def) => {
				const m = t.metricas[def.clave];
				const elegida = sel.i === i && sel.clave === def.clave;
				const meta = m.meta ? __("de {0} · {1}%", [m.meta, m.porcentaje]) : m.meta === undefined ? "" : __("sin meta");
				return `<td class="crm-der">
					<button type="button" class="crm-enlace ${elegida ? "crm-act-celda-sel" : ""}" data-accion="act-detalle" data-ref="${i}:${def.clave}"
						data-bajar="1" aria-pressed="${elegida}" title="${this.e(__("Ver el detalle abajo"))}">${this.e(m.cantidad)}</button>
					<span class="crm-sub">${this.e(meta)}</span>
					${m.estado ? this.tag(m.estado, m.estado.color, true) : ""}
				</td>`;
			};
			return `
				<div class="crm-scroll crm-mt-8">
					<table class="crm-tabla">
						<caption class="crm-sr">${__("Actividad del mes por asesor")}</caption>
						<thead><tr><th class="crm-izq">${__("Asesor")}</th>${defs.map((d) => `<th class="crm-der">${this.e(d.titulo)}</th>`).join("")}</tr></thead>
						<tbody>
							${asesores
								.map((t, k) => `<tr><td class="crm-izq">${this.e(t.nombre)}</td>${defs.map((d) => celda(t, k + 1, d)).join("")}</tr>`)
								.join("")}
						</tbody>
					</table>
				</div>`;
		}

		// Documentos de la métrica elegida, bajo las tarjetas. Cada fila abre su documento.
		html_actividad_detalle() {
			const datos = this.actividad.actividad;
			const sel = this.seleccion_actividad();
			const t = datos.tarjetas[sel.i];
			const def = this.metricas_actividad().find((d) => d.clave === sel.clave);
			const m = t.metricas[sel.clave];
			const grupo = this.grupo_actividad(m, sel.sub);
			const nombres = new Set(grupo.nombres);
			const filas = (datos.filas[def.filas] || []).filter((x) => nombres.has(x.name));
			const corte = crm_tableros.cortar_lista(filas, { limite: crm_tableros.FILAS_ACTIVIDAD, holgura: 0, ampliada: !!sel.ampliada });
			const hoy = frappe.datetime.get_today();
			const doc = (x) =>
				`<a class="crm-doc crm-doc-op" target="_blank" rel="noopener" href="/app/${frappe.router.slug(def.doctype)}/${encodeURIComponent(x.name)}">${this.e(x.name)}</a>`;
			const texto = (v) => (v ? `<span class="crm-act-texto">${this.e(v)}</span>` : `<span class="crm-sub">—</span>`);
			const si_no = (v) => (v ? this.e(v) : `<span class="crm-sub">—</span>`);
			const col = (titulo, celda, clase = "") => ({ titulo, celda, clase });
			const columnas = {
				visitas: [
					col(__("Tipo"), (x) => si_no(x.tipo || __("Showroom"))),
					col(__("Origen / empresa"), (x) => si_no(x.empresa || x.origen)),
					col(__("Comentario"), (x) => texto(x.comentario)),
					col(__("¿Pidió cotización?"), (x) => si_no(x.pidio_cotizacion)),
					col(__("¿Compró?"), (x) => si_no(x.cliente_compro)),
				],
				prospecciones: [
					col(__("Empresa"), (x) => si_no(x.empresa)),
					col(__("Objetivo"), (x) => si_no(x.objetivo)),
					col(__("Resultado"), (x) => si_no(x.resultado)),
					col(__("Seguimiento"), (x) =>
						x.seguimiento
							? `<span class="${x.seguimiento < hoy ? "crm-act-vencido" : ""}">${this.e(this.fecha(x.seguimiento))}${
									x.seguimiento < hoy ? " · " + __("ya pasó") : ""
							  }</span>`
							: `<span class="crm-sub">—</span>`
					, "crm-nowrap"),
					col(__("Próximos pasos"), (x) => texto(x.proximos_pasos)),
				],
				test_drives: [
					col(__("Cliente"), (x) => si_no(x.cliente)),
					col(__("Estado"), (x) => si_no(x.estado)),
					col(__("Cotización"), (x) =>
						x.cotizacion
							? `<a class="crm-doc crm-doc-qt" target="_blank" rel="noopener" href="/app/quotation/${encodeURIComponent(x.cotizacion)}">${this.e(x.cotizacion)}</a>`
							: `<span class="crm-sub">—</span>`
					),
				],
				leads: [
					col(__("Nombre"), (x) => si_no(x.nombre)),
					col(__("Empresa"), (x) => si_no(x.empresa)),
					col(__("Estado"), (x) => si_no(x.estado)),
					col(__("Origen"), (x) => si_no(x.origen)),
				],
				actividades: [
					col(__("Oportunidad"), (x) =>
						x.oportunidad
							? `<a class="crm-doc crm-doc-op" target="_blank" rel="noopener" href="/app/opportunity/${encodeURIComponent(x.oportunidad)}">${this.e(
									x.oportunidad
							  )}</a>${x.cliente ? `<span class="crm-doc-nota">${this.e(x.cliente)}</span>` : ""}`
							: `<span class="crm-sub">—</span>`
					),
					col(__("Tipo"), (x) => si_no(x.tipo)),
					col(__("Comentario"), (x) => texto(x.comentario)),
					col(__("Próximo contacto"), (x) => (x.proximo_contacto ? this.e(this.fecha(x.proximo_contacto)) : `<span class="crm-sub">—</span>`), "crm-nowrap"),
				],
			}[sel.clave];
			const todas = [col(__("Documento"), doc), col(__("Fecha"), (x) => this.e(this.fecha(x.fecha)), "crm-nowrap")]
				.concat(t.es_tienda ? [col(__("Asesor"), (x) => this.e(x.asesor))] : [])
				.concat(columnas);
			const filtro = sel.sub ? this.texto_subgrupo_actividad(m, sel.sub) : "";
			const titulo = __("{0} de {1}", [def.titulo, t.es_tienda ? __("toda la tienda") : t.nombre]);
			const resumen = crm_tableros.plural(filas.length, def.unidad[0], def.unidad[1]) + " · " + this.mes_en_texto();
			const nota_td =
				sel.clave === "test_drives" && !sel.sub ? " · " + __("sin cancelados ni denegados (búscalos por su estado en la tarjeta)") : "";
			return `
				<div class="crm-docs crm-act-detalle">
					<div class="crm-docs-cab">
						<div>
							<h3>${this.e(titulo)}</h3>
							<p>${this.e(resumen + nota_td)}</p>
						</div>
						<div class="crm-act-botones">
							${
								filtro
									? `<span class="crm-tag crm-tag-gris crm-tag-sm">${this.e(__("Filtro: {0}", [filtro]))}</span>
										<button type="button" class="crm-boton-texto" data-accion="act-detalle" data-ref="${sel.i}:${sel.clave}">${__("Quitar filtro")}</button>`
									: ""
							}
							<button type="button" class="crm-boton-texto" data-accion="act-erp">${__("Ver lista completa")}</button>
						</div>
					</div>
					${
						filas.length
							? `<div class="crm-scroll crm-mt-8">
								<table class="crm-tabla crm-tabla-docs">
									<caption class="crm-sr">${this.e(titulo)}</caption>
									<thead><tr>${todas.map((c) => `<th class="${c.clase}">${this.e(c.titulo)}</th>`).join("")}</tr></thead>
									<tbody>${corte.visibles.map((x) => `<tr>${todas.map((c) => `<td class="${c.clase}">${c.celda(x)}</td>`).join("")}</tr>`).join("")}</tbody>
								</table>
							</div>
							${
								corte.cortable
									? `<button type="button" class="crm-columna-mas crm-mt-8" data-accion="act-ver-mas" aria-expanded="${!!sel.ampliada}">
										<span>${this.e(sel.ampliada ? __("Ver menos") : __("Ver {0} más", [corte.ocultas.length]))}<span class="crm-sr"> · ${this.e(titulo)}</span></span>
									</button>`
									: ""
							}`
							: `<p class="crm-sub crm-mt-8">${this.e(__("Sin registros este mes."))}</p>`
					}
				</div>`;
		}

		elegir_actividad(ref, bajar) {
			const [i, clave, ...sub] = ref.split(":");
			this.estado.act = { i: Number(i), clave, sub: sub.join(":") };
			this.pintar_actividad();
			if (bajar) {
				const $d = this.$body.find(".crm-act-detalle");
				if ($d.length) $d[0].scrollIntoView({ behavior: "smooth", block: "start" });
			}
		}

		// Registros que forman un número de las vistas del mes (para abrir la lista de ERPNext).
		nombres_de_vistas(clave) {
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
			return null;
		}

		// Botones del consolidado (modo, comisión y documentos vinculados).
		accion_vistas(nombre, $t) {
			const valor = $t.attr("data-valor");
			const acciones = {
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
					"act-detalle": () => this.elegir_actividad($t.attr("data-ref"), $t.attr("data-bajar")),
					"act-ver-mas": () => {
						const sel = this.seleccion_actividad();
						sel.ampliada = !sel.ampliada;
						this.pintar_actividad();
						const $d = this.$body.find(".crm-act-detalle");
						if (sel.ampliada) $d.find(".crm-columna-mas")[0]?.focus({ preventScroll: true });
						else if ($d.length) $d[0].scrollIntoView({ behavior: "smooth", block: "start" });
					},
					"act-erp": () => {
						const sel = this.seleccion_actividad();
						const m = this.actividad.actividad.tarjetas[sel.i].metricas[sel.clave];
						const def = this.metricas_actividad().find((d) => d.clave === sel.clave);
						crm_tableros.abrir_lista(def.doctype, this.grupo_actividad(m, sel.sub).nombres);
					},
			};
			if (acciones[nombre]) acciones[nombre]();
		}
	};


// ----------------------------------------------------------------------
// Barra de avance de la meta, comisión y bono por sobrecumplimiento (common/avance.py).
// Azul: facturado hasta la meta; naranja: lo que pasa de la meta. Marcas en la meta y en el
// doble de la meta. Cada color va con su texto.
// ----------------------------------------------------------------------
// Puntualidad del mes (common/puntualidad.py): resumen y días con incidencia del reporte de RR. HH.
crm_tableros.html_puntualidad = (p, nombre) => {
	const e = crm_tableros.esc;
	const fecha = (f) => (f ? frappe.datetime.str_to_user(f) : "");
	const titulo = `<div class="crm-kpi-titulo">${e(__("Puntualidad del mes · {0}", [nombre]))}</div>`;
	const abrir = p.puede_abrir && p.url
		? `<a class="crm-pu-abrir" href="${e(p.url)}" target="_blank" rel="noopener">${__("Abrir reporte completo")}</a>`
		: "";
	let cuerpo;
	if (p.error) {
		cuerpo = `<p class="crm-kpi-pie">${e(p.error)}</p>`;
	} else if (p.sin_horario) {
		cuerpo = `<p class="crm-kpi-pie">${e(__("Sin horario asignado para este periodo en «Horario Asesor»."))}</p>`;
	} else {
		// El color acompaña al texto: un conteo en cero no se pinta aunque el reporte lo marque en rojo.
		const chips = p.resumen
			.map((s) => {
				const valor = s.tipo === "Percent" ? `${s.valor}%` : s.valor;
				const color = s.tipo === "Percent" || Number(s.valor) > 0 ? s.indicador : "";
				return `<div class="crm-pu-chip ${color ? `crm-pu-${e(color)}` : ""}"><span>${e(s.etiqueta)}</span><strong>${e(valor)}</strong></div>`;
			})
			.join("");
		const dias = p.incidencias.length
			? `<details class="crm-av-detalle">
				<summary>${e(__("Ver días con incidencia ({0})", [p.incidencias.length]))}</summary>
				<table class="crm-tabla">
					<thead><tr><th>${__("Fecha")}</th><th>${__("Entrada")}</th><th>${__("Salida")}</th><th class="crm-der">${__("Min. tarde")}</th><th>${__("Incidencias")}</th></tr></thead>
					<tbody>${p.incidencias
						.map(
							(d) => `<tr>
						<td>${e(fecha(d.fecha))} <small>${e(d.dia)}</small></td>
						<td>${e(d.entrada_prog)} → ${e(d.entrada_real)}</td>
						<td>${e(d.salida_prog)} → ${e(d.salida_real)}</td>
						<td class="crm-der crm-num">${e(d.min_tarde || "")}</td>
						<td>${e(d.incidencias)}</td></tr>`
						)
						.join("")}</tbody>
				</table>
			</details>`
			: `<p class="crm-kpi-pie">${__("Sin incidencias en el periodo.")}</p>`;
		cuerpo = `<div class="crm-pu-chips">${chips}</div>${dias}`;
	}
	return `
		<section class="crm-card crm-puntualidad" aria-label="${e(__("Puntualidad de {0}", [nombre]))}">
			<div class="crm-av-cabeza">${titulo}<span class="crm-kpi-pie">${e(__("Del {0} al {1}", [fecha(p.desde), fecha(p.hasta)]))} ${abrir}</span></div>
			${cuerpo}
		</section>`;
};

// Meta anual de la tienda en la tarjeta del jefe de tienda, que no tiene meta propia
// (common/consolidado.py: _meta_anual). Ventas de toda la tienda en el año contra la suma
// de sus metas mensuales.
crm_tableros.html_meta_anual = (m, dinero) => {
	const e = crm_tableros.esc;
	const fecha = (f) => frappe.datetime.str_to_user(f);
	const ancho = m.meta > 0 ? Math.max(0, Math.min(100, (m.vendido / m.meta) * 100)) : 0;
	const pct = m.porcentaje == null ? "—" : `${m.porcentaje}%`;
	const estado = !m.meta
		? __("Sin metas de la tienda cargadas para {0}.", [m.anio])
		: m.falta > 0
			? __("Faltan {0} para la meta anual", [dinero(m.falta)])
			: __("¡Meta anual cumplida!");
	return `
		<section class="crm-card crm-meta-anual" aria-label="${e(__("Meta anual de la tienda {0}", [m.anio]))}">
			<div class="crm-av-cabeza">
				<div class="crm-kpi-titulo">${e(__("Meta anual de la tienda · {0}", [m.anio]))}</div>
				<span class="crm-kpi-pie">${e(__("Ventas sin IVA del {0} al {1}", [fecha(m.desde), fecha(m.hasta)]))}</span>
			</div>
			<div class="crm-av-fila">
				<span class="crm-av-subtitulo">${__("Vendido en el año")}</span>
				<span><strong>${e(dinero(m.vendido))}</strong> = ${e(pct)} ${__("de {0}", [dinero(m.meta)])}</span>
			</div>
			<div class="crm-av-barra" role="img" aria-label="${e(__("{0} vendido, {1} de la meta anual de {2}", [dinero(m.vendido), pct, dinero(m.meta)]))}">
				<span class="crm-av-azul" style="width:${ancho}%"></span>
			</div>
			<div class="crm-av-leyenda"><strong>${e(estado)}</strong></div>
		</section>`;
};

// Ventas del mes en otro país (otra moneda; common/consolidado.py: _otras_monedas). Se ven
// con su comisión, pero no suman a la meta de este tablero: se comisionan en su país.
crm_tableros.html_otras_monedas = (grupos, nombre) => {
	const e = crm_tableros.esc;
	const fecha = (f) => frappe.datetime.str_to_user(f);
	return grupos
		.map((g) => {
			const dinero = (m) => crm_tableros.dinero(m, g.moneda);
			const tiendas = g.tiendas.length ? ` (${g.tiendas.join(", ")})` : "";
			const filas = g.facturas
				.map(
					(f) => `<tr>
					<td><a href="/app/sales-invoice/${encodeURIComponent(f.name)}" target="_blank" rel="noopener">${e(f.name)}</a></td>
					<td>${e(fecha(f.fecha))}</td>
					<td>${e(f.cliente || "")}</td>
					<td>${e(f.sales_person || "")}</td>
					<td class="crm-der crm-num">${e(dinero(f.monto))}</td>
					<td class="crm-der crm-num">${e(dinero(f.por_cobrar))}</td>
					<td class="crm-der crm-num">${e(f.tasa ? `${f.tasa}%` : "—")}</td></tr>`
				)
				.join("");
			return `
		<section class="crm-card crm-otras-monedas" aria-label="${e(__("Ventas en {0} de {1}", [g.lugar, nombre]))}">
			<div class="crm-av-cabeza">
				<div class="crm-kpi-titulo">${e(__("Ventas en {0}{1}", [g.lugar, tiendas]))}</div>
				<span class="crm-kpi-pie">${e(__("No suman a la meta de esta tienda; se comisionan en {0}.", [g.lugar]))}</span>
			</div>
			<dl class="crm-av-montos">
				<div><dt>${__("Facturado del mes (sin IVA)")}</dt><dd>${e(dinero(g.facturado))}</dd></div>
				<div><dt>${__("Cobrado")}</dt><dd>${e(dinero(g.cobrado))}</dd></div>
				<div><dt>${__("Comisión de lo cobrado")}</dt><dd>${e(dinero(g.comision))}</dd></div>
				<div><dt>${__("Comisión cuando se cobre el resto")}</dt><dd>${e(dinero(g.comision_por_cobrar))}</dd></div>
			</dl>
			<details class="crm-av-detalle">
				<summary>${e(__("Ver facturas ({0})", [g.facturas.length]))}</summary>
				<table class="crm-tabla">
					<thead><tr><th>${__("Factura")}</th><th>${__("Fecha")}</th><th>${__("Cliente")}</th><th>${__("Sales Person")}</th><th class="crm-der">${__("Monto sin IVA")}</th><th class="crm-der">${__("Por cobrar")}</th><th class="crm-der">${__("% comisión")}</th></tr></thead>
					<tbody>${filas}</tbody>
				</table>
			</details>
		</section>`;
		})
		.join("");
};

crm_tableros.html_avance = (av, nombre, dinero) => {
	const e = crm_tableros.esc;
	const pct = (n) => (n == null ? "—" : `${Math.round(n)}%`);
	const tasas = (lista) => (lista.length ? lista.map((t) => `${t}%`).join(" / ") : "—");

	let facturacion = "";
	if (av.meta > 0) {
		const escala = Math.max(av.doble_meta, av.facturado) || 1;
		const ancho = (n) => Math.max(0, Math.min(100, (n / escala) * 100));
		const hasta_meta = Math.min(av.facturado, av.meta);
		const estado = av.excedente > 0
			? __("Te pasaste {0} de tu meta", [dinero(av.excedente)])
			: av.falta > 0
				? __("Te faltan {0} para tu meta", [dinero(av.falta)])
				: __("Llegaste exacto a tu meta");
		facturacion = `
			<div class="crm-av-bloque">
				<div class="crm-av-fila">
					<span class="crm-av-subtitulo">${__("Facturado del mes (sin IVA)")}</span>
					<span><strong>${e(dinero(av.facturado))}</strong> = ${e(pct(av.porcentaje))} ${__("de la meta")}</span>
				</div>
				<div class="crm-av-barra" role="img" aria-label="${e(__("{0} facturado, {1} de la meta de {2}", [dinero(av.facturado), pct(av.porcentaje), dinero(av.meta)]))}">
					<span class="crm-av-azul" style="width:${ancho(hasta_meta)}%"></span>
					<span class="crm-av-naranja" style="left:${ancho(av.meta)}%;width:${ancho(av.excedente)}%"></span>
					<span class="crm-av-marca" style="left:${ancho(av.meta)}%"></span>
					<span class="crm-av-marca crm-av-marca-doble" style="left:${ancho(av.doble_meta)}%"></span>
				</div>
				<div class="crm-av-escala">
					<span style="left:${ancho(av.meta)}%">${__("Meta")} ${e(dinero(av.meta))}</span>
					<span style="left:${ancho(av.doble_meta)}%">${__("Doble")} ${e(dinero(av.doble_meta))}</span>
				</div>
				<div class="crm-av-leyenda">
					<span><i class="crm-av-punto crm-av-azul"></i>${__("Hasta la meta")}</span>
					<span><i class="crm-av-punto crm-av-naranja"></i>${__("Sobre la meta")}</span>
					<strong>${e(estado)}</strong>
				</div>
			</div>`;
	}

	const total = av.total || 0;
	// Escala: lo que recibirá en el mes cuando se cobre todo lo facturado (comisión + bono).
	const maximo = Math.max(total, av.total_mes || 0);
	const parte = (n) => (maximo > 0 ? Math.max(0, Math.min(100, (n / maximo) * 100)) : 0);
	const nota_bono = av.excedente_valido > 0
		? __("excedente {0} × tu tasa, según lo cobrado", [dinero(av.excedente_valido)])
		: __("al pasar tu meta, el excedente vuelve a comisionar");
	const con_meta = av.meta > 0;
	const por_cobrar = (av.comision_por_cobrar || 0) + (av.bono_por_cobrar || 0);
	// Sin meta no hay bono: solo la comisión. La barra se muestra cuando ya hay algo cobrado.
	const barra = total > 0 || con_meta
		? `<div class="crm-av-barra" role="img" aria-label="${e(__("Comisión {0} más bono {1}", [dinero(av.comision), dinero(av.bono)]))}">
				<span class="crm-av-azul" style="width:${parte(av.comision)}%"></span>
				<span class="crm-av-naranja" style="left:${parte(av.comision)}%;width:${parte(av.bono)}%"></span>
			</div>`
		: "";
	const pie_por_cobrar = con_meta
		? __("Además, {0} de comisión y {1} de bono cuando se cobre lo que ya facturaste.", [dinero(av.comision_por_cobrar), dinero(av.bono_por_cobrar)])
		: __("Además, {0} de comisión cuando se cobre lo que ya facturaste.", [dinero(av.comision_por_cobrar)]);
	const todas_las_tasas = [...new Set(av.por_sales_person.flatMap((s) => s.tasas))].sort();
	const recibes = `
		<div class="crm-av-bloque">
			<div class="crm-av-fila">
				<span class="crm-av-subtitulo">${__("Lo que recibís este mes")}</span>
				<span><strong>${e(dinero(total))}</strong></span>
			</div>
			${barra}
			<div class="crm-av-escala"><span style="left:100%">${__("Cuando se cobre todo")} ${e(dinero(maximo))}</span></div>
			<dl class="crm-av-montos">
				<div><dt><i class="crm-av-punto crm-av-azul"></i>${__("Comisión")} <small>(${e(tasas(todas_las_tasas))} ${__("sobre lo cobrado")})</small></dt><dd>${e(dinero(av.comision))}</dd></div>
				${con_meta ? `<div><dt><i class="crm-av-punto crm-av-naranja"></i>${__("Bono por sobrecumplimiento")} <small>(${e(nota_bono)})</small></dt><dd>${e(dinero(av.bono))}</dd></div>` : ""}
				<div class="crm-av-total"><dt>${__("Total")}</dt><dd>${e(dinero(total))}</dd></div>
			</dl>
			${por_cobrar > 0 ? `<div class="crm-kpi-pie">${e(pie_por_cobrar)}</div>` : ""}
			${con_meta ? `<div class="crm-kpi-pie">${e(__("El excedente cuenta hasta el doble de tu meta: bono máximo {0}.", [dinero(av.bono_maximo)]))}</div>` : ""}
		</div>`;

	const detalle = av.por_sales_person.length > 1
		? `<details class="crm-av-detalle">
			<summary>${__("Ver por Sales Person")}</summary>
			<table class="crm-tabla">
				<thead><tr><th>${__("Sales Person")}</th><th class="crm-der">${__("Meta")}</th><th class="crm-der">${__("Facturado")}</th><th class="crm-der">%</th><th class="crm-der">${__("% comisión")}</th><th class="crm-der">${__("Comisión")}</th><th class="crm-der">${__("Bono")}</th></tr></thead>
				<tbody>${av.por_sales_person
					.map(
						(s) => `<tr>
					<td>${e(s.sales_person)}${s.modelo ? ` <small>· ${e(s.modelo)}</small>` : ""}</td>
					<td class="crm-der crm-num">${e(dinero(s.meta))}</td>
					<td class="crm-der crm-num">${e(dinero(s.facturado))}</td>
					<td class="crm-der crm-num">${e(pct(s.porcentaje))}</td>
					<td class="crm-der crm-num">${e(tasas(s.tasas))}</td>
					<td class="crm-der crm-num">${e(dinero(s.comision))}</td>
					<td class="crm-der crm-num">${e(dinero(s.bono))}</td></tr>`
					)
					.join("")}</tbody>
			</table>
			<p class="crm-kpi-pie">${__("El bono oficial se calcula con la meta combinada; el bono por Sales Person es solo referencia.")}</p>
		</details>`
		: "";

	return `
		<section class="crm-card crm-avance" aria-label="${e(__("Avance de la meta de {0}", [nombre]))}">
			<div class="crm-av-cabeza">
				<div class="crm-kpi-titulo">${e(con_meta ? __("Avance de la meta · {0}", [nombre]) : __("Tu comisión del mes · {0}", [nombre]))}</div>
				<p class="crm-av-mensaje" aria-live="polite">${e(av.mensaje)}</p>
			</div>
			<div class="crm-av-cuerpo">${facturacion}${recibes}</div>
			${detalle}
		</section>`;
};
