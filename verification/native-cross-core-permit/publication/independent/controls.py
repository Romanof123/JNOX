"""Offline evidence validation controls for the developer scorer. Work only in memory."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from check import check_run, clock_ticks


lab = Path(sys.argv[1])
historical = Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("candidate_scorer", lab/"replay.py")
scorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorer)


def trial(run, score):
    original = scorer.load(run)
    ref = scorer.score(*original)
    PC = 0x402061b8 + (4 if original[0]["policy"] == "rr" else 0)
    cases = {}
    for name in ("unstable_clock", "bad_cell_bytes", "check_command", "after_pc",
                 "wrong_plugin_pin", "missing_breakpoint_ack", "wrong_role_hash", "wrong_open_svc_result", "broken_loan_cleanup"):
        meta,trace,uart,device = deepcopy(original)
        if name=="unstable_clock":
            next(r for r in trace if r[0]=="qmp" and r[2].get("return")==ref["P_ns"][0])[2]["return"] += 1
        elif name=="bad_cell_bytes":
            next(r for r in trace if r[:2]==["rsp","m4022eb40,8"])[2] = (12).to_bytes(8,"little").hex()
        elif name=="check_command":
            next(r for r in trace if r[:2]==["rsp","p14"] and r[2]==(1).to_bytes(8,"little").hex())[2] = (3).to_bytes(8,"little").hex()
        elif name=="after_pc":
            next(r for r in trace if r[:2]==["rsp","p20"] and r[2]==(PC+4).to_bytes(8,"little").hex())[2] = (PC+8).to_bytes(8,"little").hex()
        elif name=="wrong_plugin_pin":
            meta["observer_so"]="0"*64
        elif name=="missing_breakpoint_ack":
            next(r for r in trace if r[:2]==["rsp",f"Z1,{PC:x},4"])[2] = "E22"
        elif name=="wrong_role_hash":
            ln = next(l for l in uart.splitlines() if l.startswith(b"NATIVE EL0 PEER ELF "))
            uart=uart.replace(ln, ln[:-64]+b"0"*64)
        elif name=="wrong_open_svc_result":
            lines=uart.splitlines(keepends=True)
            pos=next(i for i,l in enumerate(lines) if l.startswith(b"NATIVE SAFETY EVENT 17 ") and l.split()[5]==str(ref["C"]).encode())
            before=lines[pos+1]
            assert b" 1 60 1 0 1 3 " in before
            uart=uart.replace(before, before.replace(b" 1 60 1 0 1 3 ",b" 1 60 1 7 1 3 "))
        elif name=="broken_loan_cleanup":
            uart=uart.replace(b"NATIVE LOAN PAGE 0 0 0 0",b"NATIVE LOAN PAGE 0 2 16 44")
        try:
            score(meta,trace,uart,device)
        except (ValueError,KeyError) as err:
            cases[name] = "rejected: "+str(err)
        else:
            cases[name] = "accepted"
    return cases


def independent_score(meta,protocol,uart,device):
    return check_run(lab,historical,meta["policy"],(meta,protocol,uart,device))


sys.path.insert(0,str(lab))
spec = importlib.util.spec_from_file_location("developer_tests", lab/"controls.py")
developer_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(developer_tests)
cases={}
for key,score in (("published",scorer.score),("independent",independent_score)):
    developer_tests.score = score
    developer_tests.tick_interval = scorer.tick_interval if key=="published" else clock_ticks
    cases[key] = {}
    for policy in ("fifo","rr"):
        run = lab/(policy+"-01")
        cases[key][policy] = {"independent_controls":trial(run,score),
                              "developer_controls":developer_tests.test(run)}
print(json.dumps({"scorer_sha256":hashlib.sha256((lab/"replay.py").read_bytes()).hexdigest(),"cases":cases},indent=2))
if any(v=="accepted" for checks in cases.values() for row in checks.values() for v in row["independent_controls"].values()):
    sys.exit(1)
