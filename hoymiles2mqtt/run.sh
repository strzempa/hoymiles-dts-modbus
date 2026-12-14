#!/usr/bin/with-contenv bashio
# Punkt startowy dodatku: opcje z UI -> zmienne środowiskowe -> hoymiles2mqtt.py
set -e

export HOYMILES_HOST="$(bashio::config 'host')"
export HOYMILES_SERIAL="$(bashio::config 'serial' '')"
# adresy sticka w kolejności (np. kabel, Wi-Fi) -> "a=etykieta,b=etykieta"
export HOYMILES_HOSTS="$(jq -r '(.hosts // []) | join(",")' /data/options.json)"
export POLL_INTERVAL="$(bashio::config 'interval')"
export DEVICE_NAME="$(bashio::config 'device_name')"
export MQTT_BASE_TOPIC="$(bashio::config 'base_topic')"
export LOG_LEVEL="$(bashio::config 'log_level')"
export STATE_FILE="/data/hoymiles2mqtt_energy.json"
export HISTORY_FILE="/data/hoymiles2mqtt_hours.json"
export FORECAST_CACHE="/data/open-meteo-cache.json"

export EMS_WRITE="$(bashio::config 'ems.write')"
export EMS_EVERY="$(bashio::config 'ems.read_every')"
export RATED_POWER_W="$(bashio::config 'ems.rated_power_w')"
export EMS_MIN_SOC="$(bashio::config 'ems.min_soc')"
export EMS_CHARGE_POWER_W="$(bashio::config 'ems.charge_power_w')"
export EMS_DISCHARGE_POWER_W="$(bashio::config 'ems.discharge_power_w')"
export EMS_ALLOW_ANY="$(bashio::config 'ems.allow_any_register')"

export FORECAST_ENABLED="$(bashio::config 'forecast.enabled')"
export FORECAST_LAT="$(bashio::config 'forecast.lat')"
export FORECAST_LON="$(bashio::config 'forecast.lon')"

export PRICE_MORNING_PEAK="$(bashio::config 'tariff_g13.price_morning_peak')"
export PRICE_EVENING_PEAK="$(bashio::config 'tariff_g13.price_evening_peak')"
export PRICE_OFFPEAK="$(bashio::config 'tariff_g13.price_offpeak')"
export VAT_PCT="$(bashio::config 'tariff_g13.vat_pct')"

# Strefy G13 i klucze historii godzinowej zależą od czasu lokalnego; Supervisor
# podaje TZ, ale bez tzdata w obrazie Python i tak liczyłby w UTC.
export TZ="${TZ:-Europe/Warsaw}"

if bashio::config.true 'mqtt_override.enabled'; then
    bashio::log.info "Używam ręcznie podanego brokera MQTT"
    export MQTT_HOST="$(bashio::config 'mqtt_override.host')"
    export MQTT_PORT="$(bashio::config 'mqtt_override.port')"
    export MQTT_USER="$(bashio::config 'mqtt_override.user' '')"
    export MQTT_PASSWORD="$(bashio::config 'mqtt_override.password' '')"
elif bashio::services.available 'mqtt'; then
    bashio::log.info "Pobieram dane brokera MQTT z Supervisora (dodatek Mosquitto)"
    export MQTT_HOST="$(bashio::services 'mqtt' 'host')"
    export MQTT_PORT="$(bashio::services 'mqtt' 'port')"
    export MQTT_USER="$(bashio::services 'mqtt' 'username')"
    export MQTT_PASSWORD="$(bashio::services 'mqtt' 'password')"
else
    bashio::exit.nok "Brak brokera MQTT: zainstaluj dodatek 'Mosquitto broker' albo włącz mqtt_override w opcjach."
fi

bashio::log.info "Start hoymiles2mqtt: falownik=${HOYMILES_HOST} interwał=${POLL_INTERVAL}s broker=${MQTT_HOST}:${MQTT_PORT}"
exec python3 /app/hoymiles2mqtt.py
