"""labels: jump targets and addresses checked against @labels in comments.

Run in Linux (WSL): python3 -m unittest discover -s tests -p test_labels.py
"""

import unittest

from bytebench import elfcheck, hexfile, labels

HEADER = """7f 45 4c 46 02 01 01 00 00 00 00 00 00 00 00 00
02 00 3e 00 01 00 00 00 78 00 40 00 00 00 00 00
40 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 40 00 38 00 01 00 00 00 00 00 00 00
01 00 00 00 05 00 00 00 00 00 00 00 00 00 00 00
00 00 40 00 00 00 00 00 00 00 40 00 00 00 00 00
00 10 00 00 00 00 00 00 00 10 00 00 00 00 00 00
00 10 00 00 00 00 00 00
"""

GOOD = HEADER + """# @start:
b9 05 00 00 00        # mov ecx,5
# @loop:
ff c9                 # dec ecx
75 fc                 # jnz @loop
e8 07 00 00 00        # call @quit
48 8d 35 f1 ff ff ff  # lea rsi,[rip-0xf]  @loop+1
31 ff                 # @quit: xor edi,edi
b8 3c 00 00 00        # mov eax,60
0f 05                 # syscall
"""


def check(text, **kw):
    data, _ = hexfile.parse(text)
    return labels.check(elfcheck.Elf(data), text, **kw)


class Labels(unittest.TestCase):
    def test_correct_program_has_no_problems(self):
        report = check(GOOD)
        self.assertEqual(report.problems, [], report.text())
        self.assertEqual(report.checked, 3)
        self.assertEqual(report.labels["start"][0], 0x400078)
        self.assertEqual(report.labels["quit"][0], 0x40008d)   # a definition on a line with bytes

    def test_wrong_offsets_are_reported_with_the_gap(self):
        text = GOOD.replace("75 fc", "75 fa").replace("f1 ff ff ff", "f5 ff ff ff")
        messages = [m for _, m in check(text).problems]
        self.assertEqual(len(messages), 2, messages)
        self.assertIn("2 bytes too early", messages[0])
        self.assertIn("4 bytes too high", messages[1])

    def test_unknown_and_duplicate_labels(self):
        text = GOOD + "75 00  # jnz @nowhere\n# @loop:\n"
        messages = " ".join(m for _, m in check(text).problems)
        self.assertIn("@nowhere: no such label", messages)
        self.assertIn("@loop: defined twice", messages)

    def test_reference_without_a_jump_or_address(self):
        text = GOOD.replace("b8 3c 00 00 00        # mov eax,60",
                            "b8 3c 00 00 00        # mov eax,60   back to @start")
        messages = [m for _, m in check(text).problems]
        self.assertTrue(any("no jump, call or address" in m for m in messages), messages)

    def test_infer_reads_plain_comments(self):
        plain = GOOD.replace("# @loop:", "# loop:").replace("jnz @loop", "jnz loop") \
                    .replace("call @quit", "call quit").replace("@quit: xor", "quit: xor") \
                    .replace("@loop+1", "")
        self.assertEqual(check(plain).checked, 0)                 # nothing marked with @
        report = check(plain, infer=True)
        self.assertEqual((report.checked, report.problems), (2, []), report.text())
        wrong = plain.replace("75 fc", "75 fb") + "e8 00 00 00 00  # call helper\n"
        report = check(wrong, infer=True)
        self.assertEqual(len(report.problems), 1, report.text())
        self.assertEqual(report.unresolved, {"helper": 1})       # listed, not a problem


if __name__ == "__main__":
    unittest.main()
