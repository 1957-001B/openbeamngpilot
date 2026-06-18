import socket
import json
import time


HOST = "127.0.0.1"
PORT = 5057


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((HOST, PORT))
    sock.settimeout(2.0)

    print(f"Listening for BeamNG Lua telemetry on UDP {HOST}:{PORT}")
    print("Load Lua extension in BeamNG console:")
    print('  extensions.load("openbeamngpilot_telemetry")')
    print("Ctrl+C to stop.")

    last_print = 0.0
    packets = 0
    last_rate_t = time.perf_counter()

    try:
        while True:
            data, addr = sock.recvfrom(65535)
            packets += 1

            try:
                msg = json.loads(data.decode("utf-8"))
            except Exception as e:
                print(f"Bad JSON from {addr}: {e}: {data[:100]!r}")
                continue

            now = time.perf_counter()

            if now - last_print >= 0.05:
                last_print = now

                speed = msg.get("speed", 0.0)
                wheelspeed = msg.get("wheelspeed", 0.0)
                rpm = msg.get("rpm", 0.0)
                gear = msg.get("gear", 0.0)

                throttle = msg.get("throttle", 0.0)
                brake = msg.get("brake", 0.0)

                steering = msg.get("steering", 0.0)
                steering_input = msg.get("steering_input", 0.0)
                steeringInput = msg.get("steeringInput", 0.0)
                steeringWheel = msg.get("steeringWheel", 0.0)
                steeringAngle = msg.get("steeringAngle", 0.0)

                pos = msg.get("pos", [0, 0, 0])
                vel = msg.get("vel", [0, 0, 0])

                print(
                    f"\rspeed={speed:7.3f} wheelspeed={wheelspeed:7.3f} "
                    f"rpm={rpm:7.0f} gear={gear:3.0f} "
                    f"thr={throttle:.2f} brake={brake:.2f} "
                    f"steer={steering:+.3f} "
                    f"steer_in={steering_input:+.3f}/{steeringInput:+.3f} "
                    f"wheel={steeringWheel:+.3f} angle={steeringAngle:+.3f} "
                    f"pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})",
                    end="",
                    flush=True,
                )

            if now - last_rate_t >= 1.0:
                # Optional: print packet rate occasionally on new line if needed.
                packets = 0
                last_rate_t = now

    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()