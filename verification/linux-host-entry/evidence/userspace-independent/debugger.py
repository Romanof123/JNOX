"""RSP/QMP transport reused from the independent #501 entry observer."""
import json
import re
import xml.etree.ElementTree as ET


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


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
