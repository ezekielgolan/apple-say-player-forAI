#!/usr/bin/env python3
"""Read Aloud player: speaks text with macOS `say`, with Play / Pause / Stop controls
on a local web page.

Usage:
  python3 readaloud.py FILE.txt        read a text file (opens the control page)
  some-command | python3 readaloud.py -   read text from standard input
  python3 readaloud.py --pause | --play | --stop | --status | --quit   control a running player
  python3 readaloud.py --bookmark      bookmark the sentence being read
  python3 readaloud.py --export        print the bookmarked sentences
  python3 readaloud.py --say "text"    speak something without disturbing the reading
  add --no-browser to skip opening the page, --paused to load without speaking,
  --at N to start at sentence N, --rules FILE for a pronunciation rules script,
  --port N to run a second player beside an existing one

One player runs at a time on a port. It owns the voice: everything that wants to speak
posts to it, so two readings never overlap. The control page is at http://127.0.0.1:8765

Two lanes. The READING lane holds a long document, with its position and bookmarks.
The ANSWER lane holds short utterances that arrive while you are reading (from a Claude
Code hook, from --say, from anything that can POST). An answer never loads over a
document: the player remembers where the reading was, speaks the answer, and returns.

Pronunciation rules. --rules FILE names an executable-by-perl script that reads text on
standard input and writes the spoken form out, one line in, one line out. The page keeps
showing the true sentence; only the voice gets the respelling, so bookmarks and the text
on screen are untouched by any rule. A rules file may also declare a watchlist of words
it does not yet handle, with lines of the form:  # WATCH: lead live wound tear
Sentences holding one are marked so you can find them by listening.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, time
import urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("READALOUD_PORT", "8765"))
SAY = os.environ.get("READALOUD_SAY", "say")
RULES = os.environ.get("READALOUD_RULES", "")
HERE = os.path.dirname(os.path.abspath(__file__))
STORE_FILE = os.environ.get("READALOUD_BOOKMARKS", os.path.expanduser("~/.apple-say-player/bookmarks.json"))

MODES = ("interrupt", "polite", "queue", "hold")
DEFAULTS = {"mode": "polite", "gap_before": 0.4, "gap_after": 0.6}


def load_store():
    try:
        return json.load(open(STORE_FILE, encoding="utf-8"))
    except Exception:
        return {}


def save_store(store):
    os.makedirs(os.path.dirname(STORE_FILE), exist_ok=True)
    tmp = STORE_FILE + ".tmp"
    json.dump(store, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STORE_FILE)


def split_sentences(text):
    out = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        parts = re.split(r"(?<=[.!?])[\"”’)]*\s+(?=[A-Z0-9“\"(])", para)
        out.extend(p for p in parts if p.strip())
    return out


# ---- pronunciation -------------------------------------------------------------------
# The rules script is handed every sentence at once, one per line, and must give back the
# same number of lines. That is what keeps the spoken list aligned with the displayed one;
# if it ever does not, the original text is spoken rather than something mismatched.

def have_rules():
    return bool(RULES) and os.path.exists(RULES) and shutil.which("perl") is not None


def apply_rules(lines, fix_text=""):
    if not lines or not have_rules():
        return list(lines)
    joined = "\n".join(" ".join(l.split()) for l in lines)
    env = dict(os.environ)
    fix_path = ""
    try:
        if fix_text.strip():
            fd, fix_path = tempfile.mkstemp(prefix="readaloud-fix-", suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(fix_text)
            env["SAY_FIX"] = fix_path
        else:
            env.pop("SAY_FIX", None)
        r = subprocess.run(["perl", "-CSD", RULES], input=joined, env=env,
                           capture_output=True, text=True, timeout=30)
        got = r.stdout.split("\n")
    except Exception:
        return list(lines)
    finally:
        if fix_path:
            try:
                os.unlink(fix_path)
            except OSError:
                pass
    if len(got) != len(lines):
        return list(lines)
    return [g if g.strip() else lines[i] for i, g in enumerate(got)]


def load_watchwords():
    """Words the rules file admits it cannot yet decide: '# WATCH: lead live wound'."""
    if not RULES or not os.path.exists(RULES):
        return []
    try:
        txt = open(RULES, encoding="utf-8", errors="replace").read()
    except Exception:
        return []
    words = set()
    for m in re.finditer(r"^\s*#\s*WATCH:\s*(.+)$", txt, re.M):
        for w in re.split(r"[\s,/|]+", m.group(1)):
            w = w.strip().strip("()[].:;'\"").lower()
            if len(w) > 1 and w.isalpha():
                words.add(w)
    return sorted(words)


def scan_watch(sentences, words):
    if not words:
        return {}
    rx = re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I)
    hits = {}
    for i, s in enumerate(sentences):
        found = sorted({m.group(1).lower() for m in rx.finditer(s)})
        if found:
            hits[i] = found
    return hits


class Player:
    def __init__(self):
        self.lock = threading.RLock()
        self.sentences, self.spoken, self.idx, self.playing = [], [], 0, False
        self.proc, self.title, self.path, self.rate, self.gen = None, "", "", 175, 0
        self.key, self.marks = "", {}          # marks: sentence index -> sentence text
        self.watchwords, self.watch = load_watchwords(), {}
        self.cur, self.queue, self.apaused = None, [], False   # the answer lane
        self.return_to, self.pending_gap, self.seq = 0, 0.0, 0
        self.let_through = False   # play the answers that are waiting, without ending hold
        st = load_store().get("settings", {})
        self.settings = dict(DEFAULTS)
        for k in self.settings:
            if k in st:
                self.settings[k] = st[k]
        self.hold = bool(st.get("hold", False))
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- the reading lane -------------------------------------------------------------
    def load(self, path, autoplay=True, at=0):
        text = open(path, encoding="utf-8", errors="replace").read()
        with self.lock:
            self._kill()
            self.cur, self.queue, self.apaused = None, [], False
            self.sentences = split_sentences(text)
            self.path, self.title = path, os.path.basename(path)
            # bookmarks belong to the text as written, never to the respelling, so they
            # are untouched when a pronunciation rule changes
            self.key = hashlib.sha1("\n".join(self.sentences).encode("utf-8")).hexdigest()
            saved = load_store().get(self.key, {}).get("marks", {})
            self.marks = {int(i): t for i, t in saved.items() if int(i) < len(self.sentences)}
            self.idx = max(0, min(int(at), max(len(self.sentences) - 1, 0)))
            self.playing = autoplay and bool(self.sentences)
        self._respeak()

    def _respeak(self):
        """Re-run the rules over the loaded text. Position and bookmarks are kept."""
        with self.lock:
            src = list(self.sentences)
        spoken = apply_rules(src)
        words = load_watchwords()
        watch = scan_watch(src, words)
        with self.lock:
            if self.sentences == src:
                self.spoken, self.watchwords, self.watch = spoken, words, watch

    def reload_rules(self):
        self._respeak()
        with self.lock:
            self._kill()           # the current sentence restarts, now pronounced anew

    def _kill(self):
        self.gen += 1
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()

    def play(self):
        with self.lock:
            if self.cur is not None:
                self.apaused = False
                return
            # With answers held back, Play means "play what is waiting for me". The
            # document is one press further on; reaching for Play and being given the
            # document instead is the wrong answer to an obvious gesture.
            if self.queue and self.hold:
                self.let_through = True
                return
            if self.idx >= len(self.sentences):
                self.idx = 0
            self.playing = bool(self.sentences)

    def release_once(self):
        """Speak what is waiting, and go on holding whatever arrives next."""
        with self.lock:
            self.let_through = True

    def pause(self):
        with self.lock:
            if self.cur is not None:
                self.apaused = True
            else:
                self.playing = False
            self._kill()

    def stop(self):
        with self.lock:
            # Stop means stop talking and put the document back to the start. It must
            # not throw away an answer that has not been heard, so one being spoken
            # goes back to the front of the queue rather than being discarded.
            if self.cur is not None:
                self.cur["idx"] = 0
                self.queue.insert(0, self.cur)
                self.cur = None
            self.apaused = False
            self.playing = False
            self._kill()
            self.idx = 0

    def seek(self, i):
        with self.lock:
            if self.cur is not None:
                return          # an answer is one utterance; there is nothing to seek in
            self._kill()
            self.idx = max(0, min(int(i), max(len(self.sentences) - 1, 0)))

    def set_rate(self, r):
        with self.lock:
            self.rate = max(90, min(int(r), 360))
            self._kill()

    def next_watch(self, after):
        with self.lock:
            later = [i for i in sorted(self.watch) if i > int(after)]
            target = later[0] if later else (sorted(self.watch)[0] if self.watch else None)
        if target is not None:
            self.seek(target)
        return target

    # ---- the answer lane --------------------------------------------------------------
    def speak(self, text, source="", mode="", gap_before=None, gap_after=None, fix=""):
        text = (text or "").strip()
        if not text:
            return
        parts = split_sentences(text) or [text]
        spoken = apply_rules(parts, fix)
        # An answer is spoken as ONE utterance. Starting a voice process costs about half
        # a second, which between every sentence of a short reply is most of the silence
        # you hear; handing the whole thing over at once gives the voice its own phrasing
        # back, the way it was before this player existed. The reading lane stays
        # sentence by sentence, because that is what pays for its position and bookmarks.
        with self.lock:
            mode = mode if mode in MODES else self.settings["mode"]
            self.seq += 1
            item = {"id": self.seq, "source": source or "answer", "mode": mode,
                    "show": " ".join(parts), "say": " ".join(spoken), "idx": 0,
                    "gap_before": self.settings["gap_before"] if gap_before is None else float(gap_before),
                    "gap_after": self.settings["gap_after"] if gap_after is None else float(gap_after)}
            self.queue.append(item)
            self.apaused = False
            if mode == "interrupt" and self.cur is None:
                self._kill()       # our own kill, so the reading does not skip a sentence
        return item["id"]

    def skip_answer(self):
        with self.lock:
            if self.cur is not None:
                gap, self.cur = self.cur["gap_after"], None
                self.idx, self.pending_gap, self.apaused = self.return_to, gap, False
                self._kill()
            elif self.queue:
                self.queue.pop(0)

    def drop_answers(self):
        with self.lock:
            self.queue = []
            self.skip_answer()

    def set_hold(self, on):
        with self.lock:
            self.hold = bool(on)
        self.save_settings()

    def set_settings(self, mode=None, gap_before=None, gap_after=None):
        with self.lock:
            if mode in MODES:
                self.settings["mode"] = mode
            if gap_before is not None:
                self.settings["gap_before"] = max(0.0, min(float(gap_before), 10.0))
            if gap_after is not None:
                self.settings["gap_after"] = max(0.0, min(float(gap_after), 10.0))
        self.save_settings()

    def save_settings(self):
        store = load_store()
        with self.lock:
            store["settings"] = dict(self.settings, hold=self.hold)
        save_store(store)

    # ---- bookmarks --------------------------------------------------------------------
    def _save_marks(self):
        store = load_store()
        if self.marks:
            store[self.key] = {"title": self.title,
                               "marks": {str(i): t for i, t in sorted(self.marks.items())}}
        else:
            store.pop(self.key, None)
        save_store(store)

    def bookmark(self):
        with self.lock:
            if self.cur is None and self.idx < len(self.sentences):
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

    # ---- state ------------------------------------------------------------------------
    def _watch_top(self, n=6):
        """Which unsettled words actually occur here, commonest first, so the list
        can be pruned against a real text rather than guessed at."""
        count = {}
        for words in self.watch.values():
            for w in words:
                count[w] = count.get(w, 0) + 1
        return [{"w": w, "n": c} for w, c in
                sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]

    def state(self):
        with self.lock:
            n, a = len(self.sentences), self.cur
            if a is not None:
                i, total = a["idx"], 1          # one utterance, not a list of sentences
                sentence = a["show"] if i < 1 else ""
                nxt = ""
                left = len(a["show"].split()) if i < 1 else 0
            else:
                i, total = self.idx, n
                sentence = self.sentences[i] if i < n else ""
                nxt = self.sentences[i + 1] if i + 1 < n else ""
                left = sum(len(s.split()) for s in self.sentences[self.idx:])
            return {
                "title": self.title, "idx": i, "total": total,
                "playing": (not self.apaused) if a is not None else self.playing,
                "rate": self.rate, "sentence": sentence, "next": nxt,
                "minutes_left": round(left / max(self.rate, 1), 1),
                "seconds_left": int(round(left / max(self.rate, 1) * 60)),
                "lane": "answer" if a is not None else "reading",
                "source": a["source"] if a is not None else "",
                "reading_idx": self.idx, "reading_total": n,
                "pending": len(self.queue), "hold": self.hold,
                "settings": dict(self.settings),
                "rules": os.path.basename(RULES) if have_rules() else "",
                "watch_total": len(self.watch),
                "watch": sorted(self.watch) if a is None else [],
                "watch_here": self.watch.get(i, []) if a is None else [],
                "watch_top": self._watch_top(),
                "bookmarked": a is None and i in self.marks,
                "bookmarks": [{"i": k, "text": t} for k, t in sorted(self.marks.items())],
            }

    # ---- the one thread that speaks ---------------------------------------------------
    def _next_job(self):
        """Pick what to speak next. Returns (kind, text, gen, gap) or None."""
        if self.proc is not None:
            return None
        gap, self.pending_gap = self.pending_gap, 0.0
        a = self.cur
        if a is not None:
            if self.apaused:
                self.pending_gap = gap
                return None
            if a["idx"] < 1:
                return ("answer", a["say"], self.gen, gap)
            self.cur, self.idx = None, self.return_to      # answer done, go back
            self.pending_gap = a["gap_after"]
            return None
        if self.queue and (not self.hold or self.let_through) and not self.apaused:
            item = self.queue[0]
            if not (item["mode"] == "queue" and self.playing):
                self.queue.pop(0)
                if not self.queue:
                    self.let_through = False      # back to holding once these are heard
                self.cur, self.return_to = item, self.idx
                return ("answer", item["say"], self.gen, max(gap, item["gap_before"]))
        if self.playing and self.idx < len(self.spoken):
            return ("reading", self.spoken[self.idx], self.gen, gap)
        self.pending_gap = gap
        return None

    def _loop(self):
        while True:
            with self.lock:
                job = self._next_job()
            if job is None:
                time.sleep(0.05)
                continue
            kind, text, gen, gap = job
            if gap > 0:
                time.sleep(gap)
            with self.lock:
                if self.gen != gen or self.proc is not None:
                    continue
                if not text.strip():                       # nothing to voice, just advance
                    self._advance(kind)
                    continue
                self.proc = subprocess.Popen([SAY, "-r", str(self.rate), text])
                proc = self.proc
            proc.wait()
            with self.lock:
                # Advance only when the voice finished of its own accord. A negative
                # return code means it was killed from outside, and a killed sentence
                # has not been heard.
                killed = self.gen != gen or (proc.returncode or 0) < 0
                if self.proc is proc:
                    self.proc = None
                if not killed:
                    self._advance(kind)

    def _advance(self, kind):
        if kind == "answer":
            if self.cur is not None:
                self.cur["idx"] += 1
        else:
            self.idx += 1
            if self.idx >= len(self.sentences):
                self.playing = False


PLAYER = Player()

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Read Aloud</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light dark;--bg:#f6f5f1;--fg:#1d1d1b;--mut:#6b6a66;--card:#fff;--line:#dcdad3;--acc:#1f5f8b;--ans:#6c4a9c;--watch:#9a6a12}
@media(prefers-color-scheme:dark){:root{--bg:#1b1b1a;--fg:#ecebe6;--mut:#a09f99;--card:#262624;--line:#3a3a37;--acc:#7fb6dc;--ans:#b79ae0;--watch:#d7ae5c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:15px;font-weight:600;color:var(--mut);margin:0 0 4px;letter-spacing:.02em}
h1 em{font-style:normal;color:var(--ans)}
#title{font-size:18px;font-weight:600;word-break:break-word;margin-bottom:18px}
.btns{display:flex;gap:10px;margin-bottom:10px}
button{flex:1;font:inherit;font-size:17px;font-weight:600;padding:16px 8px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}
button:active{transform:scale(.98)}button.on{background:var(--acc);border-color:var(--acc);color:#fff}
button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.small button{font-size:14px;font-weight:500;padding:9px 6px}
#bar{width:100%;margin:14px 0 4px;accent-color:var(--acc)}
#meta{display:flex;justify-content:space-between;color:var(--mut);font-size:13px;font-variant-numeric:tabular-nums}
#nowrow{display:flex;align-items:flex-start;gap:8px;margin-top:18px}
#now{flex:1;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;min-height:96px;font-size:17px}
body.answer #now{border-color:var(--ans);box-shadow:inset 3px 0 0 var(--ans)}
#ribbon{flex:0 0 30px;color:#ff1f8e;visibility:hidden;margin-top:-4px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.25))}
#ribbon.show{visibility:visible}
.small #mark{flex:0 0 58px;display:flex;align-items:center;justify-content:center;padding:7px 6px}
.small #mark.on{color:#ff1f8e;border-color:#ff1f8e;background:var(--card)}
#menu{position:fixed;display:none;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:5px;box-shadow:0 6px 24px rgba(0,0,0,.22);z-index:10;min-width:200px}
#menu button{display:block;width:100%;text-align:left;font-size:14px;font-weight:500;padding:9px 12px;border:0;border-radius:7px;background:none}
#menu button:hover{background:var(--bg)}
#pend{display:none;align-items:center;gap:10px;margin-top:14px;padding:10px 12px;border:1px solid var(--ans);border-radius:10px;font-size:14px;color:var(--ans)}
#pend.show{display:flex}#pend span{flex:1}#pend button{flex:0 0 auto;font-size:13px;font-weight:600;padding:7px 12px;border-radius:8px}
#watchrow{display:none;align-items:center;gap:10px;margin-top:12px;font-size:13px;color:var(--watch)}
#watchrow.show{display:flex}#watchrow span{flex:1}#watchrow button{flex:0 0 auto;font-size:13px;font-weight:500;padding:6px 11px;border-radius:8px;color:var(--watch);border-color:var(--watch)}
#next{color:var(--mut);font-size:14px;margin-top:10px;padding:0 4px}
label{font-size:13px;color:var(--mut);display:flex;align-items:center;gap:8px;margin-top:14px}
#rate{flex:1;accent-color:var(--acc)}
details{margin-top:20px;border-top:1px solid var(--line);padding-top:12px}
summary{cursor:pointer;font-size:14px;font-weight:600;color:var(--mut)}
.bm{display:flex;gap:8px;align-items:flex-start;padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}
.bm .go{flex:1;text-align:left;font-size:14px;font-weight:400;padding:2px 4px;border:0;background:none;border-radius:6px}
.bm .go b{color:#ff1f8e;font-weight:600;margin-right:6px;font-variant-numeric:tabular-nums}
.bm .x{flex:0 0 auto;font-size:13px;font-weight:500;padding:3px 9px;border-radius:7px}
#bmact{display:flex;gap:8px;margin-top:12px}#bmact button{flex:0 0 auto;font-size:13px;font-weight:500;padding:7px 12px;border-radius:8px}
#empty{font-size:13px;color:var(--mut);padding:8px 0}
.row{display:flex;gap:8px;align-items:center;margin-top:12px;font-size:13px;color:var(--mut);flex-wrap:wrap}
.row select,.row input[type=number],.row input[type=text]{font:inherit;font-size:13px;padding:7px 9px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--fg)}
.row input[type=text]{flex:1;min-width:140px}
.row button{flex:0 0 auto;font-size:13px;font-weight:500;padding:7px 12px;border-radius:8px}
#tryout{margin-top:10px;font-size:14px;background:var(--card);border:1px solid var(--line);border-radius:9px;padding:10px 12px;display:none;word-break:break-word}
#tryout.show{display:block}
#status{font-size:13px;color:var(--mut);margin-top:18px}
</style></head><body><main>
<h1 id="lane">READ ALOUD</h1><div id="title">Nothing loaded</div>
<div class="btns"><button id="play">&#9654; Play</button><button id="pause">&#10073;&#10073; Pause</button><button id="stop">&#9632; Stop</button></div>
<div class="btns small"><button id="back">&#8592; Back one sentence</button>
<button id="mark" title="Bookmark this sentence. Right-click to export." aria-label="Bookmark this sentence"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M6 2.5h12a1 1 0 0 1 1 1V22l-7-5-7 5V3.5a1 1 0 0 1 1-1z" fill="currentColor"/></svg></button>
<button id="fwd">Skip one sentence &#8594;</button></div>
<input id="bar" type="range" min="0" max="0" value="0" aria-label="Position">
<div id="meta"><span id="pos"></span><span id="left"></span></div>
<div id="pend"><span id="pendtxt"></span><button id="rel">Hear it</button><button id="skipa">Skip</button></div>
<div id="nowrow"><div id="now" aria-live="off"></div><div id="ribbon" title="Bookmarked"><svg viewBox="0 0 24 34" width="30" height="42" aria-label="Bookmarked"><path d="M2 0h20v34l-10-8-10 8z" fill="currentColor"/></svg></div></div>
<div id="next"></div>
<div id="watchrow"><span id="watchtxt"></span><button id="wnext">Next unsettled word</button></div>
<label>Speed <input id="rate" type="range" min="120" max="300" step="5" value="175"><span id="ratev">175</span> wpm</label>

<details id="bml" open><summary id="bmsum">Bookmarks</summary><div id="list"></div>
<div id="bmact"><button id="exp">Export bookmarks</button><button id="clear">Erase all</button></div></details>

<details id="ansset"><summary>Answers &amp; timing</summary>
<div class="row"><label style="margin:0">When an answer arrives
<select id="mode"><option value="interrupt">Interrupt at once</option><option value="polite">Finish the sentence first</option><option value="queue">Wait until the reading stops</option><option value="hold">Hold until I press Hear it</option></select></label></div>
<div class="row">Silence before <input id="gb" type="number" min="0" max="10" step="0.1" style="width:76px"> s
&nbsp;after <input id="ga" type="number" min="0" max="10" step="0.1" style="width:76px"> s</div>
<div id="status">Pause and Stop act on whatever is speaking. An answer never replaces the document: the reading goes back to the sentence it was on.</div>
</details>

<details id="rulebox"><summary>Pronunciation rules</summary>
<div class="row"><span id="rulename" style="flex:1"></span><button id="reload">Reload rules</button></div>
<div class="row"><input id="tryin" type="text" placeholder="Type a phrase to test" aria-label="Phrase to test">
<button id="tryshow">Show</button><button id="tryhear">Hear</button></div>
<div id="tryout"></div>
</details>
</main>
<div id="menu" role="menu"><button id="mexp" role="menuitem">Export bookmarks&#8230;</button><button id="mclear" role="menuitem">Erase all bookmarks</button></div>
<script>
const $=id=>document.getElementById(id);let s={},drag=false,typing=false;
const post=(p,b)=>fetch(p,{method:'POST',headers:{'X-ReadAloud':'1'},body:b?JSON.stringify(b):null}).then(poll);
const postJ=(p,b)=>fetch(p,{method:'POST',headers:{'X-ReadAloud':'1'},body:JSON.stringify(b)}).then(r=>r.json());
$('play').onclick=()=>post('/play');$('pause').onclick=()=>post('/pause');$('stop').onclick=()=>post('/stop');
$('back').onclick=()=>post('/seek?i='+Math.max(0,s.idx-1));$('fwd').onclick=()=>post('/seek?i='+(s.idx+1));
$('bar').oninput=()=>{drag=true};$('bar').onchange=()=>{drag=false;post('/seek?i='+$('bar').value)};
$('rate').onchange=()=>post('/rate?r='+$('rate').value);$('rate').oninput=()=>{$('ratev').textContent=$('rate').value};
$('skipa').onclick=()=>post('/skipanswer');$('rel').onclick=()=>post('/release');
$('wnext').onclick=()=>post('/nextwatch?i='+s.idx);
$('reload').onclick=()=>post('/reloadrules');
document.addEventListener('keydown',e=>{if(e.code==='Space'&&e.target.tagName!=='BUTTON'&&e.target.tagName!=='INPUT'&&e.target.tagName!=='SELECT'){e.preventDefault();post(s.playing?'/pause':'/play')}});
const esc=t=>t.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));let lastB='',armed=0;
$('mark').onclick=()=>post('/bookmark');
const menu=$('menu'),hide=()=>{menu.style.display='none'};
$('mark').addEventListener('contextmenu',e=>{e.preventDefault();menu.style.display='block';
 menu.style.left=Math.min(e.clientX,innerWidth-215)+'px';menu.style.top=Math.min(e.clientY,innerHeight-95)+'px'});
document.addEventListener('click',e=>{if(!menu.contains(e.target))hide()});document.addEventListener('keydown',e=>{if(e.key==='Escape')hide()});
const doExport=()=>{hide();if(s.bookmarks&&s.bookmarks.length)location.href='/export'};
const doClear=btn=>{if(Date.now()-armed<4000){armed=0;hide();post('/clearbookmarks')}else{armed=Date.now();btn.textContent='Click again to erase all'}};
$('exp').onclick=doExport;$('mexp').onclick=doExport;$('clear').onclick=()=>doClear($('clear'));$('mclear').onclick=e=>{e.stopPropagation();doClear($('mclear'))};
const sset=()=>post('/settings',{mode:$('mode').value,gap_before:+$('gb').value,gap_after:+$('ga').value});
$('mode').onchange=sset;$('gb').onchange=sset;$('ga').onchange=sset;
['tryin','gb','ga'].forEach(id=>{$(id).onfocus=()=>{typing=true};$(id).onblur=()=>{typing=false}});
$('tryshow').onclick=()=>postJ('/tryrule',{text:$('tryin').value}).then(d=>{$('tryout').textContent=d.spoken||'(nothing)';$('tryout').classList.add('show')});
$('tryhear').onclick=()=>{const t=$('tryin').value;if(t.trim())post('/speak',{text:t,source:'test',mode:'interrupt'})};
$('tryin').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();$('tryshow').click()}});
function renderB(b){const j=JSON.stringify(b);if(j===lastB)return;lastB=j;armed=0;$('clear').textContent='Erase all';$('mclear').textContent='Erase all bookmarks';
 $('bmsum').textContent='Bookmarks ('+b.length+')';$('bmact').style.display=b.length?'flex':'none';
 $('list').innerHTML=b.length?b.map(m=>'<div class="bm"><button class="go" data-i="'+m.i+'" title="Go to this sentence"><b>'+(m.i+1)+'</b>'+esc(m.text)+'</button><button class="x" data-x="'+m.i+'" aria-label="Erase bookmark '+(m.i+1)+'">Erase</button></div>').join(''):'<div id="empty">No bookmarks yet. Press the bookmark button while a sentence is showing.</div>'}
$('list').onclick=e=>{const g=e.target.closest('[data-i]'),x=e.target.closest('[data-x]');if(x)post('/unbookmark?i='+x.dataset.x);else if(g)post('/seek?i='+g.dataset.i)};
function poll(){return fetch('/state').then(r=>r.json()).then(d=>{s=d;const ans=d.lane==='answer';
 document.body.classList.toggle('answer',ans);
 $('lane').innerHTML=ans?('READ ALOUD &middot; <em>answer from '+esc(d.source)+'</em>'):'READ ALOUD';
 $('title').textContent=ans?(d.title?'while reading '+d.title:'Answer'):(d.title||'Nothing loaded');
 $('now').textContent=d.sentence||(d.total?'End of text.':'');
 $('next').textContent=d.next?'Next: '+d.next:'';$('bar').max=Math.max(d.total-1,0);if(!drag)$('bar').value=d.idx;
 $('bar').disabled=ans;$('mark').disabled=ans;
 $('pos').textContent=d.total?((ans?'Answer, sentence ':'Sentence ')+Math.min(d.idx+1,d.total)+' of '+d.total):'';
 $('left').textContent=d.total?('about '+(d.seconds_left<60?d.seconds_left+' sec':d.minutes_left+' min')+' left'):'';
 const waiting=d.pending>0;$('pend').classList.toggle('show',waiting||ans);
 $('pendtxt').textContent=ans?('Speaking an answer. The reading waits at sentence '+(d.reading_idx+1)+'.')
   :(d.pending+' answer'+(d.pending===1?'':'s')+' waiting'+(d.hold?' — Play hears them; Play again resumes the reading':''));
 $('rel').style.display=waiting&&!ans?'block':'none';
 const wh=(d.watch_here||[]).length,wt=d.watch_total||0;
 $('watchrow').classList.toggle('show',!ans&&wt>0);
 const top=(d.watch_top||[]).map(x=>x.w+' '+x.n).join(' · ');
 $('watchtxt').textContent=wt?(wh?('This sentence has an unsettled word: '+d.watch_here.join(', '))
   :(wt+' of '+d.reading_total+' sentences hold a word the rules cannot yet decide'+(top?' — '+top:''))):'';
 $('ribbon').classList.toggle('show',!!d.bookmarked);$('mark').classList.toggle('on',!!d.bookmarked);renderB(d.bookmarks||[]);
 $('play').classList.toggle('on',d.playing);$('pause').classList.toggle('on',!d.playing&&d.total>0);
 $('rulename').textContent=d.rules?('Using '+d.rules):'No rules file; text is spoken as written.';
 if(document.activeElement!==$('rate')){$('rate').value=d.rate;$('ratev').textContent=d.rate}
 if(!typing&&d.settings){$('mode').value=d.hold?'hold':d.settings.mode;$('gb').value=d.settings.gap_before;$('ga').value=d.settings.gap_after}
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

    def _body(self):
        n = int(self.headers.get("Content-Length", "0") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n))
        except Exception:
            return {}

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
            elif path == "/nextwatch": PLAYER.next_watch(arg or 0)
            elif path == "/reloadrules": PLAYER.reload_rules()
            elif path == "/skipanswer": PLAYER.skip_answer()
            elif path == "/dropanswers": PLAYER.drop_answers()
            elif path == "/release": PLAYER.release_once()
            elif path == "/tryrule":
                text = (self._body().get("text") or "").strip()
                out = apply_rules([text])[0] if text else ""
                return self._send(200, json.dumps({"spoken": out, "rules": have_rules()}))
            elif path == "/settings":
                b = self._body()
                if b.get("mode") == "hold":
                    PLAYER.set_hold(True)
                    b["mode"] = PLAYER.settings["mode"]
                else:
                    PLAYER.set_hold(False)
                PLAYER.set_settings(b.get("mode"), b.get("gap_before"), b.get("gap_after"))
            elif path == "/speak":
                b = self._body()
                PLAYER.speak(b.get("text", ""), b.get("source", ""), b.get("mode", ""),
                             b.get("gap_before"), b.get("gap_after"), b.get("fix", ""))
            elif path == "/load":
                b = self._body()
                PLAYER.load(b["path"], b.get("autoplay", True), b.get("at", 0))
            elif path == "/quit":
                PLAYER.stop(); self._send(200, "{}"); os._exit(0)
            else:
                return self._send(404, "{}")
        except Exception as e:
            return self._send(400, json.dumps({"error": str(e)}))
        self._send(200, json.dumps(PLAYER.state()))


def _post(path, payload=None, timeout=2):
    data = json.dumps(payload).encode() if payload is not None else b""
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data,
                                 headers={"X-ReadAloud": "1", "Content-Type": "application/json"},
                                 method="POST")
    return urllib.request.urlopen(req, timeout=timeout).read().decode()


def already_running(path, autoplay=True, at=0):
    try:
        _post("/load", {"path": path, "autoplay": autoplay, "at": at})
        return True
    except Exception:
        return False


def control(cmd, text=""):
    try:
        if cmd in ("status", "export"):
            r = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/" + ("state" if cmd == "status" else "export"), timeout=2)
            print(r.read().decode())
        elif cmd == "say":
            _post("/speak", {"text": text, "source": "command line"})
            print("Queued.")
        else:
            print(_post("/" + cmd))
    except Exception:
        print("Player is not running.")


if __name__ == "__main__":
    argv = sys.argv[1:]
    at, saytext = 0, ""
    for flag, cast in (("--at", int), ("--rules", str), ("--port", int), ("--say", str)):
        if flag in argv:
            k = argv.index(flag)
            val = argv[k + 1] if k + 1 < len(argv) else ""
            del argv[k:k + 2]
            if flag == "--at":
                at = max(cast(val) - 1, 0)
            elif flag == "--rules":
                RULES = os.path.abspath(val)
            elif flag == "--port":
                PORT = cast(val)
            else:
                saytext = val
    autoplay = "--paused" not in argv
    nobrowser = "--no-browser" in argv
    args = [a for a in argv if a not in ("--no-browser", "--paused")]
    if saytext:
        control("say", saytext); sys.exit(0)
    if args and args[0] in ("--pause", "--play", "--stop", "--status", "--quit",
                            "--bookmark", "--export", "--reloadrules", "--skipanswer"):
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
        PLAYER.watchwords = load_watchwords()
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        if path:
            PLAYER.load(path, autoplay, at)
        print(f"Read Aloud player at http://127.0.0.1:{PORT}"
              + (f"  (rules: {RULES})" if have_rules() else "  (no pronunciation rules)"))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not nobrowser:
            webbrowser.open(f"http://127.0.0.1:{PORT}")
        while True:
            time.sleep(3600)
    if not nobrowser and path:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
