from pathlib import Path
import unittest

from check_x86_policy_response import CASES, HARD, U64_MAX, config_line, verify


def fixture(policy, mode):
    """Synthetic input for verifier negative controls, in microseconds."""
    isolated = mode != "normal" and policy != "off"
    loaded = mode in ("spin", "block")
    events = []

    def add(time, tag, pid, job, value):
        events.append((time, config_line("EV " + tag, pid, job, time, value)))

    for job in range(1, 9):
        nominal = job * 80_000
        fast_d = nominal + 65_000
        add(nominal, "RELEASE", 0, job, nominal)
        add(nominal + 1, "START", 0, job, fast_d)
        completed = nominal + 14
        if job % 2 == 1:
            slow = (job + 1) // 2
            if isolated and slow > 2:
                add(nominal + 13, "ERR", 0, job, (-32) % (1 << 64))
            else:
                slow_d = nominal + 18_000
                add(nominal, "RELEASE", 1, slow, nominal)
                add(nominal + 2, "CALL", 0, job, 0xa000 + job)
                add(nominal + 3, "START", 1, slow, slow_d)
                add(nominal + 4, "WORD", 1, slow, 0xa000 + job)
                if loaded and slow == 2:
                    add(nominal + 5, mode.upper(), 1, slow, 0)
                else:
                    add(nominal + 5, "REPLY", 1, slow, 0xb000 + job)
                    add(nominal + 6, "WORD", 0, job, 0xb000 + job)
                if slow == 2 and isolated:
                    add(slow_d + 10, "MISS_IRQ", 1, slow, slow_d)
                    cutoff = nominal + HARD[policy]
                    detected = cutoff + 20
                    add(detected, "CPU_IRQ", 1, slow, 1 if mode == "spin" else U64_MAX)
                    add(detected, "BLOCKED_IRQ", 1, slow, int(mode == "block"))
                    add(detected, "PEER_BLOCKED_IRQ", 1, slow, int(loaded))
                    add(detected, "FAULT", 1, slow, cutoff)
                    add(detected + 1, "ISOLATED", 1, slow, cutoff)
                    if loaded:
                        add(detected + 2, "ERR", 0, job, (-32) % (1 << 64))
                        completed = detected + 3
                elif slow != 2 or mode == "normal":
                    add(nominal + 7, "COMPLETE", 1, slow, slow_d)
                if slow == 4:
                    add(nominal + 9, "EXIT", 1, slow, 0)
        add(completed, "COMPLETE", 0, job, fast_d)
        if job == 8:
            add(completed + 1, "EXIT", 0, job, 0)
    return ["JNOX x86_64 LONG MODE", "SUPERVISION", config_line("CFG", 0, 80_000, 65_000, 8),
            config_line("CFG", 1, 160_000, 18_000, 4), config_line("POL", 0, 80_000, 65_000, 70_000, 8),
            config_line("POL", 1, 160_000, 18_000, HARD[policy], 7),
            *[line for _, line in sorted(events, key=lambda pair: pair[0])], "JNOX x86_64 READY"]


class ResponseTest(unittest.TestCase):
    def test_expected_profiles(self):
        for policy, mode in CASES:
            with self.subTest(policy=policy, mode=mode):
                report = verify(fixture(policy, mode), policy, mode)
                self.assertEqual(sum(j["pid"] == 0 for j in report["jobs"]), 8)

    def test_rejects_wrong_deadline_action_or_threshold_in_guest_evidence(self):
        root = Path(__file__).resolve().parents[1] / "verification/x86-deadline-actions/final"
        for profile, tag in (("strict35", "FAULT"), ("report", "MISS_IRQ"), ("silent", "DLA")):
            rows = (root / f"01-{profile}-omit.uart").read_text().splitlines()
            prefix = "DLA " if tag == "DLA" else f"EV {tag} "
            idx = next(i for i, row in enumerate(rows) if row.startswith(prefix))
            body, val = rows[idx].rsplit(" ", 1)
            rows[idx] = f"{body} {int(val, 16) ^ 1:016x}"
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                verify(rows, profile, "omit")

    def test_isolation_witnesses(self):
        for tag in ("CPU_IRQ", "BLOCKED_IRQ", "PEER_BLOCKED_IRQ", "ISOLATED", "ERR"):
            lines = fixture("early", "block")
            index = next(i for i, row in enumerate(lines) if row.startswith(f"EV {tag} "))
            with self.subTest(tag=tag):
                missing = lines[:index] + lines[index+1:]
                with self.assertRaises(ValueError):
                    verify(missing, "early", "block")
                lines[index] = lines[index][:-1] + ("1" if lines[index][-1] == "0" else "0")
                with self.assertRaises(ValueError):
                    verify(lines, "early", "block")

    def test_budgets_and_peer_deadline(self):
        for delay, message in [(12_001, "detection budget"), (15_001, "isolation budget"),
                               (65_001, "incorrect COMPLETE timing")]:
            rows = fixture("early", "omit")
            for index, line in enumerate(rows):
                if not line.startswith("EV "):
                    continue
                _, tag, pid, job, at, value = line.split()
                if delay == 65_001 and tag == "COMPLETE" and int(pid, 16) == 0 and int(job, 16) == 4:
                    at = f"{4 * 80_000 + delay:016x}"
                elif delay < 65_000 and (tag == "ISOLATED" or
                        (delay == 12_001 and tag in ("CPU_IRQ", "BLOCKED_IRQ", "PEER_BLOCKED_IRQ", "FAULT"))):
                    at = f"{3 * 80_000 + HARD['early'] + delay:016x}"
                rows[index] = f"EV {tag} {pid} {job} {at} {value}"
            with self.subTest(delay=delay), self.assertRaisesRegex(ValueError, message):
                verify(rows, "early", "omit")

    def test_no_fabricated_completion(self):
        rows = fixture("off", "omit")
        i = next(i for i, r in enumerate(rows) if r.startswith("EV REPLY ") and r.split()[3].endswith("2"))
        rows.insert(i + 1, config_line("EV COMPLETE", 1, 2, 240005, 258000))
        with self.assertRaises(ValueError):
            verify(rows, "off", "omit")

    def test_fresh_dead_endpoint_errno(self):
        rows = fixture("early", "omit")
        i = next(i for i, r in enumerate(rows) if r.startswith("EV ERR "))
        rows[i] = rows[i].rsplit(" ", 1)[0] + f" {(-3) % (1 << 64):016x}"
        with self.assertRaisesRegex(ValueError, "wrong peer error"):
            verify(rows, "early", "omit")
