# Independent review of the sequence-4 enqueue

Both instrumented 62,500,000 Hz runs published sequence 4 after the accepted sequence-3 permit expired and before CPU0 checked it. Neither run met P = C = D. The measured store and counter read each advanced the stopped QEMU virtual clock by 1 ns. Both endpoints of each bracket fell in the same 16 ns tick.

| Policy | CPU1 store PC | P bracket in virtual ns | Store tick P | CPU0 check C | Prior expiry D | C − P |
|---|---|---:|---:|---:|---:|---:|
| FIFO | `0x402061b8` | 290,011,189–290,011,190 | 18,125,699 | 18,125,985 | 18,125,214 | 286 |
| RR | `0x402061bc` | 290,011,953–290,011,954 | 18,125,747 | 18,126,001 | 18,125,219 | 254 |

The independent decoder locates the queue instructions by matching code inside the linked `LoanIpc::publish` symbol in each historical ELF. The disassembly loads the old tail at offset 144. It writes state 2, slot 0, handle 16 and length 44 to the slot descriptor, writes handle 16 to cell 1 at channel + 128, adds one to the old tail, then executes `STLR X8,[X10]`. The debugger returned X8 = 4, X10 = `0x4022eb50`, head = tail = 3 and the expected cell and descriptor bytes. After one CPU1 EL1 step, PC advanced by four and the tail was 4.

Slot 0's privileged identity mapping at `0x4026f000` held a 44-byte frame with generation 1, sequence 4, validity 20 ms and enable request 1. Its CRC32 was `110e41f7` under FIFO and `6b579ce1` under RR. The CPU0 protected receive snapshot matched all bytes. The original role ELFs were each embedded once in the frozen kernel and matched the three startup UART digests.

The acquisition journal and the directly read output word showed three successful commits and output 1. The accepted sequence-3 issue was 16,875,214 under FIFO and 16,875,219 under RR. Its 20 ms validity added 1,250,000 counts. A CPU0 EL1 step executed `MRS X23,CNTPCT_EL0` at `0x40205174` or `0x40205178`, respectively. The next instructions passed X23 to `check_at`. X23 equaled both virtual clock endpoints divided by 16 and matched the protected expiry and opening decision. The decision saw one queued frame, handle 16 and length 44. The enabled device fell at tick 18,125,995 under FIFO and within [18,126,011, 18,126,012] under RR. The terminal output word was zero, all three loan pages were free, and the three roles exited 71, 72 and 73. Each run retained all 167 safety rows and all 18 cross-core loan records. The separate fixed scheduler trace dropped 188 entries per run.

The clock plugin examined locally had SHA-256 `566bcf18cf261652f4d3b495a73f1172e0f7add1eead37e99bff19c842c69a6c`. Its getter passes 1 (QEMU_CLOCK_VIRTUAL) to the pinned host's `qemu_clock_get_ns` and forwards the result through the QOM visitor. Its installer registers that getter without a setter or vCPU callbacks. Neither clock bracket used host timestamps. The single-step timing applies to the instrumented executions. The ordinary #518 capture placed the FIFO store in [18,125,416, 18,125,665] and the RR store in [18,125,421, 18,125,673]. The instrumented P exceeded the upper end of each ordinary bracket by 34 and 74 ticks. The opening check moved 85 ticks later in each policy.

## Offline replay

The checker uses Python's standard library and the retained packet. Extract the historical archive to a directory called `frozen`. It supplies the original FIFO/RR kernel ELFs and ordinary UART, the embedded ELF inputs and the archived source manifest and patch. The historical archive's SHA-256 is `f42c966a86d8aa0ac7795e9addc7a32312ecc122f47767d07bf6f557be9e5960`. The optional `--source` argument also compares the manifest's integrated file hashes against the historical source checkout. [Historical development archive](https://github.com/Romanof123/JNOX/blob/a05fed7d19234152e9afad3d87d41795b022ba06/verification/native-cross-core-permit/evidence/development.zip) · [Frozen source checkout](https://github.com/Romanof123/JNOX/tree/2e3727aae3fa417148dd12a43e902969cb3c3462)

From the packet root, place the independent files under `independent/` and run

```sh
python3 -B independent/check.py . frozen
python3 -B independent/controls.py . frozen
```

The developer and independent scorers each rejected every case from both test suites under both policies. The developer suite exercises 16 mutations per policy, and the independent suite exercises nine, including altered observer identity, a failed breakpoint acknowledgement, changed role identity, an unsuccessful opening SVC and a retained loan page. Each scorer also preserved both tick values for the synthetic 31–32 ns bracket. The mutation suites overlap. [Independent results](independent-results.json) · [Dual-scorer mutation results](control-results.json)
