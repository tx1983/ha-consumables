# Consumables for Home Assistant

A custom Home Assistant integration that tracks unopened stock, monitors the remaining resource of installed consumables, and adds replacements to the built-in Shopping List.

Инструкция на русском: [README.ru.md](README.ru.md).

## Features

- **Stock on hand.** Track unopened units separately from the remaining resource of the one in use.
- **Replacement detection.** Use a reset button with sensor confirmation, an increase in the resource sensor, or manual confirmation.
- **Automatic shopping.** Add a purchase when stock runs out and, for items with a resource sensor, the remaining value falls below the purchase threshold.
- **Service life.** Optionally set a service life in days, such as 90 for a toothbrush head. Each replacement sets a replace-by date, and a purchase is requested **Buy this many days before replacement** days before it (7 by default) when stock is empty.
- **No spare, no sensor.** For something like a large shampoo bottle, report that it is running low with a button or by voice. The integration learns how long a unit lasts and tells you when it is time to check.
- **Products and stores.** List what you buy and the only stores that may sell it. Products work with or without stock tracking.
- **Pack sizes.** Checking off a tracked purchase adds the pieces it brought to stock: the number a store integration reports for the pack it ordered, or one replacement if it reports none. Unchecking the same item reverses its stock increase.
- **Pieces per replacement.** Stock is counted in replacements. Mop pads fitted as a pair use 2 pieces per replacement, so a pack of 2 adds one.
- **Codes in priority order.** A product can have several Ozon SKUs or Perekrestok PLUs; store integrations try them in order.
- **Configuration through the UI.** Add multiple consumables to one integration. English and Russian translations are included.

## Installation

This release targets Home Assistant 2026.12.1 and uses its built-in **Shopping list** integration.

### HACS (custom repository)

These steps apply once the integration is published on GitHub with the metadata and assets required by HACS. For a local copy, use the manual installation below. [HACS integration requirements](https://www.hacs.xyz/docs/publish/integration/)

1. Open HACS, click the three-dot menu and choose **Custom repositories**.
2. Enter the GitHub repository URL and select the **Integration** category.
3. Install **Consumables** and restart Home Assistant.

### Manual

1. Copy `custom_components/consumables` into your Home Assistant `<config>/custom_components/` directory.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration** and search for **Consumables**.
2. Select the built-in shopping list.
3. Open the integration and click **Add consumable**. Enter its name, shopping list title, desired pack size, pieces per replacement, and current unopened stock.
4. Choose how to record replacements.

| Mode | When to use it | What to configure |
| --- | --- | --- |
| Manual confirmation | You open a bottle or fit a replacement without a reliable sensor signal. | Press **Opened a new unit** each time you take one from stock. A purchase is requested at zero stock. |
| I report it or get asked | You keep no spare and there is no sensor, such as a large bottle of shampoo. | Press **Running low**, or say so by voice. Nothing is bought at zero stock by itself. Enter a service life to be asked in time. |
| By date | Replaced after a fixed time, such as a water filter. | Enter the service life. The purchase is requested **Buy this many days before replacement** days (7 by default) before **Replace by**, without a question. Press **Opened a new unit** after replacing it. |
| By week | The use is known in advance, such as washing capsules. | Enter pieces per week: `1`, or `1, 2` for one and two in turn. Written off on the chosen days and time, one piece a day, the rest on the last day (by default all on Sunday at 21:00); missed write-offs are caught up. |
| By uses | Uses matter, not days, such as 90 brushings. | Pick a sensor that gets a new value after each use, how many uses one unit lasts and when to buy. Press **Opened a new unit** after replacing it. |
| Reset and resource recovery | You press a button to reset a device's resource reading after fitting a new part. | Select the sensor and reset button. Set the purchase threshold, the minimum reading for a new part, and the minimum increase that confirms a replacement. |
| Increase in remaining resource | The device increases the sensor reading when you fit a new part. | Select the sensor and set the same three thresholds. |

Set thresholds in the sensor's own units. If the reading is stored in a numeric sensor attribute, enter its name in **Numeric sensor attribute**. Use a distinct shopping list title for each consumable.

Optionally, enter a **Service life, days**. Each detected replacement then sets **Replace by** to that many days ahead. When you first enable it, the unit in use is treated as new; correct **Replace by** if it is older. With empty stock, the purchase is requested that many days before the date, even if the resource reading is still high. Without a service life you can still set **Replace by** by hand; the next replacement clears it.

To order an exact item in a store, pick a **Product** for the consumable: store codes are set on products only.

**Desired pack size for ordering** only tells a store integration which pack to order, for example 8 rolls; it is not added to stock. **Pieces per replacement** is how many pieces one replacement uses, usually 1. **Buy when spares drop to** orders early, for example at 6 left from a pack of 60 capsules; 0 waits for the last spare. **Unopened stock** counts replacements: a purchase adds its pieces divided by pieces per replacement, rounded down.

In the **I report it or get asked** mode, **Runs out soon** turns on that many days before **Replace by**. If you pick people, labels or phones under **Configure**, a notification then asks whether the unit is really running low; the purchase is added only after you confirm. The same setting sends reminders for the **By date** mode. Press **Opened a new unit** when you start the next one. From then on, the service life is the average of the last three units.

To also get a task, pick a to-do list (for example Google Tasks) under **Configure → To-do list for replacement tasks**. Seven days before **Replace by** it gets a task «🔧 Replace: …» due that day; the due date follows changes of **Replace by**, and **Opened a new unit** closes the task. A task you close or delete yourself is not made again for the same date. Leave the field empty for no tasks (the default).

## Products

Click **Add product** to describe something you buy: its name, other names you use in the shopping list, the stores where it may be bought, and its codes in each store. Several codes are separated by commas, most wanted first; store integrations take the first one in stock.

To keep a long product list tidy, add more entries of the integration: each is a product category shown as its own block. Products are found across all categories, and editing a product lets you move it to another category. Store integrations, such as MyOzon, then order that exact product, and never look for it in a store you did not select, even when it is sold out elsewhere.

Each product gets an **Add to shopping list** button. To track its stock too, select the product in a consumable; the consumable then uses the product's name in the shopping list, and its device page links to the product under «Connected via». Nothing is put in a store's cart by Consumables itself.

An item that only mentions a product, such as "coffee filters" for "coffee", is not ordered as that product, but the store restriction still applies to it.

## Actions

| Action | Description |
| --- | --- |
| `consumables.report_low` | Add the consumable with this `name` to the shopping list unless there is a spare. Returns `status`: `added`, `already_listed`, `in_stock`, `ambiguous` or `not_found`. |
| `consumables.report_opened` | Report a replacement by name. Manual modes write off one spare (`opened`); reset mode presses the configured button (`reset_requested` or `reset_pending`) and only the sensor confirmation writes off stock. Resource-rise mode remains `automatic`. Other statuses: `ambiguous`, `not_found`, `unavailable`. |
| `consumables.match_products` | For store integrations: the stores and product codes for the given shopping list `items`. |
| `consumables.postpone` | Ask about the consumable with this `name` again in `days` days (14 by default). |
| `consumables.report_order` | For store integrations: an `order` is `ordered`, `received` or `cancelled`. The product is found by the list item `uid` or `title`, or by its `code` in a `store`. |
| `consumables.set_purchase_units` | For store integrations: how many pieces the purchase for the shopping list item with this `uid` really brings (`units`). |
| `consumables.report_order` | For store integrations: an order was placed, received or cancelled. `units`, if given, is how many pieces the order brings; it replaces the number Consumables worked out, also for an order already on its way. |

`name` may be a part of the name, in any grammatical form, so it can come straight from a voice command:

```yaml
triggers:
  - trigger: conversation
    command: "{item} is running low"
actions:
  - action: consumables.report_low
    data:
      name: "{{ trigger.slots.item }}"
    response_variable: result
  - set_conversation_response: "{{ result.name }}: {{ result.status }}"
```

Assist also understands "I opened a new shampoo" without any automation. "We ran out of shampoo" puts a new one on the shopping list, as **Running low** does. A name that is no consumable but a catalog product, such as "we ran out of shower gel", puts that product on the shopping list under its catalog name, so stores find it by its saved code. "We ran out of …" and "we are running low on …" put even an unknown name on the shopping list as said.

## Entities

| Entity | Description |
| --- | --- |
| **Unopened stock** | Number of spare units. Edit this number to correct the physical count. |
| **On the way** | Ordered but not received yet, not bought again meanwhile. Editable. |
| **Already ordered**, **Received** | Buttons for orders no store integration follows. |
| **Remaining resource** | Reading from the selected sensor in the automatic modes. |
| **Opened a new unit** | Button that subtracts one spare unit in the modes without a sensor. |
| **Running low** | Button that adds a purchase in the **I report it or get asked** mode. |
| **Runs out soon** | On when it is time to ask whether the unit in use is running low. |
| **Replace by** | Date by which the unit in use should be replaced. Editable. |
| **Days until replacement** | Days left until **Replace by**; negative once it has passed. Unknown without a date. |

## Limitations

- In reset mode, the resource must recover within 15 minutes. Correct **Unopened stock** if a replacement was missed.
- A checkmark normally adds the quantity fixed when the purchase was added or linked. If you raise **Unopened stock** while the purchase is open, the new count is treated as already including the purchase. The checkmark then only closes the list item.
- Stock stays within its supported range when a checkmark is removed. Purchases completed before this feature was added lack the recorded quantity needed to reverse them.

## Support the project

If this integration saves you time, you can
[buy me a coffee](https://pay.cloudtips.ru/p/a039d481).

## License

This project is licensed under the [MIT License](LICENSE).
