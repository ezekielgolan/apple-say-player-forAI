# apple-say-player-forAI

A small read-aloud player for macOS, built so an AI assistant (or you) can speak text
through the Mac's built-in `say` voice and you can control it with **Play**, **Pause**
and **Stop** buttons, bookmark sentences as you listen, and give the voice your own
pronunciation rules.

One Python file, no dependencies beyond the Python 3 and `say` that macOS already provides.

## Why

Asking an assistant to "read aloud" usually ends in a bare `say` command: no way to pause,
and a second request talks over the first. This player fixes both:

- A local control page with Play, Pause and Stop, plus back/skip by sentence, a position
  slider and speed.
- **The player owns the voice.** Everything that wants to speak posts to it, so two
  readings never overlap and nothing is cut off mid-word.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/ezekielgolan/apple-say-player-forAI/main/install.sh | sh
```

This puts `readaloud.py` in `~/apple-say-player`. To install elsewhere, download
`readaloud.py` to any folder; it is self-contained.

## Use

```sh
python3 ~/apple-say-player/readaloud.py notes.txt        # read a file
pbpaste | python3 ~/apple-say-player/readaloud.py -      # read the clipboard
python3 ~/apple-say-player/readaloud.py --pause          # also --play, --stop, --status, --quit
python3 ~/apple-say-player/readaloud.py --say "Build finished."   # speak without disturbing the reading
```

The control page opens at <http://127.0.0.1:8765>. Add `--no-browser` to skip opening it,
`--paused` to load a text without speaking yet, `--at N` to start at sentence N,
`--port N` to run a second player beside an existing one.

- **Pause** and **Stop** act on whatever is speaking. Pause resumes from the start of the
  sentence it interrupted; Stop returns the reading to the beginning.
- The space bar toggles play and pause.

## Two lanes: the reading and the answers

The **reading lane** holds a long document, with its position, its bookmarks and the
controls above.

The **answer lane** holds short utterances that arrive while you are reading — from an
assistant finishing a turn, from `--say`, from anything that can post. An answer never
loads over the document. The player remembers which sentence the reading was on, speaks
the answer, and goes back to exactly that sentence.

```sh
curl -H 'X-ReadAloud: 1' -H 'Content-Type: application/json' \
     -d '{"text":"The build is green.","source":"ci"}' \
     http://127.0.0.1:8765/speak
```

Under **Answers & timing** on the page you choose what happens when one arrives, and the
choice is remembered:

| Setting | What it does |
| --- | --- |
| Interrupt at once | Cuts the sentence being read and speaks immediately. |
| Finish the sentence first | Waits for the current sentence to end, then speaks. The default. |
| Wait until the reading stops | Holds the answer back until you pause or the document ends. |
| Hold until I press Hear it | Never speaks on its own; a badge says how many are waiting. |

Plus a silence before an answer and a silence after it, in seconds, before the reading
picks up again. Several answers queue and are spoken in turn, each labelled with where it
came from, and **Skip** drops the one being spoken.

An interrupted sentence is never counted as heard: the reading resumes at the sentence it
was cut off in, not the one after.

## Pronunciation rules

```sh
python3 readaloud.py annex.txt --rules ~/my-rules.pl
```

`--rules` (or `READALOUD_RULES`) names a Perl script that reads text on standard input and
writes the spoken form out, **one line in, one line out**. The player hands it every
sentence at once and keeps the result beside the original; if the line count ever differs,
the text is spoken as written rather than mismatched.

The page keeps showing the true sentence. Only the voice gets the respelling, so what you
read on screen, and what your bookmarks are keyed to, are untouched by any rule you add.

The rules apply to both lanes, so a document you load yourself is pronounced exactly like
an answer from an assistant.

Under **Pronunciation rules** on the page: **Reload rules** re-reads the file and respeaks
the loaded document from where you are, with no restart and no lost place, and a box lets
you type a phrase and either see what the rules make of it or hear it.

A rules script may also declare the words it knows it cannot yet decide:

```perl
# WATCH: lead live wound tear close bow row
```

The player marks every sentence holding one and offers **Next unsettled word**, so you
find the cases by listening instead of by guessing. It also names the commonest ones in
the text you have loaded, which is the quickest way to see which are worth a rule and
which are just noise and should come off the list.

## The menu bar control

The web page is one remote control for the player; `menubar/` is another, and it does not
need a browser at all.

```sh
cd menubar && ./build.sh --run
```

One Swift file, compiled by the Xcode command line tools, no project and nothing to fetch.
A speaker appears in the menu bar: filled while something is being spoken, a quote bubble
while an answer is speaking, a bell when answers are waiting, crossed out when no player
is running. The menu shows what is being spoken and carries Play, Pause, Stop, back and
skip, bookmark, the next unsettled word, hold answers, reload rules, and a way to open the
full page. It holds no state of its own — it asks the player a second at a time — so the
page, the menu bar and the command line can all be in use at once without disagreeing.

`menubar/login-item.plist` starts it at every login; the comment at its top says how.

## Bookmarks

- The bookmark button, between Back and Skip, marks the sentence being read at that moment.
  A bright bookmark appears beside the text box whenever a marked sentence is showing.
- Bookmarks are listed under the controls. Click one to jump to it, **Erase** to remove it,
  or **Erase all** to clear them.
- Right-click the bookmark button (or use **Export bookmarks**) to download a text file of
  the marked sentences.
- Bookmarks are stored with the text in `~/.apple-say-player/bookmarks.json`, so they
  return whenever the same text is loaded again.
- From the command line: `--bookmark` marks the current sentence and `--export` prints the
  marked sentences.

## For AI assistants

When the user asks for something to be read aloud on their Mac:

1. If `readaloud.py` is not installed, run the install command above (or download the one
   file into a folder you can write to).
2. Put the exact text in a plain `.txt` file on the Mac, or pipe it in with `-`. Blank lines
   separate paragraphs.
3. Start it detached so it outlives your command:
   `nohup python3 readaloud.py FILE.txt >/dev/null 2>&1 &`
4. **Never call `say` directly while the player is in use.** Load a document with `/load`,
   and say anything short by posting it to `/speak` so it does not replace what is loaded.
5. Use `--status` to see the position and `--pause`, `--play`, `--stop` if the user asks you
   to control it.

### Speaking the end of every turn

To have an assistant's replies spoken without them cutting each other off, give its
end-of-turn hook one job: post the text to `/speak` and fall back to `say` if the player is
not running. The player then applies the rules and the timing. A one-off pronunciation fix
for a single utterance can ride along as `"fix"`, lines of `phrase => spoken phrase`, which
is handed to the rules script as `SAY_FIX` for that utterance only.

## Notes

- The player listens only on `127.0.0.1`, and a POST must carry `X-ReadAloud: 1`, which
  other web pages cannot set. It keeps running until you run `--quit` or restart the Mac.

## License

MIT. See [LICENSE](LICENSE).
