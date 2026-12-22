"""Draw findings.svg: the smallest passing program per task and model.

    python3 experiments/findings_chart.py          # from the bytebench folder, in Linux or WSL

Sizes come from the same cached scores as `rank`, so the chart cannot drift from
the leaderboard. It prints the table that goes under the chart in FINDINGS.md.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bytebench.__main__ import collect_rows  # noqa: E402

TASKS = ["cube", "shaded", "intro", "calc", "json", "demo", "lisp", "render"]
# fixed order and colour per model; the shape tells them apart without colour
MODELS = [("claude-opus-5.5", "Opus 5.5", "#257de0", "circle"),
          ("claude-sonnet-5.5", "Sonnet 5.5", "#f47230", "square"),
          ("claude-haiku-5.5", "Haiku 5.5", "#00b894", "triangle")]
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
LEFT, PLOT, TOP, ROW = 90, 560, 76, 36


def mark(shape, x, y, colour, title):
    ring = 'stroke="#ffffff" stroke-width="2"'
    if shape == "circle":
        body = f'<circle cx="{x:.1f}" cy="{y}" r="6" fill="{colour}" {ring}>'
        end = "</circle>"
    elif shape == "square":
        body = f'<rect x="{x - 5.5:.1f}" y="{y - 5.5}" width="11" height="11" rx="1" fill="{colour}" {ring}>'
        end = "</rect>"
    else:
        body = (f'<path d="M{x:.1f} {y - 7}L{x + 7:.1f} {y + 5.5}H{x - 7:.1f}Z" fill="{colour}" '
                f'{ring}>')
        end = "</path>"
    return f"{body}<title>{title}</title>{end}"


def smallest():
    rows = collect_rows(os.path.join(ROOT, "attempts"))
    out = {}
    for task in TASKS:
        for agent, *_ in MODELS:
            sizes = [e["size"] for e in rows[task] if e["agent"] == agent and e["passed"]]
            if sizes:
                out[task, agent] = min(sizes)
    return out


def draw(best):
    top_value = (max(best.values()) // 1000 + 1) * 1000
    x = lambda value: LEFT + PLOT * value / top_value
    height = TOP + ROW * len(TASKS) + 34
    width = LEFT + PLOT + 30
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif" font-size="13">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="16" y="28" font-size="16" font-weight="600" fill="{INK}">'
        "Smallest passing program, in bytes (smaller is better)</text>",
    ]
    lx = 16
    for agent, label, colour, shape in MODELS:
        parts.append(mark(shape, lx + 6, 52, colour, label))
        parts.append(f'<text x="{lx + 18}" y="56" fill="{INK}">{label}</text>')
        lx += 110
    bottom = TOP + ROW * len(TASKS)
    for value in range(0, top_value + 1, 1000):
        parts.append(f'<line x1="{x(value):.1f}" y1="{TOP}" x2="{x(value):.1f}" y2="{bottom}" '
                     f'stroke="{GRID}"/>')
        parts.append(f'<text x="{x(value):.1f}" y="{bottom + 20}" text-anchor="middle" '
                     f'fill="{MUTED}">{value:,}</text>')
    for row, task in enumerate(TASKS):
        y = TOP + ROW * row + ROW // 2
        parts.append(f'<text x="16" y="{y + 4}" fill="{INK}">{task}</text>')
        for nudge, (agent, label, colour, shape) in zip((-7, 0, 7), MODELS):
            if (task, agent) in best:
                size = best[task, agent]
                parts.append(mark(shape, x(size), y + nudge, colour,
                                  f"{task}, {label}: {size:,} bytes"))
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def table(best):
    lines = ["| Task | " + " | ".join(label for _, label, _, _ in MODELS) + " |",
             "|---|" + "---|" * len(MODELS)]
    for task in TASKS:
        cells = [f"{best[task, a]:,}" if (task, a) in best else "–" for a, *_ in MODELS]
        lines.append(f"| {task} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    best = smallest()
    with open(os.path.join(ROOT, "findings.svg"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(draw(best))
    print(table(best))
