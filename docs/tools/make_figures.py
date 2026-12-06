#!/usr/bin/env python3
"""Regenerate the figures in docs/figures/ that the top-level README shows.

The numbers are typed in from docs/battery.md, "Raw readings (12 Nov, pack 1)": Mission Planner's
time in air, pack voltage and mAh, read off during the endurance hover. If that table changes,
change READINGS below to match and run this again.

Usage (from the repo root, any Python with matplotlib):
    pip install matplotlib
    python docs/tools/make_figures.py            # writes docs/figures/endurance-12-nov{,-dark}.png

Each figure is written twice, for GitHub's light and dark themes; the README picks one with <picture>.
"""
import argparse
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

# Time in air (min), pack voltage under load (V), mAh used since power-up (None = not noted).
# 5:00 is where the drone landed briefly to check the Jetson's 12 V lead; nothing was read between
# 5:00 and 8:00 in the air.
READINGS = [
    (1.0, 23.47, None),
    (2.0, 23.33, None),
    (5.0, 23.10, None),
    (8.0, 22.74, 3500),
    (10.0, 22.49, 4420),
    (15.0, 21.28, 6680),
    (20.0, 20.95, 9060),
    (23 + 27 / 60, 20.50, 10750),
    (24.0, 20.40, 11000),
    (25 + 41 / 60, 20.22, 11827),
    (27.0, 20.03, 12500),
    (27 + 49 / 60, 19.9, 12800),  # low-battery failsafe (RTL); voltage read as "≈ 19.9"
]
REST_FULL_V = 25.18            # resting voltage before take-off (4.197 V/cell)
BATT_LOW_VOLT = 19.8           # ardupilot/params/battery_liion_6s16ah.parm
LOW_MAH_USED = 16000 - 3200    # BATT_CAPACITY - BATT_LOW_MAH: low-battery failsafe (RTL)
CRT_MAH_USED = 16000 - 1600    # BATT_CAPACITY - BATT_CRT_MAH: critical failsafe (Land)
SORTIE_MIN = 24                # docs/battery.md: full_pack_minutes 34 at reserve_pct 30
FAILSAFE_MIN = 27 + 49 / 60

THEMES = {
    "": dict(surface="#fcfcfb", ink="#0b0b0b", ink2="#52514e", grid="#e4e3df", series="#2a78d6"),
    "-dark": dict(surface="#0d1117", ink="#f0efec", ink2="#c3c2b7", grid="#30363d", series="#3987e5"),
}


def style(t):
    plt.rcParams.update({
        "figure.facecolor": t["surface"], "axes.facecolor": t["surface"], "savefig.facecolor": t["surface"],
        "axes.edgecolor": t["grid"], "axes.labelcolor": t["ink2"], "axes.titlecolor": t["ink"],
        "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.labelsize": 9,
        "xtick.color": t["ink2"], "ytick.color": t["ink2"], "xtick.labelsize": 8, "ytick.labelsize": 8,
        "axes.grid": True, "axes.axisbelow": True, "grid.color": t["grid"], "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "lines.linewidth": 2, "font.family": "DejaVu Sans", "text.color": t["ink"],
    })


def endurance(t, path):
    style(t)
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(9, 6.4), sharex=True,
                                      gridspec_kw={"hspace": 0.32})
    fig.suptitle("Endurance hover, 12 Nov 2026: one 16 Ah pack, full payload, 4.8 kg all-up",
                 x=0.07, y=0.985, ha="left", fontsize=12, fontweight="bold", color=t["ink"])
    note = dict(fontsize=8, color=t["ink2"])
    ref = dict(color=t["ink2"], linewidth=1, linestyle=(0, (4, 3)))

    minutes = [r[0] for r in READINGS]
    volts = [r[1] for r in READINGS]
    early, late = slice(0, 3), slice(3, None)

    # Pack voltage under load
    top.set_title("Pack voltage under load (V)", pad=8)
    top.plot(minutes[early], volts[early], color=t["series"], marker="o", markersize=5)
    top.plot(minutes[2:4], volts[2:4], color=t["series"], linestyle=":", linewidth=1.5)
    top.plot(minutes[late], volts[late], color=t["series"], marker="o", markersize=5)
    top.plot([0], [REST_FULL_V], marker="o", markersize=6, markerfacecolor=t["surface"],
             markeredgecolor=t["series"], markeredgewidth=1.6, linestyle="none")
    top.annotate(f"{REST_FULL_V} V at rest, full", (0, REST_FULL_V), xytext=(8, -2),
                 textcoords="offset points", va="center", **note)
    top.annotate("landed briefly at 5:00\n(Jetson power check)", (5, 23.10), xytext=(6, 10),
                 textcoords="offset points", va="bottom", **note)
    top.axhline(BATT_LOW_VOLT, **ref)
    top.text(0.3, BATT_LOW_VOLT + 0.08, f"low-voltage failsafe {BATT_LOW_VOLT} V", va="bottom", **note)
    top.set_ylim(19.4, 25.8)

    # Charge used
    mah_t = [r[0] for r in READINGS if r[2] is not None]
    mah = [r[2] for r in READINGS if r[2] is not None]
    bottom.set_title("Charge used (mAh, counted from power-up)", pad=8)
    bottom.plot(mah_t, mah, color=t["series"], marker="o", markersize=5)
    bottom.axhline(LOW_MAH_USED, **ref)
    bottom.text(0.3, LOW_MAH_USED + 250, f"low-battery failsafe → RTL at {LOW_MAH_USED:,} mAh", va="bottom", **note)
    bottom.axhline(CRT_MAH_USED, color=t["ink2"], linewidth=1, linestyle=":")
    bottom.text(0.3, CRT_MAH_USED + 250, f"critical failsafe → Land at {CRT_MAH_USED:,} mAh (not reached)",
                va="bottom", **note)
    bottom.set_ylim(0, 16500)
    bottom.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    bottom.set_xlabel("time in air (min)")

    for ax in (top, bottom):
        ax.axvline(SORTIE_MIN, **ref)
        ax.axvline(FAILSAFE_MIN, color=t["ink2"], linewidth=1)
        ax.set_xlim(-0.5, 31)
        ax.tick_params(length=0)
    top.text(SORTIE_MIN - 0.3, 25.6, "24 min: one sortie\n(30 % reserve)", ha="right", va="top", **note)
    top.text(FAILSAFE_MIN + 0.3, 25.6, "27:49\nRTL", ha="left", va="top", **note)

    fig.text(0.07, 0.005, "Source: docs/battery.md, raw readings from Mission Planner. "
             "Loiter hover with small moves; ≈ 465 mAh/min, so a full pack is ≈ 34 min.",
             ha="left", va="bottom", **note)
    fig.savefig(path, dpi=150, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    print("wrote", path)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(here, "..", "figures"), help="output folder")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    for suffix, theme in THEMES.items():
        endurance(theme, os.path.join(args.out, f"endurance-12-nov{suffix}.png"))


if __name__ == "__main__":
    main()
