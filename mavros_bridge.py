"""MAVROS köprüsü (gerçek ROS 2) ve SimBridge (--sim, rclpy gerektirmez).
İki sınıf da aynı arayüzü sunar: snapshot() -> dict, send(drone, action, msg)."""
import time, random, threading, collections

DRONES = ["drone1", "drone2", "drone3"]
TIMEOUT = 2.0      # sn: state paketi gelmezse BAĞLANTI YOK
HZ_WINDOW = 3.0    # sn: Hz hesabı için kayan pencere


def _blank():
    return dict(connected=False, armed=None, mode=None, alt=None, speed=None,
                bat_pct=None, bat_v=None, lat=None, lon=None, sats=None,
                heading=None, hz=0.0)


class MavrosBridge:
    def __init__(self, log, prefixes=None):
        import rclpy
        from rclpy.node import Node
        from rclpy.executors import MultiThreadedExecutor
        from rclpy.qos import qos_profile_sensor_data as qos
        from mavros_msgs.msg import State, VfrHud
        from mavros_msgs.srv import CommandBool, SetMode, CommandTOL, CommandLong
        from sensor_msgs.msg import NavSatFix, BatteryState
        from std_msgs.msg import Float64, UInt32

        self.log = log
        # Varsayılan: /droneX/mavros. Tek drone / namespace'siz MAVROS için --prefix drone1=/mavros
        self.prefixes = {d: f"/{d}/mavros" for d in DRONES}
        self.prefixes.update(prefixes or {})
        for d, p in self.prefixes.items():
            log(f"[{d}] MAVROS öneki: {p}")
        self.R = dict(bool=CommandBool, mode=SetMode, tol=CommandTOL, long=CommandLong)
        self.lock = threading.Lock()
        self.s = {d: _blank() for d in DRONES}
        self.stamps = {d: collections.deque() for d in DRONES}
        self.last = {d: 0.0 for d in DRONES}
        self.conn = {d: False for d in DRONES}
        self.prev_conn = {d: False for d in DRONES}

        rclpy.init()
        n = self.node = Node("yki_bridge")
        self.cli = {}
        for d in DRONES:
            p = self.prefixes[d]
            n.create_subscription(State, f"{p}/state", lambda m, d=d: self._on_state(d, m), qos)
            n.create_subscription(NavSatFix, f"{p}/global_position/global",
                                  lambda m, d=d: self._set(d, lat=m.latitude, lon=m.longitude), qos)
            n.create_subscription(Float64, f"{p}/global_position/rel_alt",
                                  lambda m, d=d: self._set(d, alt=m.data), qos)
            n.create_subscription(VfrHud, f"{p}/vfr_hud",
                                  lambda m, d=d: self._set(d, speed=m.groundspeed, heading=m.heading), qos)
            n.create_subscription(BatteryState, f"{p}/battery",
                                  lambda m, d=d: self._on_bat(d, m), qos)
            n.create_subscription(UInt32, f"{p}/global_position/raw/satellites",
                                  lambda m, d=d: self._set(d, sats=m.data), qos)
            self.cli[d] = dict(
                arm=n.create_client(CommandBool, f"{p}/cmd/arming"),
                mode=n.create_client(SetMode, f"{p}/set_mode"),
                takeoff=n.create_client(CommandTOL, f"{p}/cmd/takeoff"),
                kill=n.create_client(CommandLong, f"{p}/cmd/command"))
        self.ex = MultiThreadedExecutor()
        self.ex.add_node(n)
        threading.Thread(target=self.ex.spin, daemon=True).start()
        log("ROS 2 / MAVROS köprüsü başlatıldı (drone1-3 dinleniyor)")

    # ---- abonelik callback'leri ----
    def _set(self, d, **kw):
        with self.lock:
            self.s[d].update(kw)

    def _on_bat(self, d, m):
        pct = m.percentage
        pct = None if pct != pct else (pct * 100 if pct <= 1.0 else pct)
        self._set(d, bat_pct=pct, bat_v=m.voltage)

    def _on_state(self, d, m):
        now = time.time()
        with self.lock:
            s = self.s[d]
            if s["armed"] is not None and s["armed"] != m.armed:
                self.log(f"[{d}] {'ARMED' if m.armed else 'DISARMED'}")
            if s["mode"] and s["mode"] != m.mode:
                self.log(f"[{d}] Mod değişti: {s['mode']} → {m.mode}")
            s.update(armed=m.armed, mode=m.mode)
            self.conn[d] = bool(m.connected)
            self.last[d] = now
            self.stamps[d].append(now)

    # ---- dışarı açılan arayüz ----
    def snapshot(self):
        now = time.time()
        out = {}
        with self.lock:
            for d in DRONES:
                dq = self.stamps[d]
                while dq and now - dq[0] > HZ_WINDOW:
                    dq.popleft()
                alive = self.conn[d] and (now - self.last[d] < TIMEOUT)
                st = dict(self.s[d])
                st["connected"] = alive
                st["hz"] = round(len(dq) / HZ_WINDOW, 1) if alive else 0.0
                if not alive:
                    st["armed"] = None
                    st["mode"] = None
                if alive != self.prev_conn[d]:
                    self.log(f"[{d}] {'BAĞLANTI KURULDU' if alive else 'BAĞLANTI YOK (STANDBY)'}")
                    self.prev_conn[d] = alive
                out[d] = st
        return out

    def send(self, d, action, msg):
        c, R = self.cli[d], self.R
        if action == "mode":
            r = R["mode"].Request(); r.custom_mode = msg["mode"]
            self._call(d, c["mode"], r, f"MODE {msg['mode']}")
        elif action == "arm":
            r = R["bool"].Request(); r.value = bool(msg["value"])
            self._call(d, c["arm"], r, "ARM" if r.value else "DISARM")
        elif action == "takeoff":
            r = R["tol"].Request(); r.altitude = float(msg["alt"])
            self._call(d, c["takeoff"], r, f"TAKEOFF {r.altitude:g} m")
        elif action == "kill":
            r = R["long"].Request()
            r.broadcast = False; r.command = 400; r.confirmation = 0
            r.param1 = 0.0; r.param2 = 21196.0   # ArduPilot force-disarm
            self._call(d, c["kill"], r, "KILL (force-disarm)")

    def _call(self, d, client, req, label):
        if not client.service_is_ready():
            self.log(f"[{d}] {label}: servis hazır değil")
            return
        fut = client.call_async(req)
        fut.add_done_callback(lambda f: self._done(d, label, f))

    def _done(self, d, label, fut):
        try:
            r = fut.result()
            if hasattr(r, "mode_sent"):
                self.log(f"[{d}] {label} → mode_sent={r.mode_sent}")
            else:
                self.log(f"[{d}] {label} → success={r.success} result={r.result}"
                         + ("" if r.success else "  ⚠ REDDEDİLDİ (pre-arm/mod kontrol et)"))
        except Exception as e:
            self.log(f"[{d}] {label} → HATA: {e}")


class SimBridge:
    """Sahte telemetri: drone1 + drone2 aktif, drone3 STANDBY."""

    def __init__(self, log):
        self.log = log
        self.lock = threading.Lock()
        self.s = {d: _blank() for d in DRONES}
        self.tgt = {d: 0.0 for d in DRONES}
        base = {"drone1": (39.148210, 34.120760), "drone2": (39.148210, 34.120860)}
        for i, (d, (la, lo)) in enumerate(base.items()):
            self.s[d].update(connected=True, armed=False, mode="STABILIZE", alt=0.0,
                             speed=0.0, bat_pct=95.0 - i, bat_v=16.0, lat=la, lon=lo,
                             sats=17, heading=74 + 20 * i, hz=10.0)
        threading.Thread(target=self._run, daemon=True).start()
        log("SİMÜLASYON modu: drone1+drone2 sahte telemetri, drone3 STANDBY")

    def _run(self):
        dt = 0.1
        while True:
            time.sleep(dt)
            with self.lock:
                for d, s in self.s.items():
                    if not s["connected"]:
                        continue
                    s["hz"] = round(random.uniform(9.5, 10.5), 1)
                    step = 0.0
                    if s["armed"]:
                        s["bat_pct"] = max(0.0, s["bat_pct"] - 0.01)
                        if s["mode"] in ("LAND", "RTL"):
                            self.tgt[d] = 0.0
                        step = max(-1.5 * dt, min(1.5 * dt, self.tgt[d] - s["alt"]))
                        s["alt"] = max(0.0, s["alt"] + step)
                        if s["mode"] in ("LAND", "RTL") and s["alt"] <= 0.05:
                            s["alt"], s["armed"] = 0.0, False
                            self.log(f"[{d}] (SIM) indi, otomatik DISARM")
                    s["bat_v"] = round(13.2 + 3.0 * s["bat_pct"] / 100, 2)
                    s["speed"] = round(abs(step) / dt + random.uniform(0, .1), 1)
                    s["heading"] = (s["heading"] + random.choice((-1, 0, 1))) % 360

    def snapshot(self):
        with self.lock:
            return {d: dict(s) for d, s in self.s.items()}

    def send(self, d, action, msg):
        with self.lock:
            s = self.s[d]
            if action == "mode":
                s["mode"] = msg["mode"]
                self.log(f"[{d}] MODE {msg['mode']} → mode_sent=True (SIM)")
            elif action == "arm":
                s["armed"] = bool(msg["value"])
                if not s["armed"]:
                    s["alt"] = 0.0 if s["alt"] < 1 else s["alt"]
                self.log(f"[{d}] {'ARM' if s['armed'] else 'DISARM'} → success=True result=0 (SIM)")
            elif action == "takeoff":
                ok = s["armed"] and s["mode"] == "GUIDED"
                if ok:
                    self.tgt[d] = float(msg["alt"])
                self.log(f"[{d}] TAKEOFF {msg['alt']} m → success={ok} result={0 if ok else 4} (SIM)"
                         + ("" if ok else "  ⚠ önce GUIDED + ARM"))
            elif action == "kill":
                s["armed"], s["alt"], self.tgt[d] = False, 0.0, 0.0
                self.log(f"[{d}] KILL → success=True result=0 (SIM, motorlar kesildi)")
