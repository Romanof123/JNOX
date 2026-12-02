# Conditions fixed before the two boots

Use the original linked FIFO and RR nominal-same images, unmodified 44-byte seq4,
two Cortex-A72 CPUs, 62,500,000 Hz and the existing single-thread shift-zero profile.
Run each in a separate QEMU process. Stop the guest only for observations.

At seq4 writer acquisition, require the real seq3 commit and an enabled device.
At the linked STLR, read CPU1, EL1, instruction, address and value registers.
Require the actual channel tail at offset 0x90 to change from 3 to 4 after
single-stepping CPU1 to the next PC. Require ring cell 1 to contain handle 16,
the published slot to identify handle 16 and length 44, and the linked physical
page to contain a valid generation-1 sequence-4 frame.

Bracket that single instruction with paused-VM readings of QEMU_CLOCK_VIRTUAL.
Check pause stability and calibrate these readings against a single-stepped
architectural CNTPCT read on CPU0 and its real destination register. Require
the CPU0 register, command and UART to identify the opening CHECK that expired
sequence 3. Convert both endpoints using integer division by 16. A bracket
crossing a tick edge stays an interval. Treat all results as instrumented runs.

Obtain D from the accepted seq3 issue. Retain UART, the debugger and QMP reads,
raw frame and terminal output. Require matching queue observation, expired
prior, output fall, no later commit, and all three authenticated exits.
Exact release success still requires P = C = D.
