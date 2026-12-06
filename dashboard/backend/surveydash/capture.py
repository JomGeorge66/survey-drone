"""Polls the capture service's status API (capture/surveycam/web.py: GET /camera/status) and tells
it which survey is active (POST /session/survey).

Status is used for image counts per sortie, panel-shot reminders and camera/disk warnings. The
active survey names the capture service's session folder, so each survey's photos land in their
own folder even when two fields are flown the same day from the same spot. The dashboard works
without the capture service; it just has less to tell the pilot.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Optional

log = logging.getLogger("capture")

FIELDS = ("camera_ok", "camera_error", "camera_settings", "recording", "flight", "flight_images",
          "next_panel_tag", "free_gb", "writer_errors", "writer_last_error", "batt_rest_pct", "session",
          "triggers_total", "flight_pre_panel", "fc_camera", "survey_id", "survey_set", "light_low",
          "camera_mount")


class CaptureClient:
    def __init__(self, url: str, period_s: float = 2.0, timeout_s: float = 1.5):
        self.url = url.rstrip("/") + "/camera/status" if url else ""
        self.survey_url = url.rstrip("/") + "/session/survey" if url else ""
        self._survey: Optional[dict] = None       # what the capture service should be told
        self._survey_sent: Optional[dict] = None  # what it last accepted
        self._survey_unsupported = False
        self._survey_tried: Optional[dict] = None
        self.period_s, self.timeout_s = period_s, timeout_s
        self.lock = threading.Lock()
        self._status: dict = {"reachable": False, "error": "not polled yet"}
        self._stop = threading.Event()
        self._logged_down = False

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def start(self) -> None:
        if self.enabled:
            threading.Thread(target=self._run, name="capture", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def set_survey(self, survey: Optional[dict]) -> None:
        """{"id", "name", "boundary"} of the active survey; sent on the next poll and again whenever
        the capture service reports a different one (e.g. after its state was wiped)."""
        with self.lock:
            self._survey = survey

    def status(self) -> Optional[dict]:
        if not self.enabled:
            return None
        with self.lock:
            return dict(self._status)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(self.period_s)

    def poll_once(self) -> None:
        try:
            with urllib.request.urlopen(self.url, timeout=self.timeout_s) as r:
                data = json.loads(r.read().decode())
            st = {k: data.get(k) for k in FIELDS}
            st.update(reachable=True, error=None, t=time.time())
            if self._logged_down:
                log.info("capture service reachable again")
            self._logged_down = False
        except (urllib.error.URLError, OSError, ValueError) as e:
            st = {"reachable": False, "error": str(getattr(e, "reason", e)), "t": time.time()}
            if not self._logged_down:
                log.warning("capture service %s not reachable: %s", self.url, st["error"])
                self._logged_down = True
        with self.lock:
            self._status = st
            want = self._survey
        if (st.get("reachable") and want and (want != self._survey_sent or st.get("survey_set") != want["id"])
                and not (self._survey_unsupported and want == self._survey_tried)):
            self._send_survey(want)

    def _send_survey(self, survey: dict) -> None:
        self._survey_tried = survey
        req = urllib.request.Request(self.survey_url, data=json.dumps(survey).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                reply = json.loads(r.read().decode() or "{}")
            self._survey_sent = survey
            self._survey_unsupported = False
            log.info("capture service: survey %r (%s) -> session %s", survey["name"], survey["id"], reply.get("session"))
        except urllib.error.HTTPError as e:
            if e.code == 404 and not self._survey_unsupported:
                log.warning("capture service has no /session/survey (old version): photos are filed by GPS only")
                self._survey_unsupported = True
            elif e.code != 404:
                log.warning("capture service refused the survey: %s", e)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("could not send the survey to the capture service: %s", getattr(e, "reason", e))
