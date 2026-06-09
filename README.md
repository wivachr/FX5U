# FX5U-32M PLC Monitor — Web Server

Real-time I/O monitor for **Mitsubishi FX5U-32M** via Modbus TCP.
Live browser UI with SSE push — no page refresh needed.

## Requirements

- Python 3.9+
- FX5U accessible at **192.168.3.5:502** (Modbus TCP enabled)
- PC on same network as PLC

## Install & Run

```bash
cd fx5u_monitor
pip install -r requirements.txt
python server.py
```

Open browser: **http://localhost:5000**  
(or `http://<your-pc-ip>:5000` from any device on the same network)

---

## FX5U Modbus TCP Setup (GX Works3)

1. Open project → **Navigation** → **Parameter** → **Module Parameter**  
   → **Ethernet Port** → **Basic Settings**
2. Set **IP Address**: 192.168.3.5 / Subnet: 255.255.255.0
3. **Communication Data Code**: Binary
4. Enable **MELSOFT Connection** and **MC Protocol**
5. For Modbus TCP — go to **CC-Link IE Field Basic** tab  
   → Enable **Modbus TCP Server** (Port 502)
6. Write to PLC, reset module

## Address Map (Modbus coil/register)

| PLC Device | Modbus Function | Address |
|---|---|---|
| X0–X17 (inputs) | Read Coils (FC01) | 0x0000–0x000F |
| Y0–Y17 (outputs) | Read/Write Coils (FC01/FC05) | 0x0100–0x010F |
| D0–D15 (registers) | Read/Write Holding Reg (FC03/FC06) | 0x1000–0x100F |

> Note: FX5U octal addressing — X10 = index 8, X17 = index 15.  
> Modbus addresses above follow sequential 0-based indexing.

## Features

- **Live SSE stream** — browser updates every 200 ms (no polling from JS)
- **Force Y output** — click any Y terminal or Y00 ON/OFF buttons
- **Write D register** — hover a D card, type value, press Enter
- **Event log** — timestamped I/O change history
- **Auto-reconnect** — retries every 3 s on disconnect

## Adjust poll rate

Edit `POLL_MS` in `server.py` (default 200 ms).  
Min recommended: 100 ms (depends on PLC scan time).

## Run as a service (Linux systemd)

```ini
# /etc/systemd/system/fx5u-monitor.service
[Unit]
Description=FX5U PLC Monitor
After=network.target

[Service]
WorkingDirectory=/opt/fx5u_monitor
ExecStart=/usr/bin/python3 server.py
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now fx5u-monitor
```
