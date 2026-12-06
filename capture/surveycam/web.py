"""Tiny field page + JSON API (stdlib only). Open http://<jetson>:8080 on a phone.

GET  /                 status page (auto-refresh), preview, notes form
GET  /camera/status    JSON (matches the Dashboard v0 camera API)
POST /session/survey   JSON {"id", "name", "boundary": [[lat, lon], ...]} or null: the dashboard's active
                       survey, which names the session folder
GET  /preview.jpg      latest frame, downscaled
POST /session/notes    form or JSON with the NOTE_FIELDS keys
"""
from __future__ import annotations

import html
import json
import logging
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .report import NOTE_FIELDS

log = logging.getLogger("web")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Survey camera</title><style>
body{font-family:system-ui,sans-serif;margin:12px;max-width:720px}td{padding:2px 8px}
.ok{color:#1a7f37}.bad{color:#c62828;font-weight:600}img{width:100%;border-radius:6px}
input,textarea{width:100%;box-sizing:border-box;padding:6px;margin:2px 0 8px}button{padding:8px 16px}
</style></head><body><h3>Survey camera</h3><table id="s"></table>
<img id="p" src="/preview.jpg" alt="preview"><h4>Field notes for this session</h4>
<form method="post" action="/session/notes">%FORM%<button>Save notes</button></form>
<script>
const ex=s=>s&&s.exposure_time_us!=null&&s.analog_gain!=null?(s.exposure_time_us/1000).toFixed(2)+' ms, '+(s.analog_gain/1000).toFixed(1)+' dB':'-';
async function r(){try{const j=await (await fetch('/camera/status')).json();
const rows=[['Camera',j.camera_ok?'<span class=ok>OK</span>':'<span class=bad>'+j.camera_error+'</span>'],
['Exposure',(j.exposure_locked?'locked ':'auto ')+ex(j.exposure_locked?j.camera_settings:j.camera_live)+(j.light_low?' <span class=bad>TOO DARK</span>':'')],
['Autopilot',j.autopilot?'<span class=ok>connected</span>':'<span class=bad>no heartbeat</span>'],
['Mode / armed',j.mode+' / '+(j.armed?'<b>ARMED</b>':'disarmed')],
['GPS',j.gps_fix+'D fix, '+j.sats+' sats, hdop '+j.hdop],
['Battery',j.batt_v+' V ('+j.batt_rest_pct+'% rest est.)'],
['Session',j.session],['Flight',j.flight||'-'],['Images this flight',j.flight_images],
['Next panel shot',j.next_panel_tag],['Disk free',j.free_gb+' GB'],['CPU temp',j.cpu_temp_c+' C'],
['Writer errors',j.writer_errors? '<span class=bad>'+j.writer_errors+' '+j.writer_last_error+'</span>':'0']];
document.getElementById('s').innerHTML=rows.map(x=>'<tr><td>'+x[0]+'</td><td>'+x[1]+'</td></tr>').join('');}catch(e){}}
r();setInterval(r,2000);setInterval(()=>{document.getElementById('p').src='/preview.jpg?'+Date.now()},4000);
</script></body></html>"""


def serve(service, port: int):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/camera/status":
                self._send(200, json.dumps(service.status()).encode())
            elif path == "/preview.jpg":
                jpg = service.preview_jpeg()
                self._send(200 if jpg else 503, jpg or b"", "image/jpeg")
            elif path == "/":
                notes = service.notes()
                form = "".join(
                    f"<label>{html.escape(lbl)}</label>"
                    + (f"<textarea name='{k}' rows=3>{html.escape(notes.get(k, ''))}</textarea>" if k == "notes"
                       else f"<input name='{k}' value='{html.escape(notes.get(k, ''))}'>")
                    for k, lbl in NOTE_FIELDS)
                self._send(200, PAGE.replace("%FORM%", form).encode(), "text/html; charset=utf-8")
            else:
                self._send(404, b"{}")

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n).decode("utf-8", "replace")
            if self.path.startswith("/session/notes"):
                if self.headers.get("Content-Type", "").startswith("application/json"):
                    data = json.loads(raw or "{}")
                else:
                    data = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
                service.set_notes({k: str(data.get(k, "")) for k, _ in NOTE_FIELDS if k in data})
                self.send_response(303)
                self.send_header("Location", "/")
                self.end_headers()
            elif self.path.startswith("/session/survey"):
                try:
                    service.set_survey(json.loads(raw or "null"))
                except (ValueError, TypeError, KeyError) as e:
                    self._send(400, json.dumps({"error": str(e)}).encode())
                    return
                st = service.status()
                self._send(200, json.dumps({"session": st["session"], "survey_id": st["survey_id"]}).encode())
            else:
                self._send(404, b"{}")

    httpd = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()
    log.info("field page on http://0.0.0.0:%d", port)
    return httpd
