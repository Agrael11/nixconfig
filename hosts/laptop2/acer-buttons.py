"""Nitro ANV17-41 controls, running in the graphical user's session."""
import socket
import subprocess
import sys
from pathlib import Path

PROFILES = ("power-saver", "balanced", "performance")
MODE = b"wmi PNP0C14:00 000000bc 00000000"
NITRO = bytes.fromhex("04 81 ff")


def cycle():
    current = subprocess.check_output(["powerprofilesctl", "get"], text=True).strip()
    target = PROFILES[(PROFILES.index(current) + 1) % len(PROFILES)]
    subprocess.run(["powerprofilesctl", "set", target], check=True)
    subprocess.run(["notify-send", "-a", "Acer Mode", "-t", "1800",
                    "-h", "string:x-canonical-private-synchronous:acer-mode",
                    "Power profile", target.replace("-", " ").title()])


def mode():
    with socket.socket(socket.AF_UNIX) as acpi:
        acpi.connect("/run/acpid.socket")
        with acpi.makefile("rb") as events:
            for event in events:
                if event.strip() == MODE:
                    cycle()
    raise ConnectionError("acpid disconnected")


def nitrosense():
    from evdev import UInput, ecodes


    devices = Path("/sys/bus/hid/devices").glob("0018:1025:174B.*/hidraw/hidraw*")
    device, = devices
    with (
        (Path("/dev") / device.name).open("rb", buffering=0) as hid,
        UInput({ecodes.EV_KEY: [ecodes.KEY_NUMLOCK]}, name="Acer Nitro Num Lock") as key,
    ):
        while report := hid.read(256):
            if report == NITRO:
                for value in (1, 0):
                    key.write(ecodes.EV_KEY, ecodes.KEY_NUMLOCK, value)
                    key.syn()
    raise ConnectionError("Acer control device disconnected")


if __name__ == "__main__":
    if sys.argv[1] == "mode":
        mode()
    else:
        nitrosense()
