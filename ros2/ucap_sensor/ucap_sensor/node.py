"""ROS 2 node hosting uCap v1 USB CDC telemetry."""

from __future__ import annotations

import math

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import CameraInfo, Image, MagneticField, Range
from std_msgs.msg import Bool, Float64, String

from ucap_sensor.serial_parser import TofGrid, parse_telemetry_line, parse_tof_grid_line
from ucap_sensor.sim_policy import Route, frame, routes, topic

try:
    import serial
    from serial import SerialException
except ImportError:  # pragma: no cover - runtime dependency
    serial = None
    SerialException = OSError


class UcapSensorNode(Node):
    """Read firmware CDC lines and publish idiomatic sensor topics."""

    def __init__(self) -> None:
        super().__init__('ucap_sensor')

        self.declare_parameter('port', '/dev/ttyACM0')
        self.declare_parameter('baud', 115200)
        self.declare_parameter('frame_id', 'ucap_link')
        self.declare_parameter('publish_raw', True)
        self.declare_parameter('tof_fov_rad', 0.785398)  # ~45 deg; VL53L5CX FOV approx
        self.declare_parameter('tof_min_range_m', 0.02)
        self.declare_parameter('tof_max_range_m', 4.0)
        self.declare_parameter('reconnect_period_s', 1.0)
        self.declare_parameter('read_period_s', 0.02)
        # FAKE data from the env:ucap_sim firmware is dropped unless this is
        # true; even then it goes only to simulated/ topics. See sim_policy.
        self.declare_parameter('allow_simulated', False)

        self._port = self.get_parameter('port').get_parameter_value().string_value
        self._baud = int(self.get_parameter('baud').get_parameter_value().integer_value)
        self._frame_id = self.get_parameter('frame_id').get_parameter_value().string_value
        self._publish_raw = self.get_parameter('publish_raw').get_parameter_value().bool_value
        self._tof_fov = float(self.get_parameter('tof_fov_rad').value)
        self._tof_min = float(self.get_parameter('tof_min_range_m').value)
        self._tof_max = float(self.get_parameter('tof_max_range_m').value)
        self._allow_simulated = bool(self.get_parameter('allow_simulated').value)

        # Publishers are created on first use so simulated/ topics only exist
        # when simulated data is actually being published.
        self._pubs = {}
        # Latched: which sources the firmware is faking ('' = none).
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self._pub_sim_sources = self.create_publisher(String, 'simulated_sources', latched)
        self._sim_sources = None
        self._publish_sim_sources(frozenset())
        self._pub_raw = (
            self.create_publisher(String, 'raw', 10) if self._publish_raw else None
        )

        self._ser = None
        self._buf = ''

        reconnect_s = float(self.get_parameter('reconnect_period_s').value)
        read_s = float(self.get_parameter('read_period_s').value)
        self.create_timer(reconnect_s, self._ensure_serial)
        self.create_timer(read_s, self._poll_serial)

        self.get_logger().info(
            f'uCap sensor node starting (port={self._port}, baud={self._baud})'
        )
        self._ensure_serial()

    def destroy_node(self) -> bool:
        self._close_serial()
        return super().destroy_node()

    def _close_serial(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:  # noqa: BLE001
                pass
            self._ser = None

    def _ensure_serial(self) -> None:
        if serial is None:
            self.get_logger().error('pyserial is not installed (python3-serial)')
            return
        if self._ser is not None and self._ser.is_open:
            return
        try:
            self._ser = serial.Serial(
                port=self._port,
                baudrate=self._baud,
                timeout=0,
            )
            self._buf = ''
            self.get_logger().info(f'Opened {self._port} @ {self._baud}')
        except (SerialException, OSError) as exc:
            self._ser = None
            self.get_logger().warning(f'Waiting for {self._port}: {exc}', throttle_duration_sec=5.0)

    def _poll_serial(self) -> None:
        if self._ser is None or not self._ser.is_open:
            return
        try:
            waiting = self._ser.in_waiting
            if waiting:
                chunk = self._ser.read(waiting)
                self._buf += chunk.decode('utf-8', errors='replace')
        except (SerialException, OSError) as exc:
            # in_waiting's TIOCINQ ioctl raises a plain OSError on unplug,
            # which SerialException (an OSError subclass) does not cover.
            self.get_logger().warning(f'Serial read failed: {exc}')
            self._close_serial()
            return

        while True:
            nl = self._buf.find('\n')
            if nl < 0:
                break
            line = self._buf[:nl].rstrip('\r')
            self._buf = self._buf[nl + 1:]
            self._handle_line(line)

    def _pub(self, msg_type, name: str):
        pub = self._pubs.get(name)
        if pub is None:
            pub = self.create_publisher(msg_type, name, 10)
            self._pubs[name] = pub
        return pub

    def _send(self, msg_type, base: str, route: Route, msg) -> None:
        if route is not Route.DROP:
            self._pub(msg_type, topic(base, route)).publish(msg)

    def _publish_sim_sources(self, sources) -> None:
        if sources == self._sim_sources:
            return
        self._sim_sources = sources
        msg = String()
        msg.data = ','.join(sorted(sources))
        self._pub_sim_sources.publish(msg)

    def _handle_tof_grid(self, grid: TofGrid) -> None:
        """Publish one full ToF frame as a depth image (+ status, camera info).

        tof<i>/depth        sensor_msgs/Image 16UC1, millimetres, invalid zones = 0
        tof<i>/status       sensor_msgs/Image mono8, VL53L5CX target_status per zone
        tof<i>/camera_info  sensor_msgs/CameraInfo, pinhole from tof_fov_rad
        Row-major in ST zone order; simulated frames go to simulated/ only.
        """
        self._publish_sim_sources(grid.simulated)
        rt = routes(grid.simulated, self._allow_simulated)['tof']
        if rt is Route.DROP:
            return
        i, w, h = grid.index, grid.width, grid.height
        header_frame = frame(f'{self._frame_id}_tof{i}', rt)
        stamp = self.get_clock().now().to_msg()

        depth = Image()
        depth.header.stamp = stamp
        depth.header.frame_id = header_frame
        depth.height, depth.width = h, w
        depth.encoding = '16UC1'
        depth.is_bigendian = 0
        depth.step = w * 2
        depth.data = b''.join(min(d, 0xFFFF).to_bytes(2, 'little')
                              for d in grid.depth_mm_or_zero())
        self._send(Image, f'tof{i}/depth', rt, depth)

        status = Image()
        status.header = depth.header
        status.height, status.width = h, w
        status.encoding = 'mono8'
        status.is_bigendian = 0
        status.step = w
        status.data = bytes(min(max(v, 0), 255) for v in grid.status)
        self._send(Image, f'tof{i}/status', rt, status)

        info = _tof_camera_info(w, h, self._tof_fov)
        info.header = depth.header
        self._send(CameraInfo, f'tof{i}/camera_info', rt, info)

    def _handle_line(self, line: str) -> None:
        if not line:
            return

        if self._pub_raw is not None:
            msg = String()
            msg.data = line
            self._pub_raw.publish(msg)

        grid = parse_tof_grid_line(line)
        if grid is not None:
            self._handle_tof_grid(grid)
            return

        sample = parse_telemetry_line(line)
        if sample is None:
            self.get_logger().debug(f'boot/status: {line}')
            return

        self._publish_sim_sources(sample.simulated)
        route = routes(sample.simulated, self._allow_simulated)
        if sample.is_simulated:
            fake = ','.join(sorted(sample.simulated))
            if self._allow_simulated:
                self.get_logger().warning(
                    f'Board is running SIMULATED-sensor firmware: {fake} data is FAKE. '
                    'Publishing it only under simulated/ topics (allow_simulated=true).',
                    throttle_duration_sec=10.0)
            else:
                self.get_logger().error(
                    f'Board is running SIMULATED-sensor firmware: {fake} data is FAKE '
                    'and is NOT published. Flash the real firmware (env:ucap), or set '
                    'allow_simulated:=true to publish it under simulated/ topics.',
                    throttle_duration_sec=10.0)

        stamp = self.get_clock().now().to_msg()

        rc = route['cap']
        valid = Bool()
        valid.data = sample.capacitance_valid
        self._send(Bool, 'capacitance_valid', rc, valid)

        if sample.capacitance_valid and sample.capacitance_fF is not None:
            ff = Float64()
            ff.data = sample.capacitance_fF
            self._send(Float64, 'capacitance_fF', rc, ff)
            farads = Float64()
            farads.data = sample.capacitance_fF * 1e-15
            self._send(Float64, 'capacitance', rc, farads)

        if sample.charge_time_us is not None:
            t_us = Float64()
            t_us.data = sample.charge_time_us
            self._send(Float64, 'charge_time_us', rc, t_us)

        if sample.sense_v is not None:
            sense = Float64()
            sense.data = sample.sense_v
            self._send(Float64, 'adc/sense_voltage', rc, sense)

        if sample.vth_v is not None:
            vth = Float64()
            vth.data = sample.vth_v
            self._send(Float64, 'adc/vth_voltage', rc, vth)

        rm = route['mag']
        if rm is not Route.DROP and sample.mag_valid and sample.mag_uT is not None:
            mag = MagneticField()
            mag.header.stamp = stamp
            mag.header.frame_id = frame(self._frame_id, rm)
            # Firmware prints microtesla; sensor_msgs uses tesla.
            mag.magnetic_field.x = sample.mag_uT[0] * 1e-6
            mag.magnetic_field.y = sample.mag_uT[1] * 1e-6
            mag.magnetic_field.z = sample.mag_uT[2] * 1e-6
            # -1 in [0] means covariance unknown (sensor_msgs convention).
            mag.magnetic_field_covariance = [-1.0] + [0.0] * 8
            self._send(MagneticField, 'magnetic_field', rm, mag)

        rt = route['tof']
        if rt is Route.DROP:
            return
        for i, reading in enumerate(sample.tof):
            present = Bool()
            present.data = reading.present
            self._send(Bool, f'tof{i}/present', rt, present)

            if not reading.present or reading.waiting or reading.distance_mm is None:
                continue

            rng = Range()
            rng.header.stamp = stamp
            rng.header.frame_id = frame(f'{self._frame_id}_tof{i}', rt)
            rng.radiation_type = Range.INFRARED
            rng.field_of_view = self._tof_fov
            rng.min_range = self._tof_min
            rng.max_range = self._tof_max
            # Firmware prints center-zone mm; sensor_msgs/Range uses meters.
            rng.range = float(reading.distance_mm) * 1e-3
            if math.isnan(rng.range):
                continue
            self._send(Range, f'tof{i}/range', rt, rng)


def _tof_camera_info(width: int, height: int, fov_rad: float) -> CameraInfo:
    """Pinhole model for a square zone grid spanning fov_rad on each axis."""
    info = CameraInfo()
    info.width, info.height = width, height
    fx = (width / 2.0) / math.tan(fov_rad / 2.0)
    fy = (height / 2.0) / math.tan(fov_rad / 2.0)
    cx, cy = (width - 1) / 2.0, (height - 1) / 2.0
    info.distortion_model = 'plumb_bob'
    info.d = [0.0] * 5
    info.k = [fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0]
    info.r = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    info.p = [fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0]
    return info


def main(args=None) -> None:
    rclpy.init(args=args)
    node = UcapSensorNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        # Ctrl-C, or SIGTERM from ros2 launch / systemd (rclpy's signal
        # handler shuts the context down and spin raises this).
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
