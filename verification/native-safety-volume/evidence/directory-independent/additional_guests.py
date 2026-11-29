"""Independent constructed v2 records and additional cold remounts."""
from pathlib import Path
import json
import shutil
import struct
import sys

out = Path(sys.argv[1])
sys.path.insert(0, str(Path.cwd() / 'verification/native-safety-volume'))
from verify import boot

def crc(data):
    value = 0xffffffff
    for octet in data:
        value ^= octet
        for _ in range(8):
            value = (value >> 1) ^ (0x82f63b78 if value & 1 else 0)
    return value ^ 0xffffffff

def set_block(disk, n, data):
    assert len(data) == 512
    return disk[:512*n] + data + disk[512*(n+1):]

def record(slot, name, generation, data):
    raw = bytearray(512)
    raw[:8] = b'JNXFILE2'
    struct.pack_into('<QI', raw, 8, generation, len(data))
    raw[20:23] = bytes([(generation-1) % 2, slot, len(name)])
    struct.pack_into('<I', raw, 24, crc(data.ljust(512,b'\0')))
    raw[28:28+len(name)] = name
    struct.pack_into('<I', raw, 508, crc(raw[:508]))
    return bytes(raw)

def fixture(name, data):
    path = out / ('extra-' + name + '.raw')
    with path.open('xb') as stream:
        stream.write(data)
    return path

def trial(name, path, package, mode, expected, *, writable=False,
          counts=(0,0,0), generation=None, data=None, file='config'):
    result = boot(shutil.which('qemu-system-aarch64'), out / ('package-' + package) / 'kernel.elf',
                  out / ('extra-' + name), path, mode, writable, counts,
                  generation=generation, contents=data)
    assert path.read_bytes() == expected, name
    result.update(file='/safe/' + file, whole_disk_compared_bytes=len(expected))
    results[name] = result

assert crc(b'123456789') == 0xe3069283
results = {}
original = (out/'provisioned.raw').read_bytes()
config = (out/'config.raw').read_bytes()
cut = (out/'cut.raw').read_bytes()
new = (out/'successor.bin').read_bytes()
old = (out/'initial.bin').read_bytes()
cal = (out/'calibration.bin').read_bytes()
assert config[13*512:14*512] == record(3,b'config',2,new)
assert config[14*512:15*512] == record(3,b'config',2,new)
assert cut == set_block(set_block(original,16,new),13,record(3,b'config',2,new))

# Two well-formed checksummed records whose publication order or contents conflict.
same_gen = set_block(config,14,record(3,b'config',2,new[1:]))
gap = set_block(config,13,record(3,b'config',5,old))
both_bad = set_block(set_block(config,13,bytes(512)),14,bytes(512))
for name, image in [('same-generation-disagreement',same_gen),('generation-gap',gap),('both-invalid',both_bad)]:
    trial(name,fixture(name,image),'corrupt-ro-read','corrupt',image)

# A canonical single surviving old commit with new data present in the other bank.
surviving_old = set_block(cut,13,bytes(512))
survivor = fixture('single-old',surviving_old)
trial('single-old-read',survivor,'read-ro-read','read',surviving_old,generation=1,data=old)
trial('single-old-write',survivor,'degraded-rw-write','degraded',surviving_old,writable=True)

# Replacing a different healthy file on a degraded volume must succeed.
neighbor = fixture('neighbor-write',cut)
cal_next = set_block(set_block(set_block(cut,4,new),1,record(0,b'calibration',2,new)),2,record(0,b'calibration',2,new))
trial('healthy-neighbor-write',neighbor,'cal-replace-rw-write','replace',cal_next,
      writable=True,counts=(3,3,0),generation=2,file='calibration')
trial('healthy-neighbor-read',neighbor,'cal-read-ro-read','read',cal_next,
      generation=2,data=new,file='calibration')
trial('degraded-config-remains-readable',neighbor,'read-ro-read','read',cal_next,generation=2,data=new)

with (out/'extras.json').open('x') as stream:
    json.dump(results,stream,indent=2)
print(f'{len(results)} independent extra guest boots passed.')
