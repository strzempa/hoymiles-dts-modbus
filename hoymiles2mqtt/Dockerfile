# Supervisor podaje obraz bazowy z build.yaml; wartość domyślna na wypadek
# ręcznego `docker build` bez --build-arg.
ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.21
FROM ${BUILD_FROM}

# python3 + paho-mqtt; iproute2 i iputils dla `ip neigh` / ping, których
# hoymiles_hit.resolve_host używa do odnalezienia sticka po zmianie adresu;
# tzdata, żeby strefy G13 i historia godzinowa liczyły się w czasie lokalnym.
RUN apk add --no-cache python3 py3-pip iproute2 iputils tzdata \
    && pip3 install --no-cache-dir --break-system-packages "paho-mqtt>=1.6"

WORKDIR /app
COPY hoymiles_hit.py hoymiles2mqtt.py hoymiles_ems.py hoymiles_forecast_ha.py tariff_g13.py /app/
# Historia produkcji do kalibracji prognozy zbiera się sama w /data
# (opcjonalnie /app/history_seed.json jako start -- nie jest dołączony).
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
