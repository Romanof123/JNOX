"""Compare executable segments, section contents and every differing ELF byte."""
from pathlib import Path
import json
import struct
import sys

sys.dont_write_bytecode = True
from independent import inspect_image

def sections(data):
    off = struct.unpack_from("<Q",data,40)[0]
    size,num,stridx = struct.unpack_from("<3H",data,58)
    headers = [struct.unpack_from("<IIQQQQIIQQ",data,off+i*size) for i in range(num)]
    start = headers[stridx][4]
    return {data[start+h[0]:data.index(0,start+h[0])].decode():[h[4],h[4]+h[5]]
            for h in headers if h[1] != 8}

a,b = map(Path,sys.argv[1:3])
x,y = a.read_bytes(),b.read_bytes()
ax,by = sections(x),sections(y)
offsets = [i for i,(left,right) in enumerate(zip(x,y)) if left != right]
image_a,image_b = inspect_image(a),inspect_image(b)
changed_sections = [key for key,span in ax.items() if any(span[0] <= i < span[1] for i in offsets)]
print(json.dumps(dict(development=image_a,independent=image_b,
    same_size=len(x) == len(y), section_offsets_equal=ax == by, differing_offsets=offsets,
    differing_sections=changed_sections,
    all_differences_in_strtab=all(ax[".strtab"][0] <= i < ax[".strtab"][1] for i in offsets),
    differing_string_values=[[z[z.rfind(b"\0",0,offsets[0])+1:z.index(b"\0",offsets[-1])].decode() for z in (x,y)]] if offsets else [],
    pt_loads_identical=image_a["segments"] == image_b["segments"]),indent=2))
