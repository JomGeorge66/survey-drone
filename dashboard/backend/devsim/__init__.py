"""devsim: a small stand-in vehicle for developing the dashboard without ArduPilot SITL.

It speaks enough MAVLink to exercise the dashboard end to end: heartbeats with Copter modes, position,
battery, GPS, home, the mission upload/download protocol, MISSION_CURRENT / MISSION_ITEM_REACHED,
distance-based camera triggers and a fake capture-service status page. Its AUTO logic copies the
ArduCopter behaviour that matters for sorties, including resuming a stopped mission at the old item
after a new upload (only a reboot clears it).

It is NOT a flight model and proves nothing about the real autopilot: every dashboard change is still
proven in SITL (docs/reference.md R10) before hardware. The dashboard package never imports it.
"""
