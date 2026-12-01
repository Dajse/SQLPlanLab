"""System RAM pressure, sampled without installing a monitoring dependency."""
import re
import subprocess
import sys
from pathlib import Path


def system_ram_percent():
    if sys.platform == "darwin":
        output = subprocess.check_output(["/usr/bin/vm_stat"], text=True, timeout=2)
        total = int(subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "hw.memsize"], text=True, timeout=2))
        match = re.search(r"page size of (\d+) bytes", output)
        if match is None or total <= 0:
            raise ValueError("No se pudo medir la RAM fisica.")
        pages = {name.strip(): int(count) for name, count in
                 re.findall(r"^([^:\n]+):\s+(\d+)\.", output, re.MULTILINE)}
        required = ("Pages active", "Pages wired down", "Pages occupied by compressor")
        if any(name not in pages for name in required):
            raise ValueError("vm_stat no informa los contadores de RAM requeridos.")
        return min(100.0, sum(pages[name] for name in required) * int(match[1]) / total * 100)
    if sys.platform.startswith("linux"):
        fields = dict(re.findall(r"^(\w+):\s+(\d+)", Path("/proc/meminfo").read_text(),
                                 re.MULTILINE))
        return (1 - int(fields["MemAvailable"]) / int(fields["MemTotal"])) * 100
    raise ValueError("El limite porcentual de RAM requiere macOS o Linux.")


class RamGuard:
    def __init__(self, percent=0):
        self.percent = percent
        self.last_check = float("-inf")

    def check(self):
        import time
        now = time.monotonic()
        if not self.percent or now - self.last_check < 0.5:
            return ""
        self.last_check = now
        used = system_ram_percent()
        if used >= self.percent:
            return (f"RAM del sistema {used:.1f}% >= limite {self.percent}%. "
                    "La captura ya usa disco; se detiene para proteger el equipo.")
        return ""
