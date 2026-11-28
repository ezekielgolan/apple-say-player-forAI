#!/usr/bin/env python3
"""Read Aloud player: speaks a text file with macOS `say`, with Play / Pause / Stop controls
on a local web page.

Usage:
  python3 readaloud.py FILE.txt        read a text file (opens the control page)
  some-command | python3 readaloud.py -   read text from standard input
  python3 readaloud.py --pause | --play | --stop | --status | --quit   control a running player
  python3 readaloud.py --bookmark      bookmark the sentence being read
  python3 readaloud.py --export        print the bookmarked sentences
  add --no-browser to skip opening the page, --paused to load without speaking,
  --at N to start at sentence N

One player runs at a time. Loading another text replaces what is loaded, so two readings
never overlap. The control page is at http://127.0.0.1:8765
"""
import hashlib, json, os, re, subprocess, sys, threading, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765
SAY = os.environ.get("READALOUD_SAY", "say")
HERE = os.path.dirname(os.path.abspath(__file__))
BOOKMARK_FILE = os.environ.get("READALOUD_BOOKMARKS", os.path.expanduser("~/.apple-say-player/bookmarks.json"))


def load_store():
    try:
        return json.load(open(BOOKMARK_FILE, encoding="utf-8"))
    except Exception:
        return {}


def save_store(store):
    os.makedirs(os.path.dirname(BOOKMARK_FILE), exist_ok=True)
    tmp = BOOKMARK_FILE + ".tmp"
    json.dump(store, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, BOOKMARK_FILE)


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
        self.key, self.marks = "", {}      # marks: sentence index -> sentence text
        threading.Thread(target=self._loop, daemon=True).start()

    def load(self, path, autoplay=True, at=0):
        text = open(path, encoding="utf-8", errors="replace").read()
        with self.lock:
            self._kill()
            self.sentences = split_sentences(text)
            self.idx, self.path, self.title = 0, path, os.path.basename(path)
            # bookmarks belong to the text itself, so they survive reloads and renamed files
            self.key = hashlib.sha1("\n".join(self.sentences).encode("utf-8")).hexdigest()
            saved = load_store().get(self.key, {}).get("marks", {})
            self.marks = {int(i): t for i, t in saved.items() if int(i) < len(self.sentences)}
            self.idx = max(0, min(int(at), max(len(self.sentences) - 1, 0)))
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

    def _save_marks(self):
        store = load_store()
        if self.marks:
            store[self.key] = {"title": self.title, "marks": {str(i): t for i, t in sorted(self.marks.items())}}
        else:
            store.pop(self.key, None)
        save_store(store)

    def bookmark(self):
        with self.lock:
            if self.idx < len(self.sentences):
                self.marks[self.idx] = self.sentences[self.idx]
                self._save_marks()

    def unbookmark(self, i):
        with self.lock:
            if self.marks.pop(int(i), None) is not None:
                self._save_marks()

    def clear_bookmarks(self):
        with self.lock:
            self.marks = {}
            self._save_marks()

    def export_text(self):
        with self.lock:
            return "\n\n".join(t for _, t in sorted(self.marks.items())) + ("\n" if self.marks else "")

    def state(self):
        with self.lock:
            n = len(self.sentences)
            words_left = sum(len(s.split()) for s in self.sentences[self.idx:])
            return {"title": self.title, "playing": self.playing, "idx": self.idx, "total": n, "rate": self.rate,
                    "sentence": self.sentences[self.idx] if self.idx < n else "",
                    "next": self.sentences[self.idx + 1] if self.idx + 1 < n else "",
                    "minutes_left": round(words_left / max(self.rate, 1), 1),
                    "bookmarked": self.idx in self.marks,
                    "bookmarks": [{"i": i, "text": t} for i, t in sorted(self.marks.items())]}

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
#nowrow{display:flex;align-items:flex-start;gap:8px;margin-top:18px}
#now{flex:1;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;min-height:96px;font-size:17px}
#ribbon{flex:0 0 30px;color:#ff1f8e;visibility:hidden;margin-top:-4px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.25))}
#ribbon.show{visibility:visible}
.small #mark{flex:0 0 58px;display:flex;align-items:center;justify-content:center;padding:7px 6px}
.small #mark.on{color:#ff1f8e;border-color:#ff1f8e;background:var(--card)}
#menu{position:fixed;display:none;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:5px;box-shadow:0 6px 24px rgba(0,0,0,.22);z-index:10;min-width:200px}
#menu button{display:block;width:100%;text-align:left;font-size:14px;font-weight:500;padding:9px 12px;border:0;border-radius:7px;background:none}
#menu button:hover{background:var(--bg)}
#bml{margin-top:20px;border-top:1px solid var(--line);padding-top:12px}
#bml summary{cursor:pointer;font-size:14px;font-weight:600;color:var(--mut)}
.bm{display:flex;gap:8px;align-items:flex-start;padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}
.bm .go{flex:1;text-align:left;font-size:14px;font-weight:400;padding:2px 4px;border:0;background:none;border-radius:6px}
.bm .go b{color:#ff1f8e;font-weight:600;margin-right:6px;font-variant-numeric:tabular-nums}
.bm .x{flex:0 0 auto;font-size:13px;font-weight:500;padding:3px 9px;border-radius:7px}
#bmact{display:flex;gap:8px;margin-top:12px}#bmact button{flex:0 0 auto;font-size:13px;font-weight:500;padding:7px 12px;border-radius:8px}
#empty{font-size:13px;color:var(--mut);padding:8px 0}
#next{color:var(--mut);font-size:14px;margin-top:10px;padding:0 4px}
#status{font-size:13px;color:var(--mut);margin-top:16px}
label{font-size:13px;color:var(--mut);display:flex;align-items:center;gap:8px;margin-top:14px}
#rate{flex:1;accent-color:var(--acc)}
</style></head><body><main>
<h1>READ ALOUD</h1><div id="title">Nothing loaded</div>
<div class="btns"><button id="play">▶ Play</button><button id="pause">❚❚ Pause</button><button id="stop">■ Stop</button></div>
<div class="btns small"><button id="back">← Back one sentence</button>
<button id="mark" title="Bookmark this sentence. Right-click to export." aria-label="Bookmark this sentence"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M6 2.5h12a1 1 0 0 1 1 1V22l-7-5-7 5V3.5a1 1 0 0 1 1-1z" fill="currentColor"/></svg></button>
<button id="fwd">Skip one sentence →</button></div>
<input id="bar" type="range" min="0" max="0" value="0" aria-label="Position">
<div id="meta"><span id="pos"></span><span id="left"></span></div>
<div id="nowrow"><div id="now" aria-live="off"></div><div id="ribbon" title="Bookmarked"><svg viewBox="0 0 24 34" width="30" height="42" aria-label="Bookmarked"><path d="M2 0h20v34l-10-8-10 8z" fill="currentColor"/></svg></div></div><div id="next"></div>
<label>Speed <input id="rate" type="range" min="120" max="300" step="5" value="175"><span id="ratev">175</span> wpm</label>
<details id="bml" open><summary id="bmsum">Bookmarks</summary><div id="list"></div>
<div id="bmact"><button id="exp">Export bookmarks</button><button id="clear">Erase all</button></div></details>
<div id="menu" role="menu"><button id="mexp" role="menuitem">Export bookmarks…</button><button id="mclear" role="menuitem">Erase all bookmarks</button></div>
<div id="status">Space bar: play or pause. Pause resumes from the start of the sentence it interrupted. Stop returns to the beginning. Bookmarks are kept with the text and return whenever it is loaded again.</div>
</main><script>
const $=id=>document.getElementById(id);let s={},drag=false;
const post=(p)=>fetch(p,{method:'POST',headers:{'X-ReadAloud':'1'}}).then(poll);
$('play').onclick=()=>post('/play');$('pause').onclick=()=>post('/pause');$('stop').onclick=()=>post('/stop');
$('back').onclick=()=>post('/seek?i='+Math.max(0,s.idx-1));$('fwd').onclick=()=>post('/seek?i='+(s.idx+1));
$('bar').oninput=()=>{drag=true};$('bar').onchange=()=>{drag=false;post('/seek?i='+$('bar').value)};
$('rate').onchange=()=>post('/rate?r='+$('rate').value);$('rate').oninput=()=>{$('ratev').textContent=$('rate').value};
document.addEventListener('keydown',e=>{if(e.code==='Space'&&e.target.tagName!=='BUTTON'){e.preventDefault();post(s.playing?'/pause':'/play')}});
const esc=t=>t.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));let lastB='',armed=0;
$('mark').onclick=()=>post('/bookmark');
const menu=$('menu'),hide=()=>{menu.style.display='none'};
$('mark').addEventListener('contextmenu',e=>{e.preventDefault();menu.style.display='block';
 menu.style.left=Math.min(e.clientX,innerWidth-215)+'px';menu.style.top=Math.min(e.clientY,innerHeight-95)+'px'});
document.addEventListener('click',e=>{if(!menu.contains(e.target))hide()});document.addEventListener('keydown',e=>{if(e.key==='Escape')hide()});
const doExport=()=>{hide();if(s.bookmarks&&s.bookmarks.length)location.href='/export'};
const doClear=btn=>{if(Date.now()-armed<4000){armed=0;hide();post('/clearbookmarks')}else{armed=Date.now();btn.textContent='Click again to erase all'}};
$('exp').onclick=doExport;$('mexp').onclick=doExport;$('clear').onclick=()=>doClear($('clear'));$('mclear').onclick=e=>{e.stopPropagation();doClear($('mclear'))};
function renderB(b){const j=JSON.stringify(b);if(j===lastB)return;lastB=j;armed=0;$('clear').textContent='Erase all';$('mclear').textContent='Erase all bookmarks';
 $('bmsum').textContent='Bookmarks ('+b.length+')';$('bmact').style.display=b.length?'flex':'none';
 $('list').innerHTML=b.length?b.map(m=>'<div class="bm"><button class="go" data-i="'+m.i+'" title="Go to this sentence"><b>'+(m.i+1)+'</b>'+esc(m.text)+'</button><button class="x" data-x="'+m.i+'" aria-label="Erase bookmark '+(m.i+1)+'">Erase</button></div>').join(''):'<div id="empty">No bookmarks yet. Press the bookmark button while a sentence is showing.</div>'}
$('list').onclick=e=>{const g=e.target.closest('[data-i]'),x=e.target.closest('[data-x]');if(x)post('/unbookmark?i='+x.dataset.x);else if(g)post('/seek?i='+g.dataset.i)};
function poll(){return fetch('/state').then(r=>r.json()).then(d=>{s=d;
 $('title').textContent=d.title||'Nothing loaded';$('now').textContent=d.sentence||(d.total?'End of text.':'');
 $('next').textContent=d.next?'Next: '+d.next:'';$('bar').max=Math.max(d.total-1,0);if(!drag)$('bar').value=d.idx;
 $('pos').textContent=d.total?('Sentence '+Math.min(d.idx+1,d.total)+' of '+d.total):'';
 $('left').textContent=d.total?('about '+d.minutes_left+' min left'):'';
 $('ribbon').classList.toggle('show',!!d.bookmarked);$('mark').classList.toggle('on',!!d.bookmarked);renderB(d.bookmarks||[]);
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
        if self.path == "/export":
            data = PLAYER.export_text().encode("utf-8")
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(PLAYER.title or "reading")[0]).strip("-") or "reading"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{name}-bookmarks.txt"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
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
            elif path == "/bookmark": PLAYER.bookmark()
            elif path == "/unbookmark": PLAYER.unbookmark(arg)
            elif path == "/clearbookmarks": PLAYER.clear_bookmarks()
            elif path == "/load":
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n))
                PLAYER.load(body["path"], body.get("autoplay", True), body.get("at", 0))
            elif path == "/quit":
                PLAYER.stop(); self._send(200, "{}"); os._exit(0)
            else:
                return self._send(404, "{}")
        except Exception as e:
            return self._send(400, json.dumps({"error": str(e)}))
        self._send(200, json.dumps(PLAYER.state()))


def already_running(path, autoplay=True, at=0):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/load",
                                     data=json.dumps({"path": path, "autoplay": autoplay, "at": at}).encode(),
                                     headers={"X-ReadAloud": "1", "Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2)
        return True
    except Exception:
        return False


def control(cmd):
    try:
        if cmd in ("status", "export"):
            r = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/" + ("state" if cmd == "status" else "export"), timeout=2)
        else:
            r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/{cmd}", data=b"",
                                       headers={"X-ReadAloud": "1"}, method="POST"), timeout=2)
        print(r.read().decode())
    except Exception:
        print("Player is not running.")


if __name__ == "__main__":
    argv = sys.argv[1:]
    at = 0
    if "--at" in argv:                      # --at N starts at sentence N (1 = first)
        k = argv.index("--at"); at = max(int(argv[k + 1]) - 1, 0); del argv[k:k + 2]
    autoplay = "--paused" not in argv
    nobrowser = "--no-browser" in argv
    args = [a for a in argv if a not in ("--no-browser", "--paused")]
    if args and args[0] in ("--pause", "--play", "--stop", "--status", "--quit", "--bookmark", "--export"):
        control(args[0][2:]); sys.exit(0)
    if args and args[0] == "-":
        path = os.path.join(HERE, "last-reading.txt")
        open(path, "w", encoding="utf-8").write(sys.stdin.read())
    else:
        path = os.path.abspath(args[0]) if args else None
    if path and already_running(path, autoplay, at):
        print("Loaded into the running player.")
    else:
        subprocess.run(["killall", "say"], stderr=subprocess.DEVNULL)   # clear any stray reading
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        if path:
            PLAYER.load(path, autoplay, at)
        print(f"Read Aloud player at http://127.0.0.1:{PORT}")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not nobrowser:
            webbrowser.open(f"http://127.0.0.1:{PORT}")
        while True:
            time.sleep(3600)
    if not nobrowser and path:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
