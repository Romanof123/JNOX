"""Expected public request/response sequence from the volatile storage fixture contract."""
import re

VERSION=0xc3004a00
BEGIN,COMPLETE,POLL,FAIL=0xc3004a10,0xc3004a11,0xc3004a12,0xc3004a13
OLD,NEW=0x43464731,0x43464732
TICKS=1250000


def foreground_checksum():
    value=0x811c9dc5
    for byte in b"JNOX nonsecure foreground":
        value=((value^byte)*16777619)&0xffffffff
    return value


LEGACY_CASES=[
    ("initial",POLL,0,0,0,OLD),
    ("direct-begin",BEGIN,0,0,0,"t1"),
    ("direct-busy",BEGIN,0,0,-16,0),
    ("direct-late",COMPLETE,"t1",NEW,-110,0),
    ("direct-retired",POLL,0,0,0,OLD),
    ("poll-begin",BEGIN,0,0,0,"t2"),
    ("pending",POLL,0,0,0,OLD),
    ("poll-expired",POLL,0,0,-110,OLD),
    ("poll-retired",POLL,0,0,0,OLD),
    ("bad-begin",BEGIN,0,0,0,"t3"),
    ("wrong-word",COMPLETE,"t3",OLD,-74,0),
    ("bad-unchanged",POLL,0,0,0,OLD),
    ("valid-begin",BEGIN,0,0,0,"t4"),
    ("stale",COMPLETE,"t2",NEW,-116,0),
    ("stale-unchanged",POLL,0,0,0,OLD),
    ("valid",COMPLETE,"t4",NEW,0,0),
    ("installed",POLL,0,0,0,NEW)]

CASES=LEGACY_CASES[:12]+[
    ("io-begin",BEGIN,0,0,0,"t4"),
    ("io-fail",FAIL,"t4",0,-5,0),
    ("io-duplicate",FAIL,"t4",0,-116,0),
    ("io-unchanged",POLL,0,0,0,OLD),
    ("late-fail-begin",BEGIN,0,0,0,"t5"),
    ("late-fail",FAIL,"t5",0,-110,0),
    ("late-fail-retired",POLL,0,0,0,OLD),
    ("valid-begin",BEGIN,0,0,0,"t6"),
    ("stale",COMPLETE,"t2",NEW,-116,0),
    ("stale-fail",FAIL,"t4",0,-116,0),
    ("stale-unchanged",POLL,0,0,0,OLD),
    ("valid",COMPLETE,"t6",NEW,0,0),
    ("installed",POLL,0,0,0,NEW)]


def check(value,what):
    if not value:
        raise ValueError(what)


def verify(rows,counter=False,cases=CASES):
    check(len(rows)==len(cases),f"expected {len(cases)} storage calls, got {len(rows)}")
    tickets={}
    times={}
    for expected,actual in zip(cases,rows):
        label,fid,arg1,arg2,status,out1=expected
        check(actual["case"]==label and actual["args"]==[fid,tickets.get(arg1,arg1),arg2,0,0,0,0,0],
              "request "+label)
        if isinstance(out1,str):
            ticket=actual["reply"][1]
            check(ticket>max(tickets.values(),default=0),"monotonic fresh ticket "+label)
            tickets[out1]=ticket
            out1=ticket
        check(actual["reply"]==[status,out1,0,0],"reply "+label)
        if counter:
            times[label]=actual["counter"]
    if counter:
        check(all(0<=a<=b for a,b in zip(times.values(),list(times.values())[1:])), "ordered secure counter readings")
        check(times["direct-late"]-times["direct-begin"]>=TICKS,"late COMPLETE threshold")
        check(times["pending"]-times["poll-begin"]<TICKS<=times["poll-expired"]-times["poll-begin"],
              "POLL deadline brackets")
        check(times["valid"]-times["valid-begin"]<TICKS,"valid completion precedes deadline")
        if "io-begin" in times:
            check(times["io-fail"]-times["io-begin"]<TICKS,"timely backend failure")
            check(times["late-fail"]-times["late-fail-begin"]>=TICKS,"expired backend failure")
            check(times["stale-fail"]-times["valid-begin"]<TICKS,"foreign FAIL while current ticket live")


def uart(data,kind,cases=CASES):
    check(all(b in (10,13) or 32<=b<=126 for b in data),"printable UART")
    lines=data.decode("ascii").splitlines()
    check(lines[:3]==["JNOX M1 BOOT","JNOX TEE version (0,1,0,0)","JNOX TEE GATE SUPPORTED"],
          "VERSION UART")
    if kind=="version":
        check(lines[3:]==["JNOX M1 READY"],"ordinary VERSION-only UART")
        return []
    check(lines[-2:]==["JNOX TEE STORAGE PASS","JNOX M1 READY"],"storage PASS and READY")
    clock=re.fullmatch(r"JNOX TEE STORAGE CLOCK el=(\d+) mpidr=(0x[0-9a-f]+) midr=(0x[0-9a-f]+) hz=(\d+) deadline=(\d+)",lines[3])
    check(clock and int(clock[1])==1 and int(clock[2],16)&0xff00ffffff==0 and
          (int(clock[3],16)>>4)&0xfff==0xd08 and int(clock[4])==62500000 and int(clock[5])==TICKS,
          "guest EL1/core/frequency/deadline fields")
    check(len(lines)==len(cases)+7,"unexpected UART lines")
    rows=[]
    for line in lines[3:-2]:
        if not line.startswith("JNOX TEE STORAGE CALL "):
            continue
        fields=dict(re.findall(r"(\w+)=([^ ]+)",line))
        read=lambda key:int(fields[key],0)
        rows.append({"case":fields["case"],"args":[read("fid"),read("arg1"),read("arg2"),0,0,0,0,0],
                     "reply":[read("status"),read("out1"),read("out2"),read("out3")],
                     "before":read("before"),"after":read("after")})
    verify(rows,cases=cases)
    fg=re.fullmatch(r"JNOX TEE STORAGE FOREGROUND before=(\d+) after=(\d+) bytes=(\d+) checksum=(0x[0-9a-f]+)",lines[-3])
    check(fg and rows[1]["after"]<=int(fg[1])<=int(fg[2])<=rows[2]["before"] and
          int(fg[3])==25 and int(fg[4],16)==foreground_checksum(),"non-secure foreground result and interval")
    check(all(a["before"]<=a["after"] for a in rows) and
          all(l["after"]<=r["before"] for l,r in zip(rows,rows[1:])),"ordered guest timestamps")
    by_case={row["case"]:row for row in rows}
    if "io-begin" in by_case:
        check(by_case["late-fail"]["before"]-by_case["late-fail-begin"]["after"]>TICKS,
              "caller waited past the secure deadline before late FAIL")
    return rows
