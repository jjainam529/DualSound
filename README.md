# dualsound

**One sound, two earphones.** Play your computer's audio on two outputs at once, line them up, and shape the sound with an equalizer. Built for Fedora with PipeWire.

## Features

- Plays to two Bluetooth devices, or one Bluetooth device and the aux output
- Separate volume for each earphone
- Sync slider that delays either earphone by up to 500 ms, saved for each pair
- 9-band equalizer (100 Hz to 13 kHz), plus bass boost and clarity
- Presets for games, movies, video, music and calls, each editable and resettable
- Keeps playing in the background when you close the window

## Coming soon

Future updates will bring dualsound to **Android** and **Windows**. For now, it runs on Fedora with PipeWire only.

## Requirements

- Fedora with PipeWire
- Python 3 and GTK 3

```bash
sudo dnf install python3-gobject python3-cairo gtk3 pipewire pipewire-utils \
    pipewire-pulseaudio pulseaudio-utils procps-ng
```

## Install and run

Put `dualsound.py` somewhere permanent, then from that folder:

```bash
python3 dualsound.py             # run it
python3 dualsound.py --install   # add it to your app menu
```

If you move the file later, run `--install` again.

## Use

1. Pair and connect both earphones in your system's Bluetooth settings.
2. Open dualsound and choose a device for **Earphone 1** and **Earphone 2**. Press **↻** if one is missing.
3. Press **Start**. All sound now goes to both.
4. Pick a preset, or drag the points on the graph.

### Fix an echo between the earphones

1. Press **Play test ticks**.
2. If you hear Earphone 1 first, drag the sync slider left. If you hear Earphone 2 first, drag it right.
3. Stop when the two ticks sound like one.

Bluetooth timing can change after reconnecting, so you may need to adjust it again.

### Close or quit

| Action | Result |
| --- | --- |
| **✕** while playing | Window hides, sound continues |
| Open dualsound again | Window comes back |
| **✕** while stopped | App exits |
| **Stop** | Sound returns to your previous output, app stays open |
| **Quit** or `python3 dualsound.py --quit` | Stops the sound and exits |

### Keyboard

Click the graph, then use **←** and **→** to choose a band and **↑** and **↓** to change it by 1 dB.

## How it works

```
apps → equalizer → combined output ─┬→ delay 1 → earphone 1
                                    └→ delay 2 → earphone 2
```

dualsound uses PipeWire's filter chain for the equalizer and delays, and a combine sink to split the sound.

## Troubleshooting

**A device is not listed.** Check that it is connected, then press **↻**. HDMI outputs are hidden on purpose.

**One earphone is silent after reconnecting.** Press **Stop**, then **Start**.

**Start shows an error.** List your outputs and check that both devices appear:

```bash
pactl list short sinks
```

**Audio is stuck after a crash.** Open dualsound, press **Start**, then **Quit**. Logging out also clears it.

## Files

| Path | Contents |
| --- | --- |
| `~/.config/dualsound-v2.json` | Equalizer presets |
| `~/.config/dualsound-sync.json` | Sync delays |
| `~/.local/share/applications/io.github.dualsound.desktop` | App menu entry |

## Uninstall

Quit the app, then delete `dualsound.py` and the three files above.
