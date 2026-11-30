"""QEMU GDB Remote Serial Protocol over a private local socket, in ACK mode."""
import re
import xml.etree.ElementTree as ET


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Remote:
    def __init__(self, sock):
        self.sock = sock
        self.reader = sock.makefile("rb")
        self.registers = {}
        self.next_reg = 0
        self.request("qSupported:qXfer:features:read+;xmlRegisters=aarch64")
        self.xml("target.xml")

    def request(self, msg):
        data = msg.encode()
        self.sock.sendall(b"$" + data + b"#" + f"{sum(data) % 256:02x}".encode())
        prefix = self.reader.read(1)
        require(prefix == b"+", f"GDB request acknowledgement {prefix!r}")
        require(self.reader.read(1) == b"$", "GDB reply start")
        response = bytearray()
        while True:
            char = self.reader.read(1)
            if char == b"#":
                break
            require(char, "GDB remote closed")
            response.extend(char)
        require(int(self.reader.read(2), 16) == sum(response) % 256, "GDB checksum")
        self.sock.sendall(b"+")
        return response.decode()

    def xml(self, name):
        data = ""
        while True:
            chunk = self.request(f"qXfer:features:read:{name}:{len(data):x},800")
            require(chunk.startswith(("m", "l")), "GDB target XML")
            data += chunk[1:]
            if chunk[0] == "l":
                break
        for item in ET.fromstring(data.replace("xi:include", "include")).iter():
            if item.tag.endswith("include"):
                self.xml(item.attrib["href"])
            if item.tag == "reg":
                number = int(item.get("regnum", self.next_reg))
                self.next_reg = number + 1
                # QEMU also advertises FPCR/FPSR in its read-only system-register
                # feature. Keep their writable FPU-feature definitions.
                key = item.attrib["name"].upper()
                if key not in self.registers or (key in {"FPCR", "FPSR"} and name == "aarch64-fpu.xml"):
                    self.registers[key] = (number, int(item.attrib["bitsize"]))

    def register(self, name):
        aliases = {"SCTLR_EL1": "SCTLR", "CPACR_EL1": "CPACR", "SCR_EL3": "SCR"}
        for key in (name, aliases.get(name)):
            if key in self.registers:
                return self.registers[key]
        raise ValueError(f"missing GDB target register {name}")

    def get(self, name):
        number, width = self.register(name)
        data = self.request(f"p{number:x}")
        require(re.fullmatch("[0-9a-fA-F]+", data) and len(data) * 4 == width,
                f"GDB register {name} returned {data!r}")
        return int.from_bytes(bytes.fromhex(data), "little")

    def set(self, name, value):
        number, width = self.register(name)
        data = value.to_bytes(width // 8, "little").hex()
        require(self.request(f"P{number:x}={data}") == "OK", f"GDB set {name}")

    def breakpoint(self, addr, enable):
        cmd = "Z1" if enable else "z1"
        require(self.request(f"{cmd},{addr:x},4") == "OK", f"GDB breakpoint {addr:#x}")

    def run(self, command):
        stop = self.request(command)
        require(stop.startswith(("T05", "S05", "T02", "S02")), f"GDB stop {stop}")
        return self.get("PC")
