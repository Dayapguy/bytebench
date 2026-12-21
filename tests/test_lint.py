"""Run in Linux (WSL): python3 -m unittest tests.test_lint

Each broken program is checked twice: lint must name the bug without running
it, and (where it crashes) the real run must agree.
"""

import glob
import os
import unittest

from bytebench import elfcheck, lint, runner
from test_bytebench import EXIT0, tiny_elf

HERE = os.path.dirname(os.path.abspath(__file__))


def findings(code, **kwargs):
    result = lint.lint(elfcheck.Elf(tiny_elf(code, **kwargs)))
    return [(level, message) for level, _, message in result.results()]


def errors(code, **kwargs):
    return [message for level, message in findings(code, **kwargs) if level == "error"]


def crashes(code, **kwargs):
    result = runner.run(tiny_elf(code, **kwargs), timeout=3)
    return result["signal"] or result["timed_out"]


H = bytes.fromhex
RCX_LOOP = H("b903000000" "b827000000" "0f05" "e2f7") + EXIT0      # loop counter in rcx
RAX_REUSE = H("b827000000" "0f05" "0f05") + EXIT0                  # rax not reloaded
MOVAPS = H("4883ec08" "0f290424") + EXIT0                           # [rsp] is 8 off
PUSH_LOOP = H("bb03000000" "50" "ffcb" "75fb") + EXIT0             # push, never pop
RET_IMBALANCE = H("e809000000") + EXIT0 + H("50" "c3")             # push rax; ret
TOP_RET = H("c3")
WRITE_CODE = H("89042500014000") + EXIT0                           # store to 0x400100
BAD_BUFFER = H("b801000000" "bf01000000" "be00005000" "ba10000000" "0f05") + EXIT0
FAR_JUMP = H("e900100000")
# edx is 0, so "ja" is never taken and the bad load behind it never runs
DEAD_BRANCH = H("31d2" "83fa40" "7709") + EXIT0 + H("8a02") + EXIT0
# the same: rax is 0, so "je" is always taken; two paths (ebx 0 or 1) meet before it
MERGED_BRANCH = (H("488b0c24" "31c0" "31db" "4885c9" "7402" "ffc3" "4885c0" "7404" "488b4010")
                 + EXIT0)
# f returns rcx = 3 on the path analysed first and rcx = rdx (unknown) on the other,
# so after the call rcx is unknown: no error, even though one return alone says 3
PARTIAL_SUMMARY = (H("0f31" "89c7" "e80c000000" "0fb601") + EXIT0
                   + H("85ff" "7404" "4889d1" "c3" "b903000000" "c3"))
# rdtsc gives an unknown index into a 2-entry jump table: exit, or a top-level ret
JUMP_TABLE = (H("0f31" "83e001" "8b048586004000" "ffe0") + H("8e004000" "97004000")
              + EXIT0 + H("c3"))


class Lint(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(findings(EXIT0), [])

    def test_rcx_after_syscall(self):
        self.assertTrue(any("rcx" in e and "syscall" in e for e in errors(RCX_LOOP)))
        self.assertTrue(crashes(RCX_LOOP))      # rcx holds an address: loops ~forever

    def test_rax_reuse(self):
        self.assertTrue(any("reload rax" in e for e in errors(RAX_REUSE)))

    def test_misaligned_movaps(self):
        self.assertTrue(any("aligned" in e for e in errors(MOVAPS)))
        self.assertTrue(crashes(MOVAPS))
        aligned = H("4883ec10" "0f290424") + EXIT0
        self.assertEqual(errors(aligned), [])

    def test_push_in_loop(self):
        self.assertTrue(any("different stack depths" in m for _, m in findings(PUSH_LOOP)))

    def test_ret_imbalance(self):
        self.assertTrue(any("8 bytes pushed" in e for e in errors(RET_IMBALANCE)))
        self.assertTrue(crashes(RET_IMBALANCE))

    def test_ret_from_entry(self):
        self.assertTrue(any("top level" in e for e in errors(TOP_RET)))
        self.assertTrue(crashes(TOP_RET))

    def test_write_to_code(self):
        self.assertTrue(any("not writable" in e for e in errors(WRITE_CODE, extra_memsz=0x200)))
        self.assertTrue(crashes(WRITE_CODE, extra_memsz=0x200))
        self.assertEqual(errors(WRITE_CODE, flags=7, extra_memsz=0x200), [])

    def test_buffer_outside(self):
        self.assertTrue(any("write buffer" in e for e in errors(BAD_BUFFER)))

    def test_jump_outside(self):
        self.assertTrue(any("outside the code" in e for e in errors(FAR_JUMP)))
        self.assertTrue(crashes(FAR_JUMP))

    def test_impossible_branch_is_not_followed(self):
        self.assertEqual(errors(DEAD_BRANCH), [])
        self.assertEqual(errors(MERGED_BRANCH), [])

    def test_findings_come_from_complete_summaries(self):
        self.assertEqual(errors(PARTIAL_SUMMARY), [])

    def test_jump_table_targets_are_followed(self):
        self.assertTrue(any("top level" in e for e in errors(JUMP_TABLE)))

    def test_real_solutions_are_clean(self):
        from bytebench import hexfile
        # Only the main solutions (<task>.hex), which were debugged with the tools.
        # Variants such as <task>.notools-1.hex are single blind tries and may have bugs.
        paths = [p for p in glob.glob(os.path.join(HERE, "..", "attempts", "*", "*.hex"))
                 if "." not in os.path.basename(p)[:-4]]
        self.assertTrue(paths)
        for path in paths:
            data, sources = hexfile.load(path)
            result = lint.lint(elfcheck.Elf(data), sources)
            bad = [m for level, _, m in result.results() if level == "error"]
            self.assertEqual(bad, [], path)


if __name__ == "__main__":
    unittest.main()
