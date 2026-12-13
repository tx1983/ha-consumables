"""Constants for tracking consumables."""

DOMAIN = "consumables"
ITEM_TYPE = "consumable"
PRODUCT_TYPE = "product"
# An entry of this kind is a product category: it holds products only.
CONF_KIND = "kind"
KIND_CATALOG = "catalog"
CONF_CATEGORY = "category"
OZON = "ozon"
PEREKRESTOK = "perekrestok"
# Stores and the product field with the store's own code.
STORE_CODES = {OZON: "ozon_sku", PEREKRESTOK: "perekrestok_plu"}
MANUAL = "manual"
ASK = "ask"
# The unit is replaced by date, whatever its condition.
LIFETIME = "lifetime"
# So many pieces go every week.
SCHEDULE = "schedule"
# Each new value of a sensor, such as "last session", is one use.
USES = "uses"
# Modes without a sensor.
UNSENSED = (MANUAL, ASK, LIFETIME, SCHEDULE)
# Modes where a person tells that a new unit was opened.
OPENED_BY_HAND = (*UNSENSED, USES)
RESET = "reset"
RISE = "rise"
# A week of scheduled use is written off on Sunday at this hour.
WEEK_DONE_HOUR = 21
# By default the week's use is written off on Sunday evening.
DEFAULT_WRITE_OFF_DAYS = ("sun",)
DEFAULT_WRITE_OFF_TIME = "21:00:00"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Uses closer together than this are one use reported twice.
SAME_USE_SECONDS = 60
MAX_STOCK = 10000
# What a store says about an order.
ORDERED = "ordered"
RECEIVED = "received"
CANCELLED = "cancelled"
# Orders that are over, kept so that they are not counted again.
KEEP_ORDERS = 50
MAX_LIFETIME_DAYS = 3650
# A purchase is due this many days before the replace-by date.
PURCHASE_LEAD_DAYS = 7
# How many past units the service life is learned from, and the shortest that counts.
LEARN_UNITS = 3
LEARN_MIN_DAYS = 3
# Options of the main entry: where, when and with what link to send questions.
CONF_NOTIFY = "notify"
CONF_NOTIFY_TIME = "notify_time"
CONF_NOTIFY_URL = "notify_url"
# Tell when an order may be picked up; off unless chosen.
CONF_NOTIFY_PICKUP = "notify_pickup"
CONF_TASKS_LIST = "tasks_list"
DEFAULT_NOTIFY_TIME = "20:00:00"
POSTPONE_DAYS = 14
