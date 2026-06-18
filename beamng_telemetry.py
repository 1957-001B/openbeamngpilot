# beamng_telemetry.py

import json
import socket
import threading
import time
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class BeamNGTelemetry:
    # Raw sim time from BeamNG/Lua if provided
    t: float = 0.0

    # Python receive time
    rx_time: float = 0.0

    # Vehicle data
    speed: float = 0.0          # likely m/s depending on Lua field
    wheelspeed: float = 0.0     # likely m/s
    rpm: float = 0.0
    gear: float = 0.0

    throttle: float = 0.0
    brake: float = 0.0
    clutch: float = 0.0

    # Steering candidates from Lua
    steering: float = 0.0
    steering_input: float = 0.0
    steeringInput: float = 0.0
    steeringWheel: float = 0.0
    steeringAngle: float = 0.0

    # Position/velocity
    pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    vel: tuple[float, float, float] = (0.0, 0.0, 0.0)

    # Debug
    packet: int = 0
    raw: Optional[dict] = None

    @property
    def speed_mps(self) -> float:
        # Prefer wheelspeed if present; otherwise speed.
        return self.wheelspeed if abs(self.wheelspeed) > 0.001 else self.speed

    @property
    def speed_mph(self) -> float:
        return self.speed_mps * 2.2369362921

    @property
    def speed_kph(self) -> float:
        return self.speed_mps * 3.6

    @property
    def best_steering(self) -> float:
        """
        Best normalized-ish steering signal.

        We'll refine this after seeing which BeamNG field actually moves.
        """
        candidates = [
            self.steering,
            self.steering_input,
            self.steeringInput,
            self.steeringWheel,
            self.steeringAngle,
        ]

        for x in candidates:
            if abs(x) > 0.0001:
                return x

        return 0.0

    @property
    def stale(self) -> bool:
        return self.rx_time == 0.0 or (time.perf_counter() - self.rx_time) > 0.5

    def to_dict(self) -> dict:
        d = asdict(self)
        d["speed_mps"] = self.speed_mps
        d["speed_mph"] = self.speed_mph
        d["speed_kph"] = self.speed_kph
        d["best_steering"] = self.best_steering
        d["stale"] = self.stale
        return d


class TelemetryReceiver:
    def __init__(self, host: str = "127.0.0.1", port: int = 5057):
        self.host = host
        self.port = port

        self._lock = threading.Lock()
        self._latest = BeamNGTelemetry()

        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def get(self) -> BeamNGTelemetry:
        with self._lock:
            return self._latest

    def _set_latest(self, msg: dict):
        def f(name, default=0.0):
            try:
                return float(msg.get(name, default))
            except (TypeError, ValueError):
                return default

        def vec3(name):
            v = msg.get(name, [0.0, 0.0, 0.0])
            try:
                return (float(v[0]), float(v[1]), float(v[2]))
            except Exception:
                return (0.0, 0.0, 0.0)

        telem = BeamNGTelemetry(
            t=f("t"),
            rx_time=time.perf_counter(),

            speed=f("speed"),
            wheelspeed=f("wheelspeed"),
            rpm=f("rpm"),
            gear=f("gear"),

            throttle=f("throttle"),
            brake=f("brake"),
            clutch=f("clutch"),

            steering=f("steering"),
            steering_input=f("steering_input"),
            steeringInput=f("steeringInput"),
            steeringWheel=f("steeringWheel"),
            steeringAngle=f("steeringAngle"),

            pos=vec3("pos"),
            vel=vec3("vel"),

            packet=int(msg.get("packet", 0)),
            raw=msg,
        )

        with self._lock:
            self._latest = telem

    def _run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.host, self.port))
        sock.settimeout(0.2)

        print(f"Telemetry receiver listening on UDP {self.host}:{self.port}")

        while not self._stop.is_set():
            try:
                data, _ = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                msg = json.loads(data.decode("utf-8"))
                self._set_latest(msg)
            except Exception as e:
                print(f"Bad telemetry packet: {e}: {data[:120]!r}")

        sock.close()


# Convenience singleton for easy import
_receiver = TelemetryReceiver()


def start(host: str = "127.0.0.1", port: int = 5057):
    global _receiver
    _receiver = TelemetryReceiver(host, port)
    _receiver.start()
    return _receiver


def get() -> BeamNGTelemetry:
    return _receiver.get()


def stop():
    _receiver.stop()