"""Calibrate the film task's card check with the stand-in renderer.

    python3 experiments/film_calibrate.py DIR

DIR holds tests/film_standin.rs built as `correct`, `direct`, `point`, `linear`
and `plain` (see that file for the flags). The correct one must pass on both
cards and every wrong one must fail on both.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bytebench import film  # noqa: E402

VARIANTS = ("correct", "direct", "point", "linear", "plain")


def main(argv):
    good = True
    print("| variant | card | blocks right | worst difference | verdict |")
    print("|---|---|---|---|---|")
    for name in VARIANTS:
        with open(os.path.join(argv[0], name), "rb") as handle:
            data = handle.read()
        for card in film.CARDS:
            out = tempfile.mkdtemp(prefix="filmcal-")
            result = film.film(data, out, card=card, frames=1)["card"]
            print(f"| {name} | {card} | {result['share']:.1%} | {result['worst']:.0f} | "
                  f"{'PASS' if result['passed'] else 'FAIL'} |", flush=True)
            good = good and result["passed"] == (name == "correct")
    print("calibrated" if good else "NOT calibrated")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
