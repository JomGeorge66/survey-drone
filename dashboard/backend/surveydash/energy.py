"""Battery and endurance: how much flying the pack on the drone has in it.

Charge comes from the pack's *resting* voltage (disarmed, under 1.5 A), never from ArduPilot's
battery %, which reads 100 % after every boot because it only counts mAh since power-on
(docs/findings.md, 4 Nov).

Endurance comes from `docs/flight-log.csv` once Phase 3 has filled it (at least 3 usable rows);
until then a placeholder `energy.full_pack_minutes` from the config is used and the UI says so.
Flight log columns: date,field,sortie,pack,rest_v_before,rest_v_after,mah,flight_min,mission_min,wind,notes
"""
from __future__ import annotations

import csv
import logging
import statistics
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("energy")

# Resting cell voltage -> state of charge, highest voltage first.
# Must stay identical to capture/surveycam/geo.py REST_CURVES (tests/test_energy.py checks it), so the
# capture service's "rest ~xx%" message and the dashboard agree. Refit both from Phase 3 flight logs.
REST_CURVES = {
    "liion": [(4.20, 100), (4.08, 90), (3.98, 80), (3.88, 70), (3.79, 60), (3.71, 50),
              (3.64, 40), (3.57, 30), (3.48, 20), (3.35, 10), (3.22, 5), (2.80, 0)],
    "lipo": [(4.20, 100), (4.15, 95), (4.11, 90), (4.08, 85), (4.02, 80), (3.98, 75), (3.95, 70),
             (3.91, 65), (3.87, 60), (3.85, 55), (3.84, 50), (3.82, 45), (3.80, 40), (3.79, 35),
             (3.77, 30), (3.75, 25), (3.73, 20), (3.71, 15), (3.69, 10), (3.61, 5), (3.27, 0)],
}

MIN_LOG_ROWS = 3


def rest_pct(pack_v: float, cells: int, chemistry: str = "liion") -> int:
    """Resting pack voltage -> approximate % charge; -1 if cells or voltage is unknown."""
    try:
        curve = REST_CURVES[chemistry]
    except KeyError:
        raise ValueError(f"unknown battery chemistry {chemistry!r}; use one of {sorted(REST_CURVES)}") from None
    if cells <= 0 or pack_v <= 0:
        return -1
    v = pack_v / cells
    if v >= curve[0][0]:
        return 100
    for (v1, p1), (v2, p2) in zip(curve, curve[1:]):
        if v2 <= v <= v1:
            return int(round(p2 + (p1 - p2) * (v - v2) / (v1 - v2)))
    return 0


@dataclass(frozen=True)
class EnergyModel:
    full_pack_min: float     # flight minutes from 100 % to 0 % resting charge
    source: str              # "flight-log" | "placeholder"
    rows: int                # flight-log rows used
    note: str

    def usable_s(self, start_pct: float, reserve_pct: float) -> float:
        """Seconds of flying from `start_pct` down to the reserve."""
        return max(0.0, self.full_pack_min * 60.0 * (start_pct - reserve_pct) / 100.0)


def load_energy_model(energy_cfg: dict, cells: int, chemistry: str, base_dir: Path) -> EnergyModel:
    placeholder = float(energy_cfg["full_pack_minutes"])
    path_cfg = energy_cfg.get("flight_log")
    if not path_cfg:
        return EnergyModel(placeholder, "placeholder", 0, "No flight log configured.")
    path = Path(path_cfg)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    if not path.exists():
        return EnergyModel(placeholder, "placeholder", 0, f"{path.name} not found; using the config value.")
    try:
        rows = _read_log(path)
    except (OSError, csv.Error) as e:
        log.warning("cannot read %s: %s", path, e)
        return EnergyModel(placeholder, "placeholder", 0, f"Could not read {path.name}: {e}")
    per_pct = []
    for r in rows:
        try:
            before, after, minutes = float(r["rest_v_before"]), float(r["rest_v_after"]), float(r["flight_min"])
        except (KeyError, TypeError, ValueError):
            continue
        used = rest_pct(before, cells, chemistry) - rest_pct(after, cells, chemistry)
        if used >= 5 and minutes > 0:
            per_pct.append(minutes / used)
    if len(per_pct) < MIN_LOG_ROWS:
        return EnergyModel(placeholder, "placeholder", len(per_pct),
                           f"{len(per_pct)} usable rows in {path.name}; need {MIN_LOG_ROWS}.")
    full = round(statistics.median(per_pct) * 100.0, 1)
    return EnergyModel(full, "flight-log", len(per_pct), f"Median of {len(per_pct)} flights in {path.name}.")


def _read_log(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        out = []
        for row in reader:
            out.append({(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items()})
        return out
