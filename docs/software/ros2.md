# ROS 2 node: `ucap_sensor`

An `ament_python` package that reads the board's USB serial stream and
publishes standard ROS 2 messages. Source: `ros2/ucap_sensor/`.

## Package contents

| Path | Role |
| --- | --- |
| `ucap_sensor/node.py` | `UcapSensorNode` and the `ucap_sensor_node` entry point |
| `ucap_sensor/serial_parser.py` | line parser, no ROS imports (also used by `ucap_check.py`) |
| `ucap_sensor/sim_policy.py` | routing of real vs simulated sources, no ROS imports |
| `launch/ucap.launch.py` | launches the node in namespace `ucap` |
| `config/ucap_sensor.yaml` | parameter defaults |
| `test/` | pytest suite for the parser and the policy |
| `package.xml`, `setup.py`, `setup.cfg` | package metadata, version 0.1.0, MIT |

Runtime dependencies: `rclpy`, `sensor_msgs`, `std_msgs`, `launch`,
`launch_ros`, `python3-serial` (pyserial).

## Build and run

```bash
cd ~/ros2_ws/src
ln -s /path/to/ucap/ros2/ucap_sensor .
cd ~/ros2_ws
rosdep install --from-paths src -y --ignore-src
colcon build --packages-select ucap_sensor
source install/setup.bash
```

```bash
ros2 launch ucap_sensor ucap.launch.py port:=/dev/ttyACM0
```

or without the launch file (no namespace, so topics are at the root):

```bash
ros2 run ucap_sensor ucap_sensor_node --ros-args -p port:=/dev/ttyACM0
```

or with the YAML file:

```bash
ros2 run ucap_sensor ucap_sensor_node --ros-args --params-file config/ucap_sensor.yaml
```

### Launch arguments

| Argument | Default | Passed to parameter |
| --- | --- | --- |
| `port` | `/dev/ttyACM0` | `port` |
| `baud` | `115200` | `baud` |
| `frame_id` | `ucap_link` | `frame_id` |
| `publish_raw` | `true` | `publish_raw` |
| `allow_simulated` | `false` | `allow_simulated` |

The launch file sets node name `ucap_sensor`, namespace `ucap`, output to
screen. Other parameters keep their defaults unless you pass a params file.

## Parameters

Read once at start-up; changing them later has no effect.

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `port` | string | `/dev/ttyACM0` | serial device. Use a stable path (`/dev/serial/by-id/…` or a udev symlink) when several boards are attached |
| `baud` | int | 115200 | passed to pyserial; CDC ignores it |
| `frame_id` | string | `ucap_link` | frame for the magnetometer; ToF frames are `<frame_id>_tof<N>` |
| `publish_raw` | bool | true | publish every line on `raw` |
| `tof_fov_rad` | double | 0.785398 (45°) | field of view for `Range.field_of_view` and the `camera_info` pinhole model |
| `tof_min_range_m` | double | 0.02 | `Range.min_range` |
| `tof_max_range_m` | double | 4.0 | `Range.max_range` |
| `reconnect_period_s` | double | 1.0 | how often to retry opening the port |
| `read_period_s` | double | 0.02 | how often to read the port (50 Hz) |
| `allow_simulated` | bool | false | publish fake data from `ucap_sim` firmware under `simulated/` (see below) |

## Topics

Names are relative; with the launch file they sit under `/ucap/`. Publishers
use depth 10, reliable, volatile QoS, except `simulated_sources`.

### From the telemetry line (5 Hz)

| Topic | Type | Content |
| --- | --- | --- |
| `capacitance_valid` | `std_msgs/Bool` | false when the line says `C_fF=timeout` |
| `capacitance_fF` | `std_msgs/Float64` | mean capacitance in fF, as printed; only when valid |
| `capacitance` | `std_msgs/Float64` | the same in farads (× 1e-15); only when valid |
| `charge_time_us` | `std_msgs/Float64` | mean charge time in µs; only when valid |
| `adc/sense_voltage` | `std_msgs/Float64` | `sense_V`, volts |
| `adc/vth_voltage` | `std_msgs/Float64` | `vth_V`, volts |
| `magnetic_field` | `sensor_msgs/MagneticField` | tesla (µT × 1e-6), frame `frame_id`; covariance `[-1, 0, …]` (unknown); only when the line has `mag_uT` |
| `tof0/present` .. `tof2/present` | `std_msgs/Bool` | a sensor answered on that socket at boot |
| `tof0/range` .. `tof2/range` | `sensor_msgs/Range` | mean of the valid centre zones in metres, `INFRARED`, frame `<frame_id>_tof<N>`; skipped for `-` and `wait` |

`Range.range` is published as reported, even outside
`min_range`..`max_range`. The `cap_n`, `cap_sd_fF`, `usb_*` and
`loop_max_us` fields are not published as topics; they are on `raw`.

### From ToF frame lines (60 Hz per sensor)

| Topic | Type | Content |
| --- | --- | --- |
| `tof<N>/depth` | `sensor_msgs/Image`, `16UC1`, little-endian | distance in mm per zone, row-major in ST zone order; invalid zones (status not 5 or 9) and non-positive distances are 0 |
| `tof<N>/status` | `sensor_msgs/Image`, `mono8` | VL53L5CX `target_status` per zone |
| `tof<N>/camera_info` | `sensor_msgs/CameraInfo` | pinhole model, see below |

All three share one header: stamp at reception, frame `<frame_id>_tof<N>`.
Image size is 4×4 by default (8×8 if the firmware is built for it).

The camera model treats the grid as a pinhole camera covering `tof_fov_rad`
on each axis:

    fx = (w / 2) / tan(fov / 2),  fy = (h / 2) / tan(fov / 2)
    cx = (w − 1) / 2,             cy = (h − 1) / 2

with no distortion (`plumb_bob`, all zeros). This is enough for
`depth_image_proc` to make a point cloud. The VL53L5CX's diagonal FoV is
about 63° (45° per axis); set `tof_fov_rad` to suit your optics or cover
glass.

### Diagnostics and policy

| Topic | Type | Content |
| --- | --- | --- |
| `raw` | `std_msgs/String` | every non-empty line, unparsed, including boot lines and `SIM=` prefixes (if `publish_raw`) |
| `simulated_sources` | `std_msgs/String`, latched (depth 1, transient local) | comma list of sources the firmware is faking, `""` for real firmware. Published at start-up and whenever it changes |
| `simulated/…` | as above | fake data, only with `allow_simulated:=true` |

### Timestamps and frames

Stamps are the host's ROS clock when the line was parsed, not the time of
measurement. Expect a few ms of USB and polling latency (the port is read
every 20 ms). The node publishes no TF; provide static transforms from your
robot frame to `ucap_link` and `ucap_link_tof0..2` yourself, for example:

```bash
ros2 run tf2_ros static_transform_publisher --frame-id base_link --child-frame-id ucap_link_tof0 --x 0.1
```

## Connection handling

- At start-up and every `reconnect_period_s`, the node tries to open `port`.
  While it cannot, it logs `Waiting for <port>` at most every 5 s.
- Every `read_period_s` it reads whatever is waiting, splits on `\n`, strips
  `\r`, and handles each line.
- On a read error (unplug, reflash) it closes the port and goes back to
  reconnecting. A board reset therefore costs at most about a second of data.
- Opening the port raises DTR, which starts the firmware's output (two quick
  STAT blinks). Closing it on shutdown gives one long blink.
- Ctrl-C and SIGTERM (from `ros2 launch` or systemd) shut down cleanly.

## Simulated data

Lines from `env:ucap_sim` firmware start with `SIM=mag,tof`.
`sim_policy.routes()` decides, per source (`cap`, `mag`, `tof`):

| Source in `SIM=`? | `allow_simulated` | Route | Result |
| --- | --- | --- | --- |
| no | any | `REAL` | normal topic, normal frame |
| yes | false (default) | `DROP` | not published; ERROR logged at most every 10 s |
| yes | true | `SIMULATED` | `simulated/<topic>`, frame id + `_SIMULATED`; WARN at most every 10 s |

Capacitance is real in `ucap_sim`, so it still goes to the normal topics.
Fake values never reach a real topic, whatever the parameters say.
Publishers for `simulated/` topics are created only when first used, so those
topics do not exist unless fake data is being published.

```bash
ros2 launch ucap_sensor ucap.launch.py allow_simulated:=true
ros2 topic echo /ucap/simulated_sources
ros2 topic echo /ucap/simulated/magnetic_field
```

Before recording or reporting data, check that no `raw` line starts with
`SIM=` and that `simulated_sources` is empty.

## Python API

Both modules are plain Python and can be imported without ROS:

```python
import sys; sys.path.insert(0, 'ros2/ucap_sensor')
from ucap_sensor.serial_parser import parse_telemetry_line, parse_tof_grid_line

for line in open('capture.txt'):
    if (g := parse_tof_grid_line(line)):
        print(g.index, g.seq, g.depth_mm_or_zero())
    elif (t := parse_telemetry_line(line)):
        print(t.capacitance_fF, t.mag_uT, [r.distance_mm for r in t.tof])
```

### `serial_parser`

| Name | Description |
| --- | --- |
| `parse_telemetry_line(line) -> TelemetrySample \| None` | parse a telemetry line; `None` for anything else |
| `parse_tof_grid_line(line) -> TofGrid \| None` | parse a ToF frame line; `None` for anything else or an inconsistent line |
| `is_telemetry_line(line) -> bool` | true for a telemetry line, with or without `SIM=` |
| `TOF_VALID_STATUS` | `frozenset({5, 9})` |

`TelemetrySample` fields: `raw`, `capacitance_valid`, `capacitance_fF`,
`charge_time_us`, `sense_v`, `vth_v`, `mag_valid`, `mag_uT` (tuple x, y, z),
`tof` (three `TofReading`: `present`, `waiting`, `distance_mm`), `simulated`
(frozenset), and the property `is_simulated`.

`TofGrid` fields: `raw`, `index`, `seq`, `width`, `height`, `distance_mm`,
`status`, `simulated`; methods `valid(zone)` and `depth_mm_or_zero()`;
property `is_simulated`.

### `sim_policy`

| Name | Description |
| --- | --- |
| `SOURCES` | `('cap', 'mag', 'tof')` |
| `Route` | enum `REAL`, `SIMULATED`, `DROP` |
| `routes(simulated, allow_simulated) -> dict[str, Route]` | route for every source; `'*'` in `simulated` marks all fake |
| `topic(base, route)` | `base` or `simulated/<base>`; raises for `DROP` |
| `frame(base, route)` | `base` or `<base>_SIMULATED`; raises for `DROP` |

## Tests

```bash
cd ros2/ucap_sensor
python3 -m pytest -q
```

No ROS installation is needed. `colcon test --packages-select ucap_sensor`
runs the same suite. See [development.md](development.md#tests).
