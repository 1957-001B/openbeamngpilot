from collections import deque
from pathlib import Path
import time
import socket
import json
import threading

import cv2
import numpy as np
import mss
import win32gui

import beamng_telemetry

# ----------------------------
# Config
# ----------------------------

FPS = 12
MAX_FRAMES = 48
PREVIEW_SCALE = 0.75

OUT_DIR = Path("frames_dump")

# Window border crop.
# Tweak these if you see titlebar/borders in preview.
BORDER_LEFT = 8
BORDER_TOP = 64
BORDER_RIGHT = 8
BORDER_BOTTOM = 8

# UDP listener for latest commanded controls.
CONTROL_HOST = "127.0.0.1"
CONTROL_PORT = 5056


# ----------------------------
# Shared controls state
# ----------------------------

latest_controls = {
    "steer": 0.0,
    "throttle": 0.0,
    "brake": 0.0,
    "last_rx": 0.0,
}

controls_lock = threading.Lock()


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def control_listener():
    """
    Receives JSON packets like:
      {"steer": 0.0, "throttle": 0.2, "brake": 0.0}

    This is only for preview overlay.
    Your controller_server.py should listen on 5055.
    This preview script listens on 5056.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((CONTROL_HOST, CONTROL_PORT))
    sock.settimeout(0.2)

    print(f"Overlay UDP listener active on {CONTROL_HOST}:{CONTROL_PORT}")

    while True:
        try:
            data, _ = sock.recvfrom(4096)
            msg = json.loads(data.decode("utf-8"))

            steer = clamp(float(msg.get("steer", 0.0)), -1.0, 1.0)
            throttle = clamp(float(msg.get("throttle", 0.0)), 0.0, 1.0)
            brake = clamp(float(msg.get("brake", 0.0)), 0.0, 1.0)

            with controls_lock:
                latest_controls["steer"] = steer
                latest_controls["throttle"] = throttle
                latest_controls["brake"] = brake
                latest_controls["last_rx"] = time.perf_counter()

        except socket.timeout:
            continue
        except Exception as e:
            print(f"Bad overlay UDP packet: {e}")


def get_latest_controls():
    """
    Returns latest command values.

    If no command has arrived recently, overlay still shows the old values
    but marks them stale visually in the text.
    """
    with controls_lock:
        return (
            latest_controls["steer"],
            latest_controls["throttle"],
            latest_controls["brake"],
            latest_controls["last_rx"],
        )


# ----------------------------
# Window capture helpers
# ----------------------------

def get_foreground_window():
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd)
    x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)

    if not title:
        raise RuntimeError("No foreground window title found.")
    if x2 <= x1 or y2 <= y1:
        raise RuntimeError(f"Invalid foreground window rect: {(x1, y1, x2, y2)}")

    return hwnd, title, (x1, y1, x2, y2)


def dump_frames(buffer):
    OUT_DIR.mkdir(exist_ok=True)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    dump_dir = OUT_DIR / f"dump_{stamp}"
    dump_dir.mkdir(exist_ok=True)

    print(f"\nDumping {len(buffer)} frames to {dump_dir}")

    for i, (t, frame) in enumerate(buffer):
        path = dump_dir / f"frame_{i:03d}_{t:.3f}.jpg"
        cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

    print("Dump complete.")


# ----------------------------
# Overlay drawing
# ----------------------------

def draw_control_overlay(frame, steer, throttle, brake, telemetry=None, stale=False):
    """
    Yellow = commanded
    Blue   = real telemetry
    """
    steer = clamp(steer, -1.0, 1.0)
    throttle = clamp(throttle, 0.0, 1.0)
    brake = clamp(brake, 0.0, 1.0)

    # Telemetry-backed "real" values
    if telemetry is not None and not telemetry.stale:
        real_steer = clamp(-telemetry.best_steering/900, -1.0, 1.0)
        real_throttle = clamp(telemetry.throttle, 0.0, 1.0)
        real_brake = clamp(telemetry.brake, 0.0, 1.0)
    else:
        real_steer = 0.0
        real_throttle = 0.0
        real_brake = 0.0

    h, w = frame.shape[:2]

    # Colors in OpenCV are BGR
    CMD_COLOR = (0, 255, 255)    # yellow
    REAL_COLOR = (255, 0, 0)     # blue
    WHITE = (255, 255, 255)
    GREY = (180, 180, 180)
    DARK = (20, 20, 20)

    # ----------------------------
    # Bottom panel
    # ----------------------------
    panel_h = 150
    overlay = frame.copy()
    cv2.rectangle(
        overlay,
        (10, h - panel_h - 10),
        (w - 10, h - 10),
        DARK,
        -1,
    )
    frame = cv2.addWeighted(overlay, 0.45, frame, 0.55, 0)

    # ----------------------------
    # Steering dual-ball bar
    # ----------------------------
    bar_x1 = 120
    bar_x2 = w - 120
    bar_y = h - 70
    center_x = (bar_x1 + bar_x2) // 2
    half_width = (bar_x2 - bar_x1) / 2

    cv2.line(frame, (bar_x1, bar_y), (bar_x2, bar_y), GREY, 2)
    cv2.line(frame, (center_x, bar_y - 18), (center_x, bar_y + 18), WHITE, 2)

    cmd_x = int(center_x + steer * half_width)
    real_x = int(center_x + real_steer * half_width)

    # draw real first, then command on top
    cv2.circle(frame, (real_x, bar_y), 10, REAL_COLOR, -1)
    cv2.circle(frame, (cmd_x, bar_y), 8, CMD_COLOR, -1)

    # Legend
    cv2.circle(frame, (bar_x1, h - 128), 6, CMD_COLOR, -1)
    cv2.putText(frame, "commanded", (bar_x1 + 14, h - 122),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, CMD_COLOR, 1)

    cv2.circle(frame, (bar_x1 + 120, h - 128), 6, REAL_COLOR, -1)
    cv2.putText(frame, "real", (bar_x1 + 134, h - 122),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, REAL_COLOR, 1)

    # ----------------------------
    # Throttle column: left side
    # left half = commanded, right half = real
    # ----------------------------
    tx1, ty1 = 35, h - 120
    tx2, ty2 = 75, h - 25
    cv2.rectangle(frame, (tx1, ty1), (tx2, ty2), GREY, 2)

    col_mid = (tx1 + tx2) // 2

    cmd_fill_h = int((ty2 - ty1) * throttle)
    real_fill_h = int((ty2 - ty1) * real_throttle)

    # commanded half (left)
    cv2.rectangle(
        frame,
        (tx1 + 2, ty2 - cmd_fill_h),
        (col_mid - 1, ty2 - 2),
        CMD_COLOR,
        -1,
    )

    # real half (right)
    cv2.rectangle(
        frame,
        (col_mid + 1, ty2 - real_fill_h),
        (tx2 - 2, ty2 - 2),
        REAL_COLOR,
        -1,
    )

    cv2.putText(frame, "T", (tx1 + 12, ty1 - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, WHITE, 1)

    # ----------------------------
    # Brake column: right side
    # left half = commanded, right half = real
    # ----------------------------
    bx1, by1 = w - 75, h - 120
    bx2, by2 = w - 35, h - 25
    cv2.rectangle(frame, (bx1, by1), (bx2, by2), GREY, 2)

    col_mid = (bx1 + bx2) // 2

    cmd_fill_h = int((by2 - by1) * brake)
    real_fill_h = int((by2 - by1) * real_brake)

    cv2.rectangle(
        frame,
        (bx1 + 2, by2 - cmd_fill_h),
        (col_mid - 1, by2 - 2),
        CMD_COLOR,
        -1,
    )

    cv2.rectangle(
        frame,
        (col_mid + 1, by2 - real_fill_h),
        (bx2 - 2, by2 - 2),
        REAL_COLOR,
        -1,
    )

    cv2.putText(frame, "B", (bx1 + 12, by1 - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, WHITE, 1)

    # ----------------------------
    # Text block
    # ----------------------------
    status = "CMD STALE" if stale else "CMD LIVE"
    status_color = (0, 165, 255) if stale else (0, 255, 0)

    cv2.putText(frame, status, (20, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, status_color, 2)

    if telemetry is not None:
        telem_status = "TEL STALE" if telemetry.stale else "TEL LIVE"
        telem_color = (0, 165, 255) if telemetry.stale else (0, 255, 0)

        cv2.putText(frame, telem_status, (220, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, telem_color, 2)

        cv2.putText(
            frame,
            f"Speed: {telemetry.speed_mph:5.1f} mph / {telemetry.speed_kph:5.1f} kph",
            (20, 58),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            WHITE,
            2,
        )

        cv2.putText(
            frame,
            f"Steer cmd {steer:+.3f}  real {real_steer:+.3f}",
            (20, 88),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            WHITE,
            2,
        )

        cv2.putText(
            frame,
            f"Gas cmd {throttle:.2f} real {real_throttle:.2f}   Brake cmd {brake:.2f} real {real_brake:.2f}",
            (20, 118),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.56,
            WHITE,
            2,
        )

        cv2.putText(
            frame,
            f"RPM {telemetry.rpm:5.0f}  Gear {telemetry.gear:.0f}",
            (20, 148),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.56,
            WHITE,
            2,
        )
    else:
        cv2.putText(
            frame,
            f"Steer cmd {steer:+.3f}",
            (20, 88),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            WHITE,
            2,
        )

        cv2.putText(
            frame,
            f"Gas cmd {throttle:.2f}   Brake cmd {brake:.2f}",
            (20, 118),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.56,
            WHITE,
            2,
        )

    return frame


# ----------------------------
# Main capture loop
# ----------------------------

def main():
    print("Focus/click the BeamNG game window now...")
    time.sleep(3)

    hwnd, title, rect = get_foreground_window()

    print("Capturing foreground window:")
    print(f"  title = {title!r}")
    print(f"  rect  = {rect}")
    print(f"Keeping last {MAX_FRAMES} frames in RAM.")
    print("Press S to dump RAM buffer to disk. Press ESC to quit.")

    threading.Thread(target=control_listener, daemon=True).start()
    beamng_telemetry.start("127.0.0.1", 5057)
    frame_buffer = deque(maxlen=MAX_FRAMES)

    interval = 1.0 / FPS
    next_t = time.perf_counter()
    last_stats_t = time.perf_counter()
    frame_count = 0
    last_frame_count = 0

    cv2.namedWindow("BeamNG Capture", cv2.WINDOW_NORMAL)

    with mss.MSS() as sct:
        try:
            while True:
                if not win32gui.IsWindow(hwnd):
                    raise RuntimeError("Captured window disappeared.")

                x1, y1, x2, y2 = win32gui.GetWindowRect(hwnd)

                left = x1 + BORDER_LEFT
                top = y1 + BORDER_TOP
                width = (x2 - BORDER_RIGHT) - left
                height = (y2 - BORDER_BOTTOM) - top

                if width <= 0 or height <= 0:
                    time.sleep(0.1)
                    continue

                shot = sct.grab({
                    "left": left,
                    "top": top,
                    "width": width,
                    "height": height,
                })

                frame = np.array(shot)
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

                now = time.perf_counter()
                frame_buffer.append((now, frame))
                frame_count += 1

                steer, throttle, brake, last_rx = get_latest_controls()
                stale = (last_rx == 0.0) or ((now - last_rx) > 0.5)

                # Resize first, then draw overlay onto preview.
                preview = cv2.resize(
                    frame,
                    None,
                    fx=PREVIEW_SCALE,
                    fy=PREVIEW_SCALE,
                    interpolation=cv2.INTER_AREA,
                )

                telemetry = beamng_telemetry.get()
                preview = draw_control_overlay(
                    preview,
                    steer,
                    throttle,
                    brake,
                    telemetry=telemetry,
                    stale=stale,
                )

                cv2.imshow("BeamNG Capture", preview)

                key = cv2.waitKey(1) & 0xFF

                if key == 27:  # ESC
                    break
                elif key in (ord("s"), ord("S")):
                    dump_frames(frame_buffer)

                # Stats once per second
                if now - last_stats_t >= 1.0:
                    fps_now = frame_count - last_frame_count
                    print(
                        f"\rpreview_fps={fps_now:2d} "
                        f"steer={steer:+.2f} throttle={throttle:.2f} brake={brake:.2f} "
                        f"{'STALE' if stale else 'LIVE'}      ",
                        end="",
                        flush=True,
                    )
                    last_frame_count = frame_count
                    last_stats_t = now

                next_t += interval
                sleep = next_t - time.perf_counter()

                if sleep > 0:
                    time.sleep(sleep)
                else:
                    next_t = time.perf_counter()

        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()