# Crew card plate

The crew card as a 3D-printed plate to keep with the drone: 180 × 250 mm, 3 mm thick, four colours.
It is a condensed field version of [`docs/crew-card.md`](../../docs/crew-card.md). The files are dated
16 Nov 2026.

![The plate's face, rendered from the STLs](preview.png)

| File | What |
|---|---|
| `crew-card-plate.3mf` | the whole plate: four parts, each with its colour and filament slot (1–4). Open this one in Bambu Studio, OrcaSlicer or PrusaSlicer |
| `1-white-plate.stl` · `2-black.stl` · `3-orange.stl` · `4-dark-green.stl` | the same four parts as separate STLs, for a slicer that can't read the 3MF. Load them together as one object and give each part its colour |
| `preview.png` | the face as printed, rendered from the STLs |

## Printing

- It prints **face down**: the card's face is at z = 0 in the files, so the smooth bed side becomes the
  face. On the bed the text is mirrored; it reads correctly once the plate is turned over.
- Four filaments: white, black, orange and dark green (slots 1–4 in that order). The first layers have
  all four colours, so it needs a multi-colour printer.
- The bed must fit 180 × 250 mm.

## Keeping it in step with the paper card

- On the plate, **SD** and **SH** are the transmitter switches that `docs/crew-card.md` calls RC10
  (arm/disarm) and RC12 (panel shot). Modes 1–6 are the positions of the RC11 mode switch.
- If the field procedure changes, change the paper card and the plate together.
- Only the printable meshes are here. The design they were made from isn't in the repo yet, so the text
  can't be edited: add the source here.
