# Bitty CAD

![Bitty](renders/front.png)

A charger brick on tank tracks, with fold-down plug-prong ears, a smoked glass
face in a rim ring, and a drag-chain USB-C tail. FreeCAD 1.1.

```text
bitty.FCStd        the parametric model
macros/build       rebuilds the model from scratch
macros/check       fit check: negative clearances and overlapping parts
macros/theme       colours (from the face tokens), visibility and camera
renders/           Blender renders of the model
```

## Editing

Every dimension is a row in the **Params** spreadsheet. Change it, recompute
(Ctrl+R), then run `macros/check.FCMacro` (File › Open, then Macro › Execute
macro). Rows under "Derived" and "Checks" are formulas, so change their inputs
instead. `ear_fold_l/r` pose the ears: 0° upright, 90° folded flat.

Frame: millimetres, Z up, ground at Z = 0, face at −Y, tracks at ±X.

## Rebuilding from scratch

1. `BITTY_OUT_DIR=<empty dir> freecadcmd macros/build.FCMacro` writes
   `build_report.json` there, and `bitty.FCStd` only if the model came out
   valid; a failed build saves nothing else and stops with an error.
2. Open it in the FreeCAD GUI, run `macros/theme.FCMacro`, and save. A headless
   save stores no colours or visibility, so nothing is drawn until you do.

## Parts

- **Printed:** shell, back cover, face plate (smoked acrylic), rim ring (in
  the body's colour), ears.
- **Tracks:** TPU belts, driven rear sprockets (D-bore for N20 shaft), idlers on
  M3 screws.
- **Tail:** USB-C cable in a printed drag chain, held by a stop collar inside
  the cover.
- **Reference, not printed:** display, motors, servos, battery and controller as
  size envelopes. The display carries the face, whose shapes and colours the
  macros take from the face tokens in `packages/face`; a test there checks that
  the saved model's `icon_*` Params still match them.

## Open questions

- **Motor shafts:** the N20 shafts must reach `shaft_l` (20.6 mm) into the
  sprockets, but stock shafts are about 10 mm. This is the biggest sourcing
  risk: find long-shaft motors or add an extension and an outboard support.
- **Ear linkage:** SG90 servo shafts sit at right angles to the hinges. Turning
  the servos would make the linkage simpler.
- **Other assumed parts:** a 2.4" ILI9341 panel (needs an FPC adapter), a LiPo
  503040 battery, and a XIAO ESP32-S3-sized controller.
- **Not modelled yet:** ear linkage, chain hinges, motor and servo
  brackets, cover fasteners, motor driver, 5 V boost and wiring.
- The prongs are decorative and must never be real mains prongs or carry current.
