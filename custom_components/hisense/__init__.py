from homeassistant import config_entries, core
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .coordinator import HisenseDataUpdateCoordinator
from .pyhisenseapi import HiSenseAC, HiSenseFridge
from .tv import HiSenseTV


async def async_setup_entry(hass: core.HomeAssistant, entry: config_entries.ConfigEntry):
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {}
    session = async_get_clientsession(hass)
    username = entry.data.get("username", "")
    password = entry.data.get("password", "")

    def save_tv_tokens(device_id, access_token, refresh_token):
        devices = [
            {**device, "refresh_token": refresh_token}
            if device.get("device_id") == device_id else device
            for device in entry.data["devices"]
        ]
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "devices": devices}
        )

    import asyncio
    tv_token_lock = asyncio.Lock()
    if any(device.get("device_type") == "电视" for device in entry.data["devices"]):
        if not username or not password:
            entry.async_start_reauth(hass)

    for device_info in entry.data["devices"]:
        device_id = device_info["device_id"]
        wifi_id = device_info.get("wifi_id", "")
        refresh_token = device_info["refresh_token"]
        device_type = device_info.get("device_type", "空调")
        device_type_name = device_info.get("device_type_name", "")
        device_name = device_info.get("device_name", "")
        device_code = device_info.get("device_code", "")

        friendly_name = (
            device_info.get("label")
            or (f"{device_type_name}_{device_name}" if device_type_name and device_name else device_id)
        )
        entity_name = device_code if device_code else device_id

        if device_type == "冰箱":
            client = HiSenseFridge(
                wifi_id=wifi_id,
                device_id=device_id,
                refresh_token=refresh_token,
                session=session,
                device_name=friendly_name,
                entity_name=entity_name,
            )
        elif device_type == "电视":
            client = HiSenseTV(
                device_id=device_id,
                refresh_token=refresh_token,
                session=session,
                device_name=friendly_name,
                entity_name=entity_name,
                ip=device_info.get("ip", ""),
                tv_port=device_info.get("tv_port"),
                username=username,
                password=password,
                on_token_refresh=save_tv_tokens,
                token_lock=tv_token_lock,
            )
        else:
            client = HiSenseAC(
                wifi_id=wifi_id,
                device_id=device_id,
                refresh_token=refresh_token,
                session=session,
                device_name=friendly_name,
                entity_name=entity_name,
            )

        coordinator = HisenseDataUpdateCoordinator(hass, client, device_type)
        await coordinator.async_config_entry_first_refresh()
        hass.data[DOMAIN][entry.entry_id][device_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(
        entry, ["climate", "switch", "button", "number", "sensor", "select"]
    )
    return True


async def async_unload_entry(hass: core.HomeAssistant, entry: config_entries.ConfigEntry):
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, ["climate", "switch", "button", "number", "sensor", "select"]
    )
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
