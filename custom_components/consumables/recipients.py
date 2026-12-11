"""Who to remind: people, or everybody with a label."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, label_registry as lr
from homeassistant.util import slugify

_LABEL = "label:"


def is_people(key: str) -> bool:
    """A person or a label, unlike a notify action or a script."""
    return key.startswith((_LABEL, "person."))


def as_list(chosen: "str | list[str] | None") -> list[str]:
    """Options saved by older versions hold a single action."""
    return [chosen] if isinstance(chosen, str) and chosen else list(chosen or [])


def _labelled_people(hass: HomeAssistant, label_id: str) -> list[str]:
    rows = er.async_entries_for_label(er.async_get(hass), label_id)
    return [row.entity_id for row in rows if row.domain == "person"]


def choices(hass: HomeAssistant, chosen: list[str]) -> dict[str, str]:
    """What can be picked: every person, and the labels that some person has."""
    found = {
        state.entity_id: f"👤 {state.name}"
        for state in sorted(hass.states.async_all("person"), key=lambda state: state.name)
    }
    for label in sorted(lr.async_get(hass).async_list_labels(), key=lambda label: label.name):
        if _labelled_people(hass, label.label_id):
            found[_LABEL + label.label_id] = f"🏷️ {label.name}"
    # A person or label that is gone stays visible, so that it can be removed.
    return found | {key: key for key in chosen if key not in found}


def people(hass: HomeAssistant, chosen: list[str]) -> list[str]:
    """The people behind the choice; labels are read when the reminder is sent."""
    found: dict[str, None] = {}
    for key in chosen:
        if not is_people(key):
            continue
        if key.startswith(_LABEL):
            found |= dict.fromkeys(_labelled_people(hass, key.removeprefix(_LABEL)))
        else:
            found[key] = None
    return list(found)


def phones(hass: HomeAssistant, chosen: list[str]) -> list[str]:
    """Notify actions of these people's phones; watches only repeat what the phone shows."""
    registry = er.async_get(hass)
    found: dict[str, None] = {}
    for person in people(hass, chosen):
        state = hass.states.get(person)
        if state is None:
            continue
        for tracker in state.attributes.get("device_trackers", []):
            row = registry.async_get(tracker)
            entry = row and row.config_entry_id and hass.config_entries.async_get_entry(row.config_entry_id)
            if not entry or entry.domain != "mobile_app":
                continue
            service = f"mobile_app_{slugify(entry.data.get('device_name', ''))}"
            if "watch" not in service and hass.services.has_service("notify", service):
                found[f"notify.{service}"] = None
    return list(found)


def targets(hass: HomeAssistant, chosen: list[str]) -> list[str]:
    """Everything to notify: the phones of the people, and the actions picked as they are."""
    return list(dict.fromkeys([*phones(hass, chosen), *(key for key in chosen if not is_people(key))]))
