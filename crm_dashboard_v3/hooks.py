# Alias con «_»: Frappe trata como hook todo nombre público de este módulo.
import hashlib as _hashlib
from pathlib import Path as _Path

app_name = "crm_dashboard_v3"
app_title = "CRM Dashboard V3"
app_publisher = "Kreatech"
app_description = "Tableros CRM para asesores de Retail y Proyectos"
app_email = "agonzalez@creative-latam.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "crm_dashboard_v3",
# 		"logo": "/assets/crm_dashboard_v3/logo.png",
# 		"title": "CRM Dashboard V3",
# 		"route": "/crm_dashboard_v3",
# 		"has_permission": "crm_dashboard_v3.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# Plantilla común de los tableros CRM: debe estar cargada antes que el script de
# cada página (crm-proyectos hereda de crm_tableros.TableroBase).
#
# Las URLs llevan ?v=<huella del contenido>: nginx sirve /assets con caché larga y, sin
# versión, el navegador puede seguir usando un common.js viejo junto a un crm_proyectos.js
# nuevo (este llega dentro del documento Page, no por URL) y la página queda en blanco.
# La huella cambia sola cuando cambia el archivo; Frappe recalcula los hooks al limpiar
# caché (bench migrate / bench clear-cache), así que no hay versión que subir a mano.
_ASSETS_COMUNES = _Path(__file__).resolve().parent / "public"


def _con_version(ruta_publica):
	"""URL de /assets/crm_dashboard_v3/<ruta_publica> con ?v= según el contenido del archivo."""
	try:
		huella = _hashlib.md5((_ASSETS_COMUNES / ruta_publica).read_bytes(), usedforsecurity=False).hexdigest()[:10]
	except OSError:
		# Sin el archivo (p. ej. instalación incompleta) la URL queda sin versión, como antes.
		return f"/assets/crm_dashboard_v3/{ruta_publica}"
	return f"/assets/crm_dashboard_v3/{ruta_publica}?v={huella}"


app_include_css = _con_version("css/crm_tableros/common.css")
app_include_js = _con_version("js/crm_tableros/common.js")

# include js, css files in header of web template
# web_include_css = "/assets/crm_dashboard_v3/css/crm_dashboard_v3.css"
# web_include_js = "/assets/crm_dashboard_v3/js/crm_dashboard_v3.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "crm_dashboard_v3/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "crm_dashboard_v3/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "crm_dashboard_v3.utils.jinja_methods",
# 	"filters": "crm_dashboard_v3.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "crm_dashboard_v3.install.before_install"
# after_install = "crm_dashboard_v3.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "crm_dashboard_v3.uninstall.before_uninstall"
# after_uninstall = "crm_dashboard_v3.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "crm_dashboard_v3.utils.before_app_install"
# after_app_install = "crm_dashboard_v3.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "crm_dashboard_v3.utils.before_app_uninstall"
# after_app_uninstall = "crm_dashboard_v3.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "crm_dashboard_v3.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"crm_dashboard_v3.tasks.all"
# 	],
# 	"daily": [
# 		"crm_dashboard_v3.tasks.daily"
# 	],
# 	"hourly": [
# 		"crm_dashboard_v3.tasks.hourly"
# 	],
# 	"weekly": [
# 		"crm_dashboard_v3.tasks.weekly"
# 	],
# 	"monthly": [
# 		"crm_dashboard_v3.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "crm_dashboard_v3.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "crm_dashboard_v3.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "crm_dashboard_v3.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["crm_dashboard_v3.utils.before_request"]
# after_request = ["crm_dashboard_v3.utils.after_request"]

# Job Events
# ----------
# before_job = ["crm_dashboard_v3.utils.before_job"]
# after_job = ["crm_dashboard_v3.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"crm_dashboard_v3.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


# Tableros CRM
# ------------

after_install = "crm_dashboard_v3.crm_tableros.common.campos.crear_campos"
after_migrate = ["crm_dashboard_v3.crm_tableros.common.campos.crear_campos"]

doc_events = {
	"Opportunity": {
		"validate": "crm_dashboard_v3.crm_tableros.common.eventos.validar_oportunidad",
		"after_insert": "crm_dashboard_v3.crm_tableros.common.eventos.estado_inicial",
	},
	"Quotation": {
		"on_submit": "crm_dashboard_v3.crm_tableros.common.eventos.avanzar_con_cotizacion",
	},
	"Sales Order": {
		"on_submit": "crm_dashboard_v3.crm_tableros.common.eventos.sincronizar_ganadas_desde_orden",
	},
	# Venta POS cancelada o devuelta después de ganar: comentario en la oportunidad (no se modifica).
	# Además, toda factura enviada o cancelada avisa a los tableros abiertos (barra de avance).
	"Sales Invoice": {
		"on_submit": [
			"crm_dashboard_v3.crm_tableros.common.venta_pos.avisar_devolucion",
			"crm_dashboard_v3.crm_tableros.common.eventos.avisar_tableros_venta",
		],
		"on_cancel": [
			"crm_dashboard_v3.crm_tableros.common.venta_pos.avisar_cancelacion",
			"crm_dashboard_v3.crm_tableros.common.eventos.avisar_tableros_venta",
		],
	},
}
