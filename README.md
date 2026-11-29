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
- Only one reading at a time. Loading a new text replaces the current one, and starting
  the player clears any stray `say` voice.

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
```

The control page opens at <http://127.0.0.1:8765>. Add `--no-browser` to skip opening it,
`--paused` to load a text without speaking yet, `--at N` to start at sentence N,
`--port N` to run a second player beside an existing one.

- **Pause** resumes from the start of the sentence it interrupted.
- **Stop** returns to the beginning.
- The space bar toggles play and pause.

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

Under **Pronunciation rules** on the page: **Reload rules** re-reads the file and respeaks
the loaded document from where you are, with no restart and no lost place, and a box lets
you type a phrase and see what the rules make of it.

A rules script may also declare the words it knows it cannot yet decide:

```perl
# WATCH: lead live wound tear close bow row
```

The player marks every sentence holding one and offers **Next unsettled word**, so you
find the cases by listening instead of by guessing. It also names the commonest ones in
the text you have loaded, which is the quickest way to see which are worth a rule and
which are just noise and should come off the list.

## Bookmarks

- The bookmark button, between Back and Skip, marks the sentence being read at that moment.
  A bright bookmark appears beside the text box whenever a marked sentence is showing.
- Bookmarks are listed under the controls. Click one to jump to it, **Erase** to remove it,
  or **Erase all** to clear them.
- Right-click the bookmark button (or use **Export bookmarks**) to download a text file of
  the marked sentences.
- Bookmarks are stored with the text in `~/.apple-say-player/bookmarks.json`, so they
  return whenever the same text is loaded again. They are keyed to the text as written, so
  adding a pronunciation rule never loses them.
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
4. Never call `say` directly while the player is in use; load the new text into the player
   instead.
5. Use `--status` to see the position and `--pause`, `--play`, `--stop` if the user asks you
   to control it.

## Notes

- The player listens only on `127.0.0.1`, and a POST must carry `X-ReadAloud: 1`, which
  other web pages cannot set. It keeps running until you run `--quit` or restart the Mac.

## License

MIT. See [LICENSE](LICENSE).
