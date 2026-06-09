"""
FX5U-32M PLC Monitor — Web Server
Connects via Modbus TCP to 192.168.3.5
Polls I/O every 200ms, streams to browser via SSE
"""

import json
import time
import threading
import logging
from datetime import datetime
from flask import Flask, render_template, jsonify, Response, request
from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusException, ConnectionException

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fx5u")

PLC_HOST = "192.168.3.5"
PLC_PORT = 502
POLL_MS  = 200          # poll interval (ms)
TIMEOUT  = 2.0          # Modbus timeout (s)
RETRY_S  = 3.0          # reconnect wait (s)

# FX5U Modbus address map (iQ-F CC-Link IE Field Basic)
# Input  X0–X17  → Modbus coil  0x0000 – 0x000F  (16 points)
# Output Y0–Y17  → Modbus coil  0x0100 – 0x010F  (16 points, read/write)
# Data register D0–D511 → Holding register 0x1000+
ADDR_X_BASE = 0x0000   # X input coils
ADDR_Y_BASE = 0x0100   # Y output coils
ADDR_D_BASE = 0x1000   # D data registers
NUM_X   = 16
NUM_Y   = 16
NUM_D   = 16           # D0–D15

app = Flask(__name__)

# ── Shared state ──────────────────────────────────────────────────────────────
state = {
    "connected": False,
    "plc_run":   False,
    "X": [False] * NUM_X,
    "Y": [False] * NUM_Y,
    "D": [0] * NUM_D,
    "scan_ms": 0,
    "error": "",
    "last_update": "",
}
state_lock = threading.Lock()
subscribers = []         # SSE client queues
subs_lock   = threading.Lock()


# ── Modbus polling thread ─────────────────────────────────────────────────────
def plc_worker():
    client = None
    while True:
        try:
            if client is None or not client.is_socket_open():
                log.info(f"Connecting to PLC {PLC_HOST}:{PLC_PORT} ...")
                client = ModbusTcpClient(
                    host=PLC_HOST, port=PLC_PORT,
                    timeout=TIMEOUT, retries=1,
                )
                if not client.connect():
                    raise ConnectionException("connect() returned False")
                log.info("PLC connected.")
                with state_lock:
                    state["connected"] = True
                    state["error"] = ""

            t_start = time.perf_counter()

            # --- Read X inputs (coils) ---
            rx = client.read_coils(ADDR_X_BASE, NUM_X, slave=1)
            if rx.isError():
                raise ModbusException(f"read X: {rx}")
            x_bits = list(rx.bits[:NUM_X])

            # --- Read Y outputs (coils) ---
            ry = client.read_coils(ADDR_Y_BASE, NUM_Y, slave=1)
            if ry.isError():
                raise ModbusException(f"read Y: {ry}")
            y_bits = list(ry.bits[:NUM_Y])

            # --- Read D registers (holding registers) ---
            rd = client.read_holding_registers(ADDR_D_BASE, NUM_D, slave=1)
            if rd.isError():
                raise ModbusException(f"read D: {rd}")
            d_vals = list(rd.registers[:NUM_D])

            elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
            now_str = datetime.now().strftime("%H:%M:%S.%f")[:-3]

            with state_lock:
                state["X"]           = x_bits
                state["Y"]           = y_bits
                state["D"]           = d_vals
                state["scan_ms"]     = elapsed_ms
                state["last_update"] = now_str
                state["connected"]   = True
                state["error"]       = ""
                snap = dict(state)

            _broadcast(snap)

        except (ConnectionException, ModbusException, OSError) as e:
            log.warning(f"PLC error: {e}")
            with state_lock:
                state["connected"] = False
                state["error"]     = str(e)
                snap = dict(state)
            _broadcast(snap)
            if client:
                try:
                    client.close()
                except Exception:
                    pass
                client = None
            time.sleep(RETRY_S)
            continue

        time.sleep(POLL_MS / 1000.0)


def _broadcast(snap):
    payload = "data:" + json.dumps(snap) + "\n\n"
    dead = []
    with subs_lock:
        for q in subscribers:
            try:
                q.append(payload)
            except Exception:
                dead.append(q)
        for d in dead:
            subscribers.remove(d)


# ── REST API ──────────────────────────────────────────────────────────────────
@app.route("/api/state")
def api_state():
    with state_lock:
        return jsonify(dict(state))


@app.route("/api/write_y", methods=["POST"])
def api_write_y():
    """Force a Y output ON/OFF  { "index": 0, "value": true }"""
    data = request.get_json()
    idx  = int(data.get("index", 0))
    val  = bool(data.get("value", False))
    if not (0 <= idx < NUM_Y):
        return jsonify({"ok": False, "error": "index out of range"}), 400

    client = ModbusTcpClient(host=PLC_HOST, port=PLC_PORT, timeout=TIMEOUT)
    try:
        if not client.connect():
            return jsonify({"ok": False, "error": "PLC not reachable"}), 503
        resp = client.write_coil(ADDR_Y_BASE + idx, val, slave=1)
        if resp.isError():
            return jsonify({"ok": False, "error": str(resp)}), 500
        log.info(f"Write Y{idx:02o} = {val}")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        client.close()


@app.route("/api/write_d", methods=["POST"])
def api_write_d():
    """Write a D register  { "index": 0, "value": 1234 }"""
    data = request.get_json()
    idx  = int(data.get("index", 0))
    val  = int(data.get("value", 0))
    if not (0 <= idx < NUM_D):
        return jsonify({"ok": False, "error": "index out of range"}), 400
    if not (0 <= val <= 65535):
        return jsonify({"ok": False, "error": "value out of 16-bit range"}), 400

    client = ModbusTcpClient(host=PLC_HOST, port=PLC_PORT, timeout=TIMEOUT)
    try:
        if not client.connect():
            return jsonify({"ok": False, "error": "PLC not reachable"}), 503
        resp = client.write_register(ADDR_D_BASE + idx, val, slave=1)
        if resp.isError():
            return jsonify({"ok": False, "error": str(resp)}), 500
        log.info(f"Write D{idx} = {val}")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        client.close()


# ── SSE stream ────────────────────────────────────────────────────────────────
@app.route("/stream")
def stream():
    buf = []
    with subs_lock:
        subscribers.append(buf)

    def gen():
        # send current state immediately
        with state_lock:
            yield "data:" + json.dumps(dict(state)) + "\n\n"
        while True:
            if buf:
                yield buf.pop(0)
            else:
                yield ": keep-alive\n\n"
            time.sleep(0.05)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


# ── Pages ─────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html",
                           plc_host=PLC_HOST, plc_port=PLC_PORT,
                           num_x=NUM_X, num_y=NUM_Y, num_d=NUM_D)


# ── Start ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    t = threading.Thread(target=plc_worker, daemon=True)
    t.start()
    log.info("Starting Flask on http://0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
