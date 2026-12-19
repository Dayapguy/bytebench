"""Run in Linux (WSL): python3 -m unittest discover -s tests"""

import math
import struct
import unittest

from bytebench import elfcheck, hexfile, intro, runner, score, tasks


def tiny_elf(code, flags=5, machine=62, extra_memsz=0):
    """Test helper: wrap code bytes in the same layout as examples/exit0.hex."""
    size = 0x78 + len(code)
    header = (b"\x7fELF\x02\x01\x01" + bytes(9)
              + struct.pack("<HHIQQQIHHHHHH", 2, machine, 1, 0x400078, 64, 0, 0, 64, 56, 1, 0, 0, 0))
    phdr = struct.pack("<IIQQQQQQ", 1, flags, 0, 0x400000, 0x400000, size, size + extra_memsz,
                       0x1000)
    return header + phdr + code


EXIT0 = bytes.fromhex("31ffb83c0000000f05")


class HexFormat(unittest.TestCase):
    def test_comments_and_multibyte_tokens(self):
        data, sources = hexfile.parse("31ff # xor\n0f 05 ; syscall\n")
        self.assertEqual(data, bytes.fromhex("31ff0f05"))
        self.assertEqual(sources[2], (2, "syscall"))

    def test_rejects_mnemonics(self):
        with self.assertRaises(hexfile.HexError):
            hexfile.parse("mov eax, 1")


class Headers(unittest.TestCase):
    def test_good(self):
        self.assertTrue(elfcheck.Elf(tiny_elf(EXIT0)).ok)

    def test_entry_not_executable(self):
        elf = elfcheck.Elf(tiny_elf(EXIT0, flags=6))
        self.assertFalse(elf.ok)
        self.assertTrue(any("not executable" in m for _, m in elf.problems))

    def test_wrong_machine(self):
        self.assertFalse(elfcheck.Elf(tiny_elf(EXIT0, machine=3)).ok)

    def test_entry_mapped_by_page_rounding_is_a_warning(self):
        # Segment claims only the last byte of the file; the kernel still maps the
        # whole page, so an entry point earlier in that page is valid code.
        data = bytearray(tiny_elf(EXIT0))
        struct.pack_into("<QQQQQ", data, 64 + 8, 0x80, 0x400080, 0x400080, 1, 1)
        elf = elfcheck.Elf(bytes(data))
        self.assertTrue(elf.ok, elf.problems)
        self.assertTrue(any("rounds to 4 KiB pages" in m for _, m in elf.problems))
        self.assertEqual(elf.vaddr_to_offset(0x400078), 0x78)
        self.assertEqual(runner.run(bytes(data))["exit_code"], 0)


class Running(unittest.TestCase):
    def test_exit(self):
        result = runner.run(tiny_elf(bytes.fromhex("bf07000000b83c0000000f05")))
        self.assertEqual(result["exit_code"], 7)

    def test_segfault_reports_address(self):
        result = runner.run(tiny_elf(bytes.fromhex("890425 10000000")))  # mov [0x10], eax
        self.assertEqual(result["signal"], "SIGSEGV")
        self.assertEqual(result["crash"]["fault_address"], 0x10)
        self.assertEqual(result["crash"]["rip"], 0x400078)

    def test_illegal_instruction(self):
        result = runner.run(tiny_elf(bytes.fromhex("0f0b")))  # ud2
        self.assertEqual(result["signal"], "SIGILL")

    def test_divide_by_zero(self):
        result = runner.run(tiny_elf(bytes.fromhex("31c931d2b801000000f7f1")))
        self.assertEqual(result["signal"], "SIGFPE")

    def test_timeout_shows_loop(self):
        result = runner.run(tiny_elf(bytes.fromhex("ebfe")), timeout=0.5)  # jmp $
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["crash"]["rip"], 0x400078)

    def test_refused(self):
        result = runner.run(tiny_elf(EXIT0, machine=3))
        self.assertEqual(result["exec"], "refused")
        self.assertIn("Exec format error", result["stderr"])

    def test_stdout_and_trace(self):
        # write(1, 0x400000, 4) then exit 0: prints the ELF magic
        code = bytes.fromhex("b801000000bf01000000be00004000ba040000000f05") + EXIT0
        result = runner.run(tiny_elf(code), trace_syscalls=True)
        self.assertEqual(result["stdout"], b"\x7fELF")
        self.assertEqual(result["syscall_counts"], {"write": 1, "exit": 1})


class Scoring(unittest.TestCase):
    task = tasks.TASKS["cube"]

    def frames(self, flip=1.0, line=None):
        out = []
        for f in range(64):
            frame = bytearray(128 * 128)
            pts = [(x, 128 - y if flip < 0 else y)
                   for x, y in tasks.cube_points(f)]
            for a, b in tasks.CUBE_EDGES:
                (line or dda)(frame, *pts[a], *pts[b])
            out.append(bytes(frame))
        return b"".join(out)

    def test_reference_scores_one(self):
        stream = b"".join(tasks.cube_reference())
        self.assertEqual(score.score(stream, self.task)["mean_score"], 1.0)

    def test_other_line_algorithm_passes(self):
        self.assertGreater(score.score(self.frames(), self.task)["mean_score"], 0.95)

    def test_upside_down_fails(self):
        self.assertLess(score.score(self.frames(flip=-1), self.task)["mean_score"], 0.8)

    def test_missing_frames_count_zero(self):
        stream = b"".join(tasks.cube_reference()[:32])
        self.assertAlmostEqual(score.score(stream, self.task)["mean_score"], 0.5)


def dda(frame, x0, y0, x1, y1):
    """A different, float-based line drawer: truncates instead of rounding."""
    steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(steps + 1):
        t = i / steps
        x, y = int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t)
        if 0 <= x < 128 and 0 <= y < 128:
            frame[y * 128 + x] = 255


def painter(light=tasks.LIGHT, offset=0.5, flat=None):
    """An independent shaded renderer: painter's algorithm (no culling rule),
    normals from cross products, pixel centres at +offset, scanline-free
    half-plane test. Its differences from the reference are all legitimate."""
    out = []
    for f in range(64):
        frame = bytearray(128 * 128)
        world = [tasks.rotate(v, f) for v in tasks.CUBE_VERTICES]
        faces = []
        for _, loop in tasks.CUBE_FACES:
            a, b, c = (world[i] for i in loop[:3])
            u = [q - p for p, q in zip(a, b)]
            w = [q - p for p, q in zip(a, c)]
            n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]
            length = math.sqrt(sum(x * x for x in n))
            n = [x / length for x in n]
            centre = [sum(world[i][k] for i in loop) / 4 for k in range(3)]
            if sum(x * y for x, y in zip(n, centre)) < 0:
                n = [-x for x in n]
            value = flat or int(40 + 215 * max(0.0, sum(x * y for x, y in zip(n, light))) + 0.5)
            faces.append((centre[2], value, [tasks.project(world[i]) for i in loop]))
        for _, value, poly in sorted(faces, reverse=True):   # far faces first
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            for py in range(max(0, int(min(ys)) - 1), min(128, int(max(ys)) + 2)):
                for px in range(max(0, int(min(xs)) - 1), min(128, int(max(xs)) + 2)):
                    x, y = px + offset, py + offset
                    s = [(q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0])
                         for p, q in zip(poly, poly[1:] + poly[:1])]
                    if all(v >= 0 for v in s) or all(v <= 0 for v in s):
                        frame[py * 128 + px] = value
        out.append(bytes(frame))
    return b"".join(out)


class ShadedScoring(unittest.TestCase):
    task = tasks.TASKS["shaded"]

    def test_reference_scores_one(self):
        stream = b"".join(tasks.shaded_reference())
        self.assertEqual(score.score(stream, self.task)["mean_score"], 1.0)

    def test_reference_shows_one_to_three_faces(self):
        for f in range(64):
            self.assertIn(len(tasks.visible_faces(f)), (1, 2, 3))

    def test_independent_renderer_passes(self):
        self.assertGreater(score.score(painter(), self.task)["mean_score"], 0.95)

    def test_wrong_light_fails(self):
        wrong = (-tasks.LIGHT[0], tasks.LIGHT[1], tasks.LIGHT[2])  # light from the right
        self.assertLess(score.score(painter(light=wrong), self.task)["mean_score"], 0.8)

    def test_unshaded_fails(self):
        self.assertLess(score.score(painter(flat=200), self.task)["mean_score"], 0.8)

    def test_wireframe_fails(self):
        stream = b"".join(tasks.cube_reference())
        self.assertLess(score.score(stream, self.task)["mean_score"], 0.5)


class IntroScoring(unittest.TestCase):
    task = tasks.TASKS["intro"]

    @classmethod
    def setUpClass(cls):
        cls.ref = intro.reference()

    def stream(self, video=None, left=None, right=None):
        video = video or self.ref["video"]
        left, right = left or self.ref["left"], right or self.ref["right"]
        out = bytearray()
        for k in range(64):
            out += video[k]
            for n in range(k * 500, (k + 1) * 500):
                out += struct.pack("<hh", left[n], right[n])
        return bytes(out)

    def test_reference_scores_one(self):
        marks = score.score(self.stream(), self.task)
        self.assertEqual((marks["video_score"], marks["audio_score"]), (1.0, 1.0))
        self.assertEqual(marks["bytes_received"], 1176576)

    def test_wrong_seed_fails_video(self):
        angles = intro.particle_angles()
        shuffled = angles[1:] + angles[:1]      # every particle gets its neighbour's angles
        mixed = [(a, angles[(i * 7) % 4096][1]) for i, (a, _) in enumerate(shuffled)]
        video = [intro.particle_frame(f, mixed) for f in range(64)]
        self.assertLess(score.score(self.stream(video=video), self.task)["video_score"], 0.9)

    def test_octave_error_fails_audio(self):
        right = [round(8000 * (1 - (n % 4000) / 4000)
                       * math.sin(2 * math.pi * intro.note_frequency(n // 4000) * n / 8000))
                 for n in range(32000)]
        self.assertLess(score.score(self.stream(right=right), self.task)["audio_score"], 0.6)

    def test_one_sample_late_audio_passes(self):
        left = [0] + self.ref["left"][:-1]
        self.assertGreater(score.score(self.stream(left=left), self.task)["audio_score"], 0.98)


class DemoScoring(unittest.TestCase):
    task = tasks.TASKS["demo"]

    @classmethod
    def setUpClass(cls):
        from bytebench import demo
        cls.demo = demo
        cls.ref = demo.reference()

    def stream(self, video=None, left=None):
        video = video or self.ref["video"]
        left = left or self.ref["left"]
        out = bytearray()
        for k in range(192):
            out += video[k]
            for n in range(k * 500, (k + 1) * 500):
                out += struct.pack("<hh", left[n], self.ref["right"][n])
        return bytes(out)

    def test_reference_scores_one(self):
        marks = score.score(self.stream(), self.task)
        self.assertEqual(marks["mean_score"], 1.0)
        self.assertEqual(marks["bytes_received"], 3529728)

    def test_one_blank_scene_fails(self):
        video = self.ref["video"][:64] + [bytes(16384)] * 64 + self.ref["video"][128:]
        marks = score.score(self.stream(video=video), self.task)
        self.assertEqual(marks["scene_scores"]["cube"], 0.0)
        self.assertEqual(marks["mean_score"], 0.0)       # the worst scene decides

    def test_missing_drums_fail(self):
        drumless = [self.ref["left"][n] for n in range(96000)]
        noise = 12345
        for n in range(96000):
            noise = (1103515245 * noise + 12345) % (1 << 31)
            drum = (noise / (1 << 30) - 1) * (1 - (n % 2000) / 2000) ** 2
            drumless[n] = round(drumless[n] - 2500 * drum)
        self.assertLess(score.score(self.stream(left=drumless), self.task)["audio_left"], 0.95)


def _python_program(body):
    """A stand-in program for stdin tasks: a python3 script the kernel runs by its #! line."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return (f"#!/usr/bin/python3\nimport sys\nsys.path.insert(0, {root!r})\n"
            f"from bytebench import calc\nlines = sys.stdin.read().split('\\n')[:-1]\n{body}\n").encode()


class CalcScoring(unittest.TestCase):
    def test_grammar(self):
        from bytebench import calc
        for line, want in (("1+2*3", "7"), ("10-2-3", "5"), ("-(4-10)*0", "0"), ("--5", "5"),
                           ("2- -3", "5"), (" ( 2 - 5 ) * 007 ", "-21"), ("-0", "0"),
                           ("99999999999999999999*99999999999999999999",
                            "9999999999999999999800000000000000000001")):
            self.assertEqual(calc.answer(line), want, line)
        for bad in ("1+", "(1", "1 2", "1/2", ""):
            with self.assertRaises(calc.ParseError):
                calc.evaluate_line(bad)

    def test_cases_are_reproducible_and_within_limits(self):
        from bytebench import calc
        a, b = calc.cases(calc.PUBLIC_SEED), calc.cases(calc.PUBLIC_SEED)
        self.assertEqual(a, b)
        self.assertNotEqual(a, calc.cases(calc.HIDDEN_SEED))
        for _, lines in a + calc.cases(calc.HIDDEN_SEED):
            self.assertEqual(len(lines), calc.LINES_PER_GROUP)
            for line in lines:
                self.assertLessEqual(len(line), 1000)
                self.assertLessEqual(len(calc.answer(line).lstrip("-")), calc.MAX_RESULT_DIGITS)

    def test_correct_program_passes_and_bugs_fail(self):
        from bytebench import calc
        correct = _python_program("for l in lines: print(calc.answer(l))")
        minus_zero = _python_program(
            "for l in lines:\n v = calc.evaluate_line(l)\n"
            " print('-0' if v == 0 and l.strip().startswith('-') else v)")
        int64 = _python_program(
            "for l in lines:\n v = calc.evaluate_line(l) & (2**64 - 1)\n"
            " print(v - 2**64 if v >> 63 else v)")
        # run_cases with a long timeout, not evaluate(): the python stand-ins import
        # bytebench from /mnt/c, which can stall past the 5 s task limit on WSL
        for seed in (calc.PUBLIC_SEED, calc.HIDDEN_SEED):
            marks = calc.run_cases(correct, seed, timeout=60)[0]
            self.assertTrue(marks["clean_exit"])
            self.assertEqual(marks["mean_score"], 1.0)
            for wrong in (minus_zero, int64):
                self.assertLess(calc.run_cases(wrong, seed, timeout=60)[0]["mean_score"], 1.0)

    def test_silent_program_scores_zero(self):
        from bytebench.__main__ import evaluate
        report = evaluate(tiny_elf(EXIT0), "calc")[0]
        self.assertEqual(report["mean_score"], 0.0)
        self.assertFalse(report["passed"])


class Ranking(unittest.TestCase):
    def test_rank_orders_passing_by_size(self):
        import io, os, contextlib, shutil, tempfile
        from bytebench.__main__ import main
        root = tempfile.mkdtemp()
        try:
            for agent, path in (("a", "examples/blank.hex"), ("b", "examples/exit0.hex")):
                os.makedirs(os.path.join(root, agent))
                shutil.copy(path, os.path.join(root, agent, "cube.hex"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["rank", "--dir", root])
            text = out.getvalue()
            self.assertIn("| – | a | main | 160 | 0.0 | FAIL |", text)
            self.assertIn("| – | b | main | 129 | 0.0 | FAIL |", text)
        finally:
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
