import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import config_validation as cv
from .const import DOMAIN, CONF_USERNAME, CONF_PASSWORD
from .pyhisenseapi import HiSenseLogin
from .tv import get_tv_device_info


class HisenseConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    CONNECTION_CLASS = config_entries.CONN_CLASS_CLOUD_POLL

    def __init__(self):
        self._home_options = None
        self._access_token = None
        self._refresh_token = None
        self._device_info = None
        self._username = None
        self._password = None
        self._reauth_entry = None

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            hisense_login = HiSenseLogin(session=session)

            try:
                token_pair = await hisense_login.login(
                    user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except Exception:
                errors["base"] = "invalid_auth"
            else:
                if not token_pair:
                    errors["base"] = "invalid_auth"
                else:
                    access_token, refresh_token = token_pair
                    try:
                        self._home_options = await hisense_login.get_home_select_options(
                            access_token
                        )
                    except Exception:
                        errors["base"] = "cannot_connect"
                    else:
                        if self._home_options is None:
                            errors["base"] = "cannot_connect"
                        elif not self._home_options:
                            errors["base"] = "no_homes"
                        else:
                            self._access_token = access_token
                            self._refresh_token = refresh_token
                            self._username = user_input[CONF_USERNAME]
                            self._password = user_input[CONF_PASSWORD]
                            return await self.async_step_home()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            description_placeholders={
                "username_hint": "app login username",
                "password_hint": "app login password",
            },
            errors=errors,
        )

    async def async_step_home(self, user_input=None):
        errors = {}

        if user_input is not None:
            home_id = user_input["home_id"]
            tv_device_id = (user_input.get("tv_device_id") or "").strip()
            session = async_get_clientsession(self.hass)
            hisense_login = HiSenseLogin(session=session)
            try:
                self._device_info = await hisense_login.get_all_devices(
                    self._access_token, home_id, self._refresh_token
                )
            except Exception:
                errors["base"] = "cannot_connect"
            else:
                if self._device_info is None:
                    errors["base"] = "cannot_connect"
                else:
                    if tv_device_id:
                        tv_result = await get_tv_device_info(
                            session, self._access_token, tv_device_id
                        )
                        if tv_result is None:
                            errors["base"] = "cannot_connect"
                        else:
                            tv = tv_result["data"][0]
                            tv_name = (
                                (tv.get("alias") or "").strip()
                                or (tv.get("defaultAlias") or "").strip()
                                or "Hisense TV"
                            )
                            self._device_info[tv_device_id] = {
                                "device_id": tv_device_id,
                                "wifi_id": "",
                                "refresh_token": self._refresh_token,
                                "device_type": "电视",
                                "device_type_name": "电视",
                                "device_name": tv_name,
                                "device_code": tv.get("uuid") or tv_device_id,
                                "label": tv_name,
                                "ip": tv.get("ip") or "",
                                "tv_port": tv.get("tvPort"),
                                "api_version": tv.get("apiVersion") or "",
                            }

                    if not errors:
                        if not self._device_info:
                            errors["base"] = "no_devices"
                        else:
                            return await self.async_step_device()

        return self.async_show_form(
            step_id="home",
            data_schema=vol.Schema(
                {
                    vol.Required("home_id"): vol.In(self._home_options),
                    vol.Optional("tv_device_id"): str,
                }
            ),
            description_placeholders={
                "tv_device_id_hint": "Optional Hisense TV deviceId from the mobiletv API"
            },
            errors=errors,
        )

    async def async_step_device(self, user_input=None):
        errors = {}

        if user_input is not None:
            device_ids = user_input["device_ids"]
            if not device_ids:
                errors["base"] = "no_devices"
            else:
                devices = [self._device_info[device_id] for device_id in device_ids]
                return self.async_create_entry(
                    title="Hisense Smart Control",
                    data={
                        "devices": devices,
                        CONF_USERNAME: self._username,
                        CONF_PASSWORD: self._password,
                    },
                )

        device_id_to_label = {}
        for device_id, info in self._device_info.items():
            label = info.get("label", device_id)
            device_type = info.get("device_type", "")
            device_id_to_label[device_id] = f"{label} ({device_type})"

        data_schema = vol.Schema(
            {
                vol.Required("device_ids"): cv.multi_select(device_id_to_label),
            }
        )
        return self.async_show_form(
            step_id="device",
            data_schema=data_schema,
            errors=errors,
        )


    async def async_step_reauth(self, entry_data):
        self._reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            login = HiSenseLogin(session=session)
            try:
                tokens = await login.login(user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
            except Exception:
                errors["base"] = "cannot_connect"
            else:
                if not tokens:
                    errors["base"] = "invalid_auth"
                else:
                    access_token, refresh_token = tokens
                    try:
                        for device in self._reauth_entry.data["devices"]:
                            if device.get("device_type") == "电视":
                                result = await get_tv_device_info(session, access_token, device["device_id"])
                                if result is None:
                                    raise ValueError("TV is not visible to this account")
                    except Exception:
                        errors["base"] = "wrong_account"
                    else:
                        updated_devices = [{**device, "refresh_token": refresh_token} for device in self._reauth_entry.data["devices"]]
                        return self.async_update_reload_and_abort(self._reauth_entry, data_updates={"devices": updated_devices, CONF_USERNAME: user_input[CONF_USERNAME], CONF_PASSWORD: user_input[CONF_PASSWORD]})
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({vol.Required(CONF_USERNAME): str, vol.Required(CONF_PASSWORD): str}), errors=errors)
