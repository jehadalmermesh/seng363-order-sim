#!/usr/bin/env python3
"""Draws the conceptual model figure (results/conceptual_model.png) used in the report."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

INK, INK2 = "#1f1f1f", "#6b6b6b"
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"


def box(ax, x, y, w, h, text, edge, fill="#ffffff", size=9, dashed=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                linewidth=1.6, edgecolor=edge, facecolor=fill,
                                linestyle="--" if dashed else "-"))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size, color=INK)


def arrow(ax, x1, y1, x2, y2, label=None, dy=0.12, color=INK2, dashed=False):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=12,
                                 linewidth=1.3, color=color, linestyle="--" if dashed else "-"))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + dy, label, ha="center", fontsize=7.5, color=INK2)


def main(outdir="results"):
    os.makedirs(outdir, exist_ok=True)
    fig, ax = plt.subplots(figsize=(10, 4.6), dpi=160)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 4.6)
    ax.axis("off")

    # Source
    box(ax, 0.1, 2.3, 1.5, 0.8, "Customers\n(Poisson source)", INK2, size=8.5)
    ax.text(0.85, 2.05, "lambda = 20 /min\n(B: 40 /min, t = 20-35)", ha="center", va="top",
            fontsize=7.5, color=INK2)

    # Order queue
    box(ax, 2.2, 2.35, 1.7, 0.7, "Order queue\n(FIFO, unlimited)", BLUE, size=8.5)
    for i in range(5):
        ax.add_patch(plt.Rectangle((2.35 + i * 0.28, 2.42), 0.2, 0.12, color=BLUE, alpha=0.25))
    arrow(ax, 1.6, 2.7, 2.2, 2.7, "arrival")

    # Instances
    ys = [3.55, 2.7, 1.85]
    labels = ["Instance 1", "Instance 2", "Instance c"]
    for y, lab in zip(ys, labels):
        box(ax, 4.6, y - 0.3, 1.5, 0.6, f"{lab}\nmu = 6 /min", BLUE, fill="#eaf3fd", size=8)
        arrow(ax, 3.9, 2.7, 4.6, y, None)
    ax.text(5.35, 2.27, "...", ha="center", fontsize=12, color=INK2)
    ax.text(5.35, 4.3, "Order Module (Module 2)", ha="center", fontsize=9, color=INK, weight="bold")
    ax.text(4.25, 3.35, "start of\nservice", ha="center", fontsize=7.5, color=INK2)

    # Variant C restart
    box(ax, 4.45, 0.35, 1.8, 0.7, "Restart (C)\n2 min, p = 1%", ORANGE, size=8, dashed=True)
    arrow(ax, 5.1, 1.55, 5.1, 1.05, None, color=ORANGE, dashed=True)
    arrow(ax, 4.45, 0.7, 3.05, 2.35, "order re-queued\nat head", dy=-0.55, color=ORANGE, dashed=True)

    # Variant A payment
    box(ax, 6.8, 2.35, 1.3, 0.7, "Payment\nqueue (A)", AQUA, size=8.5, dashed=True)
    box(ax, 8.4, 2.35, 1.4, 0.7, "2 validators\nmu = 15 /min", AQUA, fill="#e6f8f4", size=8, dashed=True)
    for y in ys:
        arrow(ax, 6.1, y, 6.8, 2.7, None)
    ax.text(6.45, 3.35, "end of\nservice", ha="center", fontsize=7.5, color=INK2)
    arrow(ax, 8.1, 2.7, 8.4, 2.7, None, color=AQUA, dashed=True)
    arrow(ax, 9.1, 2.35, 9.1, 1.55, None)
    box(ax, 8.4, 0.95, 1.4, 0.6, "Order done\n(departure)", INK2, size=8)

    ax.text(0.1, 0.2, "Solid = base M/M/c model.  Dashed = variant extensions (A: payment queue, "
            "C: failure/restart).", fontsize=7.5, color=INK2)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "conceptual_model.png"))
    plt.close(fig)


if __name__ == "__main__":
    main()
