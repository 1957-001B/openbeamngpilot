import socket
import json
import time
import math


HOST = "127.0.0.1"

CONTROLLER_PORT = 5055
PREVIEW_PORT = 5056

SEND_HZ = 30.0

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def split_accel(accel_cmd: float) -> tuple[float, float]:
    """
    accel_cmd:
      +1.0 = full throttle
       0.0 = coast
      -1.0 = full brake
    """
    accel_cmd = clamp(accel_cmd, -1.0, 1.0)

    throttle = max(accel_cmd, 0.0)
    brake = max(-accel_cmd, 0.0)

    return throttle, brake


def send_to_port(steer: float, throttle: float, brake: float, port: int):
    msg = {
        "steer": clamp(steer, -1.0, 1.0),
        "throttle": clamp(throttle, 0.0, 1.0),
        "brake": clamp(brake, 0.0, 1.0),
    }

    data = json.dumps(msg).encode("utf-8")
    sock.sendto(data, (HOST, port))


def send_control(steer: float, throttle: float, brake: float):
    # Send same command to controller and preview overlay.
    send_to_port(steer, throttle, brake, CONTROLLER_PORT)
    send_to_port(steer, throttle, brake, PREVIEW_PORT)


def main():
    print("Sending test commands. Ctrl+C to stop.")

    t0 = time.perf_counter()

    try:
        while True:
            t = time.perf_counter() - t0

            # Steering test: full left to full right.
            accel_cmd = math.sin(t * 0.8)
            steer = math.sin(t * 0.1)


            # One signed longitudinal command.
            # Positive = throttle, negative = brake.
            accel_cmd = math.sin(t * 0.8)

            throttle, brake = split_accel(accel_cmd)

            send_control(steer, throttle, brake)

            print(
                f"\rTX steer={steer:+.3f} "
                f"accel_cmd={accel_cmd:+.3f} "
                f"throttle={throttle:.2f} "
                f"brake={brake:.2f}     ",
                end="",
                flush=True,
            )

            time.sleep(1.0 / SEND_HZ)

    except KeyboardInterrupt:
        print("\nSending zero.")
        send_control(0.0, 0.0, 0.0)
        time.sleep(0.1)


if __name__ == "__main__":
    main()