import unittest

from check_x86_supervision import verify


def record(tag, pid, job, now, value):
    return f"EV {tag} {pid:016x} {job:016x} {now:016x} {value:016x}"


def control(mode):
    # Fixture for the decoder only. Guest evidence comes from separate QEMU boots.
    header = ["JNOX x86_64 LONG MODE", "SUPERVISION",
              "CFG 0000000000000000 0000000000009c40 0000000000007530 0000000000000008",
              "CFG 0000000000000001 0000000000013880 000000000000d6d8 0000000000000004"]
    rows = []
    for pid, count, period, budget in [(0, 8, 40000, 30000), (1, 4, 80000, 55000)]:
        for job in range(1, count+1):
            nominal = 1000 + (job-1)*period
            due = nominal + budget
            batch = [("RELEASE", 0, nominal), ("START", pid+1, due)]
            if pid == 1:
                batch += [("WORD", 4, 0xa000+job*2-1), ("REPLY", 5, 0xb000+job*2-1)]
            elif job % 2:
                batch += [("CALL", 3, 0xa000+job), ("WORD", 6, 0xb000+job)]
            if mode == "omit" and (pid,job) == (1,2):
                batch.append(("MISS_IRQ", budget+2, due))
            else:
                batch.append(("COMPLETE", budget, due))
            if job == count:
                batch.append(("EXIT", budget+1, 0))
            for tag, delta, val in batch:
                now = nominal+delta
                rows.append((now, record(tag, pid, job, now, val)))
    return header + [line for _, line in sorted(rows, key=lambda item:item[0])] + ["JNOX x86_64 READY"]


class CheckSupervision(unittest.TestCase):
    def test_expected_runs_and_inclusive_deadline(self):
        normal = verify(control("normal"), "normal")
        omitted = verify(control("omit"), "omit")
        self.assertEqual([app["completions"] for app in normal["apps"]], [8,4])
        self.assertEqual([app["completions"] for app in omitted["apps"]], [8,3])
        self.assertEqual(omitted["healthy_jobs_released_and_completed_after_fault"], [5,6,7,8])
        self.assertEqual(omitted["jobs"][9]["detection_delay_us"], 2)
        self.assertEqual(normal["apps"][0]["min_completion_margin_us"], 0)

    def test_missing_wrong_app_early_and_non_irq_faults(self):
        lines = control("omit")
        which = next(i for i, line in enumerate(lines) if "MISS_IRQ" in line)
        due = 136000
        for replacement in [[], [lines[which],lines[which]],
                            [record("MISS_IRQ", 0, 2, due+2, due)],
                            [record("MISS", 1, 2, due+2, due)],
                            [record("MISS_IRQ", 1, 2, due, due)],
                            [record("COMPLETE", 1, 2, due+2, due)]]:
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                verify(lines[:which]+replacement+lines[which+1:], "omit")
        with self.assertRaises(ValueError):
            verify(lines, "normal")

    def test_actual_release_starts_deadlines_and_peer_progress(self):
        cases = [
            ("CFG ", 0, "corrupt"),
            ("RELEASE", 7, "value"),
            ("START", 7, "value"),
            ("COMPLETE", 7, "late"),
            ("EXIT", 8, "value"),
            ("WORD", 5, "value"),
        ]
        for tag, job, change in cases:
            lines = control("omit")
            if tag == "CFG ":
                lines[2] = lines[3]
            else:
                prefix = f"EV {tag} {0:016x} {job:016x} "
                i = next(i for i,line in enumerate(lines) if line.startswith(prefix))
                tokens = lines[i].split()
                field = 4 if change == "late" else 5
                tokens[field] = f"{int(tokens[field],16)+1:016x}"
                lines[i] = " ".join(tokens)
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                verify(lines, "omit")

    def test_reply_requires_prior_call_and_matching_receive(self):
        lines = control("normal")
        i = next(i for i,line in enumerate(lines) if "EV CALL" in line)
        j = next(i for i,line in enumerate(lines) if "EV WORD" in line)
        call, received = lines[i].split(), lines[j].split()
        # Retain monotonic timestamps and correct per-app ordering while swapping the IPC edge.
        call[4], received[4] = received[4], call[4]
        lines[i], lines[j] = " ".join(received), " ".join(call)
        with self.assertRaisesRegex(ValueError, "IPC causality"):
            verify(lines, "normal")


if __name__ == "__main__":
    unittest.main()
