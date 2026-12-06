<a id="readme-top"></a>

<div align="center">

# ms-survey-drone

**Draw a paddy field in a browser. Get back one folder of geotagged photos, one battery-sized sortie at a time.**

A survey drone for paddy fields · TiHAN / NIT Andhra Pradesh

[![ArduCopter 4.6.x](https://img.shields.io/badge/ArduCopter-4.6.x-1f6feb?style=flat-square)](docs/drone-params.md)
[![Pixhawk V6X](https://img.shields.io/badge/Pixhawk-V6X-24292f?style=flat-square)](#-the-drone)
[![Jetson Orin Nano](https://img.shields.io/badge/Jetson_Orin_Nano-JetPack_6.2.3-76B900?style=flat-square&logo=nvidia&logoColor=white)](docs/jetson-setup.md)
[![ZED X](https://img.shields.io/badge/camera-ZED_X_2.2_mm-24292f?style=flat-square)](capture/README.md)
[![MAVLink](https://img.shields.io/badge/protocol-MAVLink-0a7bbb?style=flat-square)](#-how-it-fits-together)
[![Tailscale](https://img.shields.io/badge/remote-Tailscale_over_4G-242424?style=flat-square&logo=tailscale&logoColor=white)](docs/jetson-setup.md)

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](dashboard/README.md)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)](dashboard/README.md)
[![React 19](https://img.shields.io/badge/React-19-087ea4?style=flat-square&logo=react&logoColor=white)](dashboard/README.md)
[![TypeScript 5.9](https://img.shields.io/badge/TypeScript-5.9-3178C6?style=flat-square&logo=typescript&logoColor=white)](dashboard/README.md)
[![Vite 7](https://img.shields.io/badge/Vite-7-646CFF?style=flat-square&logo=vite&logoColor=white)](dashboard/README.md)
[![Leaflet](https://img.shields.io/badge/Leaflet-1.9-199900?style=flat-square&logo=leaflet&logoColor=white)](dashboard/README.md)

[![Flown on campus](https://img.shields.io/badge/status-flown_on_campus-2ea44f?style=flat-square)](#-where-it-stands-19-nov-2026)
[![Paddy field survey next](https://img.shields.io/badge/paddy_field_survey-next-orange?style=flat-square)](docs/timeline.md#whats-left)
[![Tests](https://img.shields.io/badge/tests-unittest_%C2%B7_vitest_%C2%B7_SITL-informational?style=flat-square)](ground-rules.md#tests)

[Where it stands](#-where-it-stands-19-nov-2026) ·
[How a survey runs](#-how-a-survey-runs) ·
[The drone](#-the-drone) ·
[How it fits together](#-how-it-fits-together) ·
[Docs](#-docs) ·
[Try it on a laptop](#-try-it-on-a-laptop) ·
[License](#-license)

<img src="docs/images/dashboard-devsim.webp" alt="The survey dashboard: a paddy field split into nine colour-coded sorties on satellite imagery, sorties 1 and 2 photographed (white), the drone half-way along a pass of sortie 3, with live altitude, speed and photo counts in the side panel" width="100%">

<sub>The dashboard flying sortie 3 of 9 against <b>devsim</b>, the stand-in vehicle (8-minute test pack). Not a real flight.
Passes turn white as they are photographed.</sub>

</div>

You draw the field in a web dashboard. It plans a photo grid, splits it into sorties that each fit one
battery, and uploads each sortie to the Pixhawk as an AUTO mission. A Jetson on the drone saves a
geotagged TIFF for every camera trigger, and all the photos of one survey end up in one session folder,
ready for photogrammetry.

> [!IMPORTANT]
> **Our software never arms or flies the drone.** The dashboard only uploads AUTO missions; the pilot
> arms in Loiter and flips to AUTO on the RC, and Mission Planner on the telemetry radio stays connected
> as the backup ground station. Details in [`ground-rules.md`](ground-rules.md#safety-not-negotiable).

> [!NOTE]
> New here? Read [`ground-rules.md`](ground-rules.md) first, then [`docs/timeline.md`](docs/timeline.md).

## 📍 Where it stands (19 Nov 2026)

| ⏱️ **34 min** | 🔋 **24 min** | 📸 **278 photos** | 🎯 **≤ 30 cm** | ⚖️ **4.8 kg** |
|:---:|:---:|:---:|:---:|:---:|
| hover on a full pack, with payload | per sortie at a 30&nbsp;% reserve | first multi-sortie survey, = the autopilot's CAM count | EXIF GPS vs the autopilot's trigger position | all-up weight |

**Works on the real drone**
- [x] Multi-sortie surveys from the dashboard: battery-sized sorties, every upload read back and checked,
  battery swaps, resume after an interrupted sortie, one session folder per survey. First flown 13 Nov;
  four more tests on 14–15 Nov over a large open area on campus, flown as if it were a paddy field.
- [x] Photos: one geotagged TIFF per trigger (count = the autopilot's CAM count), EXIF GPS within 30 cm of
  the autopilot's trigger position, exposure locked per flight, a skid mask beside every photo.
- [x] Endurance: a full pack hovers about 34 min with the payload, so a sortie gets 24 min at a 30 % reserve.
- [x] Safety nets: Mission Planner alerts if the Jetson goes quiet; after a swap the Pixhawk is told the real
  charge of a partly used pack; a printed crew card is in use.
- [x] Access: the Jetson is on Tailscale over its own 4G link, so the dashboard and SSH work from anywhere,
  and it runs a Wi-Fi hotspot for the field.

**Not done yet** (details and order in [`docs/timeline.md`](docs/timeline.md#whats-left))
- [ ] A survey of a real paddy field.
- [ ] An orthomosaic from any survey.
- [ ] Flight time learned from real sorties, and the Li-ion charge curve refitted from them.
- [ ] Camera turned 90° on its mount: software done and tested in SITL; the mount is still being made.

<details>
<summary><b>🗓️ Timeline, November 2026</b> (the full story is in <a href="docs/timeline.md"><code>docs/timeline.md</code></a>)</summary>

```mermaid
gantt
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    tickInterval 2day
    todayMarker off
    section Software
    Design decisions                :milestone, 2026-11-04, 0d
    SITL and capture service        :done, 2026-11-07, 1d
    Dashboard built                 :done, 2026-11-08, 1d
    SITL field drill passed         :milestone, 2026-11-09, 0d
    No silent photo-less flights    :done, 2026-11-10, 1d
    Camera turned 90°, SITL only    :active, 2026-11-16, 1d
    section Jetson
    JetPack 7 fails                 :crit, 2026-11-08, 1d
    Reflashed to JetPack 6          :done, 2026-11-09, 1d
    Services and UART fix           :done, 2026-11-11, 2d
    section Drone
    Parameters reviewed             :done, 2026-11-11, 1d
    Endurance hover                 :done, 2026-11-12, 1d
    First multi-sortie survey       :milestone, 2026-11-13, 0d
    Four campus tests               :done, 2026-11-14, 2d
    section 10-inch
    First flights and QuikTune      :done, 2026-11-15, 2d
    AutoTune, thrust loss, 29-min hover :done, 2026-11-17, 1d
```

</details>

## 🌾 How a survey runs

```mermaid
flowchart LR
    subgraph once["Once per field: dashboard"]
        direction TB
        A["✏️ Draw the field<br/>or import KML / .poly"] --> B["📐 Plan the photo grid<br/>12.2 m lanes, 10 m trigger at 30 m"]
        B --> C["✂️ Split into sorties<br/>that each fit one pack"]
    end
    subgraph sortie["Every sortie"]
        direction TB
        D["⬆️ Upload sortie N<br/>read back and verified"] --> E(["🎮 Pilot arms in Loiter,<br/>switches to AUTO"])
        E --> F["📸 Passes flown<br/>one geotagged TIFF per trigger"]
        F --> G["🛬 RTL and land, swap the pack<br/>a cut-short sortie is resumed"]
        G -.-> D
    end
    subgraph result["Result"]
        H["📁 One session folder<br/>ready for photogrammetry"]
    end
    once --> sortie -- "field complete" --> result
```

The rounded step is the pilot's, on the RC: the dashboard never arms the drone or changes its mode.
A sortie that was cut short is resumed two trigger distances before where its photos stopped. The field
procedure is in [`docs/crew-card.md`](docs/crew-card.md).

## 🚁 The drone

| | Part | What |
|:---:|---|---|
| 🛸 | Airframe | 15-inch quad, all-up weight 4.8 kg with the pack and payload |
| 🧠 | Flight controller | CUAV Pixhawk V6X, **ArduCopter 4.6.x**; GPS and battery monitor on DroneCAN |
| ⚡ | ESCs | PWM |
| 🔋 | Battery | GenX Pro+ 6S1P 16 Ah solid-state Li-ion, three identical packs (25.2 V full) |
| 🖥️ | Companion computer | Jetson Orin Nano Developer Kit Super, JetPack 6.2.3 / L4T 36.5.2, 1 TB NVMe, 4G module, powered from the PM03D 12 V output |
| 📷 | Camera | Stereolabs ZED X, 2.2 mm lens, through a ZED Link Duo (GMSL), 1920 × 1200 at 15 fps, pointing straight down |
| 📡 | Links | TELEM2 → Jetson `/dev/ttyTHS1` at 921600 · TELEM3 → telemetry radio → Mission Planner · TELEM1 → ELRS receiver |
| 🎛️ | Switches | RC10 arm/disarm · RC11 flight mode (Loiter, Auto, RTL…) · RC12 panel shot |

### 🔋 Endurance

One pack hovered with the full payload until the low-battery failsafe sent it home at 27:49. The current
sensor agreed with the charger within 1.6 %. That puts a full pack at about 34 min, so the dashboard
plans 24 min per sortie at a 30 % reserve ([`docs/battery.md`](docs/battery.md)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/endurance-12-nov-dark.png">
  <img src="docs/figures/endurance-12-nov.png" alt="Endurance hover on 12 Nov 2026: pack voltage under load falls from 23.5 V at 1 min to about 19.9 V at 27:49, and charge used rises steadily to 12,800 mAh, where the low-battery failsafe triggered RTL. The 24-minute sortie limit sits well before it." width="100%">
</picture>

<sub>Regenerate with <code>python docs/tools/make_figures.py</code>.</sub>

## 🔌 How it fits together

```mermaid
flowchart TB
    subgraph ground["Ground"]
        RC["🎮 RC transmitter<br/>arm · modes · panel shot"]
        MP["🖥️ Mission Planner<br/>backup ground station"]
        WEB["🌐 Browser<br/>on the field laptop"]
    end
    subgraph drone["Drone"]
        FC["Pixhawk V6X<br/>ArduCopter 4.6.x"]
        subgraph jetson["Jetson Orin Nano"]
            MR["mavlink-router"]
            CAP["surveycam<br/>capture service · field page :8080"]
            DASH["surveydash<br/>dashboard · UI :8000"]
        end
        ZED["📷 ZED X<br/>via ZED Link Duo, GMSL"]
    end
    RC -->|"ELRS → TELEM1"| FC
    MP <-->|"telemetry radio → TELEM3"| FC
    FC <-->|"TELEM2 ↔ /dev/ttyTHS1<br/>921600 baud"| MR
    MR <-->|"UDP 14560"| CAP
    MR <-->|"UDP 14561<br/>AUTO missions only"| DASH
    ZED --> CAP
    WEB <-->|"Tailscale over 4G<br/>or the Wi-Fi hotspot"| DASH
```

## 📁 Repository map

| Path | What |
|---|---|
| [`ground-rules.md`](ground-rules.md) | rules for everyone working on this repo (people and AI agents) |
| [`capture/`](capture/) | surveycam, the Jetson capture service |
| [`dashboard/`](dashboard/) | surveydash: planner, sortie splitter, mission upload, field UI |
| [`deploy/jetson/`](deploy/jetson/) | mavlink-router config, systemd units, the Jetson's dashboard config, UART fix |
| [`ardupilot/params/`](ardupilot/params/) | SITL parameter files; `snapshots/` holds exports from the real drone |
| [`ardupilot/scripts/`](ardupilot/scripts/) | `jetson_watch.lua` for the Pixhawk's SD card (its SITL test is in `ardupilot/tests/`) |
| [`cad/`](cad/) | files to 3D-print: the crew card plate |
| [`docs/`](docs/) | how-tos, reference, history and lessons (below) |
| [`drone-10inch/`](drone-10inch/) | a second, separate 10-inch airframe: build, tuning, an incident, endurance |

## 📚 Docs

**Start here, by role.** Everyone: skim [`docs/findings.md`](docs/findings.md); most rules here came from something in it.

| You work on | Read first | Then |
|---|---|---|
| 🛫 Flying (crew) | [`docs/crew-card.md`](docs/crew-card.md) | [`docs/field-test-multisortie.md`](docs/field-test-multisortie.md) |
| 🗺️ Dashboard or planning code | [`dashboard/README.md`](dashboard/README.md) | [`docs/reference.md`](docs/reference.md) R12 |
| 📷 Capture or the Jetson | [`capture/README.md`](capture/README.md) | [`docs/jetson-setup.md`](docs/jetson-setup.md) |
| 🔋 Parameters or battery | [`docs/drone-params.md`](docs/drone-params.md) | [`docs/battery.md`](docs/battery.md) |

**Everything else**

| File | Read it when |
|---|---|
| [`ground-rules.md`](ground-rules.md) | before your first change |
| [`docs/timeline.md`](docs/timeline.md) | you want to know what was built when, and what's left |
| [`docs/crew-card.md`](docs/crew-card.md) | before flying (printed and kept with the drone; also a 3D-printed plate in `cad/crew-card-plate/`) |
| [`docs/field-test-multisortie.md`](docs/field-test-multisortie.md) | running a multi-sortie test; results of 13 Nov and 14–15 Nov |
| [`docs/bench-test.md`](docs/bench-test.md) | after any change to wiring, the Jetson or parameters |
| [`docs/drone-params.md`](docs/drone-params.md) | before touching the Pixhawk's parameters |
| [`docs/battery.md`](docs/battery.md) | battery numbers, failsafes, sortie sizing, logging flights |
| [`docs/arducopter-tuning-guide.md`](docs/arducopter-tuning-guide.md) | tuning any ArduCopter drone from first hover to AutoTune, with the 10-inch as the example |
| [`docs/jetson-setup.md`](docs/jetson-setup.md) | working on the Jetson: versions, services, access, the UART fix |
| [`docs/jetson-reflash.md`](docs/jetson-reflash.md) | only to reflash the Jetson (JetPack 7 → 6 from a VMware VM) |
| [`docs/reference.md`](docs/reference.md) | running SITL: cards R1–R13, commands and settings |
| [`docs/findings.md`](docs/findings.md) | you wonder why something is the way it is: the lessons log |
| [`docs/flight-log.csv`](docs/flight-log.csv) | one row per flight; the dashboard reads it for flight time |
| [`capture/README.md`](capture/README.md) | working on the capture service: wiring, install, output layout |
| [`dashboard/README.md`](dashboard/README.md) | working on the dashboard: running it, safety model, architecture, API, UI |
| [`drone-10inch/README.md`](drone-10inch/README.md) | working on the 10-inch airframe |

## 🧩 Also in this repo

| 🖨️ Crew card plate | 🚁 The 10-inch airframe |
|:---:|:---:|
| <a href="cad/crew-card-plate/"><img src="cad/crew-card-plate/preview.png" alt="The 3D-printed crew card plate: flight-mode switch positions and the every-sortie checklist in white, black, orange and green" height="300"></a> | <a href="drone-10inch/"><img src="drone-10inch/images/frame-cad-render.png" alt="CAD render of the 10-inch quad with its 3D-printed GPS antenna arms highlighted in blue" height="300"></a> |
| The field checklist as a four-colour 3D print that lives with the drone ([`cad/crew-card-plate/`](cad/crew-card-plate/)) | A separate airframe: build, tuning, a thrust loss traced to an ESC setting, then a 29-min hover ([`drone-10inch/`](drone-10inch/)) |

## 💻 Try it on a laptop

The dashboard runs against devsim, a small fake drone, with no hardware or SITL
([`dashboard/README.md`](dashboard/README.md), "Running it"):

```bash
cd dashboard/frontend && npm install && npm run build   # once: the backend serves the built UI
cd ../backend
python3 -m venv .venv && . .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m devsim --auto-pilot                           # leave it running
python -m surveydash -c config.devsim.yaml              # second terminal, same folder and venv
```

Then open http://localhost:8000, draw a field, plan it and upload sorties; devsim flies each one.

> [!TIP]
> The real proof before hardware is ArduPilot SITL: [`docs/reference.md`](docs/reference.md) R12 runs the whole field drill.

## 📄 License

[MIT](LICENSE) © 2026 Jom George

<p align="right"><a href="#readme-top">↑ back to top</a></p>
