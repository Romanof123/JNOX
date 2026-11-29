"""Send ordinary QMP input one packet at a time and verify its guest virtio report."""
from datetime import datetime, timezone
import struct
import time

from qemu_capture import journal_location, request


def guest_event(word):
    kind, code, value = word & 0xffff, (word >> 16) & 0xffff, word >> 32
    if kind == 3 and code in (0, 1) and value <= 32767:
        return ["ABS_X" if code == 0 else "ABS_Y", value]
    if kind == 1 and code == 272 and value in (0, 1):
        return ["BTN_LEFT", value]
    return ["SYN_REPORT"] if word == 0 else ["unrecognized"]


class Tablet:
    def __init__(self, qmp, kernel, private, receipt, tick):
        self.qmp = qmp
        self.path = private / "tablet-journal"
        self.tick = tick
        self.trace = {"acquired": False, "packets": []}
        receipt.setdefault("diagnostic", {})["tablet"] = self.trace
        self.state = journal_location(kernel, "jnox_tablet_state")
        self.events = journal_location(kernel, "jnox_tablet_events")
        if self.state[1] != 12 * 8 or self.events[1] != 64 * 32:
            raise ValueError("unexpected guest tablet journal layout")
        while True:
            self.tick()
            state = self.read_state()
            if state[1:3] == (1, 1):  # owner is slot zero, phase is live
                self.trace["acquired"] = True
                self.last_sequence = state[9]
                break
            if state[2] in (2, 3):
                raise ValueError("guest tablet retired before input")
            time.sleep(.02)

    def read(self, symbol):
        address, size = symbol
        request(self.qmp, "pmemsave", val=address, size=size, filename=str(self.path))
        data = self.path.read_bytes()
        if len(data) != size:
            raise ValueError("short guest tablet journal")
        return data

    def read_state(self):
        return struct.unpack("<12Q", self.read(self.state))

    def motion(self, x, y):
        axes = (("x", (x * 32767 + 318) // 319), ("y", (y * 32767 + 238) // 239))
        controls = [{"type": "abs", "data": {"axis": axis, "value": value}} for axis, value in axes]
        expected = [3 | (code << 16) | (value << 32) for code, (_, value) in enumerate(axes)]
        self.send(controls, expected, {"action": "motion", "point": [x, y]})

    def button(self, down):
        controls = [{"type": "btn", "data": {"button": "left", "down": down}}]
        self.send(controls, [1 | (272 << 16) | (int(down) << 32)], {"action": "press" if down else "release"})

    def send(self, controls, expected, packet):
        before = self.read_state()
        if before[1:3] != (1, 1) or before[9] != self.last_sequence:
            raise ValueError("guest tablet ownership or sequence changed between packets")
        start = before[9]
        packet.update(after_sequence=start, sent_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                      acknowledged=False)
        self.trace["packets"].append(packet)
        request(self.qmp, "input-send-event", events=controls)
        # The kernel publishes the event row and sequence before counting SYN_REPORT.
        # Use both counters, then check every raw event up to that exact report.
        expected = [*expected, 0]
        while True:
            self.tick()
            current = self.read_state()
            head = current[9]
            packet["observed_through"] = head
            if current[1:3] != (1, 1) or not start <= head <= start + len(expected):
                raise ValueError("guest tablet lost ownership or packet sequence")
            if current[10] > before[10]:
                rows = sorted((seq, word, length) for seq, word, _, length in
                              struct.iter_unpack("<4Q", self.read(self.events)) if start < seq <= head)
                packet["guest_events"] = [guest_event(word) for _, word, _ in rows]
                wanted = [(start + i, word, 8) for i, word in enumerate(expected, 1)]
                if rows != wanted or current[10] != before[10] + 1:
                    raise ValueError("guest tablet report differs from sent packet")
                self.last_sequence = head
                packet.update(acknowledged=True, observed_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"))
                return
            time.sleep(.02)
