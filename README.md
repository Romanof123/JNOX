# J-NOX

English · [한국어](README.ko.md)

[Developer guide](docs/developer-guide.en.md) · [Boot the Rust secure monitor and TEE on QEMU](verification/tee-smc/README.md) · [Filesystem roadmap](docs/filesystem-plan.en.md) · [Source index (llms.txt)](https://raw.githubusercontent.com/Romanof123/JNOX/main/llms.txt)

J-NOX (JNOX, 제이녹스) is developing a full-featured real-time operating system (RTOS) in Rust for embedded systems with functional safety requirements. Its priorities are predictable timing, isolation, multithreading, applications and device drivers.

The name stands for **Just-enough Nucleus, Open eXtensions**. J-NOX keeps the trusted kernel small. Device support follows two paths: native Rust drivers and selected upstream Linux C drivers built for J-NOX.

## Arm64 (AArch64) QEMU results

- **ZCU102 task supervision.** The Rust kernel ran native C and Rust tasks using the board's Cadence UART and timer interrupt. When a task missed its second completion, its 85 ms watchdog stopped it and its sibling and the Rust heartbeat continued. [Board sources, captures and verification](verification/zcu102/evidence/README.md)

- **Native C shell on `main`.** On one QEMU `virt` CPU with FIFO scheduling, `cat sample.txt | wc -l` ran two native executables. The sample contained two newline characters, and `wc` printed `2` followed by a newline. The shell, `cat` and `wc` each exited with status 0. [Independent shell verification](https://github.com/Romanof123/JNOX/blob/c6c78d5619b0533fde44123ded132eea1e55bbca/docs/evidence/native-pipe-ipc-release.en-ko.md)
- **Selected Linux C drivers on `main`.** A native J-NOX service ran the original Linux `virtio_net.c` transmit-completion callback. An independent verifier matched 80 callback entries to 80 replies from the guest in each of two QEMU boots. [Driver verification](https://github.com/Romanof123/JNOX/blob/5dabcd904a83b0301650c971d4eba4e884fd1eb5/docs/evidence/native-linux-net-tx-irq/README.md)
- **Alpine Linux guest in draft PR #505.** In a separate experiment on one emulated Cortex-A72, J-NOX ran at EL2 and booted an Alpine Linux guest to BusyBox PID 1. Two independently observed boots returned the expected challenge responses. [Draft PR #505](https://github.com/Romanof123/JNOX/pull/505) · [Guest verification](https://github.com/Romanof123/JNOX/blob/8242428779fe9c9cebaea41c239b13e6cba2ab94/verification/linux-host-entry/evidence/userspace-independent/README.md)

The automotive project targets ISO 26262 ASIL D safety goals for a specific product configuration. Product certification and physical-board validation remain open. [Product plan](https://github.com/Romanof123/JNOX/blob/c6c78d5619b0533fde44123ded132eea1e55bbca/docs/product-plan.en.md)

## System architecture

![J-NOX layers, from user apps to the Rust microkernel, isolated drivers, board support and hardware](docs/diagrams/system-architecture.en.svg)

Dashed boxes show planned components. On AArch64 QEMU, selected upstream driver callbacks run in a native J-NOX service. An adapter provides the Linux APIs used by the selected source. This build boots the J-NOX kernel alone. [Driver evidence](https://github.com/Romanof123/JNOX/tree/5dabcd904a83b0301650c971d4eba4e884fd1eb5/docs/evidence/native-linux-net-tx-irq) · [Architecture and isolation](docs/architecture.en.md)

## Display, X11 and kernel logs

On AArch64 QEMU virt, an optional Rust display service accepts input and updates the guest screen. A native C X11 client can show a window rendered by an external X server on that same screen. The interactive serial shell exposes recent kernel events through `dmesg`. Two local Rust apps can also draw overlapping windows and receive input when focused. [Local windows and guest captures](docs/evidence/native-window-pair.en-ko.md) · [Guest screenshots and original measurements](docs/evidence/native-display-x11-shell.en-ko.md) · [Build the X11 example](examples/native-x11/README.md) · [Resident compositor and Xwayland](https://github.com/Romanof123/JNOX/issues/412)

## Native applications and IPC

On AArch64 QEMU `virt`, a text policy assigns periods, priorities, deadlines and optional watchdogs to native C and Rust task entries. The example packages five apps and shows how to change monitoring while reusing the same ELFs. [Build and boot the task-policy example](examples/native-task-policy/README.md)

On single-core AArch64 QEMU `virt`, the native C shell can run `cat sample.txt | wc -l`. The shell starts two separate executables, connects their descriptors and waits for both exit statuses. The SDK example includes the build commands and input files. [Run the shell example](examples/native-shell-pipeline/README.md) · [Independent output and exit checks](docs/evidence/native-pipe-ipc-release.en-ko.md)

Nine IPC families have passed their declared FIFO/RR virtual profiles. They cover synchronous calls, bounded mailboxes, pulses and events, waitsets, shared buffer loans, local and IPv4 sockets, pipes and named FIFOs, publish/subscribe, and mailbox capability transfer. The tenth family is a protected permit channel under timing verification. [IPC requirements and results](https://github.com/Romanof123/JNOX/issues/24) · [Protected channel timing](https://github.com/Romanof123/JNOX/issues/389)

Native AArch64 applications on QEMU `virt` can read elapsed monotonic time from user mode (EL0). C uses `clock_gettime(CLOCK_MONOTONIC, &ts)`; Rust uses the safe `jnox_native::monotonic_time()` API, which returns a `Duration` on success. [Application clock evidence](docs/evidence/evd-112.en.md) Applications can also wait until a monotonic deadline with C `clock_nanosleep` or Rust `jnox_native::sleep_until`. [Native sleep examples and commands](docs/native-c-abi.en.md#sleep-until-a-monotonic-deadline)

Give native batch applications release offsets and service estimates, then run them under SJF, SRTF or HRRN. [Build and schedule the applications](examples/native-batch/README.md)

Choose lottery or stride scheduling with a weight per application. [Configure the seed and grant window and run the apps](docs/native-c-abi.en.md#schedule-native-applications-with-lottery-or-stride)

Set priorities for four threads in one process and choose priority inheritance, immediate ceiling or a timed mutex wait. [C and Rust attributes and packaging](docs/native-c-abi.en.md#configure-four-threads-and-priority-aware-mutexes)

The opt-in engineering hierarchy assigns individual CPU quotas and shared parent budgets. [Package the three workers or a single CRC process](docs/native-c-abi.en.md#assign-hierarchical-cpu-budgets-to-native-processes) Read boot-lifetime idle-refill latency and the first violation from ordinary UART. [Use the health reader](docs/native-c-abi.en.md#read-idle-refill-health)

The EEVDF telemetry deployment runs three linked Rust EL1 tasks, each with its own 16 KiB stack. From the repository root, boot QEMU once into a new capture directory, then reconstruct the result offline using the retained session digest.

~~~sh
python3 tools/eevdf_telemetry.py run --out first-run
python3 tools/eevdf_telemetry.py replay --run first-run --session-sha256 "$(cat first-run/session.sha256)"
~~~

[Tool setup, captured artifacts and scoring criteria](docs/eevdf-telemetry-deployment.en-ko.md)

Set a publication deadline for the telemetry reporter and read the per-round delay and margin alongside the background CRC result. [Package the apps and read their JSON results](examples/native-multilevel/README.md#m4-telemetry-deployment--m4-경보-게시-배포)

Keep weighted quanta active for a lone runnable app and optionally notify applications after a chosen number of closures or wakes. [Package and run the weighted monitor](examples/native-weighted/README.md#original-weighted-monitor--원래-가중치-모니터)

Give a native C service a slot budget while a Rust background worker uses spare time. [Build and run polling, deferrable or sporadic servers](examples/native-aperiodic/README.md)

Assign repeating CPU windows in milliseconds to two native applications and kernel idle. [Build and run the cyclic workers](examples/native-cyclic/README.md)

Run native C and Rust processes under FIFO or RR on the Pi 4 model. [Build and boot the two applications](docs/native-c-abi.en.md#run-two-native-applications-on-the-pi-4-model)

Give a worker a shared sample buffer and join it to collect its result. Build the cooperative C example from the repository root:

~~~sh
python3 tools/build_native_el0.py --out output/native-threads/c --threads 2 --source examples/native-threads/sensor.c
~~~

[Create and join a native worker thread](examples/native-threads/README.md)

To time-slice main and its worker on CPU0, add `--policy rr --quantum-ticks 625000` to the two-thread package. [Build the round-robin stream example](examples/native-thread-rr/README.md)

In a two-thread native package, C main and a Rust worker can use the same mutex to protect a shared aggregate. The example updates count, sum and sum of squares under one lock. [Build and boot the C/Rust sensor example](examples/native-thread-mutex/README.md)

Package the same native sensor executable twice with separate argument vectors. From the repository root on Linux or WSL, this example assigns a sum over [16,32) to the primary and a min/max over [64,96) to the peer.

~~~sh
sh sdk/native-aarch64/build.sh examples/native-argv/sensor.c sensor.elf
python3 tools/build_native_el0.py --out sensor-pair --elf sensor.elf \
    --arg sum --arg 16 --arg 32 --arg 'west rack' \
    --peer-elf sensor.elf --peer-arg minmax --peer-arg 64 --peer-arg 96 --peer-arg ''
~~~

[Boot the package and try the Rust UTF-8 example](examples/native-argv/README.md)

Run recurring C and Rust batches under rate-monotonic or deadline-monotonic scheduling. Each application keeps its private state between periods. [Package recurring native jobs](docs/native-c-abi.en.md#recurring-native-jobs-under-rm-and-dm)

Give a third native ELF selected 100 ms cells while two compute jobs use the remaining cells under EDF or LLF. [Build and run the checksum, histogram and recurring sensor service](examples/native-deadline-service/README.md)

Package up to three native jobs with their release times, deadlines and estimated CPU costs. Sampled EDF lets an urgent job interrupt a batch calculation when it becomes eligible at a grid boundary. [Build a native EDF package](docs/native-c-abi.en.md#sampled-edf-for-native-applications)

From the repository root on Linux or WSL, build the weighted analytics packages into a new output directory, then boot the C CRC and Rust histogram pair on one QEMU CPU.

~~~sh
python3 tools/weighted_analytics.py build --out output/weighted-analytics
python3 tools/weighted_analytics.py boot --out output/weighted-analytics --variant pair
~~~

[Weighted analytics operator guide](docs/weighted-analytics-deployment.en-ko.md)

Assign a weight to each native ELF to divide CPU service among ready applications, such as a C checksum worker and a Rust histogram worker. [Build a weighted package](docs/native-c-abi.en.md#weighted-cpu-service-for-native-applications)

Package up to three native C or Rust applications with fixed priorities. FIFO preserves equal-priority order, and RR lets equal-priority calculations take turns without an explicit yield. [Build and run a fixed-priority package](docs/native-c-abi.en.md#scheduling-independently-linked-applications)

An ordinary C process and an independently packaged Rust process can share CPU0 and yield to each other while keeping private writable data. [Package and run two native processes](docs/native-c-abi.en.md#package-two-cooperative-native-processes)

On AArch64 QEMU `virt`, one static C executable built with the native v1 SDK entered user mode (EL0), computed 37 and exited with status 37. Its stdout write returned `-ENOSYS` at the syscall boundary and emitted zero bytes. [Native C startup and exit](docs/native-el0-startup.en.md)

On AArch64 QEMU, the kernel runs linked Rust tasks using fixed-priority FIFO or round robin. Both policies also boot on the Raspberry Pi 4 model. In six separate Pi 4 model runs, an interrupted CRC job finished on the other core under global scheduling and on its original core under partitioned or clustered scheduling. [CRC resume evidence](https://github.com/Romanof123/JNOX/blob/447e777d7a007fef405d5f9a6ac3c38ead475a15/docs/evidence/pi4-crc-mainline-first.en-ko.md) The scheduling release matrix links each tested configuration to its evidence and lists the remaining work. [Run linked Rust tasks](docs/fixed-runtime.en.md) · [Pi 4 model results](docs/evidence/evd-031.en.md) · [Scheduling release matrix](docs/scheduling-release-cases.en.md)

On single-core QEMU, three batch policies ran a telemetry workload that summarized samples, counted samples at or above 42 and rejected malformed input. A separate nested-group workload resumed across three quota windows and checked the accumulated total of 100224. [Batch results](docs/evidence/admitted-telemetry-batch-first.en-ko.md) · [Nested-group results](docs/evidence/recurring-hierarchical-first.en-ko.md)

On the single-core QEMU `virt` model, linked Rust jobs also run under earliest-deadline-first (EDF), sampled least-laxity-first (LLF) and weighted virtual runtime. The deadline tests follow a preempted worker back to its saved instruction. The weighted tests measure CPU share for two busy workers and how long a sleeping peer takes to run after wakeup. [Run EDF and LLF jobs](docs/ordinary-deadline-plan.md) · [Run weighted workloads](docs/ordinary-weighted.md)

**Planning draft 0.1** established the project baseline. Automotive development targets ISO 26262 ASIL D safety goals for a specified product configuration and cybersecurity engineering in accordance with ISO/SAE 21434. Product selection, physical-board validation, safe-state approval and certification remain open. The virtual bench has its own safety parameters. [Bench safety decision](docs/safety-parameters.en.md)

| Document | What it covers |
| --- | --- |
| [Product plan](docs/product-plan.en.md) | Product objectives, target platforms, scope and milestone deliverables |
| [Platform capability baseline](docs/platform-capabilities.en.md) | Core and optional profiles, proposed additions and acceptance criteria |
| [Safety and cybersecurity concept](docs/safety-security-concept.en.md) | Candidate hazards and threats, assumptions, safety boundaries and initial analysis plan |
| [First bench decision by the functional safety team](docs/safety-parameters.en.md) | Safe state and timing budget for a virtual output, and the evidence needed to set product values |
| [System requirements](docs/requirements.en.md) | Requirements, trace IDs and acceptance criteria |
| [System architecture](docs/architecture.en.md) | Kernel, driver isolation, scheduling, ports and user services |
| [Kernel architecture selection](arch/README.md) | AArch64 backend and build interface |
| [Application tracing contract](docs/application-tracing.en.md) | Proposed events, request timelines, capture limits and verification stages |
| [First boot of the M1 Rust kernel](docs/m1-boot.en.md) | Scope and UART acceptance criteria for the minimal AArch64 QEMU kernel |
| [Pi 4 physical bench](docs/boards/pi4-p1.en.md) | SD boot files, serial wiring and independent model and hardware acceptance |
| [M1 timer preemption](docs/m1-scheduler.en.md) | Criteria for observing the timer interrupt, higher-priority dispatch and interrupted thread resumption in one boot |
| [M1 equal-priority FIFO](docs/m1-fifo.en.md) | Acceptance criteria for ready order, voluntary yield and resumption of equal-priority threads |
| [Run linked Rust tasks](docs/fixed-runtime.en.md) | Build the AArch64 fixed-priority runtime, select an application table and boot it with FIFO or round robin |
| [Run ordinary Rust batch jobs](docs/ordinary-batch.en.md) | Submit and release jobs, compare SJF/SRTF/HRRN and recover linked frames from a QEMU capture |
| [Run multilevel queues](docs/ordinary-multilevel.en.md) | Run linked Rust workers under MLQ and MLFQ and inspect how blocking, demotion and priority boosts affect dispatch |
| [Scheduling policies and round robin](docs/scheduling-policies.en.md) | Selection, budget and isolation contracts, with execution evidence by policy |
| [IPC profiles](docs/ipc-mechanisms.en.md) | Nine of ten IPC families passed their declared single-core AArch64 QEMU FIFO/RR cases. The end-to-end permit channel remains open on its 1 ms phase requirement. [Family results](https://github.com/Romanof123/JNOX/issues/24) · [Timing evidence](https://github.com/Romanof123/JNOX/issues/389) |
| [Verification plan](docs/verification-plan.en.md) | Methods, pass criteria, hardware verification and evidence format |
| [Development lifecycle and change control](docs/lifecycle.en.md) | Traceability from planning through implementation and verification, including redesign and reapproval after a change |
| [Current work and team handoffs](https://github.com/Romanof123/JNOX/issues/6) | Active tickets, next owners, independent verification and held releases |
| [Trace links](trace/links.csv) | Machine-readable relationships shared by both language editions |

Project templates cover [change requests](.github/ISSUE_TEMPLATE/change-request.md), [pull request handoffs](.github/pull_request_template.md), and [verification evidence](docs/templates/verification-evidence.en.md).

## License

You may use this project's original code, examples and documentation under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option (`MIT OR Apache-2.0`), unless a file specifies other terms. Third-party materials, including upstream Linux drivers and vendored dependencies, retain their own licenses and notices.
