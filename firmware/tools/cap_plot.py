#!/usr/bin/env python3
"""Live graph of uCap comparator capacitance over time.

Reads the board's USB CDC telemetry and serves a chart at
http://localhost:8765. Standard library only (no pip installs).

    python3 tools/cap_plot.py [--port /dev/cu.usbmodemXXXX] [--http 8765] [--csv log.csv]

Understands both firmware formats:
  cap_test:  n=17/32 ticks=... C_pF=114.3 sd_fF=700 sense_V=... vth_V=... comp=0
  ucap:      C_fF=114300.0 t_us=79.2 sense_V=... vth_V=... ...
The port is reopened automatically if the board resets or is reflashed.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import queue
import re
import select
import sys
import termios
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = re.compile(r'(\w+)=([^\s]+)')


def parse(line: str) -> dict | None:
    """Return a sample dict for a telemetry line, or None."""
    kv = dict(TOKEN.findall(line))
    out: dict = {}
    if 'C_pF' in kv:
        n, _, batch = kv.get('n', '0/0').partition('/')
        out['valid'] = int(n) if n.isdigit() else 0
        out['batch'] = int(batch) if batch.isdigit() else 0
        try:
            out['c_pf'] = float(kv['C_pF'])
            out['sd_ff'] = float(kv.get('sd_fF', 'nan'))
        except ValueError:
            return None
    elif 'C_fF' in kv:
        if kv['C_fF'] == 'timeout':
            out['c_pf'] = None
        else:
            try:
                out['c_pf'] = float(kv['C_fF']) / 1000.0
            except ValueError:
                return None
    elif line.startswith('n=0/') and 'timeout' in line:
        out['c_pf'] = None
        n, _, batch = kv.get('n', '0/0').partition('/')
        out['valid'], out['batch'] = 0, int(batch) if batch.isdigit() else 0
    else:
        return None
    for key, name in (('sense_V', 'sense_v'), ('vth_V', 'vth_v')):
        try:
            out[name] = float(kv[key])
        except (KeyError, ValueError):
            pass
    return out


def find_port() -> str | None:
    ports = sorted(glob.glob('/dev/cu.usbmodem*') + glob.glob('/dev/ttyACM*'))
    return ports[0] if ports else None


def open_serial(path: str) -> int:
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                      # iflag
    attrs[1] = 0                      # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0                      # lflag: raw
    attrs[4] = attrs[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


class Hub:
    """Fan samples out to every connected browser, keep recent history."""

    def __init__(self, keep: int = 20000) -> None:
        self.lock = threading.Lock()
        self.clients: list[queue.Queue] = []
        self.history: list[dict] = []
        self.keep = keep
        self.status = 'starting'

    def publish(self, msg: dict) -> None:
        with self.lock:
            if msg.get('type') == 'sample':
                self.history.append(msg)
                del self.history[:-self.keep]
            for q in self.clients:
                q.put(msg)

    def subscribe(self) -> tuple[queue.Queue, list[dict], str]:
        q: queue.Queue = queue.Queue()
        with self.lock:
            self.clients.append(q)
            return q, list(self.history), self.status

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def set_status(self, text: str) -> None:
        self.status = text
        self.publish({'type': 'status', 'text': text})


def reader(hub: Hub, port_arg: str | None, csv_path: str | None) -> None:
    csv = open(csv_path, 'a', buffering=1) if csv_path else None
    if csv and csv.tell() == 0:
        csv.write('t_s,c_pf,sd_ff,valid,batch,sense_v,vth_v\n')
    t0 = time.time()
    while True:
        path = port_arg or find_port()
        if not path or not os.path.exists(path):
            hub.set_status('waiting for board…')
            time.sleep(0.5)
            continue
        try:
            fd = open_serial(path)
        except OSError as exc:
            hub.set_status(f'cannot open {path}: {exc}')
            time.sleep(1)
            continue
        hub.set_status(f'connected {path}')
        buf = b''
        try:
            while True:
                r, _, _ = select.select([fd], [], [], 1.0)
                if not r:
                    if not os.path.exists(path):
                        raise OSError('device gone')
                    continue
                chunk = os.read(fd, 4096)
                if not chunk:
                    raise OSError('device closed')
                buf += chunk
                while b'\n' in buf:
                    raw, buf = buf.split(b'\n', 1)
                    line = raw.decode('utf-8', 'replace').strip()
                    if not line:
                        continue
                    sample = parse(line)
                    if sample is None:
                        hub.publish({'type': 'log', 'text': line})
                        continue
                    sample['type'] = 'sample'
                    sample['t'] = time.time() - t0
                    hub.publish(sample)
                    if csv:
                        csv.write('{:.3f},{},{},{},{},{},{}\n'.format(
                            sample['t'],
                            '' if sample.get('c_pf') is None else sample['c_pf'],
                            sample.get('sd_ff', ''), sample.get('valid', ''),
                            sample.get('batch', ''), sample.get('sense_v', ''),
                            sample.get('vth_v', '')))
        except OSError as exc:
            hub.set_status(f'disconnected ({exc}); retrying…')
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(0.5)


PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>uCap capacitance</title>
<style>
:root{--bg:#fbfbfa;--fg:#1d1d1b;--muted:#6b6b66;--grid:#e6e5e0;--line:#2f6fd6;--band:rgba(47,111,214,.16);--bad:#c2410c;--card:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--muted:#9a9993;--grid:#2c2c29;--line:#7aa7ff;--band:rgba(122,167,255,.18);--bad:#fb923c;--card:#1e1e1c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 -apple-system,system-ui,sans-serif}
header{display:flex;flex-wrap:wrap;gap:12px 24px;align-items:baseline;padding:14px 16px 6px}
h1{font-size:16px;margin:0;font-weight:600}.status{color:var(--muted);font-size:12px}
.stats{display:flex;flex-wrap:wrap;gap:8px 22px;padding:4px 16px 8px}
.stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums;font-weight:600}
.stat span{color:var(--muted);font-size:12px}
.controls{display:flex;flex-wrap:wrap;gap:6px;padding:0 16px 8px}
button{font:inherit;border:1px solid var(--grid);background:var(--card);color:var(--fg);border-radius:6px;padding:4px 10px;cursor:pointer}
button.on{border-color:var(--line);color:var(--line)}
.wrap{padding:0 16px 16px}canvas{width:100%;height:56vh;min-height:260px;display:block;background:var(--card);border:1px solid var(--grid);border-radius:8px}
#valid{height:70px;min-height:70px;margin-top:8px}
.log{color:var(--muted);font:12px ui-monospace,monospace;padding:0 16px 16px;white-space:pre-wrap;max-height:8em;overflow:auto}
</style></head><body>
<header><h1>uCap comparator capacitance</h1><div class="status" id="status">…</div></header>
<div class="stats">
 <div class="stat"><b id="now">–</b><span>C now (pF)</span></div>
 <div class="stat"><b id="delta">–</b><span>Δ from zero (pF)</span></div>
 <div class="stat"><b id="sd">–</b><span>sample sd (fF)</span></div>
 <div class="stat"><b id="vf">–</b><span>valid samples</span></div>
 <div class="stat"><b id="vth">–</b><span>v_th (V)</span></div>
</div>
<div class="controls" id="win">
 <button data-s="15">15 s</button><button data-s="60" class="on">1 min</button><button data-s="300">5 min</button><button data-s="0">all</button>
 <span style="width:12px"></span>
 <button id="zero">Zero Δ</button><button id="pause">Pause</button><button id="csv">Download CSV</button>
</div>
<div class="wrap"><canvas id="c"></canvas><canvas id="valid"></canvas></div>
<div class="log" id="log"></div>
<script>
const S=[];let win=60,paused=false,zero=null;
const $=id=>document.getElementById(id);
const css=v=>getComputedStyle(document.documentElement).getPropertyValue(v).trim();
function fit(cv){const r=cv.getBoundingClientRect(),d=devicePixelRatio||1;cv.width=r.width*d;cv.height=r.height*d;const g=cv.getContext('2d');g.setTransform(d,0,0,d,0,0);return [g,r.width,r.height]}
function nice(lo,hi,n){const span=hi-lo||1,step0=span/n,mag=10**Math.floor(Math.log10(step0)),err=step0/mag,step=(err>=7.5?10:err>=3.5?5:err>=1.5?2:1)*mag;const t=[];for(let v=Math.ceil(lo/step)*step;v<=hi+1e-12;v+=step)t.push(+v.toFixed(10));return [t,step]}
function view(){if(!S.length)return [];const tmax=S[S.length-1].t;return win?S.filter(s=>s.t>=tmax-win):S}
function draw(){
 const pts=view();const [g,W,H]=fit($('c'));const L=64,R=12,T=12,B=26;g.clearRect(0,0,W,H);
 g.font='11px -apple-system,system-ui,sans-serif';
 const ok=pts.filter(p=>p.c_pf!=null);
 if(!ok.length){g.fillStyle=css('--muted');g.fillText('waiting for samples…',L,T+20);drawValid(pts);return}
 const t0=win&&S.length?S[S.length-1].t-win:pts[0].t,t1=S[S.length-1].t;
 let lo=Infinity,hi=-Infinity;for(const p of ok){const e=(isFinite(p.sd_ff)?p.sd_ff:0)/1000;lo=Math.min(lo,p.c_pf-e);hi=Math.max(hi,p.c_pf+e)}
 const pad=(hi-lo)*.08||0.05;lo-=pad;hi+=pad;
 const X=t=>L+(t-t0)/((t1-t0)||1)*(W-L-R),Y=v=>T+(hi-v)/(hi-lo)*(H-T-B);
 const [yt,ys]=nice(lo,hi,6),dec=Math.max(0,-Math.floor(Math.log10(ys)));
 g.strokeStyle=css('--grid');g.fillStyle=css('--muted');g.lineWidth=1;g.textAlign='right';g.textBaseline='middle';
 for(const v of yt){const y=Math.round(Y(v))+.5;g.beginPath();g.moveTo(L,y);g.lineTo(W-R,y);g.stroke();g.fillText(v.toFixed(dec),L-6,y)}
 const [xt]=nice(0,t1-t0,6);g.textAlign='center';g.textBaseline='top';
 for(const d of xt){const x=X(t1-d);if(x<L)continue;g.fillText(d?`-${d}s`:'now',x,H-B+6)}
 g.save();g.translate(12,T+(H-T-B)/2);g.rotate(-Math.PI/2);g.textAlign='center';g.fillText('C (pF)',0,0);g.restore();
 // sd band
 g.fillStyle=css('--band');g.beginPath();let first=true;
 for(const p of ok){const e=(isFinite(p.sd_ff)?p.sd_ff:0)/1000;const x=X(p.t),y=Y(p.c_pf+e);first?g.moveTo(x,y):g.lineTo(x,y);first=false}
 for(let i=ok.length-1;i>=0;i--){const p=ok[i],e=(isFinite(p.sd_ff)?p.sd_ff:0)/1000;g.lineTo(X(p.t),Y(p.c_pf-e))}
 g.closePath();g.fill();
 // mean line, broken across timeouts
 g.strokeStyle=css('--line');g.lineWidth=2;g.lineJoin='round';g.beginPath();let pen=false;
 for(const p of pts){if(p.c_pf==null){pen=false;continue}const x=X(p.t),y=Y(p.c_pf);pen?g.lineTo(x,y):g.moveTo(x,y);pen=true}
 g.stroke();
 if(zero!=null&&zero>lo&&zero<hi){g.setLineDash([4,4]);g.strokeStyle=css('--muted');g.lineWidth=1;g.beginPath();g.moveTo(L,Y(zero));g.lineTo(W-R,Y(zero));g.stroke();g.setLineDash([])}
 drawValid(pts,X);
}
function drawValid(pts,X){
 const [g,W,H]=fit($('valid'));const L=64,R=12;g.clearRect(0,0,W,H);g.font='11px -apple-system,system-ui,sans-serif';
 g.fillStyle=css('--muted');g.textAlign='right';g.textBaseline='middle';g.fillText('valid %',L-6,H/2);
 if(!X||!pts.length)return;const bw=Math.max(1,(W-L-R)/Math.max(pts.length,1));
 for(const p of pts){const f=p.batch?p.valid/p.batch:(p.c_pf==null?0:1);g.fillStyle=f<.95?css('--bad'):css('--line');const h=(H-8)*f;g.globalAlpha=.75;g.fillRect(X(p.t)-bw/2,H-4-h,bw,h)}
 g.globalAlpha=1;
}
function stats(){
 const last=S[S.length-1];if(!last)return;
 $('now').textContent=last.c_pf==null?'timeout':last.c_pf.toFixed(3);
 $('delta').textContent=(zero==null||last.c_pf==null)?'–':((last.c_pf-zero>=0?'+':'')+(last.c_pf-zero).toFixed(3));
 $('sd').textContent=isFinite(last.sd_ff)?last.sd_ff.toFixed(0):'–';
 $('vf').textContent=last.batch?`${last.valid}/${last.batch}`:'–';
 $('vth').textContent=last.vth_v!=null?last.vth_v.toFixed(3):'–';
}
let raf=0;function redraw(){if(!raf)raf=requestAnimationFrame(()=>{raf=0;draw();stats()})}
document.querySelectorAll('#win button[data-s]').forEach(b=>b.onclick=()=>{win=+b.dataset.s;document.querySelectorAll('#win button[data-s]').forEach(x=>x.classList.toggle('on',x===b));redraw()});
$('pause').onclick=()=>{paused=!paused;$('pause').classList.toggle('on',paused);$('pause').textContent=paused?'Resume':'Pause';redraw()};
$('zero').onclick=()=>{const ok=view().filter(p=>p.c_pf!=null).slice(-8);if(ok.length){zero=ok.reduce((a,p)=>a+p.c_pf,0)/ok.length;redraw()}};
$('csv').onclick=()=>{const rows=['t_s,c_pf,sd_ff,valid,batch,sense_v,vth_v'].concat(S.map(s=>[s.t.toFixed(3),s.c_pf??'',s.sd_ff??'',s.valid??'',s.batch??'',s.sense_v??'',s.vth_v??''].join(',')));const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([rows.join('\n')],{type:'text/csv'}));a.download='ucap_cap.csv';a.click()};
addEventListener('resize',redraw);
const es=new EventSource('/events');
es.onmessage=e=>{const m=JSON.parse(e.data);
 if(m.type==='history'){S.push(...m.samples);redraw()}
 else if(m.type==='sample'){S.push(m);if(S.length>50000)S.splice(0,S.length-50000);if(!paused)redraw()}
 else if(m.type==='status'){$('status').textContent=m.text}
 else if(m.type==='log'){const el=$('log');el.textContent=(el.textContent+m.text+'\n').split('\n').slice(-12).join('\n');el.scrollTop=1e9}};
es.onerror=()=>{$('status').textContent='lost connection to cap_plot.py'};
</script></body></html>
"""


def make_handler(hub: Hub):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def do_GET(self):
            if self.path == '/':
                body = PAGE.encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path != '/events':
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            q, history, status = hub.subscribe()
            try:
                self._send({'type': 'status', 'text': status})
                self._send({'type': 'history', 'samples': history})
                while True:
                    try:
                        self._send(q.get(timeout=15))
                    except queue.Empty:
                        self.wfile.write(b': ping\n\n')
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                hub.unsubscribe(q)

        def _send(self, msg: dict) -> None:
            self.wfile.write(b'data: ' + json.dumps(msg).encode() + b'\n\n')
            self.wfile.flush()

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--port', help='serial device (default: first /dev/cu.usbmodem* or /dev/ttyACM*)')
    ap.add_argument('--http', type=int, default=8765, help='local HTTP port (default 8765)')
    ap.add_argument('--csv', help='append every sample to this CSV file')
    args = ap.parse_args()

    hub = Hub()
    threading.Thread(target=reader, args=(hub, args.port, args.csv), daemon=True).start()
    server = ThreadingHTTPServer(('127.0.0.1', args.http), make_handler(hub))
    server.daemon_threads = True
    print(f'uCap plot: http://localhost:{args.http}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    sys.exit(main())
