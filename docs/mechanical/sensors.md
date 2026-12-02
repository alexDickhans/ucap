# Sensors: mechanical considerations

How placement, materials and mounting affect what the sensors read.

## Capacitance electrode (H1)

The board measures the capacitance on mounting hole **H1** (the right-hand
hole, at (22.10, 2.79)). It charges the node through a 1 MΩ resistor and
times when it crosses half the supply voltage. Anything that adds
capacitance to that node shifts the reading.

- **H1's pad is the electrode.** With nothing attached the board reads a
  baseline of about 110–120 pF: the pad plus everything on the sense net
  (ESD diode D2, traces, the MCU pin). A touch or a nearby hand adds to that.
- **Mounting hardware in H1 is part of the electrode.** A metal screw,
  standoff or bracket adds its own capacitance and couples to whatever it
  touches. Choose one of these:
  - **Nylon (or other insulating) hardware in H1**, if H1 is only a mount.
  - **Use the screw as the electrode deliberately**, for example by
    fastening a metal plate or wire there. Expect a higher baseline, and
    keep the electrode's path rigid so it doesn't move.
- **Never ground H1.** Shorting it to a grounded chassis kills the
  measurement. H2 (the left hole) is the ground hole.
- **Keep the surroundings fixed.** Moving cables, flexing panels or loose
  metal near H1 show up as capacitance changes. Mount the board rigidly,
  and clamp cables near H1.
- **Keep large grounded metal a few millimetres or more away from H1**,
  unless it's part of the design. The closer it is, the more it raises the
  baseline and the less a touch changes the reading in proportion.
- **Plastics change the reading too.** A wall over H1 (for a touch-through
  design) adds a fixed offset and reduces sensitivity as it gets thicker.
  Calibrate with the final enclosure in place.

Readings are averaged on the board (about 100–200 samples per report, about
30 fF line-to-line noise on a bench), so small changes are visible. That
also makes mechanical movement near H1 easy to see.

## Magnetometer (LIS3MDL on J3)

The magnetometer is an external Qwiic module (Adafruit #4022) on a cable,
not on the board.

- Keep it away from ferrous metal (steel screws, brackets, enclosure
  panels), magnets, speakers, motors and wires carrying large or changing
  currents. Each of these bends or adds to the field it reads.
- Mount it rigidly in a known orientation, and mark its axes on the
  enclosure. Readings are in the sensor's frame.
- Use non-magnetic hardware (brass, aluminium, nylon) near it.
- The board's own USB and supply currents are small, but keep the module
  at least a few centimetres from the board and its USB cable if you need
  clean readings.
- Calibrate hard-iron and soft-iron offsets with the module in its final
  enclosure: everything near it is part of the field it measures.

## ToF imagers (VL53L5CX on J4–J6)

Each ToF is an external Qwiic module (SparkFun Qwiic Mini ToF Imager) on a
cable.

- **Field of view:** the VL53L5CX sees roughly 45° × 45° (about 63°
  diagonally). Anything inside that cone, including enclosure edges,
  cables or a lip around the window, shows up in the image. Keep the cone
  clear for the full range you care about.
- **Cover windows:** the sensor works at 940 nm infrared. A cover must be
  transparent at 940 nm, not just to visible light. Keep the cover close to
  the sensor, or add a gasket or baffle between the emitter and receiver.
  Light reflected inside the cover (crosstalk) otherwise reads as a close
  target. ST's application notes give cover-window guidance. Recalibrate
  crosstalk with the final cover in place.
- **Orientation:** the firmware sends zones in ST's order (row-major). Check
  how that grid maps to the physical view with the module in its housing:
  hold an object on one side and see which side of the heat map changes in
  `firmware/tools/ucap_check.py`. Mark "up" on the enclosure accordingly.
- **Mounting:** mount each module rigidly and aim it deliberately. A few
  degrees of tilt moves the whole depth image.
- Up to three modules, one per socket (J4, J5, J6). The firmware doesn't
  detect a ToF on J3.
