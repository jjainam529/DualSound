#!/usr/bin/env python3
"""dualsound: one sound, two earphones, with an equalizer (Fedora / PipeWire)."""
import json, math, os, signal, struct, subprocess, sys, time, wave
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, Gio, GLib

FREQS = [100, 200, 400, 800, 1500, 3000, 6000, 9000, 13000]
FX = ["Bass boost", "Clarity"]
# nine EQ bands, then bass boost and clarity
MODES = {"Games":  [-2, -2, -1, 0, 1, 4, 4, 2, 1, 0, 3],
         "Movies": [3, 2, 0, 0, 2, 3, 1, 1, 2, 4, 1],
         "Video":  [0, -1, 0, 1, 3, 3, 2, 0, 0, 1, 2],
         "Music":  [3, 2, 0, -1, -1, 0, 2, 2, 3, 3, 2],
         "Call":   [-8, -5, -1, 2, 4, 4, 2, -2, -5, 0, 2]}
SAVE = os.path.expanduser("~/.config/dualsound-v2.json")
CONF = os.path.join(GLib.get_user_runtime_dir(), "dualsound-eq.conf")

APP_ID = "io.github.dualsound"
RUN = GLib.get_user_runtime_dir()
SYNC_CONF = os.path.join(RUN, "dualsound-sync.conf")
SYNC_SAVE = os.path.expanduser("~/.config/dualsound-sync.json")
CLICK = os.path.join(RUN, "dualsound-click.wav")

def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def node_id(name):
    dump = subprocess.run(["pw-dump"], capture_output=True, text=True, check=True).stdout
    return next((o["id"] for o in json.loads(dump)
                 if ((o.get("info") or {}).get("props") or {}).get("node.name") == name), None)

def sync_config(sinks, delays):
    """One delay line in front of each earphone."""
    chain = """
  { name = libpipewire-module-filter-chain args = {
      node.description = "dualsound sync %d"
      filter.graph = { nodes = [ { type = builtin name = d label = delay
        config = { "max-delay" = 1.0 } control = { "Delay (s)" = %f } } ] }
      audio.channels = 2
      audio.position = [ FL FR ]
      capture.props = { node.name = "dual_sync%d" media.class = Audio/Sink }
      playback.props = { node.name = "dual_sync%d_out" node.passive = true
                         target.object = "%s" node.dont-reconnect = true }
  } }"""
    head = eq_config([0] * 11).split("  { name = libpipewire-module-filter-chain")[0]
    return head + "".join(chain % (i, d, i, i, k) for i, (k, d) in enumerate(zip(sinks, delays))) + "\n]\n"

def make_click():
    """A short tick every second, for lining up the two earphones by ear."""
    rate = 48000
    tick = [int(14000 * math.sin(2 * math.pi * 1500 * t / rate) * (1 - t / 960)) for t in range(960)]
    second = tick + [0] * (rate - len(tick))
    with wave.open(CLICK, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate)
        f.writeframes(struct.pack(f"<{rate}h", *second) * 8)

def pactl(*args):
    return subprocess.run(["pactl", *args], capture_output=True, text=True, check=True).stdout

def unload():
    for line in pactl("list", "short", "modules").splitlines():
        if "sink_name=dual_bt" in line:
            pactl("unload-module", line.split()[0])

def outputs():
    """(id, friendly name) of Bluetooth and aux outputs, Bluetooth first."""
    sinks = json.loads(pactl("-f", "json", "list", "sinks"))
    found = [(s["name"], s["description"],
              int(next(iter(s["volume"].values()))["value_percent"].rstrip("%"))) for s in sinks
             if s["name"].startswith("bluez_output")
             or (s["name"].startswith("alsa_output") and "hdmi" not in s["name"].lower())]
    return sorted(found, key=lambda x: (not x[0].startswith("bluez"), "Speaker" in x[0]))

def live_params(v):
    """Gains for the running filter, in node order n0..n11."""
    preamp = -(max(*v[:9], 0) + max(v[9], v[10]))
    return "{ params = [ %s ] }" % " ".join(
        f'"n{i}:Gain" {float(g)}' for i, g in enumerate([preamp, *v]))

def eq_config(v):
    def node(n, label, freq, gain, q=1.0):
        return (f'{{ type = builtin name = n{n} label = {label} '
                f'control = {{ "Freq" = {freq} "Q" = {q} "Gain" = {gain} }} }}')
    gains, bass, clarity = v[:9], v[9], v[10]
    # first node lowers the level so boosts do not distort
    nodes = [node(0, "bq_highshelf", 0, -(max(*gains, 0) + max(bass, clarity)))]
    nodes += [node(i + 1, "bq_peaking", f, g) for i, (f, g) in enumerate(zip(FREQS, gains))]
    nodes += [node(10, "bq_lowshelf", 110, bass, 0.7), node(11, "bq_highshelf", 5000, clarity, 0.7)]
    links = " ".join(f'{{ output = "n{i}:Out" input = "n{i+1}:In" }}' for i in range(11))
    return """
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert
                     support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-rt flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native }
  { name = libpipewire-module-client-node }
  { name = libpipewire-module-adapter }
  { name = libpipewire-module-filter-chain args = {
      node.description = "dualsound"
      filter.graph = { nodes = [ %s ] links = [ %s ] }
      audio.channels = 2
      audio.position = [ FL FR ]
      capture.props = { node.name = "dual_eq" media.class = Audio/Sink }
      playback.props = { node.name = "dual_eq_out" node.passive = true target.object = "dual_bt" }
  } }
]
""" % ("\n".join(nodes), links)

CSS = b"""
window, headerbar { background: #14141a; color: #f2f2f5; border: none; box-shadow: none; }
headerbar { padding: 12px 20px 4px; }
label { color: #f2f2f5; }
label.title { font-size: 22px; font-weight: 800; }
label.dim { color: #a2a2b0; }
.card { background: #1e1e27; border-radius: 16px; padding: 16px; }
.one { border-top: 3px solid #ff4d64; }
.two { border-top: 3px solid #ffb0bb; }
.name { font-weight: bold; }
.one .name { color: #ff4d64; }
.two .name { color: #ffb0bb; }
combobox button, button.round, .preset { background: #2a2a36; color: #f2f2f5; border: none;
  box-shadow: none; text-shadow: none; border-radius: 12px; padding: 8px 14px; }
button:hover { background-image: image(alpha(white, 0.08)); }
scale trough { background: #353545; min-height: 6px; border-radius: 6px; }
scale highlight { background: #ff4d64; border-radius: 6px; }
scale slider { background: #ffffff; border: none; box-shadow: none; min-width: 16px; min-height: 16px; }
.two scale highlight { background: #ffb0bb; }
.sync scale highlight { background: transparent; }
.preset:checked { background: #ff4d64; }
button.power { min-width: 140px; min-height: 44px; border-radius: 44px; font-size: 17px;
  background: #ff4d64; color: #ffffff; border: none; box-shadow: none; text-shadow: none; }
button.power label { color: #ffffff; }
button.power.on { background: #353545; }
"""

def styled(widget, name):
    widget.get_style_context().add_class(name)
    return widget

def round_button(text, tip, action):
    b = styled(Gtk.Button(label=text, valign=Gtk.Align.CENTER), "round")
    b.set_tooltip_text(tip)
    b.connect("clicked", action)
    return b

class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="dualsound")
        self.delays, self.busy, self.active, self.previous = None, False, (), None
        self.sync_timer, self.syncs = None, read_json(SYNC_SAVE)
        self.eq, self.on, self.timer, self.loading, self.drag = None, False, None, False, None
        self.values = {m: list(v) for m, v in MODES.items()}
        try:
            with open(SAVE) as f:
                self.values.update(json.load(f))
        except (OSError, ValueError):
            pass
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, 600)
        self.set_default_size(820, 740)
        self.mode, self.sel, self.node = "Music", 0, None
        bar = Gtk.HeaderBar()
        bar.set_custom_title(Gtk.Box())
        bar.pack_start(styled(Gtk.Label(label="dualsound"), "title"))
        bar.pack_end(round_button("✕", "Close window (sound keeps playing)", lambda *_: self.close()))
        bar.pack_end(round_button("–", "Minimize", lambda *_: self.iconify()))
        quit_button = styled(Gtk.Button(label="Quit"), "preset")
        quit_button.set_tooltip_text("Stop the sound and exit")
        quit_button.connect("clicked", lambda *_: app.activate_action("quit", None))
        bar.pack_end(quit_button)
        self.set_titlebar(bar)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=20)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(box)
        self.add(scroll)
        top = Gtk.Box(spacing=14, homogeneous=True)
        self.devs, self.vols, self.levels = [], [], {}
        for n, cls in enumerate(("one", "two")):
            card = styled(styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), "card"), cls)
            card.add(styled(Gtk.Label(label=f"Earphone {n + 1}", xalign=0), "name"))
            combo = Gtk.ComboBoxText()
            for cell in combo.get_cells():
                cell.set_property("ellipsize", 3)
                cell.set_property("width-chars", 24)
            card.add(combo)
            card.add(Gtk.Label(label="Volume", xalign=0))
            vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
            vol.set_value_pos(Gtk.PositionType.RIGHT)
            vol.connect("value-changed", self.volume, n)
            combo.connect("changed", self.picked, n)
            card.add(vol)
            self.devs.append(combo)
            self.vols.append(vol)
            top.add(card)
        box.add(top)

        sync = styled(styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6), "card"), "sync")
        head = Gtk.Box(spacing=10)
        head.add(styled(Gtk.Label(label="Sync", xalign=0), "name"))
        self.sync_text = styled(Gtk.Label(xalign=0), "dim")
        head.pack_start(self.sync_text, True, True, 0)
        test = styled(Gtk.Button(label="Play test ticks"), "preset")
        test.connect("clicked", self.test)
        head.pack_end(test, False, False, 0)
        sync.add(head)
        self.sync = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -500, 500, 5)
        self.sync.set_draw_value(False)
        self.sync.add_mark(-500, Gtk.PositionType.BOTTOM, "Delay earphone 1")
        self.sync.add_mark(0, Gtk.PositionType.BOTTOM, "0")
        self.sync.add_mark(500, Gtk.PositionType.BOTTOM, "Delay earphone 2")
        self.sync.connect("value-changed", self.sync_moved)
        sync.add(self.sync)
        box.add(sync)

        row = Gtk.Box(spacing=6)
        self.presets, group = {}, None
        for m in MODES:
            b = styled(Gtk.RadioButton.new_with_label_from_widget(group, m), "preset")
            group = group or b
            b.set_mode(False)
            row.add(b)
            self.presets[m] = b
        self.presets[self.mode].set_active(True)
        self.reset_button = styled(Gtk.Button(), "preset")
        self.reset_button.connect("clicked", self.reset)
        row.pack_end(self.reset_button, False, False, 0)
        box.add(row)

        self.graph = Gtk.DrawingArea(hexpand=True, can_focus=True)
        self.graph.set_size_request(520, 180)
        self.graph.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                              | Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.graph.connect("draw", self.draw)
        self.graph.connect("button-press-event", self.press)
        self.graph.connect("motion-notify-event", self.move)
        self.graph.connect("button-release-event", self.release)
        self.graph.connect("key-press-event", self.key)
        box.pack_start(self.graph, True, True, 0)

        fx = Gtk.Box(spacing=24, homogeneous=True)
        self.scales = []
        for i, name in enumerate(FX):
            pair = Gtk.Box(spacing=10)
            pair.add(Gtk.Label(label=name))
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 8, 1)
            sc.set_value_pos(Gtk.PositionType.RIGHT)
            sc.connect("value-changed", self.slide, 9 + i)
            pair.pack_start(sc, True, True, 0)
            fx.add(pair)
            self.scales.append(sc)
        box.add(fx)

        bottom = Gtk.Box(spacing=14)
        self.power = styled(Gtk.Button(label="Start"), "power")
        self.power.connect("clicked", lambda *_: self.stop() if self.on else self.start())
        bottom.pack_start(self.power, False, False, 0)
        self.status = styled(Gtk.Label(label="Pick two earphones, then press Start.", xalign=0), "dim")
        self.status.set_line_wrap(True)
        bottom.pack_start(self.status, True, True, 0)
        bottom.pack_end(round_button("↻", "Find earphones", self.refresh), False, False, 0)
        box.add(bottom)

        for m, b in self.presets.items():
            b.connect("toggled", self.choose, m)
        self.connect("delete-event", self.on_close)
        self.load()
        self.refresh()
        self.show_sync()

    def choose(self, button, mode):
        if button.get_active():
            self.mode = mode
            self.load()

    def refresh(self, *_):
        try:
            found = outputs()
        except Exception as e:
            self.status.set_text(f"Error: {e}")
            return
        self.busy = True
        self.levels = {sink: level for sink, _, level in found}
        for index, combo in enumerate(self.devs):
            old = combo.get_active_id()
            combo.remove_all()
            for sink, desc, _ in found:
                combo.append(sink, desc)
            if not (old and combo.set_active_id(old)) and len(found) > index:
                combo.set_active(index)
        self.busy = False

    def picked(self, combo, n):
        sink = combo.get_active_id()
        self.vols[n].set_sensitive(sink is not None)
        if sink:
            self.loading = True
            self.vols[n].set_value(self.levels[sink])
            self.loading = False
        if not self.busy:
            self.show_sync()
            if self.on and sink and sink not in self.active:
                self.start()

    def pair(self):
        return tuple(c.get_active_id() for c in self.devs)

    def show_sync(self):
        ms = self.syncs.get("|".join(map(str, self.pair())), 0)
        self.sync.set_value(ms)
        self.describe(ms)

    def describe(self, ms):
        self.sync_text.set_text("No delay added" if not ms else
                                f"Earphone {1 if ms < 0 else 2} delayed by {abs(ms)} ms")

    def delay_values(self):
        ms = int(self.sync.get_value())
        return max(0, -ms) / 1000, max(0, ms) / 1000

    def sync_moved(self, scale):
        ms = int(scale.get_value())
        self.describe(ms)
        self.syncs["|".join(map(str, self.pair()))] = ms
        if self.sync_timer:
            GLib.source_remove(self.sync_timer)
        self.sync_timer = GLib.timeout_add(80, self.apply_sync)

    def apply_sync(self):
        self.sync_timer = None
        try:
            os.makedirs(os.path.dirname(SYNC_SAVE), exist_ok=True)
            with open(SYNC_SAVE, "w") as f:
                json.dump(self.syncs, f)
            if self.on:
                for i, secs in enumerate(self.delay_values()):
                    subprocess.run(["pw-cli", "set-param", str(node_id(f"dual_sync{i}")), "Props",
                                    '{ params = [ "d:Delay (s)" %f ] }' % secs],
                                   capture_output=True, check=True)
        except Exception as e:
            self.status.set_text(f"Error: {e}")
        return False

    def test(self, *_):
        if not self.on:
            self.status.set_text("Press Start first, then play the test ticks.")
            return
        make_click()
        subprocess.Popen(["paplay", CLICK])

    def on_close(self, *_):
        if not self.on:
            return False  # nothing playing, so really close
        self.hide()
        note = Gio.Notification.new("dualsound is still playing")
        note.set_body("Open dualsound again to change settings.")
        note.set_default_action("app.show")
        note.add_button("Stop and quit", "app.quit")
        self.get_application().send_notification("playing", note)
        return True

    def volume(self, scale, n):
        sink = self.devs[n].get_active_id()
        if sink and not self.loading:
            self.levels[sink] = int(scale.get_value())
            try:
                pactl("set-sink-volume", sink, f"{self.levels[sink]}%")
            except Exception as e:
                self.status.set_text(f"Error: {e}")

    def load(self, *_):
        self.reset_button.set_label(f"Reset {self.mode}")
        self.loading = True
        for s, v in zip(self.scales, self.values[self.mode][9:]):
            s.set_value(v)
        self.loading = False
        self.changed()

    def reset(self, *_):
        mode = self.mode
        self.values[mode] = list(MODES[mode])
        self.load()

    def slide(self, scale, i):
        if not self.loading:
            self.values[self.mode][i] = int(scale.get_value())
            self.changed()

    def point(self, i, gain):
        w, h = self.graph.get_allocated_width(), self.graph.get_allocated_height()
        return 34 + i * (w - 68) / 8, (h - 16) / 2 - gain * (h - 70) / 20

    def draw(self, area, cr):
        w, h = area.get_allocated_width(), area.get_allocated_height()
        pts = [self.point(i, g) for i, g in enumerate(self.values[self.mode][:9])]
        r = 16  # rounded card
        for cx, cy, a in ((w - r, r, -1.571), (w - r, h - r, 0), (r, h - r, 1.571), (r, r, 3.142)):
            cr.arc(cx, cy, r, a, a + 1.571)
        cr.set_source_rgb(0.067, 0.067, 0.067)
        cr.fill()
        cr.set_line_width(1)
        cr.set_font_size(12)
        for (x, _), f in zip(pts, FREQS):
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.move_to(x, 18)
            cr.line_to(x, h - 34)
            cr.stroke()
            text = f"{f/1000:g}k" if f >= 1000 else str(f)
            cr.set_source_rgb(0.604, 0.604, 0.604)
            cr.move_to(x - cr.text_extents(text).width / 2, h - 12)
            cr.show_text(text)
        zero = self.point(0, 0)[1]
        for g, text in ((10, "+10"), (0, "0"), (-10, "−10")):
            y = self.point(0, g)[1]
            cr.set_source_rgba(1, 1, 1, 0.3 if g == 0 else 0.08)
            cr.move_to(34, y)
            cr.line_to(w - 34, y)
            cr.stroke()
            cr.set_source_rgb(0.604, 0.604, 0.604)
            cr.move_to(4, y + 4)
            cr.show_text(text)
        cr.new_path()
        for x, y in pts:
            cr.line_to(x, y)
        cr.line_to(pts[-1][0], zero)
        cr.line_to(pts[0][0], zero)
        cr.set_source_rgba(0.902, 0.224, 0.314, 0.2)
        cr.fill()
        cr.set_line_width(3)
        cr.set_source_rgb(0.902, 0.224, 0.314)
        for x, y in pts:
            cr.line_to(x, y)
        cr.stroke()
        v = self.values[self.mode]
        cr.set_dash([6, 4])
        cr.set_line_width(2)
        cr.set_source_rgb(0.945, 0.961, 0.976)
        for i, f in enumerate(FREQS):  # approximate shelf shapes
            total = v[i] + v[9] / (1 + (f / 110) ** 2) + v[10] / (1 + (5000 / f) ** 2)
            cr.line_to(*self.point(i, min(11, max(-11, total))))
        cr.stroke()
        cr.set_dash([])
        cr.set_line_width(3)
        for x, y in pts:
            cr.arc(x, y, 8, 0, 6.284)
            cr.set_source_rgb(0.067, 0.067, 0.067)
            cr.fill_preserve()
            cr.set_source_rgb(1.0, 0.36, 0.44)
            cr.stroke()
        i = self.drag if self.drag is not None else self.sel if area.has_focus() else None
        if i is not None:
            x, y = pts[i]
            cr.set_source_rgb(0.945, 0.961, 0.976)
            cr.move_to(x - 16, y - 14)
            cr.show_text(f"{v[i]:+d} dB")

    def release(self, *_):
        self.drag = None
        self.graph.queue_draw()

    def key(self, _, event):
        k = event.keyval
        if k in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.sel = min(8, max(0, self.sel + (1 if k == Gdk.KEY_Right else -1)))
            self.graph.queue_draw()
        elif k in (Gdk.KEY_Up, Gdk.KEY_Down):
            v = self.values[self.mode]
            v[self.sel] = min(10, max(-10, v[self.sel] + (1 if k == Gdk.KEY_Up else -1)))
            self.changed()
        else:
            return False
        return True

    def press(self, _, event):
        self.graph.grab_focus()
        step = (self.graph.get_allocated_width() - 68) / 8
        self.drag = self.sel = min(8, max(0, round((event.x - 34) / step)))
        self.move(_, event)

    def move(self, _, event):
        if self.drag is None:
            return
        h = self.graph.get_allocated_height()
        gain = round(((h - 16) / 2 - event.y) * 20 / (h - 70))
        self.values[self.mode][self.drag] = min(10, max(-10, gain))
        self.changed()

    def changed(self):
        self.graph.queue_draw()
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(60, self.apply)

    def apply(self):
        self.timer = None
        try:
            os.makedirs(os.path.dirname(SAVE), exist_ok=True)
            with open(SAVE, "w") as f:
                json.dump(self.values, f)
            if self.on:
                self.update_filter()
        except Exception as e:
            self.status.set_text(f"Error: {e}")
        return False

    def kill_filter(self):
        if self.eq:
            self.eq.terminate()
            self.eq.wait()
            self.eq = None

    def update_filter(self):
        """Change gains in place, without restarting the audio."""
        if not self.eq or self.eq.poll() is not None:
            return self.run_filter()
        if self.node is None:
            self.node = node_id("dual_eq")
        if self.node is None:
            raise RuntimeError("equalizer not found")
        subprocess.run(["pw-cli", "set-param", str(self.node), "Props",
                        live_params(self.values[self.mode])], capture_output=True, check=True)

    def run_filter(self):
        self.kill_filter()
        self.node = None
        with open(CONF, "w") as f:
            f.write(eq_config(self.values[self.mode]))
        self.eq = subprocess.Popen(["pipewire", "-c", CONF])
        time.sleep(0.8)
        if self.eq.poll() is not None:
            raise RuntimeError("equalizer failed to start")
        pactl("set-default-sink", "dual_eq")
        self.status.set_text("Playing on both earphones")

    def start(self):
        try:
            a, b = self.pair()
            if not a or not b or a == b:
                self.status.set_text("Pick two different earphones. Press refresh if one is missing.")
                return
            current = pactl("get-default-sink").strip()
            if not current.startswith("dual_"):
                self.previous = current
            self.teardown()
            with open(SYNC_CONF, "w") as f:
                f.write(sync_config((a, b), self.delay_values()))
            self.delays = subprocess.Popen(["pipewire", "-c", SYNC_CONF])
            time.sleep(0.8)
            if self.delays.poll() is not None:
                raise RuntimeError("sync delay failed to start")
            pactl("load-module", "module-combine-sink", "sink_name=dual_bt", "sinks=dual_sync0,dual_sync1")
            time.sleep(0.5)
            self.run_filter()
            self.on, self.active = True, (a, b)
            self.power.get_style_context().add_class("on")
            self.power.set_label("Stop")
        except Exception as e:
            self.stop()
            self.status.set_text(f"Error: {e}")

    def teardown(self):
        self.kill_filter()
        unload()
        if self.delays:
            self.delays.terminate()
            self.delays.wait()
            self.delays = None
        # leftovers from a run that crashed
        subprocess.run(["pkill", "-f", "pipewire -c .*dualsound-"])

    def stop(self):
        was_on, self.on, self.active = self.on, False, ()
        self.power.get_style_context().remove_class("on")
        self.power.set_label("Start")
        self.teardown()
        if was_on and self.previous:
            subprocess.run(["pactl", "set-default-sink", self.previous])
        self.status.set_text("Off")

class DualSound(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        for name, run in (("show", lambda *_: self.activate()), ("quit", self.shut)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", run)
            self.add_action(action)
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.shut)

    def do_activate(self):
        if not self.window:
            self.window = Window(self)
            self.window.show_all()
        self.withdraw_notification("playing")
        self.window.present()

    def do_command_line(self, line):
        if "--quit" in line.get_arguments():
            self.shut()
        else:
            self.activate()
        return 0

    def shut(self, *_):
        self.quit()
        return False

    def do_shutdown(self):
        if self.window and self.window.on:
            self.window.stop()
        Gtk.Application.do_shutdown(self)

def install():
    path = os.path.expanduser("~/.local/share/applications/" + APP_ID + ".desktop")
    old = os.path.join(os.path.dirname(path), "dualsound.desktop")
    if os.path.exists(old):
        os.remove(old)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=dualsound\n"
                f'Exec=python3 "{os.path.abspath(__file__)}"\n'
                "Icon=audio-headphones\nCategories=AudioVideo;\n")
    print("Added to your app menu.")

if __name__ == "__main__":
    if "--install" in sys.argv:
        install()
    else:
        sys.exit(DualSound().run(sys.argv))
