import json
import logging
import math
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import cv2

log = logging.getLogger(__name__)

PAGE = r"""<!DOCTYPE html>
<html lang="pl"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, user-scalable=no">
<meta name="theme-color" content="#111">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<title>Stop and Go</title>
<style>
  * { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
  body { margin:0; background:#111; color:#e5e5e5; font-family:system-ui, sans-serif;
         -webkit-user-select:none; user-select:none; }
  #banner { position:sticky; top:0; z-index:2; padding:16px 12px; text-align:center;
            font-size:28px; font-weight:800; letter-spacing:.04em; transition:background .2s; }
  #banner small { display:block; font-size:13px; font-weight:500; opacity:.85; letter-spacing:0; }
  .grey  { background:#3f3f46; } .green { background:#15803d; } .blue { background:#1d4ed8; }
  .amber { background:#b45309; } .red   { background:#b91c1c; } .black { background:#000; }
  .purple{ background:#6d28d9; }
  main { padding:10px 12px 28px; max-width:720px; margin:0 auto; }
  img  { width:100%; border-radius:8px; image-rendering:pixelated; background:#000; display:block; }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin:10px 0; }
  .m { background:#1f1f23; border-radius:8px; padding:8px; text-align:center; }
  .m b { display:block; font-size:20px; } .m span { font-size:12px; opacity:.7; }
  .btns { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin:12px 0; }
  button { border:0; border-radius:12px; padding:22px 0; font-size:24px; font-weight:800; color:#fff;
           touch-action:manipulation; }
  button:active { transform:scale(.97); }
  #start { background:#16a34a; } #stop { background:#dc2626; }
  .wide { width:100%; padding:14px 0; font-size:17px; margin-top:4px; }
  #toManual { background:#1d4ed8; } #toAuto { background:#52525b; }
  .pad { display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:12px auto; max-width:330px; }
  .pad button { padding:0; height:92px; font-size:38px; background:#27272a; touch-action:none; }
  .pad button.on { background:#2563eb; }
  .pad .hole { visibility:hidden; }
  #halt { background:#b91c1c; font-size:26px; }
  details { background:#1f1f23; border-radius:8px; padding:10px 12px; margin-top:10px; }
  summary { font-weight:700; }
  label { display:block; margin:12px 0 4px; font-size:14px; }
  input[type=range] { width:100%; }
  #save, #gsave, #asave { background:#2563eb; padding:12px 0; font-size:16px; width:100%; margin-top:12px; }
  input[type=checkbox] { transform:scale(1.4); margin-right:8px; }
  .note { font-size:12px; opacity:.65; margin-top:10px; line-height:1.4; }
  #sim { display:none; background:#7c3aed; color:#fff; font-size:12px; padding:2px 8px;
         border-radius:6px; margin-left:6px; vertical-align:middle; }
  .hidden { display:none; }
</style></head>
<body>
<div id="banner" class="grey">ŁĄCZENIE…<small>&nbsp;</small></div>
<main>
  <img id="cam" alt="podgląd kamery">
  <div class="grid">
    <div class="m"><b id="d">–</b><span>dystans [m]</span></div>
    <div class="m"><b id="v">–</b><span>prędkość</span></div>
    <div class="m"><b id="fps">–</b><span>FPS</span></div>
    <div class="m"><b id="dc">–</b><span>kamera [m]</span></div>
    <div class="m"><b id="ds">–</b><span>sonar [m]</span></div>
    <div class="m"><b id="src">–</b><span>sterowanie</span></div>
  </div>

  <section id="auto">
    <div class="btns">
      <button id="start">START</button>
      <button id="stop">STOP</button>
    </div>
    <button id="toManual" class="wide">Tryb ręczny</button>
  </section>

  <section id="manual" class="hidden">
    <div class="pad" oncontextmenu="return false">
      <button class="hole"></button><button data-dir="up">&#9650;</button><button class="hole"></button>
      <button data-dir="left">&#9664;</button><button id="halt">&#9632;</button><button data-dir="right">&#9654;</button>
      <button class="hole"></button><button data-dir="down">&#9660;</button><button class="hole"></button>
    </div>
    <label>Prędkość: <b id="lspeed"></b> limitu</label>
    <input id="rspeed" type="range" min="0.2" max="1.0" step="0.05" value="0.6">
    <button id="toAuto" class="wide">Wyjdź z trybu ręcznego</button>
    <p class="note">Robot jedzie tylko, dopóki trzymasz strzałkę. Jazda do przodu jest blokowana,
    gdy przeszkoda jest bliżej niż próg STOP. Do tyłu robot nic nie widzi - cofaj ostrożnie. Obrót w miejscu zawsze idzie pełną mocą.</p>
  </section>

  <details id="adet">
    <summary>Omijanie przeszkód</summary>
    <label><input id="aon" type="checkbox"> omijaj przeszkody (tryb AUTO)</label>
    <label>Czekaj przed omijaniem: <b id="law"></b> s</label>
    <input id="aw" type="range" min="0.5" max="15" step="0.5">
    <label>Długość kroku obrotu: <b id="las"></b> s</label>
    <input id="as" type="range" min="0.1" max="1.0" step="0.05">
    <label>Wolna droga od: <b id="lac"></b> m</label>
    <input id="ac" type="range" min="0.5" max="2.0" step="0.05">
    <label><input id="aret" type="checkbox"> po ominięciu wróć na pierwotny kierunek</label>
    <label>Jazda obok przeszkody przed powrotem: <b id="lap"></b> s</label>
    <input id="ap" type="range" min="0.3" max="6" step="0.1">
    <button id="asave">Zapisz omijanie</button>
    <p class="note">Robot staje przed przeszkodą, czeka podany czas (jak w Stop and Go), potem cofa się
    trochę i obraca krokami w lewo (a jeśli tam nic - w prawo), aż sonar zobaczy wolną drogę,
    obraca się jeszcze o 2 kroki na szerokość robota i jedzie obok przeszkody. Potem obraca się
    z powrotem o tyle samo kroków, więc jedzie dalej w pierwotnym kierunku (równolegle do starej trasy).
    Jeśli po powrocie znowu trafia w przeszkodę - wydłuż czas jazdy obok niej.
    Ustaw długość kroku tak, żeby jeden krok obracał robota o ok. 25-30 stopni.</p>
  </details>

  <details id="gdet">
    <summary>Linie pomocnicze (szerokość robota)</summary>
    <label><input id="gon" type="checkbox"> pokazuj linie na podglądzie</label>
    <label>Wysokość kamery nad podłogą: <b id="lgh"></b> cm</label>
    <input id="gh" type="range" min="3" max="60" step="0.5">
    <label>Pochylenie kamery w dół: <b id="lgt"></b>&deg;</label>
    <input id="gt" type="range" min="-15" max="60" step="0.5">
    <label>Kamera cofnięta od przodu robota: <b id="lgo"></b> cm</label>
    <input id="go" type="range" min="0" max="50" step="0.5">
    <label>Szerokość robota: <b id="lgw"></b> cm</label>
    <input id="gw" type="range" min="10" max="100" step="1">
    <label>Zapas z każdej strony: <b id="lgm"></b> cm</label>
    <input id="gm" type="range" min="0" max="30" step="1">
    <button id="gsave">Zapisz linie</button>
    <p class="note">Naklej na podłodze dwie taśmy wzdłuż boków robota i poprzeczną 1 m przed nim.
    Przesuwaj suwaki (najpierw wysokość - zmierz ją linijką, potem pochylenie), aż zielone linie
    i biała kreska 1 m pokryją się z taśmą. Czerwona kreska = próg STOP, pomarańczowa = SLOWING.</p>
  </details>

  <details>
    <summary>Progi odległości <span id="sim">SYMULACJA</span></summary>
    <label>Zatrzymanie (STOP): <b id="lstop"></b> m</label>
    <input id="rstop" type="range" min="0.2" max="1.0" step="0.05">
    <label>Zwalnianie (SLOWING): <b id="lslow"></b> m</label>
    <input id="rslow" type="range" min="0.4" max="2.5" step="0.05">
    <button id="save">Zapisz progi</button>
  </details>
  <p class="note">Robot uruchomiony z telefonu zatrzyma się sam, jeśli zamkniesz tę stronę,
  przełączysz aplikację albo stracisz połączenie. Fizyczny przycisk: krótko = START/STOP,
  3-10 s = tryb ręczny, 10 s = wyłączenie.</p>
</main>
<script>
const tok = new URLSearchParams(location.search).get('token') || '';
const q = tok ? '?token=' + encodeURIComponent(tok) : '';
const $ = id => document.getElementById(id);
const cam = $('cam');
function reloadStream(){ cam.src = '/stream.mjpg' + q + (q ? '&' : '?') + 't=' + Date.now(); }
reloadStream();

async function api(path, body){
  const r = await fetch(path + q, { method:'POST', headers:{'Content-Type':'application/json'},
                                    body: JSON.stringify(body || {}), cache:'no-store' });
  if (!r.ok) throw new Error(r.status);
  return r.json();
}
const fmt = x => (x === null || x === undefined) ? '–' : Number(x).toFixed(2);
let slidersInit = false, guidesInit = false, avoidInit = false;

function render(s){
  const b = $('banner');
  let cls = 'grey', txt = 'ROZBROJONY', sub = '';
  const manual = s.mode === 'MANUAL';
  if (s.hold === 2)              { cls = 'black';  txt = 'ZARAZ WYŁĄCZENIE'; sub = 'puść przycisk, aby anulować'; }
  else if (s.hold === 1)         { cls = 'purple'; txt = 'PUŚĆ = ZMIANA TRYBU'; sub = 'trzymaj do 10 s = wyłączenie'; }
  else if (s.sonar_fault)        { cls = 'red';    txt = 'AWARIA SONARU'; }
  else if (manual && s.blocked)  { cls = 'red';    txt = 'PRZESZKODA'; sub = 'jazda do przodu zablokowana'; }
  else if (manual)               { cls = 'blue';   txt = 'TRYB RĘCZNY'; sub = s.drive && s.drive !== 'stop' ? 'jazda: ' + ({up:'przód', down:'tył', left:'w lewo', right:'w prawo'}[s.drive] || s.drive) : 'trzymaj strzałkę, aby jechać'; }
  else if (!s.armed)             { cls = 'grey';   txt = 'ROZBROJONY'; sub = 'naciśnij START'; }
  else if (['BACKUP','SCAN','EXTRA','PASS','RETURN'].includes(s.avoid_phase))
                                 { cls = 'purple'; txt = 'OMIJA'; sub = {BACKUP:'cofa się', SCAN:'szuka wolnej drogi', EXTRA:'obraca się na szerokość robota', PASS:'mija przeszkodę', RETURN:'wraca na pierwotny kierunek'}[s.avoid_phase]; }
  else if (s.avoid_phase === 'GIVEUP') { cls = 'red'; txt = 'BRAK DROGI'; sub = 'ponowna próba za chwilę'; }
  else if (s.state === 'STOP' && s.avoid_phase === 'WAIT' && s.avoid_eta !== null)
                                 { cls = 'red';    txt = 'STOP'; sub = 'omijanie za ' + Math.ceil(s.avoid_eta) + ' s'; }
  else if (s.state === 'DRIVING'){ cls = 'green';  txt = 'JEDZIE'; }
  else if (s.state === 'SLOWING'){ cls = 'amber';  txt = 'ZWALNIA'; }
  else if (s.state === 'STOP')   { cls = 'red';    txt = 'STOP'; }
  if (!sub) sub = s.armed ? 'uzbrojony (' + s.source + ')' : '';
  b.className = cls;
  b.innerHTML = txt + '<small>' + (s.live ? 'silniki AKTYWNE' : 'symulacja') + (sub ? ' · ' + sub : '') + '</small>';
  $('auto').classList.toggle('hidden', manual);
  $('manual').classList.toggle('hidden', !manual);
  $('d').textContent = fmt(s.d);
  $('dc').textContent = fmt(s.d_cam);
  $('ds').textContent = s.sonar_fault ? 'AWARIA' : fmt(s.d_sonar);
  $('v').textContent = Math.round((s.cmd || 0) * 100) + '%';
  $('fps').textContent = s.fps ? s.fps.toFixed(0) : '–';
  $('src').textContent = manual ? 'ręcznie' : (s.source || '–');
  $('sim').style.display = s.live ? 'none' : 'inline';
  if (!avoidInit && s.avoid) {
    $('aon').checked = s.avoid.enabled; $('aw').value = s.avoid.wait_s;
    $('as').value = s.avoid.step_s; $('ac').value = s.avoid.clear_m;
    $('aret').checked = s.avoid.return_heading; $('ap').value = s.avoid.pass_s; avoidInit = true; showAvoid();
  }
  if (!guidesInit && s.guides) {
    const g = s.guides;
    $('gon').checked = g.enabled; $('gh').value = g.cam_height_m * 100; $('gt').value = g.tilt_deg;
    $('go').value = g.cam_offset_m * 100; $('gw').value = g.robot_width_m * 100;
    $('gm').value = g.margin_m * 100; guidesInit = true; showGuides();
  }
  if (!slidersInit && s.d_stop) {
    $('rstop').value = s.d_stop; $('rslow').value = s.d_slow; slidersInit = true; showSliders();
  }
}
function showSliders(){ $('lstop').textContent = Number($('rstop').value).toFixed(2);
                        $('lslow').textContent = Number($('rslow').value).toFixed(2);
                        $('lspeed').textContent = Math.round(Number($('rspeed').value) * 100) + '%'; }
['rstop','rslow','rspeed'].forEach(id => $(id).oninput = showSliders); showSliders();

// --- linie pomocnicze: podgląd na żywo podczas przesuwania suwaków ---
function guidesData(save){
  return { enabled: $('gon').checked, cam_height_m: $('gh').value / 100, tilt_deg: Number($('gt').value),
           cam_offset_m: $('go').value / 100, robot_width_m: $('gw').value / 100,
           margin_m: $('gm').value / 100, save: save };
}
function showGuides(){
  $('lgh').textContent = Number($('gh').value).toFixed(1); $('lgt').textContent = Number($('gt').value).toFixed(1);
  $('lgo').textContent = Number($('go').value).toFixed(1); $('lgw').textContent = $('gw').value;
  $('lgm').textContent = $('gm').value;
}
let gTimer = null;
function liveGuides(){
  showGuides(); clearTimeout(gTimer);
  gTimer = setTimeout(() => api('/api/guides', guidesData(false)).catch(()=>{}), 150);
}
['gh','gt','go','gw','gm'].forEach(id => $(id).oninput = liveGuides);
$('gon').onchange = liveGuides;
$('gsave').onclick = () => api('/api/guides', guidesData(true))
                          .then(s => { guidesInit = false; render(s); }).catch(()=>{});

// --- omijanie: zmiany działają od razu, "Zapisz" zapamiętuje po restarcie ---
function avoidData(save){
  return { enabled: $('aon').checked, wait_s: Number($('aw').value), step_s: Number($('as').value),
           clear_m: Number($('ac').value), return_heading: $('aret').checked,
           pass_s: Number($('ap').value), save: save };
}
function showAvoid(){
  $('law').textContent = Number($('aw').value).toFixed(1); $('las').textContent = Number($('as').value).toFixed(2);
  $('lac').textContent = Number($('ac').value).toFixed(2);
  $('lap').textContent = Number($('ap').value).toFixed(1);
}
let aTimer = null;
function liveAvoid(){
  showAvoid(); clearTimeout(aTimer);
  aTimer = setTimeout(() => api('/api/avoid', avoidData(false)).catch(()=>{}), 150);
}
['aw','as','ac','ap'].forEach(id => $(id).oninput = liveAvoid);
$('aon').onchange = liveAvoid; $('aret').onchange = liveAvoid;
$('asave').onclick = () => api('/api/avoid', avoidData(true))
                          .then(s => { avoidInit = false; render(s); }).catch(()=>{});

let busy = false, fails = 0;
async function tick(){
  if (document.hidden || busy) return;          // ukryta karta = brak heartbeatu = stop
  busy = true;
  try { render(await api('/api/heartbeat')); fails = 0; }
  catch(e){ if (++fails >= 3){ const b = $('banner'); b.className = 'black';
            b.innerHTML = 'BRAK POŁĄCZENIA<small>robot sam się zatrzyma</small>'; } }
  busy = false;
}
setInterval(tick, 300);

// --- jazda ręczna: robot jedzie tylko, dopóki palec trzyma strzałkę ---
let driveDir = null, driveTimer = null, activeBtn = null;
function sendDrive(){
  api('/api/drive', { dir: driveDir || 'stop', speed: Number($('rspeed').value) })
    .then(render).catch(()=>{});
}
function startDrive(btn){
  activeBtn = btn; btn.classList.add('on');
  driveDir = btn.dataset.dir; sendDrive();
  clearInterval(driveTimer); driveTimer = setInterval(sendDrive, 150);
}
function stopDrive(){
  if (activeBtn) activeBtn.classList.remove('on');
  activeBtn = null; driveDir = null;
  clearInterval(driveTimer); driveTimer = null; sendDrive();
}
document.querySelectorAll('[data-dir]').forEach(btn => {
  btn.addEventListener('pointerdown', e => { e.preventDefault();
    btn.setPointerCapture(e.pointerId); startDrive(btn); });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(ev =>
    btn.addEventListener(ev, () => { if (activeBtn === btn) stopDrive(); }));
});
$('halt').onclick = stopDrive;
document.addEventListener('visibilitychange', () => {
  if (document.hidden) stopDrive(); else reloadStream();
});

$('start').onclick    = () => api('/api/arm').then(render).catch(()=>{});
$('stop').onclick     = () => api('/api/disarm').then(render).catch(()=>{});
$('toManual').onclick = () => api('/api/manual', { on: true }).then(render).catch(()=>{});
$('toAuto').onclick   = () => { stopDrive(); api('/api/manual', { on: false }).then(render).catch(()=>{}); };
$('save').onclick     = () => api('/api/config', { d_stop: Number($('rstop').value),
                                                    d_slow: Number($('rslow').value) })
                               .then(s => { slidersInit = false; render(s); }).catch(()=>{});
</script>
</body></html>"""


class WebPanel:
    """Panel na telefon/laptop: baner stanu, podgląd, START/STOP, tryb ręczny, progi.
    http://<adres-pi>:<port>/  (opcjonalnie ?token=...)"""

    def __init__(self, port=8080, token=None, quality=70, max_fps=15):
        self.port = port
        self.token = token
        self.quality = quality
        self.min_interval = 1.0 / max_fps
        self._cond = threading.Condition()
        self._jpeg = None
        self._seq = 0
        self.clients = 0
        self._status = {}
        self._commands = []
        self._config = None
        self._last_hb = None
        self._drive = ("stop", 0.0, 0.0)          # (kierunek, prędkość, czas polecenia)
        self._guides = None                       # nowe ustawienia linii pomocniczych
        self._avoid = None                        # nowe ustawienia omijania

        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _authorized(self, query):
                if not panel.token:
                    return True
                return parse_qs(query).get("token", [""])[0] == panel.token

            def _json(self, obj, code=200):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlparse(self.path)
                if not self._authorized(url.query):
                    self.send_error(403, "Zły token")
                    return
                if url.path == "/":
                    body = PAGE.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif url.path == "/stream.mjpg":
                    panel._serve_stream(self)
                elif url.path == "/snapshot.jpg":
                    panel._serve_snapshot(self)
                elif url.path == "/api/status":
                    self._json(panel.get_status())
                else:
                    self.send_error(404)

            def do_POST(self):
                url = urlparse(self.path)
                if not self._authorized(url.query):
                    self.send_error(403, "Zły token")
                    return
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    data = {}
                if url.path == "/api/heartbeat":
                    panel._last_hb = time.monotonic()
                elif url.path == "/api/arm":
                    panel._last_hb = time.monotonic()
                    panel._push("arm")
                elif url.path == "/api/disarm":
                    panel._push("disarm")
                elif url.path == "/api/shutdown":
                    panel._push("shutdown")
                elif url.path == "/api/config":
                    with panel._cond:
                        panel._config = data
                elif url.path == "/api/avoid":
                    with panel._cond:
                        panel._avoid = data
                elif url.path == "/api/guides":
                    with panel._cond:
                        panel._guides = data
                elif url.path == "/api/manual":
                    panel._push("manual_on" if data.get("on") else "manual_off")
                elif url.path == "/api/drive":
                    direction = data.get("dir", "stop")
                    if direction not in ("up", "down", "left", "right", "stop"):
                        direction = "stop"
                    try:
                        speed = float(data.get("speed", 0.6))
                    except (TypeError, ValueError):
                        speed = 0.6
                    now = time.monotonic()
                    with panel._cond:
                        panel._drive = (direction, speed, now)
                    panel._last_hb = now
                else:
                    self.send_error(404)
                    return
                self._json(panel.get_status())

        self._httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        suffix = f"/?token={token}" if token else "/"
        log.info("Panel: http://%s.local:%d%s", socket.gethostname(), port, suffix)

    # --- komunikacja z pętlą główną -------------------------------------
    def _push(self, cmd):
        with self._cond:
            self._commands.append(cmd)

    def pop_commands(self):
        with self._cond:
            cmds, self._commands = self._commands, []
        return cmds

    def pop_config(self):
        with self._cond:
            cfg, self._config = self._config, None
        return cfg

    def seconds_since_heartbeat(self):
        hb = self._last_hb
        return math.inf if hb is None else time.monotonic() - hb

    def pop_avoid(self):
        with self._cond:
            a, self._avoid = self._avoid, None
        return a

    def pop_guides(self):
        with self._cond:
            g, self._guides = self._guides, None
        return g

    def get_drive(self):
        """Ostatnie polecenie jazdy ręcznej: (kierunek, prędkość 0-1, wiek w s)."""
        with self._cond:
            direction, speed, t = self._drive
        return direction, speed, time.monotonic() - t

    def set_status(self, **status):
        with self._cond:
            self._status = status

    def get_status(self):
        with self._cond:
            return dict(self._status)

    # --- obraz ------------------------------------------------------------
    def wants_frame(self):
        return self.clients > 0

    def update(self, frame_bgr):
        ok, buf = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        if not ok:
            return
        with self._cond:
            self._jpeg = buf.tobytes()
            self._seq += 1
            self._cond.notify_all()

    def _serve_stream(self, h):
        h.send_response(200)
        h.send_header("Cache-Control", "no-cache, private")
        h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
        h.end_headers()
        with self._cond:
            self.clients += 1
        last = -1
        try:
            while True:
                with self._cond:
                    self._cond.wait_for(lambda: self._seq != last, timeout=2.0)
                    if self._seq == last or self._jpeg is None:
                        continue
                    jpeg, last = self._jpeg, self._seq
                h.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\nContent-Length: "
                              + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                time.sleep(self.min_interval)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with self._cond:
                self.clients -= 1

    def _serve_snapshot(self, h):
        with self._cond:
            jpeg = self._jpeg
        if jpeg is None:
            h.send_error(503, "Brak klatki - otwórz najpierw podgląd")
            return
        h.send_response(200)
        h.send_header("Content-Type", "image/jpeg")
        h.send_header("Content-Length", str(len(jpeg)))
        h.end_headers()
        h.wfile.write(jpeg)

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()
