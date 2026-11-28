# apple-say-player-forAI

A small read-aloud player for macOS, built so an AI assistant (or you) can speak text through the Mac's built-in `say` voice and you can control it with **Play**, **Pause** and **Stop** buttons.

One Python file, no dependencies beyond the Python 3 and `say` that macOS already provides.

## Why

Asking an assistant to "read aloud" usually ends in a bare `say` command: no way to pause, and a second request talks over the first. This player fixes both:

- A local control page with Play, Pause and Stop, plus back/skip by sentence, a position slider and speed.
- Only one reading at a time. Loading a new text replaces the current one, and starting the player clears any stray `say` voice.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/ezekielgolan/apple-say-player-forAI/main/install.sh | sh
```

This puts `readaloud.py` in `~/apple-say-player`. To install elsewhere, download `readaloud.py` to any folder; it is self-contained.

## Use

```sh
python3 ~/apple-say-player/readaloud.py notes.txt        # read a file
pbpaste | python3 ~/apple-say-player/readaloud.py -      # read the clipboard
python3 ~/apple-say-player/readaloud.py --pause          # also --play, --stop, --status, --quit
```

The control page opens at <http://127.0.0.1:8765>. Add `--no-browser` to skip opening it.

- **Pause** resumes from the start of the sentence it interrupted.
- **Stop** returns to the beginning.
- The space bar toggles play and pause.

## For AI assistants

When the user asks for something to be read aloud on their Mac:

1. If `readaloud.py` is not installed, run the install command above (or download the one file into a folder you can write to).
2. Put the exact text in a plain `.txt` file on the Mac, or pipe it in with `-`. Blank lines separate paragraphs.
3. Start it detached so it outlives your command: `nohup python3 readaloud.py FILE.txt >/dev/null 2>&1 &`
4. Never call `say` directly while the player is in use; load the new text into the player instead.
5. Use `--status` to see the position and `--pause`, `--play`, `--stop` if the user asks you to control it.

## Notes

- The player listens only on `127.0.0.1` and ignores control requests from other web pages.
- It keeps running until you run `--quit` or restart the Mac.

## License

MIT. See [LICENSE](LICENSE).
