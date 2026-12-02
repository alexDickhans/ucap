#!/usr/bin/env python3
"""Forward the uCap USB serial port to a VM over the network.

Parallels' USB passthrough proved unreliable with uCap: after a
re-enumeration or rapid open/close it handed the board back to the Mac while
leaving a dead copy in the VM (the port opens, no data arrives). This keeps
the board on the host and carries its byte stream over TCP instead.
Standard library only.

On the host that has the board (e.g. the Mac):

    python3 tools/serial_bridge.py serve --bind 10.211.55.2 [--port 5760]

On the VM:

    python3 serial_bridge.py pty --host 10.211.55.2 [--link /tmp/ucap_tty]
    ros2 launch ucap_sensor ucap.launch.py port:=/tmp/ucap_tty

Bytes flow both ways, so the 'B' DFU command and cap_test tuning commands
still work. The serial device is opened only while a client is connected
(so it reads as "host connected" to the firmware) and is reopened after the
board resets. One client at a time. Bind to the VM-only network address,
not 0.0.0.0: the protocol has no authentication.
"""

from __future__ import annotations

import argparse
import glob
import os
import pty
import select
import socket
import sys
import termios
import time
import tty


def find_port(pattern: str) -> str | None:
    ports = sorted(glob.glob(pattern))
    return ports[0] if ports else None


def open_serial(path: str) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[4] = attrs[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def log(msg: str) -> None:
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def pump(a: int, b: int) -> str:
    """Copy bytes both ways between two fds until one side closes.

    Returns 'a' or 'b' for the side that ended."""
    while True:
        r, _, _ = select.select([a, b], [], [], 1.0)
        for src, dst, name in ((a, b, 'a'), (b, a, 'b')):
            if src not in r:
                continue
            try:
                data = os.read(src, 4096)
            except BlockingIOError:
                continue
            except OSError:
                return name
            if not data:
                return name
            try:
                os.write(dst, data)
            except BlockingIOError:
                pass  # drop on backpressure rather than block
            except OSError:
                return 'b' if name == 'a' else 'a'


def serve(args) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.bind, args.port))
    srv.listen(1)
    log(f'serving {args.serial} on {args.bind}:{args.port}')
    while True:
        conn, peer = srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        log(f'client {peer[0]} connected')
        try:
            while True:
                path = find_port(args.serial)
                if not path:
                    time.sleep(0.5)
                    # Notice a client that went away while the board was absent.
                    r, _, _ = select.select([conn], [], [], 0)
                    if r and not conn.recv(1, socket.MSG_PEEK):
                        raise ConnectionError('client closed')
                    continue
                try:
                    sfd = open_serial(path)
                except OSError:
                    time.sleep(0.5)
                    continue
                log(f'opened {path}')
                ended = pump(sfd, conn.fileno())
                os.close(sfd)
                if ended == 'b':
                    raise ConnectionError('client closed')
                log(f'{path} went away (board reset?); waiting for it')
        except (ConnectionError, OSError) as exc:
            log(f'client done: {exc}')
        finally:
            conn.close()


def run_pty(args) -> None:
    master, slave = pty.openpty()
    tty.setraw(slave)
    name = os.ttyname(slave)
    try:
        os.unlink(args.link)
    except FileNotFoundError:
        pass
    os.symlink(name, args.link)
    log(f'{args.link} -> {name}')
    # Keep `slave` open so the master never sees EIO when no reader is attached.
    os.set_blocking(master, False)
    try:
        while True:
            try:
                sock = socket.create_connection((args.host, args.port), timeout=5)
            except OSError as exc:
                log(f'connect {args.host}:{args.port} failed: {exc}; retrying')
                time.sleep(1)
                continue
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setblocking(False)
            log(f'connected to {args.host}:{args.port}')
            ended = pump(sock.fileno(), master)
            sock.close()
            log(f'connection ended ({ended}); reconnecting')
            time.sleep(0.5)
    finally:
        try:
            os.unlink(args.link)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='mode', required=True)
    s = sub.add_parser('serve', help='on the host with the board')
    s.add_argument('--bind', required=True, help='address to listen on (VM-only network)')
    s.add_argument('--port', type=int, default=5760)
    s.add_argument('--serial', default='/dev/cu.usbmodem*', help='device path or glob')
    p = sub.add_parser('pty', help='on the VM: present the stream as a tty')
    p.add_argument('--host', required=True)
    p.add_argument('--port', type=int, default=5760)
    p.add_argument('--link', default='/tmp/ucap_tty')
    args = ap.parse_args()
    try:
        serve(args) if args.mode == 'serve' else run_pty(args)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
