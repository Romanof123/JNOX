"""Cross-check native and 7-Zip readbacks against independent oracle bytes."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path


def digest(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
        return h.hexdigest()


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def uart_file(lines, tag):
    data = bytearray()
    for line in lines:
        if line.startswith(tag + ' '):
            _, _, pos, hexbytes = line.split()
            checked(int(pos) == len(data) and re.fullmatch(r'(?:[0-9a-f]{2}){1,32}', hexbytes), line)
            data.extend(bytes.fromhex(hexbytes))
    return data


def run(tree, source, archiver):
    report = {}
    for fs in ('fat32', 'exfat', 'ext4'):
        fsdir = tree / fs
        if (fsdir / fs).is_dir():
            fsdir = fsdir / fs
        expected = {name: (source / fs / name).read_bytes() for name in ('nested', 'root', 'empty')}
        volume = fsdir / (fs + '.raw')
        extracted = {}
        for name, member in [('nested', 'DOCS/HELLO.BIN'), ('root', 'ROOT.BIN'), ('empty', 'EMPTY.BIN')]:
            if fs == 'exfat':
                data = (fsdir / 'tsk' / name).read_bytes()
            else:
                data = subprocess.check_output([archiver, 'x', '-so', str(volume), member])
            checked(data == expected[name], fs + ':' + member)
            extracted[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        if fs == 'exfat':
            listing = (fsdir / 'tsk' / 'listing.txt').read_text()
            names = set(re.findall(r'^r/r \d+:\s*(.+)$', listing, flags=re.M))
        else:
            listing = subprocess.check_output([archiver, 'l', '-slt', str(volume)]).decode(errors='replace')
            names = set(re.findall(r'(?im)^Path = (.*?)\r?$', listing))
        checked({'DOCS/HELLO.BIN', 'ROOT.BIN', 'EMPTY.BIN'} <= {v.replace('\\','/') for v in names}, fs + ': missing names')
        observed = {}
        for mode, image in [('positive', volume), ('rejected', fsdir / 'damaged.raw')]:
            receipt = json.loads((fsdir / mode / 'receipt.json').read_text())
            trace = fsdir / mode / 'uart.bin'
            media = [line for line in trace.read_text('ascii').splitlines() if line.startswith('MEDIA ')]
            statuses = [line for line in media if not line.startswith(('MEDIA ROOTDATA ', 'MEDIA DATA '))]
            n = len(expected['nested'])
            wanted = (['MEDIA RAW -13', 'MEDIA WRITE -30', 'MEDIA MISSING -2', 'MEDIA TRAVERSAL -22',
                       'MEDIA EMPTY 0 0', 'MEDIA ROOT ' + str(len(expected['root'])), f'MEDIA FILE {n}',
                       f'MEDIA EOF {n} 0', 'MEDIA COMPLETE 120'] if mode == 'positive' else
                      ['MEDIA RAW -13', 'MEDIA ERROR -74', 'MEDIA COMPLETE 120'])
            checked(statuses == wanted, fs + ': ' + repr(statuses))
            for tag, key in [('MEDIA DATA', 'nested'), ('MEDIA ROOTDATA', 'root')]:
                checked(uart_file(media, tag) == (expected[key] if mode == 'positive' else b''), fs + ':' + tag)
            checked(digest(trace) == receipt['uart_sha256'], 'UART SHA')
            image_sha = digest(image)
            checked(image_sha == receipt['image_sha256_before'] == receipt['image_sha256_after'], 'volume SHA')
            stats = receipt['qmp']
            checked(stats['rd_operations'] > 0 and stats['rd_bytes'] > 0, 'missing reads')
            checked(all(stats[k] == 0 for k in ('wr_operations','wr_bytes','flush_operations','failed_rd_operations','failed_wr_operations')), 'unexpected QMP counters')
            observed[mode] = {'image_bytes': image.stat().st_size, 'whole_image_sha256': image_sha,
                              'uart_sha256': digest(trace), 'kernel_sha256': receipt['kernel_sha256'],
                              'status_rows': statuses, 'qmp': stats}
        report[fs] = {'external_reader': 'Sleuth Kit fls/icat 4.11.1' if fs == 'exfat' else '7-Zip 25.01',
                      'independent_extraction': extracted, 'boots': observed}
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
