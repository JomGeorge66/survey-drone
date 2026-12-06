"""surveydash: survey planner, sortie splitter and AUTO-mission uploader for the paddy survey drone.

The dashboard only ever plans, uploads AUTO missions while the vehicle is disarmed, reads them back,
and watches telemetry. It never arms, takes off, changes modes or flies in GUIDED: the pilot arms in
Loiter and switches to AUTO on the RC. See `safety.py` for how that is enforced.
"""
__version__ = "0.1.0"
