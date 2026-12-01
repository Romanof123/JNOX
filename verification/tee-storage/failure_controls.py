"""Replay deliberately altered archived results in memory to check rejection paths."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from unittest.mock import patch

from oracle import COMPLETE, NEW, TICKS, check, verify
from replay import replay


def must_reject(fn, message):
    try:
        fn()
    except ValueError as exc:
        check(message in str(exc), f"expected {message}, received {exc}")
        return str(exc)
    raise ValueError("corrupted data passed: "+message)


def controls(root):
    dest=root/"storage-trace"
    captured=json.loads((dest/"result.json").read_bytes())["calls"][1:]
    indices={r["case"]:i for i,r in enumerate(captured)}
    outcomes={}

    def altered(label,case,field,index,value,reason):
        rows=deepcopy(captured)
        if index is None:
            rows[indices[case]][field]=value
        else:
            rows[indices[case]][field][index]=value
        outcomes[label]=must_reject(lambda:verify(rows,counter=True),reason)

    altered("other-service","io-fail","args",0,COMPLETE,"request io-fail")
    altered("different-ticket","stale-fail","args",1,captured[indices["valid-begin"]]["reply"][1],"request stale-fail")
    for i in range(2,8):
        altered("reserved-x"+str(i),"io-fail","args",i,1,"request io-fail")
    altered("incorrect-live-error","io-fail","reply",0,-116,"reply io-fail")
    altered("accept-duplicate","io-duplicate","reply",0,-5,"reply io-duplicate")
    altered("wrong-committed-word","io-unchanged","reply",1,NEW,"reply io-unchanged")
    altered("retire-current-on-foreign-error","valid","reply",0,-116,"reply valid")
    deadline=captured[indices["late-fail-begin"]]["counter"]+TICKS
    altered("premature-expiry","late-fail","counter",None,deadline-1,"expired backend failure")

    path=dest/"events.jsonl"
    events=[json.loads(line) for line in path.read_text().splitlines()]
    start=8+9*indices["io-fail"]
    original=Path.read_text

    def architecture(label,edit,reason):
        events_copy=deepcopy(events)
        edit(events_copy)
        text="\n".join(map(json.dumps,events_copy))+"\n"
        def read(p,*args,**kw):
            return text if p==path else original(p,*args,**kw)
        with patch.object(Path,"read_text",read),redirect_stdout(io.StringIO()):
            outcomes[label]=must_reject(lambda:replay(root),reason)

    architecture("missing-secure-entry",lambda e:e.pop(start+3),"matching architectural checkpoints")
    architecture("wrong-secure-argument",lambda e:e[start+3].update(X7=1),"actual request registers")
    architecture("wrong-return-target",lambda e:e[start+7].update(ELR_EL3=e[start]["pc"]),"EL3 security state and return target")
    architecture("wrong-security-domain",lambda e:e[start+2].update(SCR_EL3=e[start+2]["SCR_EL3"]|1),"EL3 security state")
    architecture("altered-linked-opcode",lambda e:e[start+4].update(opcode="1f2003d5"),"observed instruction agrees")
    return outcomes


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt",type=Path)
    p.add_argument("--out",type=Path)
    args=p.parse_args()
    data=json.dumps(controls(args.receipt),indent=2)+"\n"
    if args.out:
        args.out.write_text(data,encoding="utf-8")
    else:
        print(data,end="")
