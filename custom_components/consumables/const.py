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
# Modes without a resource sensor.
UNSENSED = (MANUAL, ASK)
RESET = "reset"
RISE = "rise"
MAX_STOCK = 10000
MAX_LIFETIME_DAYS = 3650
# A purchase is due this many days before the replace-by date.
PURCHASE_LEAD_DAYS = 7
# How many past units the service life is learned from, and the shortest that counts.
LEARN_UNITS = 3
LEARN_MIN_DAYS = 3
