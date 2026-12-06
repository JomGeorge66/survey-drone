#!/usr/bin/env python3
"""Regenerate every figure in drone-10inch/figures/ from the flight logs.

Logs are not committed (they are large and .gitignore skips *.bin / *.tlog).
They live in Mission Planner's log folder on the ground-station laptop:
    Documents/Mission Planner/logs/QUADROTOR/1/

Usage (paths are examples; pass your own):
    pip install pymavlink matplotlib numpy
    python3 make_figures.py \
        --first     "2026-11-15 23-29-07.bin" \
        --defaults  "2026-11-16 01-13-26.bin" \
        --autotune  "2026-11-17 00-11-13.bin" \
        --incident  "2026-11-17 00-45-27.bin" \
        --after     "2026-11-17 02-41-12.tlog" \
        --out ../figures

Each figure is skipped (with a message) if the log it needs is not given.
"""
import argparse
import collections
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
from pymavlink import mavutil  # noqa: E402

# ---------------------------------------------------------------- style
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
GRID = "#e4e3df"
S1, S2, S3 = "#2a78d6", "#eb6834", "#1baf7a"  # categorical slots 1-3, fixed order
EVENT = "#52514e"

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "axes.titlecolor": INK,
    "axes.titlesize": 11, "axes.titleweight": "bold", "axes.labelsize": 9,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 8, "ytick.labelsize": 8,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "legend.fontsize": 8, "lines.linewidth": 1.6,
    "font.family": "DejaVu Sans", "text.color": INK,
})


def save(fig, out, name, note=None):
    if note:
        fig.text(0.01, 0.005, note, fontsize=7, color=INK2, ha="left", va="bottom")
    path = os.path.join(out, name)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", path)


def mmss(x, _pos=None):
    x = max(x, 0)
    return f"{int(x // 60)}:{int(x % 60):02d}"


def time_axis(ax, span_s):
    """min:sec ticks at round intervals."""
    step = next(st for st in (10, 20, 30, 60, 120, 300, 600) if span_s / st <= 9)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(step))
    ax.xaxis.set_major_formatter(mmss)


# ---------------------------------------------------------------- loading
def read_bin(path, types):
    """Return {type: {field: np.array}} plus 'MSG' list and 'PARM' first values."""
    m = mavutil.mavlink_connection(path, dialect="ardupilotmega")
    rows = collections.defaultdict(list)
    msgs, parm = [], {}
    want = set(types) | {"MSG", "PARM"}
    while True:
        x = m.recv_match(type=list(want))
        if x is None:
            break
        t = x.get_type()
        if t == "MSG":
            msgs.append((x.TimeUS / 1e6, x.Message))
        elif t == "PARM":
            parm.setdefault(x.Name, x.Value)
        else:
            rows[t].append(x.to_dict())
    out = {}
    for t, rs in rows.items():
        keys = [k for k in rs[0] if k != "mavpackettype"]
        out[t] = {k: np.array([r[k] for r in rs], dtype=float) for k in keys
                  if isinstance(rs[0][k], (int, float))}
        out[t]["t"] = out[t]["TimeUS"] / 1e6
    out["MSG"], out["PARM"] = msgs, parm
    return out


def read_tlog(path):
    m = mavutil.mavlink_connection(path, dialect="ardupilotmega")
    want = {"VFR_HUD", "SYS_STATUS", "BATTERY_STATUS", "SERVO_OUTPUT_RAW", "VIBRATION", "HEARTBEAT"}
    rows = collections.defaultdict(list)
    while True:
        x = m.recv_match(type=list(want))
        if x is None:
            break
        t = x.get_type()
        if t == "HEARTBEAT" and not (x.get_srcComponent() == 1 and x.type == 2):
            continue
        rows[t].append((x._timestamp, x.to_dict()))
    return rows


def takeoff_time(log):
    c = log["CTUN"]
    i = np.argmax(c["ThO"] > 0.1)
    return c["t"][i]


def arm_time(log):
    """Logging starts at arming (LOG_DISARMED 0), so the first CTUN sample is the arm time.
    Flight times in the docs are counted from here, like Mission Planner's time-in-air clock."""
    return log["CTUN"]["t"][0]


def flight_window(log):
    """(take-off, end) of the first flight: end = throttle off for 5 s."""
    c = log["CTUN"]
    t, on = c["t"], c["ThO"] > 0.05
    t0 = takeoff_time(log)
    for j in np.where(~on & (t > t0))[0]:
        if not on[(t >= t[j]) & (t < t[j] + 5)].any():
            return t0, t[j]
    return t0, t[-1]


def esc_mean_rpm(log):
    """Mean mechanical RPM of all ESCs, resampled on the first ESC's timestamps."""
    e = log["ESC"]
    inst = sorted(set(e["Instance"].astype(int)))
    ref = e["t"][e["Instance"] == inst[0]]
    acc = np.zeros_like(ref)
    for i in inst:
        s = e["Instance"] == i
        acc += np.interp(ref, e["t"][s], e["RPM"][s])
    return ref, acc / len(inst)


def binned(t, y, edges):
    idx = np.digitize(t, edges)
    return np.array([y[idx == k].mean() if np.any(idx == k) else np.nan for k in range(1, len(edges))])


# ---------------------------------------------------------------- figures
def fig_gain_history(first, autotune, incident, out):
    """Rate P and D per axis at the three stages."""
    stages = [("Defaults (15 Nov)", first["PARM"]), ("QuikTune (16 Nov)", autotune["PARM"]),
              ("After autotune (17 Nov)", incident["PARM"])]
    colors = [S1, S2, S3]
    fig, axes = plt.subplots(2, 3, figsize=(10, 5.6))
    for row, term in enumerate(["P", "D"]):
        for col, ax_name in enumerate(["RLL", "PIT", "YAW"]):
            ax = axes[row, col]
            vals = [p[f"ATC_RAT_{ax_name}_{term}"] for _, p in stages]
            x = np.arange(3)
            bars = ax.bar(x, vals, color=colors, width=0.62, edgecolor=SURFACE, linewidth=2)
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.4g}", ha="center", va="bottom", fontsize=8, color=INK)
            ax.set_xticks([])
            ax.set_title(f"{ {'RLL': 'Roll', 'PIT': 'Pitch', 'YAW': 'Yaw'}[ax_name]} rate {term}", fontsize=10)
            ax.set_ylim(0, max(vals) * 1.25 if max(vals) > 0 else 1)
            ax.grid(axis="x", visible=False)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in colors]
    fig.legend(handles, [s for s, _ in stages], loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.02))
    fig.suptitle("Rate-controller gains at each tuning stage", y=1.08, fontsize=12, fontweight="bold")
    fig.tight_layout()
    save(fig, out, "fig01_gain_history.png")


def att_err(log, a, b):
    t = log["ATT"]["t"]
    s = (t > a) & (t < b)
    att = {k: v[s] for k, v in log["ATT"].items()}
    er = att["Roll"] - att["DesRoll"]
    ep = att["Pitch"] - att["DesPitch"]
    ey = (att["Yaw"] - att["DesYaw"] + 180) % 360 - 180
    return att["t"], er, ep, ey


def fig_attitude_error(first, autotune, incident, out):
    """Hover attitude-hold error (RMS) per axis: defaults vs QuikTune vs autotuned.
    Defaults come from the 15 Nov flight: the 16 Nov flight ran QuikTune from 68.5 s."""
    t0, t1 = flight_window(first)
    segs = [("Defaults\n15 Nov flight", first, t0 + 10, t1 - 5, S1),
            ("QuikTune gains\n17 Nov, before AutoTune", autotune, 52, 94, S2),
            ("After autotune\n17 Nov endurance flight, first 21 min", incident, 100, 1360, S3)]
    rms = []
    for _, lg, a, b, _c in segs:
        _, er, ep, ey = att_err(lg, a, b)
        rms.append([np.sqrt(np.mean(e ** 2)) for e in (er, ep, ey)])
    rms = np.array(rms)
    fig, ax = plt.subplots(figsize=(8, 4))
    x = np.arange(3)
    w = 0.26
    for i, (lab, *_r, c) in enumerate(segs):
        bars = ax.bar(x + (i - 1) * w, rms[i], w, color=c, label=lab.replace("\n", " · "), edgecolor=SURFACE, linewidth=2)
        for b, v in zip(bars, rms[i]):
            ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.2f}°", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(x, ["Roll", "Pitch", "Yaw"])
    ax.set_ylabel("RMS error, actual − desired (degrees)")
    ax.set_title("Attitude-hold error in hover, before and after autotune (lower is better)")
    ax.legend(loc="upper left")
    ax.grid(axis="x", visible=False)
    save(fig, out, "fig02_attitude_error_by_stage.png",
         note="Source: ATT messages (10 Hz). Segments are steady Loiter/AltHold flight, not the autotune twitches themselves.")
    return rms


def fig_yaw_hold(first, incident, out):
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for lab, lg, a, c in [("Defaults (15 Nov)", first, 150, S1), ("After autotune (17 Nov)", incident, 600, S3)]:
        t, _er, _ep, ey = att_err(lg, a, a + 60)
        ax.plot(t - a, ey, color=c, label=lab, linewidth=1.6)
    ax.axhline(0, color=INK2, linewidth=0.8)
    ax.set_xlabel("seconds into a 60 s hover window")
    ax.set_ylabel("yaw error (degrees)")
    ax.set_title("Yaw hold in hover: same 60 s of hovering, before and after autotune")
    ax.legend(loc="upper right")
    save(fig, out, "fig03_yaw_hold_before_after.png")


def fig_notch(first, incident, out):
    """Harmonic-notch centre vs the motors' real rotation frequency."""
    fig, axes = plt.subplots(2, 1, figsize=(9, 6.2), sharey=True)
    for ax, (title, lg) in zip(axes, [("15 Nov first flight: static notch (INS_HNTCH_REF = 0)", first),
                                      ("17 Nov endurance flight: throttle-based notch (INS_HNTCH_MODE 1, REF 0.37)", incident)]):
        t0, land = flight_window(lg)
        tx = arm_time(lg)
        te, rpm = esc_mean_rpm(lg)
        s = (te > t0 + 5) & (te < land)
        edges = np.arange(t0 + 5, land, 5.0)
        mid = edges[:-1] + 2.5
        f_motor = binned(te[s], rpm[s] / 60.0, edges)
        nf = lg["FTNS"]
        sn = (nf["t"] > t0 + 5) & (nf["t"] < land) & (nf["I"] == 0)
        f_notch = binned(nf["t"][sn], nf["NF"][sn], edges)
        bw = lg["PARM"]["INS_HNTCH_BW"]
        ax.fill_between(mid - tx, f_notch - bw / 2, f_notch + bw / 2, color=S1, alpha=0.12, linewidth=0,
                        label=f"notch width (±{bw / 2:.0f} Hz)")
        ax.plot(mid - tx, f_notch, color=S1, label="notch centre frequency (FTNS)")
        ax.plot(mid - tx, f_motor, color=S2, label="motor rotation frequency (ESC RPM ÷ 60)")
        ax.set_title(title, fontsize=10)
        ax.set_ylabel("Hz")
        time_axis(ax, land - tx)
        ax.legend(loc="lower left", ncol=3)
    axes[-1].set_xlabel("flight time (min:sec), 5 s averages")
    fig.suptitle("Is the notch filter sitting on the motor noise?", fontsize=12, fontweight="bold")
    fig.tight_layout()
    save(fig, out, "fig04_notch_tracking.png",
         note="17 Nov: the throttle-based notch sits 2-6 Hz below the motors and creeps up as hover throttle rises with "
              "battery sag; still well inside its width. INS_HNTCH_MODE 3 (ESC RPM) would follow the orange line exactly.")


def fig_vibration(logs, after_rows, out):
    names, vals, clips = [], [], []
    for lab, lg in logs:
        if lg is None:
            continue
        v = lg["VIBE"]
        t0, land = flight_window(lg)
        s = (v["t"] > t0 + 5) & (v["t"] < land) & (v["IMU"] == 0)
        vals.append([v["VibeX"][s].mean(), v["VibeY"][s].mean(), v["VibeZ"][s].mean()])
        clips.append(int(v["Clip"][s].max() - v["Clip"][s].min()) if s.any() else 0)
        names.append(lab)
    if after_rows:
        hb = after_rows["HEARTBEAT"]
        vib = after_rows["VIBRATION"]
        armed = [(ts, bool(d["base_mode"] & 128)) for ts, d in hb]
        segs, start = [], None
        for ts, a in armed:
            if a and start is None:
                start = ts
            if not a and start is not None:
                segs.append((start, ts))
                start = None
        a, b = max(segs, key=lambda s: s[1] - s[0])
        sel = [d for ts, d in vib if a + 30 < ts < b - 30]
        vals.append([np.mean([d[k] for d in sel]) for k in ("vibration_x", "vibration_y", "vibration_z")])
        clips.append(int(sel[-1]["clipping_0"] - sel[0]["clipping_0"]))
        names.append("29-min flight\nafter ESC fix")
    vals = np.array(vals)
    fig, ax = plt.subplots(figsize=(9, 3.8))
    x = np.arange(len(names))
    w = 0.26
    for i, (axn, c) in enumerate(zip(["X", "Y", "Z"], [S1, S2, S3])):
        ax.bar(x + (i - 1) * w, vals[:, i], w, color=c, label=f"Vibe{axn}", edgecolor=SURFACE, linewidth=2)
    for xi, cl in zip(x, clips):
        ax.text(xi, vals.max() * 1.06, f"clips: {cl}", ha="center", fontsize=8, color=INK2)
    ax.set_xticks(x, names, fontsize=8)
    ax.set_ylim(0, vals.max() * 1.45)
    ax.set_ylabel("mean vibration (m/s²)")
    ax.set_title("Vibration in flight (ArduPilot guideline: keep below 30 m/s²)")
    ax.legend(loc="upper right", ncol=3)
    ax.grid(axis="x", visible=False)
    save(fig, out, "fig05_vibration.png", note="Primary IMU. Means over each flight, excluding take-off and landing.")


def fig_incident(incident, out):
    lg = incident
    t0, land = flight_window(lg)
    tx = arm_time(lg)
    c, b = lg["CTUN"], lg["BAT"]
    a, z = land - 100, land + 3
    g = (c["t"] > land + 0.5) & (c["t"] < land + 2.5)
    ground = np.median(c["Alt"][g])
    w = (c["t"] > land - 30) & (c["t"] < land) & (c["Alt"] < ground + 0.15)
    touchdown = c["t"][w][0]
    ref = (t0 + 1254, t0 + 1284)  # 20:54-21:24, steady hover before the wobble

    te, rpm = esc_mean_rpm(lg)
    edges = np.arange(a, z, 1.0)
    mid = edges[:-1] + 0.5

    def idx(t, y):
        r = y[(t > ref[0]) & (t < ref[1])].mean()
        return binned(t, y, edges) / r * 100

    fig, axes = plt.subplots(3, 1, figsize=(10, 8), sharex=True, gridspec_kw={"height_ratios": [1.4, 1, 1]})
    ax = axes[0]
    ax.plot(mid - tx, idx(c["t"], c["ThO"]), color=S1, label="throttle the flight controller asked for")
    ax.plot(mid - tx, idx(te, rpm), color=S2, label="motor RPM (ESC telemetry, mean of 4)")
    ax.plot(mid - tx, idx(b["t"], b["Curr"]), color=S3, label="battery current")
    ax.set_ylabel("% of steady hover")
    ax.set_title("Commanded throttle climbs; RPM and current stay flat (1 s averages)", fontsize=10)
    ax.legend(loc="upper left")

    ax = axes[1]
    s = (c["t"] > a) & (c["t"] < z)
    ax.plot(c["t"][s] - tx, c["Alt"][s], color=S1, label="altitude (EKF)")
    ax.plot(c["t"][s] - tx, c["DAlt"][s], color=S2, label="target altitude (AltHold)")
    ax.set_ylabel("m (baro, drifted ~2 m)")
    ax.set_title("Sinks ~2 m while the controller keeps its target", fontsize=10)
    ax.legend(loc="lower left")

    ax = axes[2]
    at, er, ep, _ = att_err(lg, a, z)
    ax.plot(at - tx, er, color=S1, label="roll error")
    ax.plot(at - tx, ep, color=S2, label="pitch error")
    ax.set_ylabel("degrees")
    ax.set_title("Slow wobble starts at ~21:33, battery 13.36 V loaded (3.34 V/cell)", fontsize=10)
    ax.legend(loc="lower left")
    ax.set_ylim(-12, 12)
    time_axis(ax, z - a)
    ax.set_xlabel("flight time (min:sec)")

    tl = [t for t, m in lg["MSG"] if "Thrust Loss" in m and a < t < z]
    for ax in axes:
        for t in tl:
            ax.axvline(t - tx, color=EVENT, linewidth=0.8, linestyle="--")
        ax.axvline(touchdown - tx, color=INK, linewidth=1.2, linestyle=":")
    from matplotlib.lines import Line2D
    h, lab = axes[0].get_legend_handles_labels()
    h += [Line2D([], [], color=EVENT, linestyle="--", linewidth=0.8), Line2D([], [], color=INK, linestyle=":", linewidth=1.2)]
    lab += [f"'Potential Thrust Loss' warning ({len(tl)}×)", "touchdown"]
    axes[0].legend(h, lab, loc="upper left")
    fig.suptitle("17 Nov 2026 endurance flight: the last 100 seconds", fontsize=12, fontweight="bold")
    fig.tight_layout()
    save(fig, out, "fig06_incident_last_100s.png",
         note="Cause: BLHeli_32 'Low RPM Power Protect' capped ESC power once the pack sagged. Fixed by turning it Off.")


def fig_before_after(incident, after_rows, out):
    lg = incident
    t0, land = flight_window(lg)
    c, b, ro = lg["CTUN"], lg["BAT"], lg["RCOU"]
    edges = np.arange(t0 + 30, land - 3, 10.0)
    v_inc = binned(b["t"], b["Volt"], edges)
    thr_inc = binned(c["t"], c["ThO"] * 100, edges)
    pwm = (ro["C9"] + ro["C10"] + ro["C11"] + ro["C12"]) / 4
    pwm_inc = binned(ro["t"], pwm, edges)

    hb = after_rows["HEARTBEAT"]
    segs, start = [], None
    for ts, d in hb:
        armed = bool(d["base_mode"] & 128)
        if armed and start is None:
            start = ts
        if not armed and start is not None:
            segs.append((start, ts))
            start = None
    a, z = max(segs, key=lambda s: s[1] - s[0])
    sys = [(ts, d["voltage_battery"] / 1000) for ts, d in after_rows["SYS_STATUS"] if a + 30 < ts < z - 20]
    hud = [(ts, d["throttle"]) for ts, d in after_rows["VFR_HUD"] if a + 30 < ts < z - 20]
    srv = [(ts, np.mean([d[f"servo{i}_raw"] for i in (9, 10, 11, 12)])) for ts, d in after_rows["SERVO_OUTPUT_RAW"]
           if a + 30 < ts < z - 20]
    e2 = np.arange(a + 30, z - 20, 10.0)
    st, sv = map(np.array, zip(*sys))
    ht, hv = map(np.array, zip(*hud))
    rt, rv = map(np.array, zip(*srv))
    v_aft, thr_aft, pwm_aft = binned(st, sv, e2), binned(ht, hv, e2), binned(rt, rv, e2)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharex=True)
    for ax, (yi, ya, lab) in zip(axes, [(thr_inc, thr_aft, "throttle output (%)"),
                                         (pwm_inc, pwm_aft, "mean motor command (µs)")]):
        ax.plot(v_inc, yi, color=S2, marker="o", markersize=3, linewidth=1.4,
                label="17 Nov, Low RPM Power Protect ON (22 min)")
        ax.plot(v_aft, ya, color=S1, marker="o", markersize=3, linewidth=1.4,
                label="17 Nov, Low RPM Power Protect OFF (29 min)")
        ax.axvline(13.36, color=EVENT, linestyle="--", linewidth=0.8)
        ax.set_ylabel(lab)
        ax.set_xlabel("battery voltage under load (V)  ← flight goes this way")
        ax.invert_xaxis()
    for ax in axes:
        ax.text(13.33, ax.get_ylim()[0] + 0.97 * (ax.get_ylim()[1] - ax.get_ylim()[0]), "wobble started\nhere (13.36 V)",
                fontsize=7, color=INK2, va="top", ha="left")
    h, lab = axes[0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 0.95))
    axes[0].set_title("Throttle needed to hover vs battery voltage", fontsize=10)
    axes[1].set_title("Motor command vs battery voltage", fontsize=10)
    fig.suptitle("Before and after the ESC fix: same pack type, same hover", fontsize=12, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    save(fig, out, "fig07_before_after_esc_fix.png",
         note="10 s averages. After the fix the drone hovered normally down to 12.4 V under load (3.1 V/cell) "
              "and ended on the battery failsafe, not on thrust loss.")


def fig_battery(incident, after_rows, out):
    lg = incident
    t0, land = flight_window(lg)
    b = lg["BAT"]
    s = (b["t"] > t0) & (b["t"] < land)
    hb = after_rows["HEARTBEAT"]
    segs, start = [], None
    for ts, d in hb:
        armed = bool(d["base_mode"] & 128)
        if armed and start is None:
            start = ts
        if not armed and start is not None:
            segs.append((start, ts))
            start = None
    a, z = max(segs, key=lambda q: q[1] - q[0])
    bs = [(ts, d["current_consumed"]) for ts, d in after_rows["BATTERY_STATUS"] if a < ts < z]
    ss = [(ts, d["voltage_battery"] / 1000) for ts, d in after_rows["SYS_STATUS"] if a < ts < z]
    bt, bm = map(np.array, zip(*bs))
    st, sv = map(np.array, zip(*ss))
    mah_aft = np.interp(st, bt, bm)
    rest_after = [d["voltage_battery"] / 1000 for ts, d in after_rows["SYS_STATUS"] if ts > z + 5]

    fig, ax = plt.subplots(figsize=(9, 4.4))
    ax.plot(b["CurrTot"][s], b["Volt"][s], color=S2, label="22-min flight (ESC power capped at the end)")
    ax.plot(mah_aft, sv, color=S1, label="29-min flight after the ESC fix")
    for v, lab in [(13.2, "13.2 V = 3.30 V/cell (recommended BATT_LOW_VOLT)"), (12.82, "12.82 V (BATT_LOW_VOLT used for the 29-min test)")]:
        ax.axhline(v, color=EVENT, linestyle="--", linewidth=0.8)
        ax.text(200, v + 0.04, lab, fontsize=7, color=INK2)
    ax.scatter([7339], [13.95], s=40, color=S2, edgecolor=SURFACE, linewidth=2, zorder=5)
    ax.annotate("rest 13.95 V (3.49 V/cell)\n~5 min after landing", (7339, 13.95), xytext=(6200, 14.6),
                fontsize=7, color=INK2, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    if rest_after:
        ax.scatter([mah_aft[-1]], [rest_after[-1]], s=40, color=S1, edgecolor=SURFACE, linewidth=2, zorder=5)
        ax.annotate(f"rest {rest_after[-1]:.2f} V ({rest_after[-1] / 4:.2f} V/cell)\n~5 min after landing",
                    (mah_aft[-1], rest_after[-1]), xytext=(8000, 13.55), fontsize=7, color=INK2,
                    arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    ax.set_xlabel("charge used (mAh, from the DroneCAN battery monitor)")
    ax.set_ylabel("pack voltage under load (V)")
    ax.set_title("GenX Pro+ 4S 13.5 Ah: voltage vs charge used in hover (~285 W)")
    ax.legend(loc="upper right")
    save(fig, out, "fig08_battery_discharge.png",
         note="The pack was nearly empty (≈3.2 V/cell at rest) after ~9.75 Ah, not 13.5 Ah. "
              "Either the current sensor reads low or the usable capacity is ~10-11 Ah: check with the charger.")


def fig_gps(incident, out):
    lg = incident
    g, gp, att = lg["GPYW"], lg["GPS"], lg["ATT"]
    t0, land = flight_window(lg)
    tx = arm_time(lg)
    cfg = lg["PARM"]["GPS1_MB_OFS_Y"] * 1000
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    ax = axes[0]
    ok = (g["OK"] == 1) & (g["t"] > t0) & (g["t"] < land)
    ax.hist(g["RDist"][ok] * 1000, bins=np.arange(420, 445, 0.5), color=S1, edgecolor=SURFACE, linewidth=0.8)
    ax.axvline(cfg, color=S2, linewidth=2, label=f"configured GPS1_MB_OFS_Y = {cfg:.1f} mm")
    med = np.median(g["RDist"][ok] * 1000)
    ax.axvline(med, color=INK2, linewidth=1, linestyle="--", label=f"measured by the receiver, median {med:.1f} mm")
    ax.set_xlabel("antenna-to-antenna distance (mm)")
    ax.set_ylabel("samples")
    ax.set_title("Antenna baseline: configured vs RTK-measured", fontsize=10)
    ax.legend(loc="upper left")
    ax = axes[1]
    s = (gp["I"] == 0) & (gp["t"] > t0) & (gp["t"] < land - 10) & (gp["Status"] >= 3)
    yaw_ekf = np.interp(gp["t"][s], att["t"], np.unwrap(np.radians(att["Yaw"])))
    d = (gp["Yaw"][s] - np.degrees(yaw_ekf) + 180) % 360 - 180
    ax.plot(gp["t"][s] - tx, d, color=S1, linewidth=1)
    ax.axhline(0, color=INK2, linewidth=0.8)
    ax.set_ylim(-5, 5)
    time_axis(ax, land - tx)
    ax.set_xlabel("flight time (min:sec)")
    ax.set_ylabel("GPS heading − EKF heading (°)")
    ax.set_title(f"Dual-antenna heading agrees with the EKF (median {np.median(d):+.2f}°)", fontsize=10)
    fig.suptitle("CUAV C-RTK 2HP dual-antenna heading, 17 Nov endurance flight", fontsize=12, fontweight="bold")
    fig.tight_layout()
    save(fig, out, "fig09_gps_dual_antenna.png")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--first", help="15 Nov flight (default gains throughout)")
    ap.add_argument("--defaults", help="16 Nov flight (default gains, then QuikTune from 68.5 s)")
    ap.add_argument("--autotune", help="17 Nov autotune flight")
    ap.add_argument("--incident", help="17 Nov 22-min endurance flight (thrust loss)")
    ap.add_argument("--after", help="tlog with the flights after the ESC fix")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "figures"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    types = ["ATT", "CTUN", "ESC", "FTNS", "VIBE", "BAT", "RCOU", "GPYW", "GPS"]
    L = {k: (read_bin(getattr(a, k), types) if getattr(a, k) else None)
         for k in ("first", "defaults", "autotune", "incident")}
    after = read_tlog(a.after) if a.after else None

    def need(*ks):
        miss = [k for k in ks if (L.get(k) is None and k != "after") or (k == "after" and after is None)]
        if miss:
            print("skip: needs", ", ".join(miss))
        return not miss

    if need("first", "autotune", "incident"):
        fig_gain_history(L["first"], L["autotune"], L["incident"], a.out)
    if need("first", "autotune", "incident"):
        rms = fig_attitude_error(L["first"], L["autotune"], L["incident"], a.out)
        print("attitude RMS (roll, pitch, yaw) per stage:\n", np.round(rms, 3))
        fig_yaw_hold(L["first"], L["incident"], a.out)
    if need("first", "incident"):
        fig_notch(L["first"], L["incident"], a.out)
    fig_vibration([("15 Nov first flight", L["first"]), ("16 Nov defaults", L["defaults"]),
                   ("17 Nov autotune", L["autotune"]), ("17 Nov 22-min flight\n(before ESC fix)", L["incident"])],
                  after, a.out)
    if need("incident"):
        fig_incident(L["incident"], a.out)
        fig_gps(L["incident"], a.out)
    if need("incident", "after"):
        fig_before_after(L["incident"], after, a.out)
        fig_battery(L["incident"], after, a.out)


if __name__ == "__main__":
    main()
