"""Observe the two fixture-owned lock records across one actual server replacement."""
import struct

from qemu_capture import request
from rotation_tiles import role_witness_address


class LockProbe:
    def __init__(self, kernel, package, slots, qmp, private):
        self.qmp = qmp
        self.path = private / "primary-loss-witness"
        self.addr = {slot: role_witness_address(kernel, package / slots[slot]["elf"], slot,
                                               "jnox_xwl_lock_loss_witness", 64)
                     for slot in (1, 5)}
        self.old_inode = None

    def words(self, slot):
        request(self.qmp, "pmemsave", val=self.addr[slot], size=64, filename=str(self.path))
        return struct.unpack("<8Q", self.path.read_bytes())

    def before_close(self):
        if any(self.words(1)) or any(self.words(5)):
            raise ValueError("primary-loss witness populated before the close")

    def retired(self, receipt):
        primary = self.words(1)
        inode = primary[2]
        if not 0 < inode <= 0xffffffff or primary != (1, 1, inode, 1, 0, 0, 0, 1):
            raise ValueError("primary did not witness its own permanent lock before exit")
        self.old_inode = inode
        receipt["primary_lock"] = {"owner_pid": 1, "inode": inode, "exit_status": 86}

    def recovered(self, receipt):
        standby = self.words(5)
        inode = standby[5]
        if (self.old_inode is None or inode == self.old_inode or not 0 < inode <= 0xffffffff
                or standby != (1, 5, self.old_inode, 1, 3, inode, 5, 3)):
            raise ValueError("successor did not observe ESRCH and replace the primary lock")
        receipt["successor_lock"] = {"old_owner_pid": 1, "old_inode": self.old_inode,
                                     "owner_probe_errno": 3, "owner_pid": 5, "inode": inode}
