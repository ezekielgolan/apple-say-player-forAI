#!/usr/bin/env python3
"""Read Aloud player: speaks a text file with macOS `say`, with Play / Pause / Stop controls
on a local web page.

Usage:
  python3 readaloud.py FILE.txt        read a text file (opens the control page)
  some-command | python3 readaloud.py -   read text from standard input
  python3 readaloud.py --pause | --play | --stop | --status | --quit   control a running player
  add --no-browser to skip opening the page

One player runs at a time. Loading another text replaces what is loaded, so two readings
never overlap. The control page is at http://127.0.0.1:8765
"""
import json, os, re, subprocess, sys, threading, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765
SAY = os.environ.get("READALOUD_SAY", "say")
HERE = os.path.dirname(os.path.abspath(__file__))


def split_sentences(text):
    out = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        parts = re.split(r"(?<=[.!?])[\"”’)]*\s+(?=[A-Z0-9“\"(])", para)
        out.extend(p for p in parts if p.strip())
    return out


class Player:
    def __init__(self):
        self.lock = threading.RLock()
        self.sentences, self.idx, self.playing = [], 0, False
        self.proc, self.title, self.path, self.rate, self.gen = None, "", "", 175, 0
        threading.Thread(target=self._loop, daemon=True).start()

    def load(self, path, autoplay=True):
        text = open(path, encoding="utf-8", errors="replace").read()
        with self.lock:
            self._kill()
            self.sentences = split_sentences(text)
            self.idx, self.path, self.title = 0, path, os.path.basename(path)
            self.playing = autoplay and bool(self.sentences)

    def _kill(self):
        self.gen += 1
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()

    def play(self):
        with self.lock:
            if self.idx >= len(self.sentences):
                self.idx = 0
            self.playing = bool(self.sentences)

    def pause(self):
        with self.lock:
            self.playing = False
            self._kill()           # resumes from the start of the interrupted sentence

    def stop(self):
        with self.lock:
            self.playing = False
            self._kill()
            self.idx = 0

    def seek(self, i):
        with self.lock:
            self._kill()
            self.idx = max(0, min(int(i), max(len(self.sentences) - 1, 0)))

    def set_rate(self, r):
        with self.lock:
            self.rate = max(90, min(int(r), 360))
            self._kill()

    def state(self):
        with self.lock:
            n = len(self.sentences)
            words_left = sum(len(s.split()) for s in self.sentences[self.idx:])
            return {"title": self.title, "playing": self.playing, "idx": self.idx, "total": n, "rate": self.rate,
                    "sentence": self.sentences[self.idx] if self.idx < n else "",
                    "next": self.sentences[self.idx + 1] if self.idx + 1 < n else "",
                    "minutes_left": round(words_left / max(self.rate, 1), 1)}

    def _loop(self):
        while True:
            with self.lock:
                ready = self.playing and self.proc is None and self.idx < len(self.sentences)
                if ready:
                    gen = self.gen
                    self.proc = subprocess.Popen([SAY, "-r", str(self.rate), self.sentences[self.idx]])
                    proc = self.proc
            if not ready:
                time.sleep(0.05)
                continue
            proc.wait()
            with self.lock:
                if self.gen == gen:            # finished on its own, not interrupted
                    self.proc = None
                    self.idx += 1
                    if self.idx >= len(self.sentences):
                        self.playing = False


PLAYER = Player()

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Read Aloud</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light dark;--bg:#f6f5f1;--fg:#1d1d1b;--mut:#6b6a66;--card:#fff;--line:#dcdad3;--acc:#1f5f8b}
@media(prefers-color-scheme:dark){:root{--bg:#1b1b1a;--fg:#ecebe6;--mut:#a09f99;--card:#262624;--line:#3a3a37;--acc:#7fb6dc}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:28px 20px}
h1{font-size:15px;font-weight:600;color:var(--mut);margin:0 0 4px;letter-spacing:.02em}
#title{font-size:18px;font-weight:600;word-break:break-word;margin-bottom:18px}
.btns{display:flex;gap:10px;margin-bottom:10px}
button{flex:1;font:inherit;font-size:17px;font-weight:600;padding:16px 8px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button:active{transform:scale(.98)}button.on{background:var(--acc);border-color:var(--acc);color:#fff}
button:focus-visible,input:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.small button{font-size:14px;font-weight:500;padding:9px 6px}
#bar{width:100%;margin:14px 0 4px;accent-color:var(--acc)}
#meta{display:flex;justify-content:space-between;color:var(--mut);font-size:13px;font-variant-numeric:tabular-nums}
#now{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-top:18px;min-height:96px;font-size:17px}
#next{color:var(--mut);font-size:14px;margin-top:10px;padding:0 4px}
#status{font-size:13px;color:var(--mut);margin-top:16px}
label{font-size:13px;color:var(--mut);display:flex;align-items:center;gap:8px;margin-top:14px}
#rate{flex:1;accent-color:var(--acc)}
</style></head><body><main>
<h1>READ ALOUD</h1><div id="title">Nothing loaded</div>
<div class="btns"><button id="play">▶ Play</button><button id="pause">❚❚ Pause</button><button id="stop">■ Stop</button></div>
<div class="btns small"><button id="back">← Back one sentence</button><button id="fwd">Skip one sentence →</button></div>
<input id="bar" type="range" min="0" max="0" value="0" aria-label="Position">
<div id="meta"><span id="pos"></span><span id="left"></span></div>
<div id="now" aria-live="off"></div><div id="next"></div>
<label>Speed <input id="rate" type="range" min="120" max="300" step="5" value="175"><span id="ratev">175</span> wpm</label>
<div id="status">Space bar: play or pause. Pause resumes from the start of the sentence it interrupted. Stop returns to the beginning.</div>
</main><script>
const $=id=>document.getElementById(id);let s={},drag=false;
const post=(p)=>fetch(p,{method:'POST',headers:{'X-ReadAloud':'1'}}).then(poll);
$('play').onclick=()=>post('/play');$('pause').onclick=()=>post('/pause');$('stop').onclick=()=>post('/stop');
$('back').onclick=()=>post('/seek?i='+Math.max(0,s.idx-1));$('fwd').onclick=()=>post('/seek?i='+(s.idx+1));
$('bar').oninput=()=>{drag=true};$('bar').onchange=()=>{drag=false;post('/seek?i='+$('bar').value)};
$('rate').onchange=()=>post('/rate?r='+$('rate').value);$('rate').oninput=()=>{$('ratev').textContent=$('rate').value};
document.addEventListener('keydown',e=>{if(e.code==='Space'&&e.target.tagName!=='BUTTON'){e.preventDefault();post(s.playing?'/pause':'/play')}});
function poll(){return fetch('/state').then(r=>r.json()).then(d=>{s=d;
 $('title').textContent=d.title||'Nothing loaded';$('now').textContent=d.sentence||(d.total?'End of text.':'');
 $('next').textContent=d.next?'Next: '+d.next:'';$('bar').max=Math.max(d.total-1,0);if(!drag)$('bar').value=d.idx;
 $('pos').textContent=d.total?('Sentence '+Math.min(d.idx+1,d.total)+' of '+d.total):'';
 $('left').textContent=d.total?('about '+d.minutes_left+' min left'):'';
 $('play').classList.toggle('on',d.playing);$('pause').classList.toggle('on',!d.playing&&d.idx>0&&d.idx<d.total);
 if(document.activeElement!==$('rate')){$('rate').value=d.rate;$('ratev').textContent=d.rate}
 }).catch(()=>{$('title').textContent='Player is not running'})}
setInterval(poll,500);poll();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _local(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self._local():
            return self._send(403, "{}")
        if self.path == "/":
            return self._send(200, PAGE, "text/html")
        if self.path == "/state":
            return self._send(200, json.dumps(PLAYER.state()))
        self._send(404, "{}")

    def do_POST(self):
        # the custom header blocks requests from other web pages
        if not self._local() or self.headers.get("X-ReadAloud") != "1":
            return self._send(403, "{}")
        path, _, q = self.path.partition("?")
        arg = q.partition("=")[2]
        try:
            if path == "/play": PLAYER.play()
            elif path == "/pause": PLAYER.pause()
            elif path == "/stop": PLAYER.stop()
            elif path == "/seek": PLAYER.seek(arg)
            elif path == "/rate": PLAYER.set_rate(arg)
            elif path == "/load":
                n = int(self.headers.get("Content-Length", "0"))
                PLAYER.load(json.loads(self.rfile.read(n))["path"])
            elif path == "/quit":
                PLAYER.stop(); self._send(200, "{}"); os._exit(0)
            else:
                return self._send(404, "{}")
        except Exception as e:
            return self._send(400, json.dumps({"error": str(e)}))
        self._send(200, json.dumps(PLAYER.state()))


def already_running(path):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/load", data=json.dumps({"path": path}).encode(),
                                     headers={"X-ReadAloud": "1", "Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2)
        return True
    except Exception:
        return False


def control(cmd):
    try:
        if cmd == "status":
            r = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/state", timeout=2)
        else:
            r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/{cmd}", data=b"",
                                       headers={"X-ReadAloud": "1"}, method="POST"), timeout=2)
        print(r.read().decode())
    except Exception:
        print("Player is not running.")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--no-browser"]
    nobrowser = "--no-browser" in sys.argv
    if args and args[0] in ("--pause", "--play", "--stop", "--status", "--quit"):
        control(args[0][2:]); sys.exit(0)
    if args and args[0] == "-":
        path = os.path.join(HERE, "last-reading.txt")
        open(path, "w", encoding="utf-8").write(sys.stdin.read())
    else:
        path = os.path.abspath(args[0]) if args else None
    if path and already_running(path):
        print("Loaded into the running player.")
    else:
        subprocess.run(["killall", "say"], stderr=subprocess.DEVNULL)   # clear any stray reading
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        if path:
            PLAYER.load(path)
        print(f"Read Aloud player at http://127.0.0.1:{PORT}")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not nobrowser:
            webbrowser.open(f"http://127.0.0.1:{PORT}")
        while True:
            time.sleep(3600)
    if not nobrowser and path:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
