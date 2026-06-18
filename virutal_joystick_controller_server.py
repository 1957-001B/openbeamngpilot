import socket
import json
import time
import threading
from collections import deque
from dataclasses import dataclass

import matplotlib.pyplot as plt
import vgamepad as vg


HOST = "127.0.0.1"
PORT = 5055

UPDATE_HZ = 60.0
PLOT_HZ = 20.0
PLOT_SECONDS = 20.0

MAX_STEER_ANGLE_DEG = 450.0  # display estimate only


@dataclass
class Controls:
    steer: float = 0.0      # -1.0 left, +1.0 right
    throttle: float = 0.0   #  0.0 to 1.0
    brake: float = 0.0      #  0.0 to 1.0


class SharedCommand:
    def __init__(self):
        self.lock = threading.Lock()
        self.controls = Controls()
        self.last_rx_time = 0.0

    def set(self, steer: float, throttle: float, brake: float):
        with self.lock:
            self.controls = Controls(steer, throttle, brake)
            self.last_rx_time = time.perf_counter()

    def get(self):
        with self.lock:
            return self.controls, self.last_rx_time


class BeamNGController:
    def __init__(self):
        self.pad = vg.VX360Gamepad()
        self.send(0.0, 0.0, 0.0)

    @staticmethod
    def clamp(x, lo, hi):
        return max(lo, min(hi, x))

    def send(self, steer: float, throttle: float, brake: float) -> Controls:
        steer = self.clamp(float(steer), -1.0, 1.0)
        throttle = self.clamp(float(throttle), 0.0, 1.0)
        brake = self.clamp(float(brake), 0.0, 1.0)

        steer_i = int(steer * 32767)
        throttle_i = int(throttle * 255)
        brake_i = int(brake * 255)

        self.pad.left_joystick(x_value=steer_i, y_value=0)
        self.pad.right_trigger(value=throttle_i)
        self.pad.left_trigger(value=brake_i)
        self.pad.update()

        return Controls(steer, throttle, brake)

    def release(self):
        self.send(0.0, 0.0, 0.0)


def udp_receiver(shared: SharedCommand, stop_event: threading.Event):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((HOST, PORT))
    sock.settimeout(0.2)

    print(f"UDP control server listening on {HOST}:{PORT}")
    print('Expected packets: {"steer": 0.0, "throttle": 0.0, "brake": 0.0}')

    while not stop_event.is_set():
        try:
            data, addr = sock.recvfrom(4096)
        except socket.timeout:
            continue

        try:
            msg = json.loads(data.decode("utf-8"))

            steer = msg.get("steer", 0.0)
            throttle = msg.get("throttle", 0.0)
            brake = msg.get("brake", 0.0)

            shared.set(steer, throttle, brake)

        except Exception as e:
            print(f"\nBad UDP packet: {e}: {data!r}")

    sock.close()


def main():
    shared = SharedCommand()
    stop_event = threading.Event()

    rx_thread = threading.Thread(
        target=udp_receiver,
        args=(shared, stop_event),
        daemon=True,
    )
    rx_thread.start()

    controller = BeamNGController()

    max_points = int(PLOT_SECONDS * PLOT_HZ)

    times = deque(maxlen=max_points)
    steer_vals = deque(maxlen=max_points)
    angle_vals = deque(maxlen=max_points)
    throttle_vals = deque(maxlen=max_points)
    brake_vals = deque(maxlen=max_points)

    plt.ion()
    fig, ax = plt.subplots()

    line_steer, = ax.plot([], [], label="steer cmd x100")
    line_angle, = ax.plot([], [], label="steering angle est deg")
    line_throttle, = ax.plot([], [], label="throttle x100")
    line_brake, = ax.plot([], [], label="brake x100")

    ax.set_title("BeamNG commanded inputs")
    ax.set_xlabel("time (s)")
    ax.set_ylabel("value")
    ax.grid(True)
    ax.legend(loc="upper right")

    t0 = time.perf_counter()
    next_control = t0
    next_plot = t0

    print("Controller alive. Ctrl+C to stop.")
    print("Failsafe: if no command received for 0.5s, throttle/brake/steer go to zero.")

    try:
        while True:
            now = time.perf_counter()

            controls, last_rx = shared.get()

            # Failsafe: if sender dies, stop commanding.
            if last_rx == 0.0 or (now - last_rx) > 0.5:
                controls = Controls(0.0, 0.0, 0.0)

            sent = controller.send(controls.steer, controls.throttle, controls.brake)

            if now >= next_plot:
                t = now - t0
                angle_deg = sent.steer * MAX_STEER_ANGLE_DEG

                times.append(t)
                steer_vals.append(sent.steer * 100.0)
                angle_vals.append(angle_deg)
                throttle_vals.append(sent.throttle * 100.0)
                brake_vals.append(sent.brake * 100.0)

                line_steer.set_data(times, steer_vals)
                line_angle.set_data(times, angle_vals)
                line_throttle.set_data(times, throttle_vals)
                line_brake.set_data(times, brake_vals)

                if len(times) > 1:
                    ax.set_xlim(max(0.0, times[-1] - PLOT_SECONDS), times[-1] + 0.1)

                ax.set_ylim(-MAX_STEER_ANGLE_DEG * 1.1, MAX_STEER_ANGLE_DEG * 1.1)

                fig.canvas.draw()
                fig.canvas.flush_events()

                print(
                    f"\rsteer={sent.steer:+.3f}  "
                    f"angle_est={angle_deg:+7.1f}deg  "
                    f"throttle={sent.throttle:.2f}  "
                    f"brake={sent.brake:.2f}      ",
                    end="",
                    flush=True,
                )

                next_plot += 1.0 / PLOT_HZ

            next_control += 1.0 / UPDATE_HZ
            sleep = next_control - time.perf_counter()

            if sleep > 0:
                time.sleep(sleep)
            else:
                next_control = time.perf_counter()

    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        stop_event.set()
        controller.release()
        plt.ioff()
        plt.show(block=False)
        time.sleep(0.2)


if __name__ == "__main__":
    main()