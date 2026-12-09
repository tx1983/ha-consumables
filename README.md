# Consumables for Home Assistant

A custom Home Assistant integration that tracks unopened stock, monitors the remaining resource of installed consumables, and adds replacements to the built-in Shopping List.

## Features

- **Stock on hand.** Track unopened units separately from the remaining resource of the one in use.
- **Replacement detection.** Use a reset button with sensor confirmation, an increase in the resource sensor, or manual confirmation.
- **Automatic shopping.** Add a purchase when stock runs out and, for items with a resource sensor, the remaining value falls below the purchase threshold.
- **Service life.** Optionally set a service life in days, such as 90 for a toothbrush head. Each replacement sets a replace-by date, and a purchase is requested 7 days before it when stock is empty.
- **Pack sizes.** Checking off a tracked purchase adds the configured quantity to stock. Unchecking the same item reverses its stock increase.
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
3. Open the integration and click **Add consumable**. Enter its name, shopping list title, pack size, and current unopened stock.
4. Choose how to record replacements.

| Mode | When to use it | What to configure |
| --- | --- | --- |
| Manual confirmation | You open a bottle or fit a replacement without a reliable sensor signal. | Press **Opened a new unit** each time you take one from stock. A purchase is requested at zero stock. |
| Reset and resource recovery | You press a button to reset a device's resource reading after fitting a new part. | Select the sensor and reset button. Set the purchase threshold, the minimum reading for a new part, and the minimum increase that confirms a replacement. |
| Increase in remaining resource | The device increases the sensor reading when you fit a new part. | Select the sensor and set the same three thresholds. |

Set thresholds in the sensor's own units. If the reading is stored in a numeric sensor attribute, enter its name in **Numeric sensor attribute**. Use a distinct shopping list title for each consumable.

Optionally, enter a **Service life, days**. Each detected replacement then sets **Replace by** to that many days ahead. When you first enable it, the unit in use is treated as new; correct **Replace by** if it is older. With empty stock, the purchase is requested 7 days before the date, even if the resource reading is still high. Without a service life you can still set **Replace by** by hand; the next replacement clears it.

Optionally, enter an Ozon SKU or product link in **Ozon product**. Consumables only stores it with the consumable. Other integrations, such as MyOzon, can read it to order that exact product when its shopping list title appears.

## Entities

| Entity | Description |
| --- | --- |
| **Unopened stock** | Number of spare units. Edit this number to correct the physical count. |
| **Remaining resource** | Reading from the selected sensor in the automatic modes. |
| **Opened a new unit** | Button that subtracts one spare unit in manual mode. |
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
