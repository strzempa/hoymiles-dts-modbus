# hoymiles-ems

Local read / **write** of the battery (EMS) settings of a **Hoymiles HIT-G3** hybrid inverter over Modbus TCP
through the **DTS-WL-G3** stick — no S-Miles cloud. Standard library only (`paho-mqtt` optional for `--mqtt`).

```bash
pip install "hoymiles-ems[mqtt] @ git+https://github.com/strzempa/hoymiles-dts-modbus"
hoymiles-ems --host 192.0.2.10 read
hoymiles-ems --host 192.0.2.10 set charge --soc 80 --power 3000
hoymiles-ems --mqtt 192.0.2.5 set hold          # through a running hoymiles2mqtt (the stick serves one client)
```

Presets: `normal` (self-use), `hold` (no discharge), `charge` (from the grid), `discharge` (to the grid).
Register map and the MQTT control API: https://github.com/strzempa/hoymiles-dts-modbus

**MCP server:** `hoymiles-mcp` (extra `[mcp]`) gives AI assistants (Claude Desktop, Claude Code, any MCP client) read access
to your MQTT broker and whitelisted commands (`MQTT_MCP_PUBLISH_ALLOW`, default `hoymiles/ems/set`). Config: env `MQTT_HOST`,
`MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD`.
