"""Sürü algoritmaları için izole modül.
Formasyon / noktaya git / 3B manevra mantığını SADECE burada doldur.
`bridge.send(drone, action, msg)` ile komut gönderebilirsin."""


class SwarmController:
    def __init__(self, log):
        self.log = log
        self.formation = None      # örn. "Okbaşı" -> arayüzde AKTİF FORMASYON'a yansır

    def virtual_leader(self, states):
        """Bağlı drone'ların ortalama LAT/LON/ALT değeri."""
        a = [s for s in states.values()
             if s["connected"] and s["lat"] is not None and s["lon"] is not None]
        if not a:
            return None
        n = len(a)
        return dict(lat=sum(s["lat"] for s in a) / n,
                    lon=sum(s["lon"] for s in a) / n,
                    alt=sum((s["alt"] or 0.0) for s in a) / n,
                    n=n)

    def handle(self, action, msg, states, bridge=None):
        """formation | goto | nav_start | goto_single | set_alt | land_single | maneuver
        Şimdilik sadece log basar; sistemi kilitlemez."""
        self.log("Formasyon/Navigasyon modülü henüz bağlanmadı")
        # TODO: örn. action == "formation": self.formation = msg["name"]; offsetleri hesapla...
