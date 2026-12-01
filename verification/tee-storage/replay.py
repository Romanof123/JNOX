"""Verify released raw UART, target register rows, virtual deadlines and image identities."""
import argparse
import hashlib
import json
from pathlib import Path
from oracle import CASES, LEGACY_CASES, VERSION, check, foreground_checksum, uart, verify


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_failure_sources(root,manifest):
    pins=json.loads((root/"failure-sources.json").read_text())
    for role,source in manifest["sources"].items():
        pin=pins[role]
        check(source["tree"]==pin["tree"] and source["commit"] in (pin["commit"],pin.get("local_build_commit")),
              "pinned source tree for "+role)
    check(set(manifest["host_tests"])=={"tee-ordinary","tee-storage","monitor-ordinary","monitor-storage"},"four host suites")
    for name,receipt in manifest["host_tests"].items():
        log=root/"host"/(name+".log")
        check(digest(log)==receipt["sha256"] and f'{receipt["passed"]} passed; 0 failed; 0 ignored' in log.read_text(),
              "archived host test result "+name)
        check(("storage-bench" in receipt["argv"])==name.endswith("-storage"),"host suite feature "+name)
    tee_log=(root/"host/tee-storage.log").read_text()
    check(all((name+" ... ok") in tee_log for name in (
        "backend_failure_retires_only_its_own_read_and_preserves_the_committed_value",
        "each_operation_treats_exact_deadline_as_expired","malformed_calls_leave_all_state_untouched_at_and_after_deadline")),
        "backend failure and deadline host tests")


def check_launch(root,result,profile,kind):
    check(profile["features"]=={"kernel":"tee-storage-bench","tee":"storage-bench","monitor":"storage-bench"}
          if kind=="storage" else profile["features"]=={"kernel":"tee-probe","tee":None,"monitor":None},
          "build feature separation")
    check(result["storage_contract"]=="backend-failure" and len(result["qemu_sha256"])==64,"frozen emulator identity")
    argv=result["argv"]
    for key,value in (("-M","virt-6.2,secure=on,virtualization=off,gic-version=2"),("-smp","1"),("-cpu","cortex-a72,cntfrq=62500000"),
                      ("-icount","shift=0,align=off,sleep=off"),("-accel","tcg,thread=single")):
        check(argv.count(key)==1 and argv[argv.index(key)+1]==value,"guest command "+key)
    check(("-S" in argv)==("-gdb" in argv)==result["trace"],"observer profile command")
    for name,expected in result["observer_sha256"].items():
        check(digest(root/"tools"/"tee-storage"/name)==expected,"actual observer "+name)


def replay(root):
    manifest=json.loads((root/"manifest.json").read_text())
    contract=manifest.get("storage_contract","legacy")
    check(contract in ("legacy","backend-failure"),"storage contract")
    cases=LEGACY_CASES if contract=="legacy" else CASES
    if contract=="backend-failure":
        check_failure_sources(root,manifest)
    for name,source in manifest["sources"].items():
        check(source["build_input"]=="verified Git blobs" and source["files_checked"]>0 and
              len(source["canonical_build_bytes_sha256"])==64,"canonical "+name)
    for kind in ("version","storage"):
        for style in ("uart","trace"):
            dest=root/(kind+"-"+style)
            result=json.loads((dest/"result.json").read_text())
            check(result["verdict"]=="PASS" and result["profile"]==kind and result["trace"]==(style=="trace")
                  and result["sha256"]==manifest["profiles"][kind]["sha256"],"run identity")
            if contract=="backend-failure":
                check_launch(root,result,manifest["profiles"][kind],kind)
            data=(dest/"uart.bin").read_bytes()
            check(hashlib.sha256(data).hexdigest()==result["uart_sha256"],"raw UART digest")
            printed=uart(data,kind,cases)
            if style=="uart":
                print("PASS",dest.name)
                continue
            calls=result["calls"]
            check(calls[0]["case"]=="version" and calls[0]["args"]==[VERSION]+[0]*7 and
                  calls[0]["reply"]==[0,1,0,0],"VERSION")
            check(len(calls)==(1 if kind=="version" else 1+len(cases)),"call count")
            events=[json.loads(line) for line in (dest/"events.jsonl").read_text().splitlines()]
            symbols={k:int(v,16) for k,v in result["symbols"].items()}
            for call in calls:
                storage=call["case"]!="version"
                start="jnox_tee_storage_smc" if storage else "jnox_tee_smc"
                end="jnox_tee_storage_resume" if storage else "jnox_tee_resume"
                names=[start,"monitor_smc_entry","monitor_enter_secure","tee_entry"]
                if storage:
                    names.append("counter_readback")
                names+=["tee_return_smc","monitor_smc_entry","monitor_return_normal",end]
                segment,events=events[:len(names)],events[len(names):]
                check([e["at"] for e in segment]==names and all(e["pc"]==symbols[e["at"]] for e in segment),
                      "actual matching architectural checkpoints")
                if contract=="backend-failure":
                    sites=result["linked_sites"]
                    for e in segment:
                        site=sites[e["at"]]
                        check(site["pc"]==e["pc"] and site["instruction"]==e["opcode"] and site["file_offset"]>=0,
                              "observed instruction agrees with linked ELF receipt")
                check([e["pstate"]>>2&3 for e in segment]==[1,3,3,1]+([1] if storage else [])+[1,3,3,1],
                      "exception levels")
                caller,entry=segment[0],segment[3]
                secure_return,completion,returning,resumed=segment[-4:]
                check(caller["pc"]==call["caller"] and resumed["pc"]==call["returned"]==caller["pc"]+4,
                      "original return PC")
                for e in (caller,entry):
                    check([e[f"X{i}"] for i in range(8)]==call["args"],"actual request registers")
                check(secure_return["X0"]==0xc3004a01 and all(
                    secure_return["X"+str(i+1)]==resumed["X"+str(i)]==(v&((1<<64)-1))
                    for i,v in enumerate(call["reply"])),"secure and caller replies")
                for event,ns,elr in ((segment[1],1,caller["pc"]+4),(segment[2],0,entry["pc"]),
                                     (completion,0,secure_return["pc"]+4),(returning,1,resumed["pc"])):
                    check(event["SCR_EL3"]&1==ns and event["ELR_EL3"]==elr and event["SPSR_EL3"]&15==5,
                          "EL3 security state and return target")
                for event in (caller,secure_return):
                    check(event["opcode"]=="030000d4","SMC #0")
                for event in (segment[2],returning):
                    check(event["opcode"]=="e0039fd6","ERET")
                for event in (segment[1],completion):
                    check(event["ESR_EL3"]>>26==0x17 and event["ESR_EL3"]&0xffff==0,"SMC64 exception")
                if storage:
                    op=call["counter_instruction"]
                    check(segment[4]["pc"]==op["pc"]+4 and segment[4][op["register"]]==call["counter"],
                          "actual counter result")
                    word=int.from_bytes(bytes.fromhex(op["opcode"]),"little")
                    check(word&~31==0xd53be020 and op["register"]==f"X{word&31}","MRS CNTPCT_EL0 encoding")
                    if contract=="backend-failure":
                        check((op["pc"],op["opcode"])==(sites["trusted_counter"]["pc"],sites["trusted_counter"]["instruction"])
                              and result["cntfrq_hz"]==62500000,"trusted counter matches linked ELF and frequency")
            check(not events,"extra crossing")
            if kind=="storage":
                verify(calls[1:],counter=True,cases=cases)
                for record,row in zip(calls[1:],printed):
                    check(record["args"]==row["args"] and record["reply"]==row["reply"]
                          and row["before"]<=record["counter"]<=row["after"],"secure tuple and timer within original NS call")
                by_case={row["case"]:row for row in calls}
                a=by_case["direct-begin"]["non_secure_progress"]
                b=by_case["direct-busy"]["non_secure_progress"]
                check(a["address"]==b["address"] and a["words"]==[0,0] and b["words"]==[25,foreground_checksum()],
                      "foreground RAM progress")
            print("PASS",dest.name)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt",type=Path)
    replay(p.parse_args().receipt)
