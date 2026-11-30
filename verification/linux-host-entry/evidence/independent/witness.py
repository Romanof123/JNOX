"""Read-only RSP/QMP observation on a private, serialized JNOX/Linux QEMU trial."""
import argparse
import gzip
import hashlib
import json
import re
import socket
import struct
import subprocess
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path


IMAGE_SHA = '4eb5c87867473f20f5ce5084c23f3dff587c84327f3fbba0cfe3157133c20c29'
CPIO_SHA = 'ffadc8e8e3229fa7fe5a34dc3d0a437f05675cd0a359b7adec21bcddcdbb34f8'
APK_SHA = '859ad147c29bf3c6d84a3ff84280aa5c94d890dc37ada31b072d099a8437f8e0'
ENTRY = 0x40200000
RAM = 0x40000000
BACKING = 0x50000000
BLOCK = 0x200000
PA_MASK = 0x0000fffffffff000


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2) + '\n')


def symbol_map(text):
    symbols = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    return symbols


def alpine_symbols(path):
    check(sha(path.read_bytes()) == APK_SHA, 'Alpine source APK hash')
    with gzip.open(path) as stream, tarfile.open(fileobj=stream, mode='r|', ignore_zeros=True) as apk:
        for entry in apk:
            if entry.name == 'boot/System.map-6.18.65-0-virt':
                return symbol_map(apk.extractfile(entry).read().decode())
    raise ValueError('missing Alpine symbols')


class Remote:
    def __init__(self, sock):
        self.sock = sock
        self.reader = sock.makefile('rb')
        self.registers = {}
        self.next_reg = 0
        self.request('qSupported:qXfer:features:read+;xmlRegisters=aarch64')
        self.parse_xml('target.xml')

    def request(self, msg):
        data = msg.encode()
        self.sock.sendall(b'$' + data + b'#' + f'{sum(data) % 256:02x}'.encode())
        while True:
            prefix = self.reader.read(1)
            if prefix == b'$':
                break
            check(prefix == b'+', f'GDB remote prefix {prefix!r}')
        response = bytearray()
        while True:
            char = self.reader.read(1)
            if char == b'#':
                break
            check(char, 'GDB remote closed')
            response.extend(char)
        check(int(self.reader.read(2), 16) == sum(response) % 256, 'GDB remote checksum')
        self.sock.sendall(b'+')
        return response.decode()

    def parse_xml(self, name):
        text = ''
        while True:
            chunk = self.request(f'qXfer:features:read:{name}:{len(text):x},800')
            check(chunk.startswith(('m', 'l')), 'GDB target XML')
            text += chunk[1:]
            if chunk[0] == 'l':
                break
        for item in ET.fromstring(text.replace('xi:include', 'include')).iter():
            if item.tag.endswith('include'):
                self.parse_xml(item.attrib['href'])
            if item.tag == 'reg':
                n = int(item.get('regnum', self.next_reg))
                self.next_reg = n + 1
                self.registers[item.attrib['name'].upper()] = n

    def reg(self, name):
        aliases = {'SCTLR_EL1': ('SCTLR',), 'VBAR_EL1': ('VBAR',), 'TTBR1_EL1': ('TTBR1',)}
        for candidate in (name, *aliases.get(name, ())):
            if candidate in self.registers:
                data = self.request(f'p{self.registers[candidate]:x}')
                check(re.fullmatch('[0-9a-fA-F]+', data) and len(data) in (8, 16), name)
                return int.from_bytes(bytes.fromhex(data), 'little')
        raise ValueError(f'missing {name} in {self.registers.keys()}')

    def regs(self, names):
        return {name: self.reg(name) for name in names.split()}

    def read(self, addr, size):
        data = bytes.fromhex(self.request(f'm{addr:x},{size:x}'))
        check(len(data) == size, 'GDB read')
        return data

    def resume(self, operation):
        reply = self.request(operation)
        check(reply.startswith(('T05', 'S05')), f'unexpected GDB stop {reply}')

    def until(self, addr):
        check(self.request(f'Z1,{addr:x},4') == 'OK', 'hardware break')
        self.resume('c')
        check(self.reg('PC') == addr, 'breakpoint PC')
        check(self.request(f'z1,{addr:x},4') == 'OK', 'remove break')


class Monitor:
    def __init__(self, sock, directory):
        self.io = sock.makefile('rwb')
        self.dir = directory
        check('QMP' in json.loads(self.io.readline()), 'QMP greeting')
        self.request('qmp_capabilities')

    def request(self, cmd, **args):
        self.io.write((json.dumps({'execute': cmd, 'arguments': args}) + '\n').encode())
        self.io.flush()
        while True:
            msg = json.loads(self.io.readline())
            if 'event' in msg:
                continue
            check('return' in msg, f'QMP {cmd}: {msg}')
            return msg['return']

    def physical(self, addr, size, name):
        path = self.dir / name
        self.request('pmemsave', val=addr, size=size, filename=str(path))
        data = path.read_bytes()
        check(len(data) == size, 'QMP physical capture size')
        return data


def stages(m, regs, out):
    check(regs['HCR_EL2'] & 1 and regs['HCR_EL2'] & (1 << 31), 'EL2 VM and AArch64')
    vtcr = regs['VTCR_EL2']
    check((vtcr & 63, vtcr >> 6 & 3, vtcr >> 14 & 3) == (25, 1, 0), '39-bit IPA + level 1 + 4K')
    root_addr = regs['VTTBR_EL2'] & PA_MASK
    root = struct.unpack('<512Q', m.physical(root_addr, 4096, 's2-l1.bin'))
    check([i for i,d in enumerate(root) if d & 1] == [1] and root[1] & 3 == 3, 'only guest RAM L1')
    table_addr = root[1] & PA_MASK
    row = struct.unpack('<512Q', m.physical(table_addr, 4096, 's2-l2.bin'))
    leaves = []
    for i,d in enumerate(row):
        if not d & 1:
            continue
        base = d & PA_MASK
        check(i < 128 and d & 3 == 1 and base == BACKING + i * BLOCK, 'stage-2 block mapping')
        check(d >> 6 & 3 == 3 and d & 1024 and not d & (1 << 54), 'RW, AF and executable guest block')
        leaves.append({'ipa': RAM + i * BLOCK, 'pa': base, 'desc': hex(d)})
    check(len(leaves) == 128, '256 MiB stage-2 coverage')
    dump(out/'stage2.json', {'root':hex(root_addr), 'next':hex(table_addr), 'leaves':leaves})
    return lambda ipa: leaves[(ipa-RAM)//BLOCK]['pa'] + (ipa-RAM)%BLOCK


def fdt(path, wanted_initrd, challenge):
    def prop(node, key, type_='s'):
        return subprocess.check_output(['fdtget','-t',type_,path,node,key], text=True).strip()
    def children(node):
        return subprocess.check_output(['fdtget','-l',path,node], text=True).splitlines()
    def cells(node, key):
        return [int(x,16) for x in prop(node,key,'x').split()]
    allowed = {'chosen','cpus','memory@40000000','serial@9000000','timer','clock-24mhz','psci','interrupt-controller@8000000'}
    nodes = set(children('/'))
    check(nodes == allowed and children('/cpus') == ['cpu@0'], 'guest-only node inventory')
    for node in allowed - {'cpus'}:
        check(not children('/'+node), 'unexpected child of '+node)
    check(not children('/cpus/cpu@0'), 'unexpected CPU child')
    check(cells('/memory@40000000','reg') == [0,RAM,0,0x10000000],'guest RAM')
    check(cells('/serial@9000000','reg') == [0,0x9000000,0,4096], 'guest PL011')
    check(cells('/interrupt-controller@8000000','reg') == [0,0x8000000,0,4096,0,0x8010000,0,8192], 'guest GIC')
    check(prop('/psci','method') == 'hvc' and prop('/chosen','stdout-path') == '/serial@9000000','PSCI/console')
    check(prop('/cpus/cpu@0','compatible') == 'arm,cortex-a72' and cells('/cpus/cpu@0','reg') == [0], 'one Cortex-A72')
    check(prop('/timer','compatible') == 'arm,armv8-timer', 'guest timer')
    args = prop('/chosen','bootargs').split()
    check(set(['earlycon=pl011,mmio32,0x09000000','rdinit=/init','console=ttyAMA0,115200','jnox.challenge='+challenge]) <= set(args), 'guest command line')
    start, end = (cells('/chosen','linux,initrd-'+k) for k in ('start','end'))
    check(start == [0,0x48000000] and end == [0,start[1]+wanted_initrd], 'guest initrd range')
    return {'nodes': sorted(nodes), 'bootargs':' '.join(args),'initrd_start':start[1],'initrd_end':end[1]}


def observe(r, m, out, host, symbols, image, cpio, dtb, challenge):
    eret = host['hv_guest_eret']
    r.until(eret)
    state = r.regs('PC CPSR ELR_EL2 SPSR_EL2 HCR_EL2 VTTBR_EL2 VTCR_EL2 VBAR_EL2')
    check(state['CPSR'] & 15 == 9 and state['ELR_EL2'] == ENTRY and state['SPSR_EL2'] & 0x3cf == 0x3c5, 'JNOX EL2 ERET state')
    check(r.read(eret,4) == bytes.fromhex('e0039fd6'), 'actual ERET opcode')
    dump(out/'host-eret.json', state)
    r.resume('s')
    entry = r.regs('PC CPSR X0 X1 X2 X3 SCTLR_EL1 HCR_EL2 VTCR_EL2 VTTBR_EL2')
    check(entry['PC'] == ENTRY and entry['CPSR'] & 0x3cf == 0x3c5 and not entry['SCTLR_EL1'] & 1, 'EL1h Image entry with MMU off')
    check([entry[f'X{i}'] for i in range(4)] == [0x47e00000,0,0,0], 'EL1 Image entry arguments')
    entry['guest_first64'] = r.read(ENTRY,64).hex()
    check(entry['guest_first64'] == image[:64].hex(), 'guest-visible Image header')
    dump(out/'entry.json',entry)
    translate = stages(m, entry, out)
    kernel = m.physical(translate(ENTRY),len(image),'live-Image.bin')
    check(kernel == image and sha(kernel) == IMAGE_SHA, 'full live Linux Image versus pinned operand')
    live_cpio = m.physical(translate(0x48000000),len(cpio),'live-initrd.bin')
    check(live_cpio == cpio and sha(live_cpio) == CPIO_SHA, 'full live initramfs versus pin')
    first = r.read(entry['X0'],8)
    magic,size = struct.unpack('>II',first)
    check(magic == 0xd00dfeed and 40 <= size <= BLOCK, 'guest-visible FDT size')
    actual = m.physical(translate(entry['X0']),size,'live.dtb')
    check(actual == dtb.read_bytes(), 'live FDT equals firmware input')
    parsed = fdt(out/'live.dtb',len(cpio),challenge)
    (out/'live.dts').write_bytes(subprocess.check_output(['dtc','-I','dtb','-O','dts',out/'live.dtb']))
    dump(out/'operands.json',{**parsed,'Image':sha(kernel),'initramfs':sha(live_cpio),'dtb':sha(actual),'linux_banner':kernel[symbols['linux_banner']-symbols['_text']:].split(b'\x00',1)[0].decode().rstrip()})
    primary = ENTRY + symbols['primary_entry'] - symbols['_text']
    r.until(primary)
    check(r.reg('CPSR') & 15 == 5 and r.read(primary,24) == image[primary-ENTRY:primary-ENTRY+24], 'Alpine primary_entry')
    dump(out/'primary-entry.json',{'pc':hex(primary),'insns':r.read(primary,24).hex()})
    trap = state['VBAR_EL2'] + 0x400
    records = []
    serial = bytearray()
    writer_pc = None
    for i in range(5000):
        r.until(trap)
        regs = r.regs('ESR_EL2 FAR_EL2 HPFAR_EL2 ELR_EL2 SPSR_EL2 SCTLR_EL1 VBAR_EL1')
        syndrome = regs['ESR_EL2']
        ipa = (regs['HPFAR_EL2'] & 0xfffffffff0) << 8 | regs['FAR_EL2'] & 4095
        if syndrome >> 26 == 0x24 and syndrome & (1 << 24) and syndrome & (1 << 6) and ipa == 0x9000000:
            check(regs['SPSR_EL2'] & 15 == 5 and regs['SCTLR_EL1'] & 1,'writing Linux EL1h with MMU on')
            srt = syndrome >> 16 & 31
            value = 0 if srt == 31 else r.reg('X'+str(srt)) & 255
            serial.append(value)
            regs.update(index=i, srt=srt, value=value, guest_ipa=ipa)
            records.append(regs)
            with (out/'trapped-uart.jsonl').open('a') as fp:
                fp.write(json.dumps(regs) + '\n')
            (out/'guest-uart.bin').write_bytes(serial)
            if writer_pc is None:
                writer_pc = regs['ELR_EL2']
                sym = symbols['pl011_putc']
                file_at = sym - symbols['_text']
                offset_in_function = (writer_pc - sym) & 4095
                function_size = symbols['qdf2400_e44_putc'] - sym
                check(offset_in_function < function_size and srt == 1, 'store within Alpine pl011_putc')
                r.resume('s')
                r.until(writer_pc)
                live_func = r.read(writer_pc-offset_in_function, function_size)
                pinned_func = image[file_at:file_at+function_size]
                live_insn = live_func[offset_in_function:offset_in_function+4]
                pinned_insn = pinned_func[offset_in_function:offset_in_function+4]
                check(live_insn == pinned_insn and int.from_bytes(live_insn,'little') in (0xb9000061,0x39000061),'pinned PL011 data-register store instruction')
                equal = sum(a == b for a,b in zip(live_func,pinned_func))
                check(equal >= function_size*3//4, 'full sampled live PL011 function differs from Alpine code')
                writer = r.regs('PC CPSR SCTLR_EL1 X1 X3')
                check(writer['CPSR'] & 15 == 5 and writer['SCTLR_EL1'] & 1, 'observed guest virtual instruction')
                dump(out/'pl011-instruction.json',dict(**writer,function='pl011_putc',function_link_address=hex(sym),runtime_offset=offset_in_function,instruction=live_insn.hex(),file_offset=file_at+offset_in_function,matching_function_bytes=equal,function_size=function_size))
                continue
            check(regs['ELR_EL2'] == writer_pc, 'unexpected PL011 writer while capturing banner')
            if value == 10 and b'Linux version 6.18.65-0-virt ' in serial:
                break
        r.resume('s')
    else:
        raise ValueError('no Linux version line from guest UART stores')
    # Observe the instruction after the vector slot and the next guest trap, allowing the last byte to reach the serial backend.
    r.resume('s')
    r.until(trap)
    raw = (out/'uart.log').read_bytes().replace(b'\r',b'')
    local = bytes(serial).replace(b'\r',b'')
    banner = next(s for s in local.splitlines() if b'Linux version 6.18.65-0-virt ' in s)
    check(banner in raw, 'full trapped Linux version line also visible on serial backend')
    pcs = sorted({v['ELR_EL2'] for v in records})
    vbars = sorted({v['VBAR_EL1'] for v in records})
    dump(out/'console.json',{'guest_uart_bytes':len(serial),'matching_serial_line':banner.decode(),'trap_counts':i+1,'guest_write_pcs':[hex(v) for v in pcs],'guest_vbars':[hex(v) for v in vbars]})


def main():
    p = argparse.ArgumentParser()
    for arg in ('host','image','cpio','dtb','apk','out'):
        p.add_argument('--'+arg,type=Path,required=True)
    p.add_argument('--challenge',required=True)
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir()
    image, cpio = a.image.read_bytes(), a.cpio.read_bytes()
    check(sha(image) == IMAGE_SHA and sha(cpio) == CPIO_SHA, '#502 pinned input bytes')
    check(b'Linux version 6.18.65-0-virt ' in image, 'pinned Alpine banner')
    symbols = alpine_symbols(a.apk)
    host = symbol_map(subprocess.check_output(['llvm-nm','-n',a.host],text=True))
    with tempfile.TemporaryDirectory(prefix='jno-x501-') as tmp:
        tmp = Path(tmp)
        args = ['qemu-system-aarch64','-machine','virt,virtualization=on,gic-version=2','-cpu','cortex-a72','-smp','1','-m','512M','-accel','tcg','-nodefaults','-nic','none','-display','none','-monitor','none','-serial','file:'+str(out/'uart.log'),'-S','-gdb',f'unix:{tmp}/rsp,server=on,wait=off','-qmp',f'unix:{tmp}/qmp,server=on,wait=off','-kernel',str(a.host)]
        for name,path in (('image',a.image),('initrd',a.cpio),('dtb',a.dtb)):
            args.extend(['-fw_cfg',f'name=opt/org.jnox/linux-{name},file={path}'])
        dump(out/'launch.json',{'argv':args,'host_sha256':sha(a.host.read_bytes()),'verifier_sha256':sha(Path(__file__).read_bytes()),'alpine_apk_sha256':APK_SHA})
        with (out/'qemu.stderr').open('wb') as err:
            proc = subprocess.Popen(args,stderr=err,stdout=subprocess.DEVNULL)
            try:
                with socket.socket(socket.AF_UNIX) as gs, socket.socket(socket.AF_UNIX) as qs:
                    for path,s in ((tmp/'rsp',gs),(tmp/'qmp',qs)):
                        s.settimeout(75)
                        for _ in range(300):
                            if path.exists():
                                break
                            check(proc.poll() is None,'QEMU exited before socket')
                            time.sleep(0.02)
                        s.connect(str(path))
                    r, m = Remote(gs), Monitor(qs,out)
                    dump(out/'register-names.json',r.registers)
                    observe(r,m,out,host,symbols,image,cpio,a.dtb,a.challenge)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
    print('Observed EL2 to pinned Alpine Linux EL1 entry and trapped Linux version line',flush=True)


if __name__ == '__main__':
    main()
