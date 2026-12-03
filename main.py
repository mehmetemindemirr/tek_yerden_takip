"""AHİ Sürü YKİ sunucusu.
Gerçek:     python3 main.py
Simülasyon: python3 main.py --sim
"""
import argparse, asyncio, collections, json, pathlib, time
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from mavros_bridge import MavrosBridge, SimBridge, DRONES
from swarm_controller import SwarmController

ap = argparse.ArgumentParser()
ap.add_argument("--sim", action="store_true", help="rclpy olmadan sahte telemetri")
ap.add_argument("--prefix", action="append", default=[], metavar="DRONE=ÖNEK",
                help="MAVROS topic öneki, örn. --prefix drone1=/mavros (tekrarlanabilir)")
ap.add_argument("--host", default="0.0.0.0")
ap.add_argument("--port", type=int, default=8000)
args, _ = ap.parse_known_args()

app = FastAPI()
clients, history = set(), collections.deque(maxlen=300)
loop = bridge = swarm = None
HERE = pathlib.Path(__file__).parent


def log(msg):
    """Her thread'den çağrılabilir (ROS callback'leri dahil)."""
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    history.append(line)
    if loop:
        loop.call_soon_threadsafe(asyncio.create_task, broadcast({"type": "log", "line": line}))


async def broadcast(obj):
    for ws in list(clients):
        try:
            await ws.send_json(obj)
        except Exception:
            clients.discard(ws)


async def telemetry_loop():
    while True:
        st = bridge.snapshot()
        await broadcast({"type": "telemetry", "drones": st,
                         "leader": swarm.virtual_leader(st), "formation": swarm.formation})
        await asyncio.sleep(0.2)


@app.on_event("startup")
async def startup():
    global loop, bridge, swarm
    loop = asyncio.get_running_loop()
    swarm = SwarmController(log)
    prefixes = dict(p.split("=", 1) for p in args.prefix if "=" in p)
    bridge = SimBridge(log) if args.sim else MavrosBridge(log, prefixes)
    asyncio.create_task(telemetry_loop())


def reboot_stub(d):
    # TODO: paramiko/ssh ile `sudo reboot` -> şimdilik sadece stub
    log(f"[{d}] RPi Reboot: stub endpoint (SSH komutu henüz bağlanmadı)")


def handle(msg):
    a, t = msg.get("action"), msg.get("target", "all")
    log(">> " + json.dumps(msg, ensure_ascii=False))
    st = bridge.snapshot()
    if a in ("mode", "arm", "takeoff", "kill"):
        if a == "kill" and not msg.get("confirm"):
            return log("KILL onaysız reddedildi")
        tg = [d for d in DRONES if (t == "all" or d == t)]
        sent = 0
        for d in tg:
            if st[d]["connected"]:
                bridge.send(d, a, msg)
                sent += 1
            elif t != "all":
                log(f"[{d}] BAĞLANTI YOK, komut atlandı")
        if t == "all" and sent == 0:
            log("Bağlı (aktif) drone yok, komut gönderilmedi")
    elif a == "reboot":
        reboot_stub(t)
    else:  # formation, goto, nav_start, goto_single, set_alt, land_single, maneuver
        swarm.handle(a, msg, st, bridge)


@app.post("/api/rpi_reboot/{drone}")
async def rpi_reboot(drone: str):
    if drone not in DRONES:
        return {"ok": False}
    reboot_stub(drone)
    return {"ok": True, "stub": True}


@app.get("/")
async def index():
    return FileResponse(HERE / "index.html")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    await ws.send_json({"type": "history", "lines": list(history)})
    try:
        while True:
            handle(json.loads(await ws.receive_text()))
    except WebSocketDisconnect:
        pass
    except Exception as e:
        log(f"WS hata: {e}")
    finally:
        clients.discard(ws)


if __name__ == "__main__":
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
