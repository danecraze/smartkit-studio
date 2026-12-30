"""SmartKit Studio v0.4 – turn any drum VST3 kit (Superior Drummer 3, Steven Slate Drums ...) into an
Alesis Strike / Strike Pro kit that fits the module's 200 MB sample memory.

Double-click "SmartKit Studio.bat" to start.
"""
import os, sys, json, re, threading, queue, time, traceback, types
import tkinter as tk
from tkinter import ttk, filedialog

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np
import host as H
import smartkit as SK
import sd3state, sd3names, ssd5state
import sources as SRC
import theme as T
messagebox = T.messagebox                         # SmartKit-themed pop-ups
import levelcal

if sys.platform == 'win32':                     # own taskbar entry (with SmartKit's icon, not Python's) –
    try:                                        # must be set before the first window exists
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('SmartKitStudio.App')
    except Exception:
        pass
from analyse import load_articulation, dedupe, read_wav, measure, guess_role
from plan import Artic, WEIGHT, MANUAL_DEFAULT

VERSION = '0.29'
PROJECTS = os.path.join(HERE, 'Projects')
PRESETS = os.path.join(HERE, 'Presets')
SETTINGS_DIR = os.path.join(HERE, 'Settings')
SETTINGS_FILE = os.path.join(HERE, 'studio_settings.json')
ROLES = ['kick', 'snare', 'rim', 'tom', 'hihat', 'pedal', 'crash', 'ride', 'other']
PADS = ['K1H', 'K2H', 'S1H', 'S1R', 'T1H', 'T1R', 'T2H', 'T2R', 'T3H', 'T3R', 'T4H', 'T4R',
        'C1B', 'C1E', 'C2B', 'C2E', 'C3B', 'C3E', 'R1B', 'R1E', 'R1D']
PAD_NAMES = {'K1H': 'Kick', 'K2H': 'Kick rim', 'S1H': 'Snare head', 'S1R': 'Snare rim', 'T1H': 'Tom 1', 'T1R': 'Tom 1 rim',
             'T2H': 'Tom 2', 'T2R': 'Tom 2 rim', 'T3H': 'Tom 3', 'T3R': 'Tom 3 rim', 'T4H': 'Tom 4', 'T4R': 'Tom 4 rim',
             'C1B': 'Crash 1 bow', 'C1E': 'Crash 1 edge', 'C2B': 'Crash 2 bow', 'C2E': 'Crash 2 edge',
             'C3B': 'Crash 3 bow', 'C3E': 'Crash 3 edge', 'R1B': 'Ride bow', 'R1E': 'Ride edge', 'R1D': 'Ride bell'}
HAT_SLOTS = (['H1B closed'] + [f'H1B open {i}' for i in range(1, 6)] +
             ['H1E closed'] + [f'H1E open {i}' for i in range(1, 6)] + ['H1F chick', 'H1F splash'])
INST_ONLY = 'INST'          # 'pad' value: build the instrument but don't put it in the kit
HAT_SLOT_NAMES = {'H1B': 'Hi-hat bow', 'H1E': 'Hi-hat edge', 'H1F': 'Hi-hat pedal'}


def pad_label(p):
    """'C1B' -> 'Crash 1 bow', 'H1B open 2' -> 'Hi-hat bow open 2'."""
    if p == INST_ONLY:
        return 'instrument only'
    if p[:3] in HAT_SLOT_NAMES:
        return f'{HAT_SLOT_NAMES[p[:3]]} {p[4:]}'.strip()
    return PAD_NAMES.get(p, p)


def pads_text(pads):
    return ', '.join(pad_label(p) for p in pads)
STEREO_MODES = ['mono', 'stereo if wide', 'stereo']
SR_MODES = ['44.1 kHz – smaller, the plugin\'s own rate', '48 kHz – like the factory samples']
STEREO_POS_MODES = ['Centred, pan like the plugin', 'Exactly like the plugin', 'Centred, pan 0']
STEREO_POS_KEYS = {STEREO_POS_MODES[0]: 'centre_pan', STEREO_POS_MODES[1]: 'plugin', STEREO_POS_MODES[2]: 'centre'}
MEM_MODES = ['Auto – SmartKit decides', 'Semi-auto – I choose per type']
DEFAULT_STEREO = {'crash': 'stereo if wide', 'ride': 'stereo if wide', 'hihat': 'stereo if wide'}
TYPE_NAMES = {'kick': 'Kick', 'snare': 'Snare', 'rim': 'Rim / sidestick', 'tom': 'Toms', 'hihat': 'Hi-hat',
              'pedal': 'Hi-hat pedal', 'crash': 'Crash / china / splash', 'ride': 'Ride', 'other': 'Other'}
MEMORY_HELP = (
    "The Strike loads every sample of a kit into its 200 MB sample memory before the kit plays, so everything "
    "has to fit at once. SmartKit starts every sound small (3 velocity layers, 2 takes, short tails), then hands "
    "out upgrades one at a time – more velocity layers (smoother dynamics), more takes per layer (round robins, "
    "less machine-gun) and longer tails – each to the sound where it buys the most quality per MB, times that "
    "type's priority, until the memory is full.\n\n"
    "Priority: 10 = upgraded first, 5 = half as keen, 0 = always the smallest setting. Stereo doubles a sound's "
    "memory; 'stereo if wide' keeps stereo only when the recording really is wide (cymbals, overheads).\n\n"
    "Semi-auto: you set velocity layers, round robins and tail (dB below the loudest hit: −60 short, −84 long) "
    "per type – hi-hat layers are per pedal position. If it all fits, every type gets exactly that; if not, the "
    "lowest priorities are lowered first (the memory plan shows what each instrument gets).")
FOLDER_MODES = ['A folder per type (<kit> KICKS, <kit> SNARES …)', 'One folder for the whole kit',
                'Shared type folders (all KICKS, all SNARES …)', 'Kit folder with type subfolders (<kit>\\SNARE …)']
FOLDER_NESTED = FOLDER_MODES[3]
COMP_MODES = ['Off – even, consistent layers', 'More layers for the hard hits', 'More layers + restore loudness steps']
AUDIO_DEFAULT, AUDIO_OFF = 'Windows default output', 'off (silent)'
LEVEL_MODES = ['Keep the kit balance', 'Every instrument at full level', "Full level, pads keep the plugin's mix"]
FILL_MODES = ['play the partner zone', 'stay silent']
HATPOS_MODES = ['Every opening the plugin has', '5 – like the factory hats']
# settings saved by older versions (long option texts) → today's names
_OLD = {
    'srate': ["44.1 kHz (the plugin's own rate, ~8 % smaller)", '48 kHz (like the factory samples)'],
    'stpos': ["Centred samples + the plugin's left/right on the pad pan (like Level for loudness)",
              'Exactly as the plugin plays it (stereo kept, mono samples panned like the plugin)',
              'Centred – samples in the middle, pads at pan 0'],
    'memmode': ['Auto – SmartKit works out the best use of the memory',
                'Semi-auto – I choose layers, round robins and tails per type'],
    'folders': ['A folder per type: <kit> KICKS, <kit> SNARES …', 'One folder for the whole kit',
                'Shared type folders: all KICKS, all SNARES …', 'Kit folder with type subfolders: <kit>\\CRASH, <kit>\\SNARE …'],
    'comp': ['Off – layers follow the loudness (even, consistent)', 'More layers for the hard hits only',
             'More layers for the hard hits + restore loudness steps'],
    'levels': ['Keep the kit balance (one gain for all)', 'Maximise every instrument (each to 0 dBFS)',
               "Every instrument at full level, kit pads keep the plugin's mix"],
}
_NEW = {'srate': SR_MODES, 'stpos': STEREO_POS_MODES, 'memmode': MEM_MODES, 'folders': FOLDER_MODES,
        'comp': COMP_MODES, 'levels': LEVEL_MODES}
LEGACY = {k: dict(zip(_OLD[k], _NEW[k])) for k in _OLD}
LEGACY['folders']['Shared type folders: all KICKS, all SNARES … (like your SD card)'] = FOLDER_MODES[2]
LEGACY['levels']['Maximise every instrument (each to -1 dBFS)'] = LEVEL_MODES[1]

# ---- Strike settings (step 4): per type layer defaults, written into each instrument and the kit pads
REVERB_TYPES = ['OFF', 'AmbBrite', 'BdSpring', 'BigGate', 'CloseMic', 'FxGate', 'HugeSpac', 'LgSpacy', 'Md80sRm',
                'MdHardRm', 'MdSoftRm', 'MetalCav', 'RmSmlDrk', 'RoomGate', 'SeaWolf', 'Slapper', 'SmBathRm', 'SmPlate',
                'SmlBrite', 'Studio', 'Warehous', 'WoodRM', 'WrmStudio']
COMP_TYPES = ['OFF', 'Master 1', 'Radio 1', 'Radio 2', 'Soft Hyper', 'Bright', 'Country', 'Crunch', 'Dance', 'Hip Hop',
              'Jazz', 'Lo Boost', 'Rock 1', 'Rock 2', 'Rock 3']
EQ_FREQS = ('20 22 24 26 28 32 36 40 44 50 58 66 76 86 98 110 120 140 160 180 210 230 260 290 320 360 400 440 490 '
            '530 580 640 700 760 820 890 970 1.0k 1.1k 1.2k 1.3k 1.4k 1.5k 1.6k 1.7k 1.8k 1.9k 2.0k 2.2k 2.3k 2.4k '
            '2.6k 2.7k 2.9k 3.0k 3.2k 3.4k 3.6k 3.8k 4.0k 4.2k 4.4k 4.6k 4.8k 5.0k 5.3k 5.5k 5.8k 6.0k 6.3k 6.6k '
            '6.9k 7.2k 7.5k 7.8k 8.1k 8.4k 8.7k 9.1k 9.4k 9.8k 10.2k 10.5k 10.9k 11.3k 11.7k 12.1k 12.6k 13.0k '
            '13.4k 13.9k 14.4k 14.8k 15.3k 15.8k 16.3k 16.9k 17.4k 17.9k 18.5k').split()
# (key, column title, layer_bytes keyword or pad offset, min, max, default)
LAYER_COLS = [('level', 'Level', 'level', 0, 99, 99), ('pan', 'Pan', 'pan', -50, 50, 0),
              ('decay', 'Decay', 'decay', 0, 99, 98), ('semi', 'Semi', 'semitone', -12, 12, 0),
              ('fine', 'Fine', 'fine', -50, 50, 0), ('cutoff', 'Cutoff', 'cutoff', 0, 99, 99),
              ('vlevel', 'Vel→Level', 'vel_level', 0, 99, 0), ('vdecay', 'Vel→Decay', 'vel_decay', -99, 99, 0),
              ('vfilter', 'Vel→Filter', 'vel_filter', -99, 99, 0), ('vtune', 'Vel→Pitch', 'vel_tune', -99, 99, 0),
              ('vlo', 'Vel low', 'vel_lo', 0, 127, 0), ('vhi', 'Vel high', 'vel_hi', 127, 127, 127),
              ('rev', 'Reverb send', 44, 0, 99, 0), ('fx', 'EQ/Comp', 46, 0, 1, 0)]
LAYER_COLS[-3] = ('vhi', 'Vel high', 'vel_hi', 0, 127, 127)
STRIKE_HELP = (
    "Written into every instrument (its defaults) and into the kit pads. Level, Decay (99 = full length), "
    "Semi/Fine (pitch), Cutoff (99 = filter open). Vel→Level 0 = the loudness changes come only from the "
    "recorded samples, as in the plugin (recommended); higher values make soft hits softer still. "
    "Vel low/high limit the velocities a pad answers to. Reverb send uses the kit reverb below. "
    "EQ/Comp: the pads of that type go through the kit's EQ and compressor (set below) – e.g. kick and snare "
    "compressed, cymbals left natural. The Strike has one EQ + compressor per kit; this chooses which pads use it.")
LAYER_ADV = {'semi', 'fine', 'cutoff', 'vlevel', 'vdecay', 'vfilter', 'vtune', 'vlo', 'vhi'}   # Advanced view only
LAYER_TIPS = {
    'level': 'Pad / instrument level (99 = full).', 'pan': 'Left −50 … right +50.',
    'decay': 'How long the sound rings (99 = full length).', 'semi': 'Pitch in semitones.',
    'fine': 'Fine pitch in cents.', 'cutoff': 'Low-pass filter (99 = open).',
    'vlevel': '0 = the loudness changes come only from the recorded samples, as in the plugin (recommended); '
              'higher values make soft hits softer still.',
    'vdecay': 'Velocity → decay length.', 'vfilter': 'Velocity → filter.', 'vtune': 'Velocity → pitch.',
    'vlo': 'Lowest velocity the pad answers to.', 'vhi': 'Highest velocity the pad answers to.',
    'rev': "How much of the pad goes to the kit's reverb.",
    'fx': "Ticked: this type goes through the kit's compressor and EQ (e.g. kick and snare), unticked: stays natural.",
}
# MIDI notes the module sends for the hi-hat (factory kits: bow 8, edge 7, pedal 22)
HAT_NOTES = {'H1B': 8, 'H1E': 7, 'H1F': 22}

STEP_TEXT = {
    'plugin': "Pick where the sounds come from: a drum plugin (load it, then choose a kit in its window) and/or "
              "samples you already have. Then go on to step 2.",
    'sounds': "Press Find sounds, then Suggest pads gives every sound a Strike pad. Listen with Space, untick what "
              "you don't want, click a pad cell to change it.",
    'settings': "The defaults suit most kits – choose where the kit goes and how much memory it may use. "
                "View → Advanced shows every option.",
    'strike': "How the kit is set up on the module: level, pan and effects per type of drum. Everything can still "
              "be changed on the module afterwards.",
    'build': "Press Record + build: SmartKit records what the plugin still has to play, fits it into the memory "
             "and writes the kit – straight onto the SD card if you chose it on step 3.",
}
# the full explanations, behind the (i) next to each step's help
STEP_DETAIL = {
    'plugin': "KIT: everything belongs to the kit named top right – type to rename it, pick another from the list, "
              "File → New kit for a fresh one.\n\n"
              "PLUGIN: 1. Pick your drum plugin.  2. Press Load plugin (Superior Drummer takes about a minute).  "
              "3. Press Open plugin window and load the kit/preset you want – click its drums to hear them. The "
              "window can stay open while you work; close it, or press the button again, when the kit is ready. "
              "Turn off humanize/randomising in the plugin. Next time you can press Use saved kit instead.\n\n"
              "SAMPLES: a sample folder (e.g. a folder in Samples on the SD card), a sampler instrument (SFZ, Decent "
              "Sampler, Hydrogen kit), Strike instruments (.sin) to rebuild with the new codes and memory plan, or "
              "long recordings (one drum played soft to loud) that are cut into single hits. No plugin and no "
              "recording needed – their sounds appear on step 2.",
    'sounds': "Superior Drummer / EZdrummer: the sounds are read from the plugin; other plugins: every MIDI note "
              "is tried. Sounds from sample sources are listed too and stay when you press Find sounds again.\n\n"
              "Click ☐ to switch a sound on/off · double-click a name to rename · right-click the type to change it "
              "· click 'layer A' or 'layer B' to choose the Strike pad(s): every pad has two layers that play "
              "together (e.g. snare head on layer A + a second snare on layer B) · Space or ▶ to listen. Values "
              "marked * were chosen automatically – check them by ear.\n\n"
              "Strike names = 5-letter code + drum, type first: SNRHD_ snare head, SNRRI_ rimshot, SNRXS_ "
              "cross-stick, KCKHD_ kick, TM1HD_ tom 1 head, TM2RI_ tom 2 rimshot, CR1ED_ crash 1 edge, CR1BW_ "
              "crash 1 bow, RD1BW_ ride bow, HHBCL_ hi-hat bow closed, HHBO1_ bow open 1, HHECL_ edge closed, "
              "HHPCL_ pedal chick … Toms and cymbals carry their number so they sit together in the module's list.\n\n"
              "Pad 'Instrument only' saves a sound as a user instrument without putting it in the kit (e.g. a "
              "rimshot you may swap in later). The type sets memory priority, stereo and hi-hat building.",
    'settings': "More velocities and takes give the memory planner more to choose from but take longer to record. "
                "Memory is the total sample memory the kit may use (the Strike Pro has 200 MB; 196 leaves a small "
                "safety margin).",
    'strike': "Written into every instrument (its defaults) and into the kit pads. Kit effects: the Strike has one "
              "reverb, one compressor and one EQ per kit; the EQ/Comp column chooses which types go through the "
              "compressor and EQ. FX1 / FX2 (delays, chorus …) are switched off.",
    'build': "Record plays every used sound at every chosen velocity (sounds already recorded are skipped unless "
             "you tick re-record). Build then plans the memory and writes Kits, Instruments and Samples to the "
             "output folder.\n\nWhen the card goes back into the module it re-reads the user kits, which takes a "
             "moment.",
}


HAT_SURFACE = {'B': 0, 'L': 1, 'E': 2, 'P': 3}           # bow (tip), bell, edge, pedal
HAT_STEP = {'TT': -2, 'CL': -1, 'MN': 0}                  # tight, closed, open min … then open 1, 2, 3 …


def art_order(r):
    """Sort key inside an instrument: hi-hats in playing order – bow tight, closed, open 1 … 5, then the bell,
    the edge (closed, open 1 … 5), the pedal chick and the foot splash. Other sounds keep their MIDI-note order."""
    if r.get('role') not in ('hihat', 'pedal'):
        return (0, 0, 0)
    code = str(r.get('sfx') or str(r.get('name', '')).split('_')[0]).upper()
    pads = ' '.join(r.get('pads', []))
    if not code.startswith('HH') or len(code) < 3:
        m = re.search(r'H1([BEF]) (closed|open|chick|splash)\s*(\d*)', pads)       # fall back to the hat pad slot
        if not m:
            return (1, 9, 0)
        surf = {'B': 0, 'E': 2, 'F': 3}[m.group(1)]
        step = {'closed': -1, 'chick': -1, 'splash': 9}.get(m.group(2), int(m.group(3) or 1))
        return (1, surf, step)
    surf = 3 if r.get('role') == 'pedal' else HAT_SURFACE.get(code[2], 4)
    rest = code[3:]
    if surf == 3:
        step = 9 if rest.startswith('SP') else -1                             # chick first, foot splash last
    elif rest in HAT_STEP:
        step = HAT_STEP[rest]
    else:
        m = re.search(r'(\d+)', rest)
        step = int(m.group(1)) if m else 5
    return (1, surf, step)


def kit_layout(raw):
    """Drums and articulations of the plugin's kit: Superior Drummer / EZdrummer, or Steven Slate Drums 5."""
    return sd3state.parse(raw) or ssd5state.parse(raw)


def safe_name(s):
    """Kit / project folder name (never '.', '..' or empty, so it always stays inside Projects)."""
    return SK.safe(s, 26, fallback='Kit')


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'SmartKit Studio {VERSION} – drum VST to Alesis Strike')
        self.geometry('1080x790'); self.minsize(900, 620)
        self.host = H.DrumHost()
        self.q = queue.Queue()
        self.busy = False
        self.cancel_flag = False
        self.rows = {}
        self._adv, self._adv_info, self.view_hooks = [], {}, []    # Simple / Advanced view
        self.layout = []          # articulations read from the plugin
        self.sources = []         # sample sources (folders, SFZ, Strike instruments …) added on step 1
        self.editor = None
        try:
            self.st = json.load(open(SETTINGS_FILE))
        except Exception:
            self.st = {}
        self.v_theme = tk.StringVar(value=self.st.get('theme', 'dark'))
        T.apply(self, self.v_theme.get())
        T.title_bar(self)
        self.set_icon()
        self.make_menu()
        sb = ttk.Frame(self, style='Bar.TFrame'); sb.pack(fill='x', side='bottom')
        ttk.Separator(sb).pack(fill='x', side='top')
        self.status = tk.StringVar(value='Ready.')
        ttk.Label(sb, textvariable=self.status, anchor='w', style='Bar.TLabel').pack(side='left', fill='x', expand=True,
                                                                                    padx=12, pady=5)
        self.mem_bar = T.MemoryBar(sb, width=190, height=14, on_panel=True)
        self.mem_bar.pack(side='right', padx=(6, 12), pady=5)
        T.tip(self.mem_bar, "The kit's sample memory, from the last memory plan or build (Strike Pro: 200 MB).")
        ttk.Label(sb, text='KIT MEMORY', style='BarMuted.TLabel').pack(side='right')
        self.busybar = ttk.Progressbar(sb, mode='indeterminate', length=140)
        self.stop_btn = ttk.Button(sb, text='■  Stop', style='Stop.TButton', command=self.stop, takefocus=False)
        nb = ttk.Notebook(self, style='Steps.TNotebook')
        self.steps = T.StepBar(self, nb); self.steps.pack(fill='x', side='top')
        ttk.Separator(self).pack(fill='x', side='top')
        nb.pack(fill='both', expand=True)
        _add = nb.add
        nb.add = lambda child, **kw: (_add(child, **kw), self.steps.add(kw.get('text', '')))
        self.nb = nb
        self.tab_plugin(nb); self.tab_sounds(nb); self.tab_settings(nb); self.tab_strike(nb); self.tab_build(nb)
        self.retag()
        self.apply_view(save=False)
        self.after(100, self.pump)
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.refresh_project()

    # ============================================================ helpers
    def instructions(self, parent, key):
        """The help text at the top of a step; click 'What to do' to fold it away (remembered)."""
        f = ttk.Frame(parent); f.pack(fill='x', padx=16, pady=(12, 8))
        hrow = ttk.Frame(f); hrow.pack(anchor='w')
        head = ttk.Label(hrow, style='HelpHead.TLabel', cursor='hand2')
        head.pack(side='left')
        if key in STEP_DETAIL:
            T.info(hrow, STEP_DETAIL[key]).pack(side='left', padx=(8, 0))
        body = T.WrapLabel(f, text=STEP_TEXT[key], style='Help.TLabel')
        if not hasattr(self, 'help_parts'):
            self.help_parts = []
        self.help_parts.append((head, body))
        self.show_help()

        def toggle(_e=None):
            self.st['help'] = not self.st.get('help', True); self.show_help(); self.save_settings()
        head.bind('<Button-1>', toggle)
        head.bind('<Enter>', lambda e: head.state(['active'])); head.bind('<Leave>', lambda e: head.state(['!active']))

    def show_help(self):
        on = self.st.get('help', True)
        for h, b in self.help_parts:
            h.configure(text=('▾  WHAT TO DO' if on else '▸  WHAT TO DO  (click to show)'))
            if on: b.pack(fill='x', anchor='w', pady=(4, 0))
            else: b.pack_forget()

    def page(self, nb, title):
        """A notebook page that scrolls when the window is too small for it."""
        p = T.ScrollPage(nb); nb.add(p, text=title)
        return p.body

    def set_icon(self):
        T.app_icon(self)

    # ---------- Simple / Advanced view
    def adv(self, *ws):
        """Widgets shown only in the Advanced view."""
        self._adv.extend(ws)
        return ws[0]

    def advanced(self):
        return hasattr(self, 'v_view') and self.v_view.get() == 'advanced'

    def mark_view(self):
        for val, b in getattr(self, 'view_btns', {}).items():
            b.configure(style='SegOn.TButton' if self.v_view.get() == val else 'Seg.TButton')

    def apply_view(self, save=True):
        self.mark_view()
        on = self.advanced()
        for w in self._adv:
            key = str(w)
            if key not in self._adv_info:
                mgr = w.winfo_manager()
                order = [str(x) for x in w.master.pack_slaves()] if mgr == 'pack' else None
                info = {k: v for k, v in w.pack_info().items() if k != 'in'} if mgr == 'pack' else None
                self._adv_info[key] = (mgr, info, order)
            mgr, info, order = self._adv_info[key]
            if mgr == 'grid':
                w.grid() if on else w.grid_remove()
            elif mgr == 'pack':
                if not on:
                    w.pack_forget()
                elif not w.winfo_manager():
                    later = order[order.index(key) + 1:]
                    nxt = next((x for x in later if self.nametowidget(x).winfo_manager() == 'pack'), None)
                    w.pack(**info, **({'before': self.nametowidget(nxt)} if nxt else {}))
        for h in self.view_hooks:
            try:
                h()
            except tk.TclError:
                pass
        if save:
            self.save_settings()

    def set_theme(self):
        T.apply(self, self.v_theme.get())
        if hasattr(self, 'tree_lines'):
            self.tree_lines()
        self.retag(); self.save_settings()

    def retag(self):
        if hasattr(self, 'logbox'):
            self.logbox.tag_configure('err', foreground=T.C['err'])
            self.logbox.tag_configure('warn', foreground=T.C['warn'])
            self.logbox.tag_configure('ok', foreground=T.C['ok'])
            self.logbox.tag_configure('head', foreground=T.C['muted'], font=T.F['semi'])
        if hasattr(self, 'tree'):
            self.tree.tag_configure('off', foreground=T.C['faint'])
            self.tree.tag_configure('group', font=T.F['semi'])

    def project_dir(self):
        return os.path.join(PROJECTS, safe_name(self.v_kit.get()))

    def save_settings(self):
        keys = ['plugin', 'kit', 'notes', 'vstep', 'reps', 'budget', 'curve', 'gain', 'hat', 'hat_fade', 'out',
                'template', 'extra_mb', 'levels', 'fill_empty', 'loadwait', 'inst_only', 'folders',
                'comp', 'comp_db', 'srate', 'stpos', 'memmode', 'hatpos']
        d = {k: getattr(self, 'v_' + k).get() for k in keys if hasattr(self, 'v_' + k)}
        if hasattr(self, 'v_prio'):
            d['priority'] = {r: v.get() for r, v in self.v_prio.items()}
            d['stereo_by_type'] = {r: v.get() for r, v in self.v_ster.items()}
            d['manual'] = {r: [v.get() for v in vs] for r, vs in self.v_manual.items()}
        if self.st.get('before_mono_pa'): d['before_mono_pa'] = self.st['before_mono_pa']
        d['load_seconds'] = self.st.get('load_seconds', 70)
        d['folders_v10'] = True
        d['comp_v18'] = True
        d['rec_v18'] = True
        d['rec_v20'] = True
        d['cout_v18'] = True
        d['comp00_v18'] = True
        if hasattr(self, 'v_theme'): d['theme'] = self.v_theme.get()
        if hasattr(self, 'v_view'): d['view'] = self.v_view.get()
        d['help'] = self.st.get('help', True)
        if hasattr(self, 'v_layer'):
            d['layer'] = {r: {k: v.get() for k, v in cols.items()} for r, cols in self.v_layer.items()}
            d['kitfx'] = {k: v.get() for k, v in self.v_fx.items()}
        try:
            json.dump(d, open(SETTINGS_FILE, 'w'), indent=1)
        except Exception:
            pass

    def settings_dict(self):
        self.save_settings()
        try:
            return json.load(open(SETTINGS_FILE))
        except Exception:
            return {}

    def save_settings_as(self):
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        p = filedialog.asksaveasfilename(initialdir=SETTINGS_DIR, defaultextension='.json',
                                         filetypes=[('SmartKit settings', '*.json')], title='Save settings')
        if not p: return
        d = self.settings_dict()
        for k in ('plugin', 'kit', 'out', 'load_seconds'):     # machine / project specific: not part of a settings file
            d.pop(k, None)
        json.dump(d, open(p, 'w'), indent=1)
        self.status.set(f'Settings saved: {os.path.basename(p)}')

    def load_settings_from(self):
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        p = filedialog.askopenfilename(initialdir=SETTINGS_DIR, filetypes=[('SmartKit settings', '*.json')],
                                       title='Load settings')
        if not p: return
        try:
            d = json.load(open(p))
        except Exception as e:
            messagebox.showerror('SmartKit', f'Could not read {p}:\n{e}'); return
        for k, v in d.items():
            if hasattr(self, 'v_' + k) and isinstance(v, str):
                getattr(self, 'v_' + k).set(LEGACY.get(k, {}).get(v, v))
        for r, v in d.get('priority', {}).items():
            if r in getattr(self, 'v_prio', {}): self.v_prio[r].set(v)
        for r, v in d.get('stereo_by_type', {}).items():
            if r in getattr(self, 'v_ster', {}): self.v_ster[r].set(v)
        for r, vs in d.get('manual', {}).items():
            if r in getattr(self, 'v_manual', {}):
                for var, x in zip(self.v_manual[r], vs): var.set(x)
        for r, cols in d.get('layer', {}).items():
            for k, v in cols.items():
                if r in getattr(self, 'v_layer', {}) and k in self.v_layer[r]: self.v_layer[r][k].set(v)
        for k, v in d.get('kitfx', {}).items():
            if k in getattr(self, 'v_fx', {}): self.v_fx[k].set(v)
        self.save_settings()
        self.status.set(f'Settings loaded: {os.path.basename(p)}')

    def var(self, name, default):
        val = self.st.get(name, default)
        val = LEGACY.get(name, {}).get(val, val)          # option names of older versions
        if name == 'folders' and val == FOLDER_MODES[0] and not self.st.get('folders_v10'):
            val = FOLDER_NESTED                  # v0.10: new default, <kit>\CRASH, <kit>\SNARE …
        if name in ('vstep', 'reps') and not self.st.get('rec_v20'):
            val = {'vstep': '1', 'reps': '1'}[name]  # v0.20: every velocity (all the plugin's samples), 1 take
        if name == 'comp' and not self.st.get('comp_v18'):
            val = COMP_MODES[0]                  # v0.18: off by default (extra hard-hit layers sounded uneven)
        v = tk.StringVar(value=val); setattr(self, 'v_' + name, v); return v

    def log(self, s):
        self.q.put(('log', s))
        try:                                     # also keep a log file in the project folder
            d = getattr(self, 'proj_dir', None) or self.project_dir()   # plain attribute: safe from worker threads
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, 'log.txt'), 'a', encoding='utf-8') as f:
                f.write(time.strftime('%H:%M:%S ') + s + '\n')
        except Exception:
            pass

    def set_busy(self, on, text=None):
        if on:
            self.busybar.pack(side='right', padx=12, pady=5); self.busybar.start(12)
            self.stop_btn.pack(side='right', padx=(12, 0), pady=3)
        else:
            self.busybar.stop(); self.busybar.pack_forget(); self.stop_btn.pack_forget()
        if text:
            self.status.set(text)

    def run_bg(self, fn, done=None, text='Working …'):
        if self.busy:
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return
        self.busy = True; self.cancel_flag = False
        self.set_busy(True, text)

        def work():
            self.host.hold = True                    # live sound of the plugin window pauses meanwhile
            try:
                r = fn()
                self.q.put(('done', (done, r)))
            except H.Cancelled:
                self.q.put(('log', 'Stopped.')); self.q.put(('done', (None, None)))
            except Exception:
                self.log('ERROR:\n' + traceback.format_exc()); self.q.put(('done', (None, None)))
                self.q.put(('error', 'Something went wrong – see the log on the Record & build tab\n(also saved as log.txt in '
                           + str(getattr(self, 'proj_dir', '') or PROJECTS) + ').'))
            finally:
                self.host.hold = False
        threading.Thread(target=work, daemon=True).start()

    def progress(self, i, n, text):
        self.q.put(('progress', (i, n, text)))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'log':
                    self.logbox.insert('end', val + '\n', self.log_tag(val)); self.logbox.see('end')
                elif kind == 'status':
                    self.status.set(val)
                elif kind == 'progress':
                    i, n, text = val
                    self.show_pbars(True)
                    for pb in (self.pbar, self.pbar2):
                        pb['maximum'] = max(n, 1); pb['value'] = i
                    self.status.set(text)
                elif kind == 'done':
                    self.busy = False
                    self.set_busy(False)
                    for pb in (self.pbar, self.pbar2):
                        pb['value'] = 0
                    self.show_pbars(False)
                    self.status.set('Ready.')
                    self.after(100, self.refresh_summary)
                    cb, r = val
                    if cb: cb(r)
                elif kind == 'error':
                    messagebox.showerror('SmartKit', val)
                elif kind == 'editor_closed':
                    self.editor_closed(val)
        except queue.Empty:
            pass
        self.after(100, self.pump)

    def show_pbars(self, on):
        for pb, before in ((self.pbar, self.tree_frame), (self.pbar2, self.log_frame)):
            if on and not pb.winfo_manager():
                pb.pack(fill='x', padx=12, pady=(8, 0), before=before)
            elif not on:
                pb.pack_forget()

    def log_tag(self, s):
        t = s.strip()
        if t.startswith('ERROR') or t.startswith('Traceback') or 'Could not' in t[:12]:
            return 'err'
        if t.startswith('WARNING') or 'not enough memory' in t:
            return 'warn'
        if t.startswith('Done') or t.startswith('✔'):
            return 'ok'
        if t.startswith('====='):
            return 'head'
        return ()

    def make_menu(self):
        self.v_view = tk.StringVar(value=self.st.get('view', 'simple'))     # Simple / Advanced settings
        bar = ttk.Frame(self, style='Bar.TFrame'); bar.pack(fill='x', side='top')
        ttk.Label(bar, text='SmartKit Studio', style='BarTitle.TLabel').pack(side='left', padx=(14, 4), pady=6)
        ttk.Label(bar, text=VERSION, style='BarMuted.TLabel').pack(side='left', padx=(0, 14), pady=(8, 6))

        def menu(label):
            m = T.Menu(self)
            b = ttk.Button(bar, text=label, style='BarMenu.TButton', takefocus=False,
                           command=lambda: m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height()))
            b.pack(side='left')
            return m
        # the kit = the project: its name sits in the header, on every step
        kb = ttk.Frame(bar, style='Bar.TFrame'); kb.pack(side='right', padx=(0, 14), pady=6)
        ttk.Label(kb, text='KIT', style='KitLabel.TLabel').pack(side='left', padx=(0, 8))
        self.v_kit = self.var('kit', 'My SD3 Kit')
        self.v_kit.trace_add('write', lambda *a: len(self.v_kit.get()) > 26 and self.v_kit.set(self.v_kit.get()[:26]))
        self.kit_box = ttk.Combobox(kb, textvariable=self.v_kit, width=26, font=T.F['title'], style='Kit.TCombobox',
                                    postcommand=self.fill_kit_list)
        self.kit_box.pack(side='left')
        self.kit_box.bind('<FocusOut>', lambda ev: self.kit_renamed())
        self.kit_box.bind('<Return>', lambda ev: (self.kit_renamed(), self.focus_set()))
        self.kit_box.bind('<<ComboboxSelected>>', lambda ev: self.open_kit())
        self.kit_tip = ttk.Label(kb, text='', style='BarMuted.TLabel'); self.kit_tip.pack(side='left', padx=(10, 0))
        fm = menu('File')
        fm.add_command(label='New kit…', command=self.new_kit)
        fm.add_command(label='Open kit…', command=self.start_dialog)
        fm.add_command(label='Clean up this kit\'s project files…', command=self.cleanup_project)
        fm.add_separator()
        fm.add_command(label='Open preset…', command=self.load_preset, accelerator='Ctrl+O')
        fm.add_command(label='Save preset…', command=self.save_preset, accelerator='Ctrl+S')
        fm.add_separator()
        fm.add_command(label='Save settings…', command=self.save_settings_as)
        fm.add_command(label='Load settings…', command=self.load_settings_from)
        fm.add_separator()
        fm.add_command(label='Open project folder', command=lambda: self.open_path(self.project_dir()))
        fm.add_command(label='Open log file', command=lambda: self.open_path(os.path.join(self.project_dir(), 'log.txt')))
        fm.add_command(label='Open output folder / SD card', command=lambda: self.open_path(self.v_out.get()))
        fm.add_separator()
        fm.add_command(label='Close', command=self.on_close, accelerator='Alt+F4')
        vm = menu('View')
        vm.add_radiobutton(label='Dark', variable=self.v_theme, value='dark', command=self.set_theme)
        vm.add_radiobutton(label='Light', variable=self.v_theme, value='light', command=self.set_theme)
        vm.add_separator()
        vm.add_radiobutton(label='Simple – the settings most kits need', variable=self.v_view, value='simple',
                           command=self.apply_view)
        vm.add_radiobutton(label='Advanced – every setting', variable=self.v_view, value='advanced',
                           command=self.apply_view)
        hm = menu('Help')
        hm.add_command(label='Read me', command=lambda: self.open_path(os.path.join(HERE, 'USER_GUIDE.txt')))
        hm.add_command(label='About', command=lambda: messagebox.showinfo(
            'SmartKit Studio', f'SmartKit Studio {VERSION}\nTurns a drum VST3 kit or your own samples into an Alesis Strike / '
            'Strike Pro kit.\n\nFree, open source (MIT licence). Not affiliated with or endorsed by Alesis, inMusic or '
            'Toontrack; all trademarks belong to their owners. Use it only with sounds you are licensed to use.'))
        # Simple | Advanced: a switch in the header, always in sight
        sw = ttk.Frame(bar, style='Bar.TFrame'); sw.pack(side='left', padx=(18, 0))
        ttk.Label(sw, text='SETTINGS', style='BarMuted.TLabel').pack(side='left', padx=(0, 8))
        self.view_btns = {}
        for val, text, tp in (('simple', 'Simple', 'Only the settings most kits need.'),
                              ('advanced', 'Advanced', 'Every setting, for fine-tuning.')):
            b = ttk.Button(sw, text=text, style='Seg.TButton', takefocus=False,
                           command=lambda v=val: (self.v_view.set(v), self.apply_view()))
            b.pack(side='left')
            self.view_btns[val] = T.tip(b, tp)
        self.mark_view()
        self.bind_all('<Control-o>', lambda e: self.load_preset())
        self.bind_all('<Control-s>', lambda e: self.save_preset())

    def notify(self, title, text):
        """Finished: bring SmartKit to the front, beep and show a message (even if another window is on top)."""
        try:
            self.deiconify(); self.lift(); self.attributes('-topmost', True)
            self.after(500, lambda: self.attributes('-topmost', False))
            self.bell()
            if sys.platform == 'win32':
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass
        messagebox.showinfo(f'SmartKit – {title}', text, parent=self)

    def open_path(self, p):
        if not p or not os.path.exists(p):
            messagebox.showinfo('SmartKit', f'Not found yet:\n{p}'); return
        try:
            os.startfile(p)
        except Exception as e:
            messagebox.showinfo('SmartKit', f'{p}\n\n{e}')

    def on_close(self):
        if self.busy and not messagebox.askyesno('SmartKit', 'SmartKit is still working. Close anyway?'):
            return
        if self.host.editor_open and getattr(self, 'editor_ev', None):
            self.editor_ev.set()
        try:
            self.host.unload()
        except Exception:
            pass
        try:
            self.save_settings(); self.save_map()
        except Exception:
            pass
        self.destroy()

    def stop(self):
        self.cancel_flag = True

    # ============================================================ step 1: sources
    def tab_plugin(self, nb):
        t = self.page(nb, '1 · Sources')
        self.instructions(t, 'plugin')
        pf = ttk.LabelFrame(t, text='Drum plugin'); pf.pack(fill='x', padx=12, pady=(2, 8))
        self.plugins = H.find_plugins()
        names = [os.path.basename(p) for p in self.plugins]
        row = ttk.Frame(pf); row.pack(fill='x')
        ttk.Label(row, text='Plugin').pack(side='left')
        self.v_plugin = self.var('plugin', names[0] if names else '')
        ttk.Combobox(row, textvariable=self.v_plugin, values=names, state='readonly', width=44
                     ).pack(side='left', padx=(10, 6))
        T.info(row, 'VST3 plugins found in ' + ' and '.join(H.VST3_DIRS) + '.\nSuperior Drummer 3, EZdrummer, '
               'Steven Slate Drums and other VST3 drum plugins work. Turn off humanize/randomising in the plugin.'
               ).pack(side='left')
        b = ttk.Frame(pf); b.pack(fill='x', pady=(10, 0))
        T.tip(ttk.Button(b, text='Load plugin', style='Accent.TButton', command=self.do_load),
              'Starts the plugin inside SmartKit (Superior Drummer takes about a minute).').pack(side='left')
        self.btn_editor = ttk.Button(b, text='Open plugin window (choose kit)', command=self.do_editor)
        T.tip(self.btn_editor, "Opens the plugin's own window: load the kit you want, click its drums to hear "
                               'them, then close it (or press this button again).')
        self.btn_editor.pack(side='left', padx=8)
        self.btn_restore = ttk.Button(b, text='Use saved kit', command=self.do_restore)
        T.tip(self.btn_restore, 'Loads the kit you chose last time for this project – no need to open the window.')
        self.btn_restore.pack(side='left')
        self.plugin_info = tk.StringVar(value='No plugin loaded.')
        ttk.Label(pf, textvariable=self.plugin_info, style='Muted.TLabel').pack(anchor='w', pady=(10, 0))
        self.loadbar = ttk.Progressbar(pf, length=420)          # only shown while the plugin loads
        if not self.plugins:
            self.plugin_info.set('No VST3 plugins found in ' + ' or '.join(H.VST3_DIRS) + ' – you can still use samples below.')

        sf = ttk.LabelFrame(t, text='Your own samples – no plugin and no recording needed')
        sf.pack(fill='both', expand=True, padx=12, pady=(0, 12))
        sb = ttk.Frame(sf); sb.pack(fill='x', pady=(0, 6))
        for text, cmd, tp in (
                ('Add folder…', self.add_folder, 'A folder of WAV samples, e.g. a folder in Samples on the SD card '
                                                 'or the output of a drum converter.'),
                ('Add SFZ / Decent Sampler / Hydrogen…', self.add_sampler, 'A sampler instrument: its velocity '
                                                                          'layers and round robins are read from the file.'),
                ('Add Strike instruments…', self.add_sin, 'Strike instruments (.sin) – rebuilt with the new names and '
                                                          'memory plan.'),
                ('Add recordings to cut…', self.add_long, 'Long recordings of one drum played soft to loud – cut into '
                                                          'single hits.')):
            T.tip(ttk.Button(sb, text=text, command=cmd), tp).pack(side='left', padx=(0, 6))
        T.info(sb, "File names are read the way common drum converters name them ('<drum>_<id> <CODE> "
                   "<number>v<velocity>', e.g. Sn, SnR, SnSS, T1, HBC, HEO2, HCH, HSP, Ri1B, C1E) or by their words "
                   "(kick, snare, rim, tom, hat, open, pedal, crash, ride, bell, china, splash, choke …). Left/right "
                   "file pairs become stereo. Check the type and pad of each sound on step 2."
               ).pack(side='left', padx=4)
        T.tip(ttk.Button(sb, text='Remove', command=self.remove_source), 'Removes the selected source and its sounds.'
              ).pack(side='right')
        self.src_list = T.register(tk.Listbox(sf, height=6, font=T.F['ui']))
        self.src_list.pack(fill='both', expand=True)
        self.src_empty = ttk.Label(self.src_list, style='Empty.TLabel',
                                   text='No sample sources yet – add a folder, a sampler instrument or Strike instruments.')
        self.src_empty.place(relx=0.5, rely=0.5, anchor='center')

    def loadbar_on(self):
        self.loadbar.configure(mode='indeterminate')
        self.loadbar.pack(anchor='w', pady=(6, 0)); self.loadbar.start(12)

    def loadbar_off(self):
        self.loadbar.stop(); self.loadbar.configure(mode='determinate'); self.loadbar.pack_forget()

    # ---------- kits (= projects)
    def kit_names(self):
        try:
            return sorted((d for d in os.listdir(PROJECTS)
                           if os.path.isdir(os.path.join(PROJECTS, d)) and not d.startswith('_')), key=str.lower)
        except OSError:
            return []

    def fill_kit_list(self):
        self.kit_box['values'] = self.kit_names()

    def open_kit(self):
        """A kit picked from the list: save the open one, then open the picked one."""
        if os.path.normcase(self.project_dir()) == os.path.normcase(getattr(self, 'proj_dir', '') or ''):
            return
        if self.busy:
            self.v_kit.set(os.path.basename(self.proj_dir))
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return
        self.save_map()                                  # goes to the kit that was open
        self.refresh_project(); self.save_settings()
        self.status.set(f'Opened kit "{self.v_kit.get()}".')
        self.focus_set()

    def new_kit(self, name=None):
        if self.busy:
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return
        if name is None:
            name = T.ask_string(self, 'New kit', 'Name of the new kit (max 26 letters):',
                                initial=self.free_kit_name(), maxlen=26)
        if not name: return
        name = safe_name(name)[:26]
        self.save_map()
        self.v_kit.set(name); self.refresh_project(); self.save_settings()
        self.status.set(f'Kit "{name}" opened.' if self.rows or self.sources else f'New kit "{name}" – add its sounds on step 1.')
        self.nb.select(0)

    def free_kit_name(self, base='New kit'):
        have = {k.lower() for k in self.kit_names()}
        n = 1
        while f'{base} {n}'.lower() in have:
            n += 1
        return f'{base} {n}'

    def kit_list(self):
        """[(name, last changed, number of sounds)] newest first."""
        out = []
        for k in self.kit_names():
            d = os.path.join(PROJECTS, k)
            mp = os.path.join(d, 'sounds.json')
            try:
                t = max(os.path.getmtime(os.path.join(d, f)) for f in os.listdir(d)) if os.listdir(d) else os.path.getmtime(d)
            except OSError:
                t = 0
            n = 0
            try:
                n = len(json.load(open(mp)).get('rows', {})) if os.path.exists(mp) else 0
            except Exception:
                pass
            out.append((k, t, n))
        return sorted(out, key=lambda x: -x[1])

    def start_dialog(self):
        """At start: a new kit, or one of the saved kits."""
        kits = self.kit_list()
        d = T.Dialog(self, 'SmartKit Studio')
        ttk.Label(d.body, text='Start a new kit or open one you made before', style='Title.TLabel').pack(anchor='w')
        nf = ttk.LabelFrame(d.body, text='New kit'); nf.pack(fill='x', pady=(12, 8))
        v_new = tk.StringVar(value=self.free_kit_name())
        v_new.trace_add('write', lambda *a: len(v_new.get()) > 26 and v_new.set(v_new.get()[:26]))
        row = ttk.Frame(nf); row.pack(fill='x')
        e = ttk.Entry(row, textvariable=v_new, width=30, font=T.F['title']); e.pack(side='left')
        ttk.Button(row, text='Create', style='Accent.TButton',
                   command=lambda: d.ok(('new', v_new.get().strip()))).pack(side='left', padx=(8, 0))
        e.bind('<Return>', lambda ev: d.ok(('new', v_new.get().strip())))
        lb = None
        if kits:
            of = ttk.LabelFrame(d.body, text='Open a kit'); of.pack(fill='both', expand=True, pady=(4, 0))
            lf = ttk.Frame(of); lf.pack(fill='both', expand=True)
            lb = ttk.Treeview(lf, columns=('kit', 'changed', 'sounds'), show='headings', selectmode='browse',
                              height=min(10, len(kits)))
            for c, w, title, anc in (('kit', 260, 'kit', 'w'), ('changed', 110, 'last changed', 'w'),
                                     ('sounds', 90, 'sounds', 'e')):
                lb.heading(c, text=title, anchor=anc); lb.column(c, width=w, anchor=anc, stretch=c == 'kit')
            sb = ttk.Scrollbar(lf, orient='vertical', command=lb.yview); lb.configure(yscrollcommand=sb.set)
            lb.pack(side='left', fill='both', expand=True)
            if len(kits) > 10: sb.pack(side='right', fill='y')
            for i, (k, t, n) in enumerate(kits):
                when = time.strftime('%d %b %Y', time.localtime(t)) if t else ''
                lb.insert('', 'end', iid=str(i), values=(k, when, n if n else 'empty'))
            cur = next((i for i, (k, _t, _n) in enumerate(kits) if k == self.v_kit.get()), 0)
            lb.selection_set(str(cur)); lb.focus(str(cur)); lb.see(str(cur))
            pick = lambda *_: lb.selection() and d.ok(('open', kits[int(lb.selection()[0])][0]))
            lb.bind('<Double-Button-1>', pick); lb.bind('<Return>', pick)
            d.button('Open', pick, accent=False)
        d.button('Close', d.cancel)
        (lb or e).focus_set()
        if lb is None:
            e.select_range(0, 'end')
        r = d.show()
        if not r:
            return
        kind, name = r
        if kind == 'new' and name:
            name = safe_name(name)[:26]
            if name in self.kit_names() and not messagebox.askyesno(
                    'SmartKit', f'There is already a kit called "{name}". Open it?'):
                return self.after(50, self.start_dialog)
            self.new_kit(name)
        elif kind == 'open':
            self.v_kit.set(name); self.open_kit(); self.save_settings()
            self.nb.select(1 if self.rows else 0)

    @staticmethod
    def folder_mb(p):
        n = 0
        if os.path.isfile(p):
            return os.path.getsize(p) / 2 ** 20
        for root, _d, files in os.walk(p):
            for f in files:
                try:
                    n += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        return n / 2 ** 20

    def cleanup_project(self):
        """Free disk space after the kit is built and tested: recordings, test hits, or the whole project."""
        if self.busy:
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return
        self.kit_renamed()
        p, kit = self.proj_dir, self.v_kit.get()
        if not os.path.isdir(p):
            messagebox.showinfo('SmartKit', f'"{kit}" has no project files.'); return
        out = os.path.join(p, 'output')
        rec = [os.path.join(p, 'renders')]
        tst = [os.path.join(p, x) for x in ('probe', '_preview.wav')]
        mb = lambda paths: sum(self.folder_mb(x) for x in paths if os.path.exists(x))
        all_mb, rec_mb, tst_mb, out_mb = self.folder_mb(p), mb(rec), mb(tst), mb([out])
        def inside(child, parent):
            try:
                c, q = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
                return os.path.commonpath([c, q]) == q
            except ValueError:                                # different drives
                return False
        if not inside(p, PROJECTS) or os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(PROJECTS)):
            messagebox.showerror('SmartKit', f'Not cleaning {p}: it is not a kit folder inside Projects.'); return
        out_used = inside(self.v_out.get().strip() or out, p)

        d = T.Dialog(self, 'Clean up project files')
        ttk.Label(d.body, text=f'Project files of "{kit}"  –  {all_mb:,.0f} MB', style='Title.TLabel').pack(anchor='w')
        T.WrapLabel(d.body, style='Help.TLabel', wraplength=470, text=(
            'Test the kit on the module first. These files are only needed to change the kit and build it again. '
            'The SD card, your sample folders and the plugin are not touched. Files go to the Recycle Bin.')
                    ).pack(fill='x', anchor='w', pady=(4, 12))
        opts = []

        def opt(text, sub, paths, size, on):
            v = tk.BooleanVar(value=on and size > 0)
            f = ttk.Frame(d.body); f.pack(fill='x', anchor='w', pady=3)
            c = ttk.Checkbutton(f, text=f'{text}  –  {size:,.0f} MB', variable=v); c.pack(anchor='w')
            if size <= 0 and paths: c.state(['disabled'])
            ttk.Label(f, text=sub, style='Small.TLabel').pack(anchor='w', padx=(26, 0))
            opts.append((v, paths)); return v
        v_rec = opt('Plugin recordings', 'Rebuilding with other settings would need the sounds recorded again.',
                    rec, rec_mb, True)
        v_tst = opt('Test hits from Find sounds', 'Made again by pressing Find sounds.', tst, tst_mb, True)
        v_out = None
        if out_mb > 0:
            v_out = opt('Kit built into the project folder (output)',
                        'Only if you copied it to the SD card already.', [out], out_mb, False)
        v_all = opt('The whole project', 'Sound list, pad choices, saved plugin kit and log – the kit leaves the '
                    'kit list. Presets and settings files stay.', [p], all_mb, False)

        def sync(*_):                                    # 'whole project' includes the others
            for v, _p in opts[:-1]:
                if v_all.get(): v.set(True)
        v_all.trace_add('write', sync)
        d.button('Move to Recycle Bin', lambda: d.ok(True), accent=True)
        d.button('Cancel', d.cancel)
        if not d.show():
            return
        paths = [p] if v_all.get() else [x for v, ps in opts[:-1] if v.get() for x in ps]
        if not paths:
            return
        if v_all.get() and out_used and out_mb > 0 and not messagebox.askyesno(
                'SmartKit', 'The built kit is inside this project folder and goes too. Continue?'):
            return
        freed = mb(paths)
        try:
            T.to_recycle_bin(paths)
        except OSError as e:
            messagebox.showerror('SmartKit', str(e)); return
        if v_all.get():
            self.rows, self.layout, self.sources = {}, [], []
            self.proj_dir = None
        self.refresh_project()
        self.status.set(f'Moved {freed:,.0f} MB of project files of "{kit}" to the Recycle Bin.')

    def kit_renamed(self):
        """The kit name is also the project folder. A new name renames the project (sounds, sources and
        recordings stay); a name that already has a project asks whether to open that one instead."""
        new, old = self.project_dir(), getattr(self, 'proj_dir', None)
        if old is None or os.path.normcase(new) == os.path.normcase(old):
            return
        self.save_map()                                  # unsaved changes go to the kit that was open
        has = lambda d: any(os.path.exists(os.path.join(d, f)) for f in ('sounds.json', 'plugin_state.bin'))
        if not (self.rows or self.sources) or not has(old):
            self.refresh_project(); return               # nothing to carry over
        if has(new):
            a = messagebox.askyesnocancel('SmartKit', f'There is already a project called "{os.path.basename(new)}".\n\n'
                                          'Yes = open that project (its own sounds)\n'
                                          f'No = keep the sounds you have now and use them for "{os.path.basename(new)}" '
                                          '(its saved sound list is replaced)\nCancel = keep the old name')
            if a is None:
                self.v_kit.set(os.path.basename(old)); return
            if a:
                self.refresh_project(); return
            self.proj_dir = new; self.save_map()
            self.status.set(f'Sounds kept for "{os.path.basename(new)}".'); return
        try:
            if os.path.isdir(new):                       # e.g. only a log file there: move the project in
                import shutil
                for f in os.listdir(old):
                    if not os.path.exists(os.path.join(new, f)):
                        shutil.move(os.path.join(old, f), os.path.join(new, f))
            else:
                os.rename(old, new)                      # move everything: sounds, sources, recordings, log
            self.proj_dir = new
            self.status.set(f'Kit renamed – sounds and recordings kept ("{os.path.basename(new)}").')
        except OSError:
            self.proj_dir = new; self.save_map()        # folder in use: copy the sound list at least
            self.status.set(f'Kit renamed – sounds kept ("{os.path.basename(new)}").')

    def refresh_project(self):
        p = self.project_dir()
        self.proj_dir = p
        self.btn_restore.state(['!disabled'] if os.path.exists(os.path.join(p, 'plugin_state.bin')) else ['disabled'])
        self.rows, self.layout, self.sources = {}, [], []
        mp = os.path.join(p, 'sounds.json')
        if os.path.exists(mp):
            try:
                d = json.load(open(mp))
                self.rows = d.get('rows', {}) if isinstance(d, dict) and 'rows' in d else {}
                self.layout = d.get('layout', []) if isinstance(d, dict) else []
                self.sources = d.get('sources', []) if isinstance(d, dict) else []
            except Exception:
                pass
        if self.st.get('combine') == 'Layer A + Layer B' and not any(r.get('pads_b') for r in self.rows.values()):
            by = {}                                    # 0.15 setting: 2nd sound on a pad went to layer B
            for k, r in sorted(self.rows.items()):
                for pd in r.get('pads', []):
                    if len(pd) == 3 and not pd.startswith('H1'):
                        by.setdefault(pd, []).append(r)
            for pd, rs in by.items():
                if len(rs) > 1:
                    rs[1]['pads'] = [x for x in rs[1]['pads'] if x != pd]
                    rs[1].setdefault('pads_b', []).append(pd)
        for r in self.rows.values():                  # projects from before 0.16
            r.setdefault('pads_b', [])
            if r.get('src') and 'name' in r.get('auto', []) and not r.get('dup') and r.get('base') and r.get('sfx'):
                r['name'] = sd3names.fit(r['base'], sd3names.strike_code(r['sfx'], r.get('code', '')))
        sp = os.path.join(p, 'plugin_state.bin')
        if os.path.exists(sp):
            try:
                lay = kit_layout(open(sp, 'rb').read())
                if lay:
                    self.layout = lay
                    self.rename_auto()
                    self.tidy_rows()
            except Exception:
                pass
        if hasattr(self, 'tree'):
            self.fill_tree()
        self.fill_sources()

    # ---------- sample sources
    SRC_KIND = {'folder': 'folder', 'sfz': 'SFZ', 'dspreset': 'Decent Sampler', 'hydrogen': 'Hydrogen kit',
                'sin': 'Strike instruments', 'cut': 'recording to cut'}

    def fill_sources(self):
        if not hasattr(self, 'src_list'): return
        self.src_list.delete(0, 'end')
        for s in self.sources:
            n = sum(1 for r in self.rows.values() if r.get('srcid') == s['id'])
            self.src_list.insert('end', f"{s['id']:2d}  {self.SRC_KIND.get(s['kind'], s['kind']):18s}  {s['path']}   ({n} sounds)")
        if self.sources:
            self.src_empty.place_forget()
        else:
            self.src_empty.place(relx=0.5, rely=0.5, anchor='center')

    def add_folder(self):
        p = filedialog.askdirectory(title='Sample folder (all WAV files in it and its sub-folders)')
        if p: self.add_source([p], 'folder')

    def add_sampler(self):
        p = filedialog.askopenfilenames(title='Sampler instrument', filetypes=[
            ('SFZ / Decent Sampler / Hydrogen', '*.sfz *.dspreset *.xml'), ('All files', '*.*')])
        if p: self.add_source(list(p), 'sampler')

    def add_sin(self):
        p = filedialog.askopenfilenames(title='Strike instruments (on the SD card or a copy of it)',
                                        filetypes=[('Strike instrument', '*.sin')])
        if p: self.add_source(list(p), 'sin')

    def add_long(self):
        p = filedialog.askopenfilenames(title='Recordings: one drum per file, played soft to loud',
                                        filetypes=[('WAV', '*.wav')])
        if p: self.add_source(list(p), 'cut')

    def add_source(self, paths, how):
        if self.busy:
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return

        def job():
            found = []
            for i, p in enumerate(paths if how != 'sin' else [None]):
                if self.cancel_flag: raise H.Cancelled()
                if how == 'sin':
                    found.append(('sin', ' + '.join(os.path.basename(x) for x in paths[:3]) + (' …' if len(paths) > 3 else ''),
                                  SRC.number_drums(SRC.scan_sin(paths, self.log))))
                elif how == 'cut':
                    found.append(('cut', p, SRC.scan_long([p], self.log)))
                else:
                    self.progress(i, len(paths), f'Reading {p} …')
                    snds = SRC.scan_any(p, self.log)
                    found.append((snds[0]['src']['kind'] if snds else 'folder', p, snds))
            # level, length and a file to play for every sound (from its loudest sample)
            tot = sum(len(x[2]) for x in found); k = 0
            for _, _, snds in found:
                for s in snds:
                    k += 1
                    if k % 10 == 0: self.progress(k, tot, f'Measuring {k} of {tot} sounds …')
                    if self.cancel_flag: raise H.Cancelled()
                    f = SRC.preview_file(s['src'])
                    try:
                        aud, sr = read_wav(f)
                        env = np.abs(aud).max(1)
                        pk = float(env.max()) + 1e-12
                        s['ring'] = round(float(np.where(env > pk * 1e-3)[0][-1]) / sr, 2)
                        s['peak'] = pk
                    except Exception as e:
                        s['ring'], s['peak'] = 0.0, 1e-9
                        self.log(f'  cannot read {f}: {e}')
                    s['file'] = f
            self.progress(tot, tot, f'{tot} sounds')
            return found

        def done(found):
            if not found: return
            for kind, path, snds in found:
                if not snds:
                    self.log(f'{path}: no sounds found'); continue
                sid = max([s['id'] for s in self.sources] + [0]) + 1
                self.sources.append({'id': sid, 'kind': kind, 'path': path})
                many = len(snds) > 60                          # a whole library: tick the ones you want
                drums = {}
                for j, s in enumerate(snds):
                    gi = drums.setdefault(s['group'], len(drums))
                    key = f'S{sid:02d}{gi:03d}_{j:03d}'
                    lbl = os.path.basename(path.rstrip('/\\')) if kind not in ('sin',) else 'Strike'
                    self.rows[key] = dict(
                        key=key, note=s['note'], notes=[s['note']], group=f"{lbl} / {s['group']}", code=s['code'],
                        base=s['base'], sfx=s['sfx'], name=sd3names.fit(s['base'], sd3names.strike_code(s['sfx'], s['code'])),
                        full=f"{s['long']}  ·  {s['base']}  ({s['label'] or self.SRC_KIND.get(kind, kind)})",
                        role=s['role'], pads=[], use=not many, ring=s['ring'], peak=s['peak'], file=s['file'],
                        auto=['name', 'role', 'pads'], dup=None, src=s['src'], srcid=sid)
                self.log(f'Added {len(snds)} sounds from {path}' + (' – switched off: tick the ones you want on step 2'
                                                                       if many else ''))
            if not any(r['pads'] for r in self.rows.values()):
                self.auto_pads(quiet=True)
            self.fill_tree(); self.fill_sources(); self.save_map()
            self.status.set('Sample sounds added – see step 2.')
        self.run_bg(job, done, 'Reading the samples …')

    def remove_source(self):
        sel = self.src_list.curselection()
        if not sel: return
        s = self.sources[sel[0]]
        if not messagebox.askyesno('SmartKit', f"Remove {s['path']} and its sounds from this kit?\n(The files are not touched.)"):
            return
        self.sources.remove(s)
        for k in [k for k, r in self.rows.items() if r.get('srcid') == s['id']]:
            del self.rows[k]
        self.fill_tree(); self.fill_sources(); self.save_map()

    def set_code(self, key, code):
        """Change a sample sound's 5-letter code: type, name and pad suggestions follow."""
        r = self.rows[key]
        role, long, note, sd3 = SRC.describe(code, 1)
        r['sfx'], r['code'] = code, sd3 or r.get('code', '')
        r['role'] = role; r['auto'] = [x for x in r.get('auto', []) if x != 'role']
        r['note'] = note if not code.startswith(('TOM', 'CRS')) else r['note']
        r['notes'] = [r['note']]
        if 'name' in r.get('auto', []):
            r['name'] = sd3names.fit(r['base'], sd3names.strike_code(code, r.get('code', '')))
        r['full'] = f"{long}  ·  " + r['full'].split('  ·  ', 1)[-1]
        self.refresh_row(key); self.save_map()

    def tidy_rows(self):
        """Projects from older versions: drop sounds that are switched off in the plugin and 'same as' links
        between different drums (those made a tom use a crash recording)."""
        keys = {f"{a['box']:02d}_{a['code']}" for a in self.layout}
        for k in [k for k in self.rows if re.match(r'\d\d_', k) and k not in keys]:
            del self.rows[k]
        for k, r in self.rows.items():           # the note that really plays it (E-drum map)
            a = self.art_of(k)
            if a and a.get('play') is not None:
                r['note'] = a['play']
        for k, r in self.rows.items():
            d = r.get('dup')
            if d and d.split('_')[0] != k.split('_')[0]:
                r['dup'] = None
                a = self.art_of(k)
                if a and 'name' in r.get('auto', []):
                    r['name'] = self.auto_name(a)[0]

    def art_of(self, key):
        for a in self.layout:
            if f"{a['box']:02d}_{a['code']}" == key:
                return a

    def auto_name(self, a):
        """'6.5x14 TamaBellBr80s_RIMON': drum name from the sound library + 5-letter articulation code."""
        base = a.get('drum_name') or a['inst']
        return sd3names.fit(base, sd3names.strike_code(sd3names.art_suffix(a['code'], a['role'], a['pos']),
                                                         a['code'])), base

    def full_name(self, a):
        """'Snare – 6.5x14" Tama Bell Brass 1980s – Rim only (snareRO)': for choosing pads."""
        d = a.get('drum_name') or a['inst']
        long = a.get('art_name') or sd3names.art_long(a['code'], a['role'], a['pos'])
        return f"{long}  ·  {d}  ({a['code']})"

    def rename_auto(self):
        for key, r in self.rows.items():
            a = self.art_of(key)
            if not a: continue
            name, base = self.auto_name(a)
            r['base'], r['sfx'] = base, sd3names.art_suffix(a['code'], a['role'], a['pos'])
            r['full'] = self.full_name(a)
            if 'name' in r.get('auto', []) and not r.get('dup'):
                r['name'] = name

    def reset_names(self):
        if not self.layout and not any(r.get('src') for r in self.rows.values()):
            messagebox.showinfo('SmartKit', 'No kit layout read from the plugin (only Superior Drummer / EZdrummer).'); return
        if not messagebox.askyesno('SmartKit', 'Name every sound after its drum in the plugin library + articulation '
                                               "code (e.g. SNRRO_6.5x14 TamaBellBr80s)?\nNames you typed are replaced."):
            return
        for r in self.rows.values():
            if 'name' not in r.setdefault('auto', []): r['auto'].append('name')
            r['dup'] = None if not r.get('dup') else r['dup']
        self.rename_auto()
        for r in self.rows.values():
            if r.get('dup'):
                a = self.art_of(r['key'])
                if a: r['name'] = self.auto_name(a)[0]
            if r.get('src'):
                r['name'] = sd3names.fit(r['base'], sd3names.strike_code(r['sfx'], r.get('code', '')))
        self.fill_tree(); self.save_map()

    def plugin_path(self):
        for p in self.plugins:
            if os.path.basename(p) == self.v_plugin.get():
                return p

    def do_load(self):
        """Load the plugin (on SmartKit's plugin thread, so this window keeps working meanwhile)."""
        path = self.plugin_path()
        if not path or self.busy:
            return
        if self.host.editor_open:
            messagebox.showinfo('SmartKit', 'Close the plugin window first.'); return
        try:
            wait = float(self.v_loadwait.get() or 15)
        except Exception:
            wait = 15
        self.plugin_info.set(f'Loading {self.v_plugin.get()} …')
        self.loadbar_on()
        t0 = time.time()

        def done(name):
            self.loadbar_off()
            if not name:
                return
            secs = time.time() - t0
            self.log(f'{name} loaded in {secs:.0f} s')
            if self.host.player == 'dawdreamer':
                self.log('  (runs in the second plugin player, DawDreamer: it is silent in the first one)')
            self.st['load_seconds'] = secs
            self.plugin_info.set(f'{name} loaded in {secs:.0f} s. Now open the plugin window or use the saved kit.')
            self.save_settings()

        def job():
            try:
                return self.host.load(path, wait=wait, log=self.log)
            except Exception as e:
                self.log('Could not load the plugin:\n' + traceback.format_exc())
                self.q.put(('error', f'Could not load {self.v_plugin.get()}:\n\n{e}\n\nClose the plugin if it is '
                                     'open on its own (or in another program) and try again.'))
                self.q.put(('status', 'Could not load the plugin.'))
                return None
        self.run_bg(job, done, f'Loading {self.v_plugin.get()} …')

    def need_plugin(self):
        if not self.host.plugin:
            messagebox.showinfo('SmartKit', 'Load the plugin first (step 1).'); return False
        if self.busy:
            messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return False
        if self.host.editor_open and getattr(self.host.plugin, 'modal_editor', False):
            messagebox.showinfo('SmartKit', 'Close the plugin window first (press "Close plugin window" on step 1 '
                                            'or close it yourself), then try again.'); return False
        return True

    def do_editor(self):
        """Open the plugin window and leave it open: its drums can be heard (audio output on step 3) while
        SmartKit stays usable. Press the button again (or close the window) when the kit is chosen."""
        if self.host.editor_open:
            if getattr(self, 'editor_ev', None):
                self.editor_ev.set()
            return
        if not self.need_plugin(): return
        self.host.audio_out = '' if self.v_audio_out.get() == AUDIO_DEFAULT else (
            'off' if self.v_audio_out.get() == AUDIO_OFF else self.v_audio_out.get())
        self.editor_ev = threading.Event()
        self.editor_cancel = False
        try:
            self.editor_before = self.host.get_state()     # for Cancel: put the kit back as it was
        except Exception:
            self.editor_before = None
        self.set_editor_buttons(True)
        if getattr(self.host.plugin, 'modal_editor', False):
            self.status.set('Plugin window open – choose your kit (this plugin plays no sound in SmartKit while the '
                            'window is open). Close it (or press the button again) when the kit has loaded.')
        else:
            self.status.set('Plugin window open – click its drums to hear them. Close it (or press the button '
                            'again) when your kit has loaded.')
        self.host.open_editor(self.editor_ev, on_closed=lambda err: self.q.put(('editor_closed', err)))
        self.after(600, self.plugin_panel)

    def plugin_panel(self):
        """Small SmartKit window that floats above the plugin window: 'Kit chosen – back to SmartKit' or
        'Cancel' (close the plugin window and put the kit back as it was)."""
        if not self.host.editor_open or getattr(self, 'panel', None) is not None:
            return
        w = self.panel = tk.Toplevel(self)
        w.withdraw(); w.title('SmartKit'); w.resizable(False, False); w.configure(background=T.C['bg'])
        w.attributes('-topmost', True)
        f = ttk.Frame(w, padding=(18, 14, 18, 16)); f.pack(fill='both', expand=True)
        ttk.Label(f, text=f'Choose the kit for "{self.v_kit.get()}"', style='Title.TLabel').pack(anchor='w')
        modal = getattr(self.host.plugin, 'modal_editor', False)
        ttk.Label(f, justify='left', wraplength=330, style='Muted.TLabel', text=(
            'Load the kit or preset you want in the plugin window and wait until its samples have loaded. '
            + ('This plugin makes no sound while its window is open.' if modal else
               'Click its drums to hear them.'))).pack(anchor='w', pady=(4, 12))

        def finish(cancel):
            self.editor_cancel = cancel
            self.status.set('Closing the plugin window …')
            self.editor_ev.set()
            for b in btns: b.state(['disabled'])
        btns = [ttk.Button(f, text='✔  Kit chosen – back to SmartKit', style='Accent.TButton',
                           command=lambda: finish(False)),
                ttk.Button(f, text='Cancel – close without changes', command=lambda: finish(True))]
        if not modal:                                     # the window can stay open while SmartKit works
            btns.insert(1, T.tip(ttk.Button(f, text='✔  Kit chosen – keep the plugin window open',
                                            command=self.keep_editor_open),
                                 'SmartKit lists the sounds on step 2 while the plugin window stays open, so you '
                                 'can click its drums to check that each sound and pad is right.'))
        for i, b in enumerate(btns):
            b.pack(fill='x', pady=(6 if i else 0, 0))
        w.protocol('WM_DELETE_WINDOW', lambda: finish(True))
        w.update_idletasks()
        w.geometry(f'+{w.winfo_screenwidth() - w.winfo_reqwidth() - 40}+60')
        w.deiconify(); T.title_bar(w); T.app_icon(w)

    def close_plugin_panel(self, raise_main=True):
        w, self.panel = getattr(self, 'panel', None), None
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass
        if not raise_main:
            return
        try:                                               # back to SmartKit
            self.deiconify(); self.lift(); self.focus_force()
            self.attributes('-topmost', True); self.after(300, lambda: self.attributes('-topmost', False))
        except tk.TclError:
            pass

    def set_editor_buttons(self, is_open):
        self.btn_editor.configure(text='Close plugin window (kit chosen)' if is_open else 'Open plugin window (choose kit)')
        if hasattr(self, 'btn_editor2'):
            self.btn_editor2.configure(text='Close plugin window' if is_open else 'Open plugin window')

    def keep_editor_open(self):
        """Kit chosen, but the plugin window stays open: SmartKit reads the kit and goes on to step 2, where its
        drums can still be clicked in the plugin window to check each sound and pad."""
        self.close_plugin_panel(raise_main=False)
        self.kept_open = True
        os.makedirs(self.project_dir(), exist_ok=True)
        try:
            self.host.save_state(os.path.join(self.project_dir(), 'plugin_state.bin'))
        except Exception as e:
            self.log(f'Could not save the kit settings: {e}')
        self.layout = []
        self.read_layout()
        self.kept_layout = [a.get('code') for a in self.layout]
        self.refresh_project_buttons()
        self.status.set('Plugin window stays open – click its drums to check each sound. Close it with "Close '
                        'plugin window" (step 1 or 2) when you are done.')
        self.wait_ready()

    def editor_closed(self, err):
        self.set_editor_buttons(False)
        self.close_plugin_panel()
        if getattr(self, 'kept_open', False) and not getattr(self, 'editor_cancel', False) and err is None:
            # the kit was already read when the window was kept open: only check whether it changed since
            self.kept_open = False
            try:
                self.host.save_state(os.path.join(self.project_dir(), 'plugin_state.bin'))
            except Exception as e:
                self.log(f'Could not save the kit settings: {e}')
            self.layout = []
            self.read_layout()
            if [a.get('code') for a in self.layout] != getattr(self, 'kept_layout', None):
                self.status.set('Plugin window closed – the kit changed in the plugin: press Find sounds on step 2.')
                self.log('The kit changed while the plugin window was open – press Find sounds to update the list.')
            else:
                self.status.set('Plugin window closed.')
            return
        self.kept_open = False
        if getattr(self, 'editor_cancel', False):
            self.editor_cancel = False
            before = getattr(self, 'editor_before', None)
            if before:
                def job():
                    try:
                        self.host.set_state(before)
                    except Exception as e:
                        self.log(f'Could not put the kit back: {e}')
                self.run_bg(job, lambda r: self.status.set('Plugin window closed – kit unchanged.'),
                            'Putting the kit back as it was …')
            else:
                self.status.set('Plugin window closed – kit unchanged.')
            return
        if err is not None:
            self.log(f'Plugin window: {err}')
            messagebox.showerror('SmartKit', f'Could not open the plugin window: {err}'); return
        os.makedirs(self.project_dir(), exist_ok=True)
        try:
            self.host.save_state(os.path.join(self.project_dir(), 'plugin_state.bin'))
        except Exception as e:
            self.log(f'Could not save the kit settings: {e}')
        self.layout = []
        self.read_layout()
        self.refresh_project_buttons()
        self.wait_ready()

    def refresh_project_buttons(self):
        p = self.project_dir()
        self.btn_restore.state(['!disabled'] if os.path.exists(os.path.join(p, 'plugin_state.bin')) else ['disabled'])

    def read_layout(self):
        try:
            self.layout = kit_layout(self.host.get_state())
        except Exception as e:
            self.layout = []
            self.log(f'Could not read the kit layout from the plugin: {e}')
        if self.layout:
            groups = sorted({a['group'] for a in self.layout})
            self.log(f'Read {len(self.layout)} articulations in {len(groups)} instruments from the plugin.')
            if ssd5state.SKIPPED and self.layout and self.layout[0].get('art_name') is not None:
                self.log('Left out (copies, rolls, e-drum duplicates, or layered instruments that sound together '
                         'with another one on the same note): ' + '; '.join(ssd5state.SKIPPED))
            if sd3state.SKIPPED:
                self.log(f'{len(sd3state.SKIPPED)} articulations are switched off in the plugin (not loaded) and are '
                         'left out: ' + ', '.join(a['code'] for a in sd3state.SKIPPED))
            self.report_edrum()

    def report_edrum(self):
        ed = sd3state.EDRUM
        if ed.get('name'):
            moved = [f"{a['code']} {a['notes'][0]}→{a['play']}" for a in self.layout if a['play'] != a['notes'][0]
                     and a['notes'][0] in ed['remap']]
            self.log(f"The plugin's MIDI In / E-drum map \"{ed['name']}\" redirects {len(ed['remap'])} notes. SmartKit "
                     'plays each sound with a note that reaches it' + (': ' + ', '.join(moved) if moved else '.'))
        if sd3state.UNREACHABLE:
            names = ', '.join(a['code'] for a in sd3state.UNREACHABLE)
            self.log(f'Cannot be played while that E-drum map is on (all their notes are redirected): {names}')
            self.after(200, lambda: messagebox.showwarning('SmartKit', (
                f"These sounds can't be recorded while Superior Drummer's MIDI In / E-drum map "
                f"\"{ed.get('name')}\" is on, because it sends their notes to other sounds:\n\n{names}\n\n"
                "To get them: open the plugin window, set Settings → MIDI In/E-Drums to the default (no "
                "e-drum preset), press 'Kit chosen – back to SmartKit', then Find sounds again.")))

    def do_restore(self):
        if not self.need_plugin(): return
        try:
            self.host.restore_state(os.path.join(self.project_dir(), 'plugin_state.bin'))
        except Exception as e:
            self.log('Could not restore the kit:\n' + traceback.format_exc())
            messagebox.showerror('SmartKit', f'Could not restore the kit: {e}'); return
        self.read_layout()
        self.wait_ready()

    def wait_ready(self):
        """After a kit is loaded: check that the plugin makes sound (and how), then go on to step 2.
        With a kit layout read from the plugin the sounds are listed straight away."""
        self.plugin_info.set('Checking that the plugin makes sound …')
        self.loadbar_on()
        probe_note = sd3state.primary_note(self.layout[0]) if self.layout else 38

        def job():
            t = time.time()
            ok = self.host.sound_check(probe_note, log=self.log, cancel=lambda: self.cancel_flag)
            if not ok and self.host.player == 'pedalboard' and not self.host.editor_open:
                self.log('No sound with the first plugin player – trying the second one (DawDreamer) …')
                self.q.put(('status', 'No sound yet – trying the second plugin player …'))
                try:
                    if self.host.switch_player(log=self.log):
                        self.log(f'{self.host.plugin.name} now runs in DawDreamer.')
                        ok = self.host.sound_check(probe_note, log=self.log, cancel=lambda: self.cancel_flag)
                except Exception as e:
                    self.log(f'DawDreamer: {e}')
            return ok, time.time() - t

        def done(r):
            self.loadbar_off()
            ok, secs = r if r else (False, 0)
            kit = f' {len(self.layout)} sounds in the kit layout.' if self.layout else ''
            how = []
            if self.host.channel: how.append(f'MIDI channel {self.host.channel + 1}')
            if self.host.realtime: how.append('real-time playback (slower recording)')
            if ok:
                self.plugin_info.set('Kit ready.' + (f" Plays on {', '.join(how)}." if how else '') + kit)
                self.log(f'Plugin makes sound (checked in {secs:.0f} s)' + (f": {', '.join(how)}" if how else '') + '.')
            else:
                self.plugin_info.set('No sound from the plugin yet.' + kit)
                self.log('No sound from the plugin: tried MIDI channels 1 and 10, fast and real-time playback.')
                self.after(100, lambda: messagebox.showwarning('SmartKit', (
                    'The plugin loaded but makes no sound in SmartKit.\n\nOpen the plugin window (step 1), check '
                    'that a kit is loaded and plays when you click a drum, press "Kit chosen" in the small SmartKit box, then try '
                    'Find sounds again. The kit layout is still listed if SmartKit could read it.')))
            self.nb.select(1)                          # on to step 2
            if not self.rows and (ok or self.layout):
                self.after(300, self.do_probe)
        self.run_bg(job, done, 'Checking the plugin …')

    # ============================================================ step 2: sounds
    def tab_sounds(self, nb):
        t = ttk.Frame(nb); nb.add(t, text='2 · Sounds & pads')
        self.instructions(t, 'sounds')
        b = ttk.Frame(t); b.pack(fill='x', padx=12)
        T.tip(ttk.Button(b, text='Find sounds', style='Accent.TButton', command=self.do_probe),
              "Lists the plugin's sounds (and the sounds of your sample sources).").pack(side='left')
        T.tip(ttk.Button(b, text='▶  Play', command=self.play_sel), 'Plays the selected sound (or press Space).'
              ).pack(side='left', padx=(8, 0))
        self.btn_editor2 = ttk.Button(b, text='Open plugin window', command=self.do_editor)
        T.tip(self.btn_editor2, "The plugin's own window: click its drums to check that each sound and pad is "
                                'right. It can stay open while you work here.').pack(side='left', padx=(8, 0))
        ttk.Separator(b, orient='vertical').pack(side='left', fill='y', padx=12, pady=4)
        T.tip(ttk.Button(b, text='Suggest pads', command=self.auto_pads),
              'Gives every sound a Strike pad by its name and type (kick → Kick, crash 1 edge → Crash 1 edge …). '
              'Pads you chose yourself are kept.').pack(side='left')
        T.tip(ttk.Button(b, text='All off', command=lambda: self.set_all_use(False)),
              'Unticks every sound – then tick only the ones you want.').pack(side='left', padx=(8, 0))
        adv = ttk.Frame(b); adv.pack(side='left')
        T.tip(ttk.Button(adv, text='Library names', command=self.reset_names),
              "Names every sound again from the plugin's library names (undoes your renames).").pack(side='left', padx=(8, 0))
        lab = ttk.Label(adv, text='MIDI notes'); lab.pack(side='left', padx=(14, 4))
        self.v_notes = self.var('notes', '0-127')
        T.tip(ttk.Entry(adv, textvariable=self.v_notes, width=9),
              'Plugins other than Superior Drummer / EZdrummer: the MIDI notes Find sounds tries, e.g. 0-127 or 35-81.'
              ).pack(side='left')
        self.v_inst_only = tk.StringVar(value=self.st.get('inst_only', '0'))
        T.tip(ttk.Checkbutton(adv, text='Instruments only', variable=self.v_inst_only, onvalue='1', offvalue='0',
                              command=self.save_settings),
              'Builds every ticked sound as a user instrument without making a kit – assign them on the module.'
              ).pack(side='left', padx=(14, 0))
        self.adv(adv)
        self.sound_count = ttk.Label(b, text='', style='Muted.TLabel'); self.sound_count.pack(side='right')
        self.pbar = ttk.Progressbar(t)                           # only shown while working
        cols = ('use', 'full', 'name', 'type', 'pads', 'padsb', 'ring', 'level', 'notes')
        tf = ttk.Frame(t); tf.pack(fill='both', expand=True, padx=12, pady=(8, 12))
        self.tree_frame = tf
        tr = ttk.Treeview(tf, columns=cols, show='tree headings', height=18)
        tr.column('#0', width=230, stretch=False); tr.heading('#0', text='instrument')
        for c, w, txt in [('use', 40, 'use'), ('full', 300, 'sound – double-click to play'),
                          ('name', 200, 'Strike instrument name'), ('type', 70, 'type'),
                          ('pads', 150, 'Strike pad – layer A'), ('padsb', 130, 'layer B'), ('ring', 64, 'ring (s)'),
                          ('level', 76, 'level (dB)'), ('notes', 84, 'MIDI notes')]:
            tr.heading(c, text=txt); tr.column(c, width=w, anchor='w', stretch=(c in ('full', 'name', 'pads', 'padsb')))
        ysb = ttk.Scrollbar(tf, orient='vertical', command=tr.yview)
        tr.configure(yscrollcommand=lambda a, b: (ysb.set(a, b), self.after_idle(self.group_lines)))
        ysb.pack(side='right', fill='y'); tr.pack(side='left', fill='both', expand=True)
        tr.bind('<Button-1>', self.on_click)
        tr.bind('<Double-1>', self.on_double)
        tr.bind('<Button-3>', self.on_right)
        tr.bind('<space>', lambda e: self.play_sel())
        self.tree = tr
        self.tree_lines = T.column_lines(tr)
        self.tree_empty = ttk.Label(tr, style='Empty.TLabel', justify='center',
                                    text='No sounds yet.\n\nLoad a plugin and choose a kit on step 1, then press '
                                         'Find sounds –\nor add a sample folder on step 1.')
        self.view_hooks.append(self.tree_columns)

    def group_lines(self):
        """A faint line above each instrument group, so the instruments stand apart (ttk draws no row lines)."""
        tr = getattr(self, 'tree', None)
        if tr is None:
            return
        lines = self.__dict__.setdefault('_group_lines', [])
        try:
            w = tr.winfo_width()
            ys = []
            for gid in tr.get_children()[1:]:
                box = tr.bbox(gid)
                if box:
                    ys.append(box[1])
        except tk.TclError:
            return
        while len(lines) < len(ys):
            lines.append(tk.Frame(tr, height=1, highlightthickness=0, bd=0))
        for ln, y in zip(lines, ys):
            ln.configure(background=T.C['border'])
            ln.place(x=0, y=y, width=w, height=1)
        for ln in lines[len(ys):]:
            ln.place_forget()
        if getattr(self, 'tree_empty', None) is not None and not self.rows:
            self.tree_empty.lift()

    def tree_columns(self):
        simple = ('use', 'full', 'name', 'type', 'pads', 'padsb')
        self.tree.configure(displaycolumns=self.tree['columns'] if self.advanced() else simple)
        self.tree.after(30, self.tree_lines)

    # ---------- rows
    def parse_notes(self):
        out = []
        for part in self.v_notes.get().replace(',', ' ').split():
            m = re.match(r'(\d+)-(\d+)$', part)
            if m:
                out += list(range(int(m.group(1)), int(m.group(2)) + 1))
            elif part.isdigit():
                out.append(int(part))
        return [n for n in out if 0 <= n <= 127]

    def do_probe(self):
        if not self.need_plugin(): return
        folder = os.path.join(self.project_dir(), 'probe')
        if self.host.editor_open or not self.layout:      # the kit may have changed in the open plugin window
            self.layout = []
            self.read_layout()
            try:
                self.host.save_state(os.path.join(self.project_dir(), 'plugin_state.bin'))
            except Exception:
                pass
        if self.layout:
            items = [(f"{a['box']:02d}_{a['code']}", sd3state.primary_note(a), a) for a in self.layout]
        else:
            items = [(f'N{n:03d}', n, None) for n in self.parse_notes()]

        def job():
            found, t0 = {}, time.time()
            if self.layout:
                # The kit layout is known (Superior Drummer, EZdrummer, SSD5): list the sounds straight away.
                # How long each one rings is measured when it is recorded, or played with ▶ Play.
                for key, note, a in items:
                    found[key] = dict(note=note, ring=0.0, peak=None, file=None, art=a)
                self.progress(len(items), len(items), f'{len(found)} sounds in the kit')
                self.log(f'Find sounds: {len(found)} sounds from the kit layout (nothing to play – instant).')
                return found
            # Known kit layout: every note should sound, so a silent one is tried several times (the plugin may
            # still be loading it). Plain note scan (other plugins): most notes are empty, so one quick try each,
            # then one more pass over the silent ones after a pause.
            tries = 6 if self.layout else 1
            passes = [items] if self.layout else [items, None]
            for p_i, todo in enumerate(passes):
                if todo is None:
                    todo = [it for it in items if it[0] not in found]
                    if not todo: break
                    time.sleep(2.0)                     # give a slow plugin a moment to load its samples
                    tries = 1
                for i, (key, note, a) in enumerate(todo):
                    if self.cancel_flag: raise H.Cancelled()
                    what = a["group"] + " " + a["label"] if a else "note " + str(note)
                    self.progress(i, len(todo), f'Listening to {what} …' + (' (second look)' if p_i else ''))
                    audio, ring = self.host.ring_hit(note, tries=tries)
                    if audio is None:
                        continue
                    f = os.path.join(folder, f'{key}.wav')
                    H.write_wav_float(f, audio)
                    found[key] = dict(note=note, ring=round(float(ring), 2), peak=float(np.abs(audio).max()), file=f, art=a)
            self.progress(len(items), len(items), f'{len(found)} sounds found')
            self.log(f'Find sounds: {len(found)} sounds in {time.time() - t0:.0f} s'
                     + ('' if self.layout else f' (scanned {len(items)} notes – this plugin\'s kit layout is not read '
                        'directly; Superior Drummer, EZdrummer and Steven Slate Drums 5 are)'))
            return found

        def done(found):
            if found is None: return
            old = self.rows
            self.rows = {k: r for k, r in old.items() if r.get('src')}     # sample sounds stay
            fps = {}
            for key, f in found.items():
                a = f['art']
                dup = None
                if f['file']:
                    aud, _ = read_wav(f['file'])
                    k = aud.mean(1)[:4096]; k = k / (np.linalg.norm(k) + 1e-12)
                    # same sound as another articulation of the SAME drum (SD3 reuses samples, e.g. bow shank = crash)
                    dup = next((m for m, kk in fps.items() if len(kk) == len(k) and float(np.dot(kk, k)) > 0.98
                                and m.split('_')[0] == key.split('_')[0]
                                and abs(20 * np.log10(found[m]['peak'] / max(f['peak'], 1e-9))) < 1.0), None)
                    fps[key] = k
                if a:
                    name, base = self.auto_name(a)
                    group, role, notes, sfx = a['group'], a['role'], a['notes'], sd3names.art_suffix(a['code'], a['role'], a['pos'])
                else:
                    group, notes = 'MIDI notes', [f['note']]
                    name = base = H.GM_NAMES.get(f['note'], f"Note {f['note']}")
                    role, sfx = guess_role([measure(aud, H.SR)])[0], ''
                row = dict(key=key, note=f['note'], notes=notes, group=group, code=a['code'] if a else '', base=base, sfx=sfx,
                           full=self.full_name(a) if a else name,
                           name=name, role=role, pads=[], use=dup is None, ring=f['ring'], peak=f['peak'],
                           file=f['file'], auto=['name', 'role'], dup=dup)
                if dup is not None:
                    row['name'] = f"{name} (same as {self.rows[dup]['name'] if dup in self.rows else dup})"
                prev = old.get(key)
                if prev:                                  # keep what the user changed before
                    for fld in ('name', 'role', 'pads', 'use'):
                        if fld not in prev.get('auto', []) or fld == 'use':
                            row[fld] = prev[fld]
                    row['auto'] = [x for x in prev.get('auto', []) if x in row['auto'] or x == 'pads']
                self.rows[key] = row
            if not any(r['pads'] for r in self.rows.values()):
                self.auto_pads(quiet=True)
            self.fill_tree(); self.save_map()
            self.status.set(f'{len(found)} sounds found. Check the names, types and pads (* = chosen automatically).')
        self.run_bg(job, done, 'Listening to every sound …')

    def fill_tree(self):
        tr = self.tree
        open_groups = {i for i in tr.get_children() if tr.item(i, 'open')}
        tr.delete(*tr.get_children())
        groups = {}
        rank = {}                                    # drum order: kick, snare, toms, hi-hat, cymbals …
        for r in self.rows.values():
            rank[r['group']] = min(rank.get(r['group'], 99), ROLES.index(r['role']) if r['role'] in ROLES else 98)
        for key, r in sorted(self.rows.items(), key=lambda kv: (rank[kv[1]['group']], kv[1]['group'],
                                                                art_order(kv[1]), kv[1]['note'])):
            g = r['group']
            if g not in groups:
                gid = 'g|' + g
                groups[g] = gid
                tr.insert('', 'end', iid=gid, text=g, open=(gid in open_groups or not open_groups), tags=('group',))
            tr.insert(groups[g], 'end', iid=key, text='', values=self.row_values(r), tags=() if r['use'] else ('off',))
        for g, gid in groups.items():
            self.update_group(gid)
        self.kit_summary()
        if self.rows:
            self.tree_empty.place_forget()
        else:
            self.tree_empty.place(relx=0.5, rely=0.45, anchor='center')
            self.after(150, self.tree_empty.lift)
        self.after_idle(self.group_lines)

    def row_values(self, r):
        star = lambda f: '*' if f in r.get('auto', []) else ''
        pads = pads_text(r['pads'])
        return ('☑' if r['use'] else '☐', r.get('full') or r['name'], r['name'] + star('name'),
                r['role'] + star('role'), (pads + star('pads')) if pads else '', pads_text(r.get('pads_b', [])),
                r['ring'] or '', f"{20 * np.log10(max(r['peak'], 1e-9)):.1f}" if r.get('peak') else '',
                ' '.join(map(str, r['notes'][:4])))

    def update_group(self, gid):
        kids = self.tree.get_children(gid)
        on = sum(self.rows[k]['use'] for k in kids)
        mark = '☑' if on == len(kids) else ('☐' if on == 0 else '◪')
        self.tree.item(gid, values=(mark, '', f'{on} of {len(kids)} used', '', '', '', '', ''))
        self.kit_summary()

    def kit_summary(self):
        if not hasattr(self, 'kit_tip'): return
        n = len(self.used_rows())
        self.kit_tip.configure(text=f'{n} sound{"s" * (n != 1)} in the kit' if self.rows else 'no sounds yet')
        if hasattr(self, 'sound_count'):
            on = sum(r['use'] for r in self.rows.values())
            self.sound_count.configure(text=f'{len(self.rows)} sounds · {on} ticked · {n} in the kit' if self.rows else '')

    def refresh_row(self, key):
        r = self.rows[key]
        self.tree.item(key, values=self.row_values(r), tags=() if r['use'] else ('off',))
        self.update_group(self.tree.parent(key))

    def save_map(self):
        if not self.rows and not self.sources: return
        d = getattr(self, 'proj_dir', None) or self.project_dir()     # the open project (also while renaming)
        os.makedirs(d, exist_ok=True)
        json.dump({'rows': self.rows, 'layout': self.layout, 'sources': self.sources},
                  open(os.path.join(d, 'sounds.json'), 'w'), indent=1)

    def set_all_use(self, on):
        for k in self.rows: self.rows[k]['use'] = on
        self.fill_tree(); self.save_map()

    # ---------- mouse
    def cell(self, event):
        return self.tree.identify_row(event.y), self.tree.identify_column(event.x)

    def colname(self, col):
        if col == '#0': return 'tree'
        shown = self.tree['displaycolumns']
        if not shown or shown[0] == '#all':
            shown = self.tree['columns']
        return shown[int(col[1:]) - 1]

    def on_click(self, e):
        iid, col = self.cell(e)
        if iid and not iid.startswith('g|') and self.colname(col) in ('pads', 'padsb'):
            self.tree.selection_set(iid)
            self.pad_menu(iid, e, layer='B' if self.colname(col) == 'padsb' else 'A')
            return 'break'
        if not iid or self.colname(col) != 'use':
            return
        if iid.startswith('g|'):
            kids = self.tree.get_children(iid)
            on = not all(self.rows[k]['use'] for k in kids)
            for k in kids:
                self.rows[k]['use'] = on; self.refresh_row(k)
        else:
            self.rows[iid]['use'] = not self.rows[iid]['use']; self.refresh_row(iid)
        self.save_map()
        return 'break'

    def on_double(self, e):
        iid, col = self.cell(e)
        if not iid or iid.startswith('g|'):
            return
        if self.colname(col) == 'name':
            self.edit_name(iid, col)
        elif self.colname(col) in ('type',):
            self.edit_type(iid, col)
        elif self.colname(col) in ('pads', 'padsb'):
            return 'break'
        else:
            self.play_key(iid)
        return 'break'

    def on_right(self, e):
        iid, col = self.cell(e)
        if not iid or iid.startswith('g|'):
            return
        self.tree.selection_set(iid)
        c = self.colname(col)
        if c == 'type':
            self.edit_type(iid, col)
        elif c == 'pads':
            self.pad_menu(iid, e)
        elif c == 'name':
            self.edit_name(iid, col)
        else:
            m = T.Menu(self)
            m.add_command(label='▶ Play', command=lambda: self.play_key(iid))
            m.add_command(label='Rename…', command=lambda: self.edit_name(iid, '#3'))
            tm = T.Menu(m)
            for r in ROLES:
                tm.add_command(label=r, command=lambda r=r: self.set_field(iid, 'role', r))
            m.add_cascade(label='Type', menu=tm)
            if self.rows[iid].get('src'):
                cm = T.Menu(m)
                for grp, codes in (('Kick / snare / tom', ['KCKHD', 'SNRHD', 'SNRRI', 'SNRRO', 'SNRXS', 'SNRFL', 'SNROF', 'TOMHD', 'TOMRI']),
                                   ('Hi-hat', ['HHBCL', 'HHBTT', 'HHBO1', 'HHBO2', 'HHBO3', 'HHBO4', 'HHBO5', 'HHECL', 'HHETT',
                                               'HHEO1', 'HHEO2', 'HHEO3', 'HHEO4', 'HHEO5', 'HHPCL', 'HHPSP']),
                                   ('Cymbals', ['CRSED', 'CRSBW', 'CRSBL', 'CRSCH', 'RIDBW', 'RIDBL', 'RIDED', 'SPLED', 'SPLCH',
                                                'CHNED', 'STKED', 'PRCHT', 'PRCCB'])):
                    sm = T.Menu(cm)
                    for c in codes:
                        sm.add_command(label=f'{c}  {SRC.describe(c)[1]}', command=lambda c=c: self.set_code(iid, c))
                    cm.add_cascade(label=grp, menu=sm)
                m.add_cascade(label='Code (5 letters)', menu=cm)
            m.add_command(label='Strike pad – layer A…', command=lambda: self.pad_menu(iid, e, 'A'))
            m.add_command(label='Strike pad – layer B…', command=lambda: self.pad_menu(iid, e, 'B'))
            m.tk_popup(e.x_root, e.y_root)

    def set_field(self, key, field, value):
        r = self.rows[key]
        r[field] = value
        if field in r.get('auto', []):
            r['auto'] = [x for x in r['auto'] if x != field]
        self.refresh_row(key); self.save_map()

    def place_editor(self, key, col, widget):
        self.tree.see(key)
        self.tree.update_idletasks()
        box = self.tree.bbox(key, col)
        x, y, w, h = box if box else (0, 0, 200, 26)           # row not drawn yet: edit at the top
        widget.place(in_=self.tree, x=x, y=y, width=max(w, 120), height=h)
        widget.focus_set()
        self.editor = widget

    def close_editor(self):
        if self.editor is not None:
            self.editor.destroy(); self.editor = None

    def edit_name(self, key, col):
        self.close_editor()
        v = tk.StringVar(value=self.rows[key]['name'])
        e = ttk.Entry(self.tree, textvariable=v)
        def ok(_=None):
            nm = re.sub(r'\s+', ' ', re.sub(sd3names.PLAIN, ' ', v.get())).strip()[:26]
            if nm: self.set_field(key, 'name', nm)
            self.close_editor()
        e.bind('<Return>', ok); e.bind('<FocusOut>', ok); e.bind('<Escape>', lambda _: self.close_editor())
        self.place_editor(key, col, e); e.select_range(0, 'end')

    def edit_type(self, key, col):
        self.close_editor()
        v = tk.StringVar(value=self.rows[key]['role'])
        cb = ttk.Combobox(self.tree, textvariable=v, values=ROLES, state='readonly')
        def ok(_=None):
            self.set_field(key, 'role', v.get()); self.close_editor()
        cb.bind('<<ComboboxSelected>>', ok); cb.bind('<Escape>', lambda _: self.close_editor())
        cb.bind('<FocusOut>', lambda _: self.after(200, self.close_editor))
        self.place_editor(key, col, cb)
        self.after(50, lambda: cb.event_generate('<Button-1>'))

    def pad_menu(self, key, e, layer='A'):
        """Pads for layer A (the 'pads' column) or layer B ('pads_b'). A pad's layer plays one sound unless
        sounds are deliberately combined on it ('together with')."""
        r = self.rows[key]
        f = 'pads' if layer == 'A' else 'pads_b'
        other_f = 'pads_b' if layer == 'A' else 'pads'
        r.setdefault('pads_b', [])
        m = T.Menu(self)
        vs = {}

        def toggle(p, combine=False):
            pads = [x for x in r.get(f, []) if x != INST_ONLY]
            if p in pads:
                pads.remove(p)
            else:
                if p.startswith('H1'):                    # one hi-hat slot per sound row
                    pads = [x for x in pads if not x.startswith(p[:3])]
                pads.append(p)
                if not combine:                           # a pad layer (or hi-hat slot) plays one sound
                    for k, o in self.rows.items():
                        if k != key and p in o.get(f, []):
                            o[f] = [x for x in o[f] if x != p]
                            if f == 'pads' and 'pads' in o.get('auto', []): o['auto'].remove('pads')
                            self.refresh_row(k)
            if f == 'pads_b':
                r['pads_b'] = pads; self.refresh_row(key); self.save_map()
            else:
                self.set_field(key, 'pads', pads)
        m.add_command(label=f'Layer {layer} of the pad' + (' (main sound)' if layer == 'A' else
                                                          ' (plays together with layer A)'), state='disabled')
        m.add_separator()
        cm = T.Menu(m)
        for p in PADS:
            vs[p] = tk.BooleanVar(value=p in r.get(f, []))
            others = [o['name'] for k, o in self.rows.items() if k != key and p in o.get(f, [])]
            lab = PAD_NAMES[p] + (f'   (now: {", ".join(others)[:40]})' if others else '')
            m.add_checkbutton(label=lab, variable=vs[p], command=lambda p=p: toggle(p))
            if others and p not in r.get(f, []):
                cm.add_command(label=f'{PAD_NAMES[p]}  together with {", ".join(others)[:40]}',
                               command=lambda p=p: toggle(p, combine=True))
        m.add_separator()
        if layer == 'A':
            hm = T.Menu(m)
            for p in HAT_SLOTS:
                vs[p] = tk.BooleanVar(value=p in r['pads'])
                hm.add_checkbutton(label=pad_label(p), variable=vs[p], command=lambda p=p: toggle(p))
            m.add_cascade(label='Hi-hat', menu=hm)
        if cm.index('end') is not None:
            m.add_cascade(label=f'Share layer {layer} of a pad with another sound (combine)', menu=cm)
        m.add_separator()
        if layer == 'A':
            vs[INST_ONLY] = tk.BooleanVar(value=INST_ONLY in r['pads'])
            m.add_checkbutton(label='Instrument only (saved to Instruments, not in the kit)', variable=vs[INST_ONLY],
                              command=lambda: self.set_field(key, 'pads', [] if INST_ONLY in r['pads'] else [INST_ONLY]))
            m.add_command(label='No pad', command=lambda: self.set_field(key, 'pads', []))
        else:
            m.add_command(label='No layer B', command=lambda: (r.__setitem__('pads_b', []), self.refresh_row(key),
                                                               self.save_map()))
        m.tk_popup(e.x_root, e.y_root)

    def sel(self):
        s = [i for i in self.tree.selection() if not i.startswith('g|')]
        return s[0] if s else None

    def play_sel(self):
        k = self.sel()
        if k: self.play_key(k)

    def update_row(self, key):
        if hasattr(self, 'tree') and self.tree.exists(key):
            self.tree.item(key, values=self.row_values(self.rows[key]))

    def measure_row(self, r):
        """Play a plugin sound once (velocity 127) and keep it: ring time, level and a preview file."""
        audio, ring = self.host.ring_hit(int(r['note']))
        if audio is None:
            return False
        f = os.path.join(getattr(self, 'proj_dir', None) or self.project_dir(), 'probe', f"{r['key']}.wav")
        H.write_wav_float(f, audio)
        r.update(ring=round(float(ring), 2), peak=float(np.abs(audio).max()), file=f)
        return True

    def play_key(self, key):
        r = self.rows[key]
        if not r.get('file') or not os.path.exists(r['file']):
            if r.get('src'):
                return
            if not self.host.plugin:
                self.status.set('Load the plugin first (step 1) to hear plugin sounds.'); return
            if self.busy:
                return
            def done(ok):
                if ok:
                    self.update_row(key); self.save_map(); self.play_key(key)
                else:
                    self.status.set(f"{r['name']}: no sound from the plugin.")
            self.run_bg(lambda: self.measure_row(r), done, f"Playing {r['name']} …")
            return
        try:
            import winsound
            a, sr = read_wav(self.rows[key]['file'])
            a = a / max(np.abs(a).max(), 1e-9) * 0.7
            tmp = os.path.join(self.project_dir(), '_preview.wav')
            H.write_wav16(tmp, a[:sr * 6], sr)
            winsound.PlaySound(tmp, winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.status.set(f"Playing {self.rows[key]['name']}")
        except Exception as e:
            self.status.set(f'Cannot play: {e}')

    # ---------- pad suggestions & presets
    def auto_pads(self, quiet=False):
        """Suggest pads from the kit layout / names (your layout: splash on the Tom 1 rim, china as crash 3)."""
        if not quiet and not messagebox.askyesno('SmartKit', 'Replace pad choices marked * with suggestions?\n'
                                                              '(pads you chose yourself are kept)'):
            return
        mine = {p for r in self.rows.values() if 'pads' not in r.get('auto', ['pads']) for p in r['pads']}
        for r in self.rows.values():
            if 'pads' in r.get('auto', ['pads']) or not r['pads']:
                r['pads'] = []
                if 'pads' not in r.setdefault('auto', []): r['auto'].append('pads')
        taken = set(mine)
        rows = [r for _, r in sorted(self.rows.items(), key=lambda kv: (kv[1]['group'], kv[1]['note'])) if r['use']]
        has = lambda r, *ns: any(n in r['notes'] for n in ns)
        code = lambda r: r.get('code', '')

        def put(r, *pads):
            free = [p for p in pads if p not in taken]
            if free and 'pads' in r.get('auto', []):
                r['pads'] = r['pads'] + free; taken.update(p if not p.startswith('H1') else p for p in free)
                return True
        first = lambda cond: next((r for r in rows if cond(r)), None)
        r = first(lambda r: r['role'] == 'kick' and has(r, 36)) or first(lambda r: r['role'] == 'kick')
        if r: put(r, 'K1H')
        # Kick rim (K2H, the kick jack's ring): a second kick if the kit has one (GM 35)
        k2 = first(lambda r: r['role'] == 'kick' and has(r, 35) and 'K1H' not in r['pads'])
        if k2: put(k2, 'K2H')
        r = first(lambda r: r['role'] == 'snare' and has(r, 38)) or first(lambda r: r['role'] == 'snare')
        if r: put(r, 'S1H')
        r = first(lambda r: has(r, 40)) or first(lambda r: r['role'] == 'rim' and has(r, 37)) or first(lambda r: r['role'] == 'rim')
        if r: put(r, 'S1R')
        toms, seen = [], set()
        for r in rows:
            if r['role'] == 'tom' and r['group'] not in seen and (re.search(r'R$', code(r)) or not code(r)):
                toms.append(r); seen.add(r['group'])
        toms.sort(key=lambda r: -max(r['notes']))           # high toms first (GM: 50/48 high … 41 floor)
        for i, r in enumerate(toms[:4]): put(r, f'T{i + 1}H')
        r = first(lambda r: r['role'] in ('crash', 'other') and ('splash' in r['name'].lower() or has(r, 55)))
        if r: put(r, 'T1R')
        c1 = first(lambda r: r['role'] == 'crash' and has(r, 49))
        c2 = first(lambda r: r['role'] == 'crash' and has(r, 57))
        c3 = first(lambda r: r['role'] == 'crash' and has(r, 52))
        for r, n in ((c1, 1), (c2, 2), (c3, 3)):
            if r: put(r, f'C{n}B', f'C{n}E')
        r = first(lambda r: r['role'] == 'ride' and has(r, 51))
        if r: put(r, 'R1B')
        r = first(lambda r: r['role'] == 'ride' and has(r, 53))
        if r: put(r, 'R1D')
        r = first(lambda r: r['role'] == 'ride' and has(r, 59))
        if r: put(r, 'R1E')
        elif first(lambda r: 'R1B' in r['pads']): put(first(lambda r: 'R1B' in r['pads']), 'R1E')
        # hi-hats (Toontrack codes: TP tip closed, T1..T5 tip opening, CL edge closed, O1..O5 edge opening,
        # PL pedal, PLO pedal splash) – best guesses, listen to check
        for r in rows:
            c = code(r)
            if r['role'] not in ('hihat', 'pedal'):
                continue
            m = re.match(r'hats(TP|T(\d)|CL|O(\d)|PL|PLO)$', c)
            if m:
                g = m.group(1)
                slot = ('H1B closed' if g == 'TP' else f'H1B open {int(m.group(2))}' if m.group(2) and 1 <= int(m.group(2)) <= 5
                        else 'H1E closed' if g == 'CL' else f'H1E open {int(m.group(3))}' if m.group(3) and 1 <= int(m.group(3)) <= 5
                        else 'H1F chick' if g == 'PL' else 'H1F splash' if g == 'PLO' else None)
            elif not c:
                slot = ('H1B closed' if has(r, 42) else 'H1B open 3' if has(r, 46) else 'H1F chick' if has(r, 44) else None)
            else:
                slot = None
            if slot: put(r, slot)
        # 'Hi-hat pedal positions: 5' (step 3): closed + 4 openings, spread out; default: every opening
        lim = self.hat_positions()
        for surf in ('H1B', 'H1E'):
            opens = sorted((int(p.rsplit(' ', 1)[1]), p, r) for r in rows if 'pads' in r.get('auto', [])
                           for p in r['pads'] if p.startswith(surf + ' open'))
            if lim and len(opens) > lim - 1:
                keep = set(SK.spread_pick(len(opens), lim - 1))
                for i, (_, p, r) in enumerate(opens):
                    if i not in keep:
                        r['pads'] = [x for x in r['pads'] if x != p]
        if hasattr(self, 'tree'):
            self.fill_tree()
        self.save_map()

    def preset_key(self, r):
        return f"{r['group'].split(' (slot')[0]}|{r['code']}" if r.get('code') else f"note|{r['note']}"

    def save_preset(self):
        os.makedirs(PRESETS, exist_ok=True)
        p = filedialog.asksaveasfilename(initialdir=PRESETS, defaultextension='.json',
                                         filetypes=[('SmartKit pad preset', '*.json')], title='Save pad preset')
        if not p: return
        d = {}
        for r in self.rows.values():
            d.setdefault(self.preset_key(r), {'pads': r['pads'], 'pads_b': r.get('pads_b', []), 'use': r['use'],
                                              'note': r['note'],
                                              'name': None if 'name' in r.get('auto', []) else r['name'],
                                              'role': None if 'role' in r.get('auto', []) else r['role']})
        json.dump({'smartkit_preset': 1, 'rows': d}, open(p, 'w'), indent=1)
        self.status.set(f'Preset saved: {os.path.basename(p)}')

    def load_preset(self):
        p = filedialog.askopenfilename(initialdir=PRESETS, filetypes=[('SmartKit pad preset', '*.json')])
        if not p: return
        d = json.load(open(p)).get('rows', {})
        by_note = {v['note']: v for v in d.values()}
        n = 0
        for r in self.rows.values():
            v = d.get(self.preset_key(r)) or (by_note.get(r['note']) if not r.get('code') else None)
            if not v: continue
            r['pads'], r['use'] = list(v['pads']), v['use']
            r['pads_b'] = list(v.get('pads_b', []))
            r['auto'] = [x for x in r.get('auto', []) if x != 'pads']
            for f in ('name', 'role'):
                if v.get(f):
                    r[f] = v[f]; r['auto'] = [x for x in r['auto'] if x != f]
            n += 1
        self.fill_tree(); self.save_map()
        self.status.set(f'Preset {os.path.basename(p)} applied to {n} sounds.')

    # ============================================================ step 3: settings
    def section(self, parent, title, adv=False, side=None):
        """A titled box of settings rows (label · control · (i))."""
        lf = ttk.LabelFrame(parent, text=title)
        lf.pack(fill='x', pady=(0, 10))
        lf.columnconfigure(3, weight=1)
        lf._row = 0
        if adv:
            self.adv(lf)
        return lf

    def srow(self, f, label, key, default, kind, tip, adv=False):
        """One setting: label, entry / drop-down, (i) with the explanation. kind: None (entry), list, 'dir', 'file'."""
        i = f._row; f._row += 1
        lab = ttk.Label(f, text=label); lab.grid(row=i, column=0, sticky='w', pady=3, padx=(0, 12))
        v = self.var(key, default)
        cell = ttk.Frame(f); cell.grid(row=i, column=1, sticky='w')
        if isinstance(kind, list):
            w = ttk.Combobox(cell, textvariable=v, values=kind, state='readonly',
                             width=42 if max(len(x) for x in kind) <= 40 else 50)
        else:
            w = ttk.Entry(cell, textvariable=v, width=46 if kind else 10)
        w.pack(side='left')
        if kind in ('dir', 'file'):
            ttk.Button(cell, text='…', width=3, command=lambda k=key, kd=kind: self.pick(k, kd)).pack(side='left', padx=(4, 0))
        if key == 'out':
            T.tip(ttk.Button(cell, text='Find SD card', command=self.find_sd),
                  'Looks for a drive with Kits, Instruments and Samples folders.').pack(side='left', padx=(6, 0))
        ic = T.info(f, tip); ic.grid(row=i, column=2, sticky='w', padx=(6, 0))
        if adv:
            self.adv(lab, cell, ic)
        return v

    def tab_settings(self, nb):
        t = self.page(nb, '3 · Kit settings')
        self.instructions(t, 'settings')
        body = ttk.Frame(t); body.pack(fill='x', padx=12, pady=(0, 6))

        f = self.section(body, 'Where the kit goes')
        self.srow(f, 'Output folder or SD card', 'out', '', 'dir',
                  'Where Kits, Instruments and Samples are written. Choose the SD card (Find SD card) to put the kit '
                  "straight onto it, or leave empty for the project's own output folder.")
        self.srow(f, 'Sample memory to use (MB)', 'budget', '196',
                  None, 'The Strike Pro has 200 MB of sample memory for one kit. 196 leaves a small safety margin. '
                        'Use less if you want room for other instruments in the same kit.')

        f = self.section(body, 'Sound')
        self.srow(f, 'Sample rate', 'srate', SR_MODES[0], SR_MODES,
                  '44.1 kHz: the rate the plugin plays at – nothing is resampled and samples are about 8 % smaller. '
                  '48 kHz: like the factory samples (needs resampling).')
        self.srow(f, 'Stereo position', 'stpos', STEREO_POS_MODES[0], STEREO_POS_MODES,
                  "Centred, pan like the plugin: samples are centred and the plugin's left/right goes on the pad's "
                  'Pan – change it on the module like Level.\nExactly like the plugin: stereo samples keep their own '
                  "left/right (mono samples get the plugin's pan).\nCentred, pan 0: everything in the middle.")
        self.v_monopa = tk.BooleanVar(value=False)
        self.monopa_cb = ttk.Checkbutton(f, text='Mono PA kit', variable=self.v_monopa, command=self.mono_pa_clicked)
        i = f._row; f._row += 1
        self.monopa_cb.grid(row=i, column=1, sticky='w', pady=3)
        T.info(f, 'For playing through a mono PA or one speaker. Every sound is summed to mono (left + right '
                  'averaged, nothing is lost) and all pads sit in the middle, so nothing drops out if only one output '
                  'is connected. Mono samples use half the memory, which goes to more velocity layers and round '
                  'robins.\nUntick to get your earlier stereo settings back.').grid(row=i, column=2, sticky='w',
                                                                                  padx=(6, 0))
        self.srow(f, 'Levels', 'levels', LEVEL_MODES[0], LEVEL_MODES,
                  'Keep the kit balance: one gain for the whole kit, the loudest sample at full level.\n'
                  'Every instrument at full level: each instrument as loud as possible on its own.\n'
                  "Full level, pads keep the plugin's mix: samples at full level and the kit's pad levels set the "
                  "balance the plugin had (loudest pad 99).")
        self.srow(f, 'Hi-hat pedal positions', 'hatpos', HATPOS_MODES[0], HATPOS_MODES,
                  "Every opening the plugin has (Superior Drummer: closed + open 1-5), or 5 like the factory "
                  'hats (closed + 4 openings, spread out).')
        self.srow(f, 'Compressed sounds', 'comp', COMP_MODES[0], COMP_MODES,
                  'For plugins whose loudness stops rising at the hard hits. Off: velocity layers follow the plugin '
                  'evenly (recommended). The other choices add layers for the hard hits.', adv=True)
        self.srow(f, '   dB given back to the hard hits', 'comp_db', '8', None,
                  "Only with 'More layers + restore loudness steps'.", adv=True)
        self.srow(f, 'Velocity curve', 'curve', '1.0', None,
                  '1 = even steps between velocity layers, above 1 = more layers for the soft hits.', adv=True)
        self.srow(f, 'Empty pad zones', 'fill_empty', FILL_MODES[0], FILL_MODES,
                  'Pad zones without a sound of their own (crash bow, ride edge, drum rims …): play the partner zone '
                  '(e.g. the crash edge) or stay silent.', adv=True)
        self.srow(f, 'Zone gain', 'gain', 'unity', ['unity', 'normalise'],
                  "unity: samples play at the level they were made at (recommended). normalise: every zone's gain "
                  'raised to full.', adv=True)

        self.memory_panel(body)

        f = self.section(body, 'Recording', adv=True)
        self.srow(f, 'Record every Nth velocity', 'vstep', '1', None,
                  '1 = all 127 velocities: every sample the plugin has. 2 = 64 velocities (half the recording time).')
        self.srow(f, 'Takes per velocity', 'reps', '1', None,
                  'More takes of the same velocity – only useful for plugins that play random round robins.')
        self.srow(f, 'Plugin start-up wait (s)', 'loadwait', '3', None,
                  'Raise this if a plugin loads but makes no sound at first.')
        self.v_audio_out = self.srow(f, 'Plugin window sound', 'audio_out', AUDIO_DEFAULT,
                                     [AUDIO_DEFAULT, AUDIO_OFF] + H.wave_outputs(),
                                     'Where you hear the plugin while its window is open.')
        self.estimate = tk.StringVar(value='')
        i = f._row
        ttk.Button(f, text='Estimate recording time', command=self.do_estimate).grid(row=i, column=0, sticky='w', pady=(6, 0))
        ttk.Label(f, textvariable=self.estimate, style='Muted.TLabel').grid(row=i, column=1, columnspan=3, sticky='w',
                                                                           pady=(6, 0))

        f = self.section(body, 'Instruments on the card', adv=True)
        self.srow(f, 'Instrument folders', 'folders', FOLDER_NESTED, FOLDER_MODES,
                  'How the new instruments are sorted into folders in Instruments on the card.')
        self.srow(f, "'Instrument only' sounds: MB each", 'extra_mb', '0', None,
                  "Memory for sounds built as instruments only (not in the kit). 0 = the same as the kit's sounds.")
        self.srow(f, 'Hi-hat closed at pedal value', 'hat', '127', None,
                  '127 = the factory layout (closed only when the pedal is fully down).')
        self.srow(f, 'Hi-hat blend between openings', 'hat_fade', '6', None,
                  'How many pedal steps two neighbouring openings overlap, so the hat opens smoothly instead of '
                  'jumping from one sample to the next. 6 = like the factory hats (closed stays crisp). '
                  '0 = hard switch (SmartKit 0.26 and older). Bigger = smoother, but two samples play at once '
                  'in the overlap.')
        self.srow(f, 'Kit settings copied from (.skt)', 'template', os.path.join(HERE, 'template.skt'), 'file',
                  'A Strike kit file whose settings (effects, triggers …) the new kit starts from.')

    def memory_panel(self, parent):
        mf = self.section(parent, 'Memory planner')
        top = ttk.Frame(mf); top.grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(top, text='Mode').pack(side='left', padx=(0, 12))
        self.v_memmode = self.var('memmode', MEM_MODES[0])
        ttk.Combobox(top, textvariable=self.v_memmode, values=MEM_MODES, state='readonly', width=30).pack(side='left')
        T.info(top, MEMORY_HELP).pack(side='left', padx=6)
        T.tip(ttk.Button(top, text='Defaults', command=self.memory_defaults),
              'Priorities, stereo and the semi-auto values back to the defaults.').pack(side='left', padx=(16, 0))

        tbl = self.mem_table = ttk.Frame(mf)
        heads = [('type', ''), ('priority', 'Who gets memory first: 10 = first, 0 = always the smallest setting.'),
                 ('stereo', "mono halves the memory; 'stereo if wide' keeps stereo only for really wide sounds."),
                 ('velocity layers', 'Semi-auto: velocity layers per sound (hi-hat: per pedal position).'),
                 ('round robins', 'Semi-auto: different samples per layer (less machine-gun).'),
                 ('tail dB', 'Semi-auto: where the decay is cut, in dB below the loudest hit (−60 short, −84 long).')]
        for j, (h, tp) in enumerate(heads):
            T.tip(ttk.Label(tbl, text=h, style='Small.TLabel'), tp).grid(row=0, column=j, sticky='w', padx=(0, 12),
                                                                          pady=(8, 2))
        prio, ster = self.st.get('priority', {}), self.st.get('stereo_by_type', {})
        man = self.st.get('manual', {})
        self.v_prio, self.v_ster, self.v_manual, self.manual_widgets = {}, {}, {}, []
        for i, r in enumerate(ROLES, 1):
            ttk.Label(tbl, text=TYPE_NAMES[r]).grid(row=i, column=0, sticky='w', padx=(0, 12))
            self.v_prio[r] = tk.StringVar(value=prio.get(r, f'{WEIGHT.get(r, 0.4) * 10:g}'))
            ttk.Spinbox(tbl, from_=0, to=10, increment=0.5, width=5, textvariable=self.v_prio[r]
                        ).grid(row=i, column=1, sticky='w', padx=(0, 12), pady=1)
            self.v_ster[r] = tk.StringVar(value=ster.get(r, DEFAULT_STEREO.get(r, 'mono')))
            ttk.Combobox(tbl, textvariable=self.v_ster[r], values=STEREO_MODES, state='readonly', width=14
                         ).grid(row=i, column=2, sticky='w', padx=(0, 12), pady=1)
            d = MANUAL_DEFAULT.get(r, MANUAL_DEFAULT['other'])
            vals = man.get(r, [str(x) for x in d])
            self.v_manual[r] = [tk.StringVar(value=str(x)) for x in vals]
            for j, (lo, hi, inc) in enumerate(((1, 32, 1), (1, 8, 1), (-96, -48, 6))):
                w = ttk.Spinbox(tbl, from_=lo, to=hi, increment=inc, width=5, textvariable=self.v_manual[r][j])
                w.grid(row=i, column=3 + j, sticky='w', padx=(0, 12), pady=1)
                self.manual_widgets.append(w)

        def mode_changed(*_):
            st = 'normal' if self.semi_auto() else 'disabled'
            for w in self.manual_widgets:
                w.configure(state=st)
            self.mem_table_view()
        self.v_memmode.trace_add('write', mode_changed)
        for v in [self.v_stpos, *self.v_ster.values()]:      # the 'Mono PA kit' tick follows the settings
            v.trace_add('write', lambda *_: self.v_monopa.set(self.is_mono_pa()))
        self.v_monopa.set(self.is_mono_pa())
        self.view_hooks.append(self.mem_table_view)
        mode_changed()

        # what the planner would give every instrument with the recordings made so far
        pf = self.plan_frame = ttk.Frame(mf); pf.grid(row=2, column=0, columnspan=4, sticky='ew', pady=(10, 0))
        bar = ttk.Frame(pf); bar.pack(fill='x')
        T.tip(ttk.Button(bar, text='Show memory plan', command=lambda: self.do_build(plan_only=True)),
              'Works out what every instrument gets (layers, round robins, MB) with the sounds recorded so far – '
              'nothing is written.').pack(side='left')
        self.plan_bar = T.MemoryBar(bar, width=240, height=18); self.plan_bar.pack(side='left', padx=12)
        self.plan_info = tk.StringVar(value='')
        ttk.Label(bar, textvariable=self.plan_info, style='Muted.TLabel').pack(side='left')
        cols = ('name', 'type', 'layers', 'rr', 'samples', 'hits', 'mib', 'tail', 'ch')
        heads = {'name': ('instrument', 260), 'type': ('type', 70), 'layers': ('velocity layers', 100),
                 'rr': ('round robins', 100), 'samples': ('samples', 70), 'hits': ('different samples', 120),
                 'mib': ('MB', 60), 'tail': ('tail cut', 70), 'ch': ('channels', 70)}
        self.plan_holder = ttk.Frame(pf)
        tv = self.plan_tree = ttk.Treeview(self.plan_holder, columns=cols, show='headings', height=8)
        for c in cols:
            tv.heading(c, text=heads[c][0])
            tv.column(c, width=heads[c][1], anchor='w' if c in ('name', 'type') else 'e', stretch=(c == 'name'))
        tv.pack(fill='x')
        T.column_lines(tv)

    def is_mono_pa(self):
        return (self.v_stpos.get() == STEREO_POS_MODES[2]
                and all(v.get() == 'mono' for v in self.v_ster.values()))

    def mono_pa_clicked(self):
        """'Mono PA kit': every type mono + pads centred. Unticking brings back the settings from before."""
        if self.v_monopa.get():
            self.st['before_mono_pa'] = {'stpos': self.v_stpos.get(),
                                         'stereo': {r: v.get() for r, v in self.v_ster.items()}}
            stpos, ster = STEREO_POS_MODES[2], {}
        else:
            old = self.st.get('before_mono_pa') or {}
            stpos = old.get('stpos', STEREO_POS_MODES[0])
            ster = old.get('stereo') or {r: DEFAULT_STEREO.get(r, 'mono') for r in self.v_ster}
        for r, v in self.v_ster.items():
            v.set(ster.get(r, 'mono'))
        self.v_stpos.set(stpos)
        self.save_settings()

    def mem_table_view(self):
        if self.advanced() or self.semi_auto():
            self.mem_table.grid(row=1, column=0, columnspan=4, sticky='w')
        else:
            self.mem_table.grid_remove()

    def show_plan(self, res):
        tv = self.plan_tree
        tv.delete(*tv.get_children())
        plan = sorted(res['plan'], key=lambda p: (p['extra'], p['name']))
        for p in plan:
            tv.insert('', 'end', values=(p['name'] + ('  (instrument only)' if p['extra'] else ''), p['role'],
                                         p['layers'], p['rr'], p['samples'], f"{p.get('distinct', p['hits'])} of {p['hits']}", f"{p['mib']:.1f}",
                                         f"{p['tail_db']} dB", 'stereo' if p['stereo'] else 'mono'))
        tv.configure(height=min(max(len(plan), 3), 18))
        n = sum(p['samples'] for p in plan if not p['extra'])
        self.plan_info.set(f"{len([p for p in plan if not p['extra']])} instruments, {n} samples")
        self.plan_holder.pack(fill='x', pady=(8, 0))
        self.set_memory(float(res['used_mib']), float(res['budget_mib']))

    def memory_defaults(self):
        for r in ROLES:
            self.v_prio[r].set(f'{WEIGHT.get(r, 0.4) * 10:g}'); self.v_ster[r].set(DEFAULT_STEREO.get(r, 'mono'))
            for v, x in zip(self.v_manual[r], MANUAL_DEFAULT.get(r, MANUAL_DEFAULT['other'])):
                v.set(str(x))

    def hat_positions(self):
        """0 = keep every hi-hat opening the plugin has, else the most pedal positions per hi-hat."""
        v = self.v_hatpos.get() if hasattr(self, 'v_hatpos') else HATPOS_MODES[0]
        return 5 if v == HATPOS_MODES[1] else 0

    def semi_auto(self):
        return hasattr(self, 'v_memmode') and self.v_memmode.get() == MEM_MODES[1]

    def manual_settings(self):
        out = {}
        for r, vs in self.v_manual.items():
            d = MANUAL_DEFAULT.get(r, MANUAL_DEFAULT['other'])
            try:
                nl = max(1, min(32, int(float(vs[0].get()))))
                nr = max(1, min(8, int(float(vs[1].get()))))
                tail = -max(40, min(120, abs(float(vs[2].get()))))
                out[r] = (nl, nr, tail)
            except Exception:
                out[r] = d
        return out

    def type_weight(self, role):
        try:
            return max(0.0, min(10.0, float(self.v_prio[role].get()))) / 10
        except Exception:
            return WEIGHT.get(role, 0.4)

    def pick(self, key, kind):
        p = filedialog.askdirectory() if kind == 'dir' else filedialog.askopenfilename(filetypes=[('Strike kit', '*.skt')])
        if p: getattr(self, 'v_' + key).set(p)

    def find_sd(self):
        import string
        for d in string.ascii_uppercase[3:]:
            root = f'{d}:\\'
            if all(os.path.isdir(os.path.join(root, x)) for x in ('Kits', 'Instruments', 'Samples')):
                self.v_out.set(root); self.status.set(f'Strike SD card found at {root}'); return
        messagebox.showinfo('SmartKit', 'No Strike SD card found (a drive with Kits, Instruments and Samples folders).')

    def vels(self):
        step = max(1, int(float(self.v_vstep.get() or 4)))
        v = list(range(127, 0, -step))
        if v[-1] != 1: v.append(1)
        return v

    def inst_only(self):
        return hasattr(self, 'v_inst_only') and self.v_inst_only.get() == '1'

    def used_rows(self):
        if self.inst_only():                     # every ticked sound becomes an instrument
            return [r for r in self.rows.values() if r['use']]
        return [r for r in self.rows.values() if r['use'] and (r['pads'] or r.get('pads_b'))]

    def do_estimate(self):
        rows = self.used_rows()
        if not rows:
            self.estimate.set('Find the sounds and give them pads first (step 2).'); return
        vels, reps = self.vels(), int(self.v_reps.get() or 1)
        sec, audio = H.estimate_seconds(rows, vels, reps, self.host.speed or 10)
        plug = [r for r in rows if not r.get('src')]
        have = sum(len(vels) * reps - len(H.missing_hits(self.render_dir(r), vels, reps)) for r in plug)
        left = 1 - have / max(1, len(plug) * len(vels) * reps)
        self.estimate.set(f'{len(rows)} sounds × {len(vels)} velocities × {reps} takes = '
                          f'{audio / 60:.0f} min of audio, about {max(1, sec / 60):.0f} min to record'
                          + (f' ({left:.0%} still to record: about {max(1, sec * left / 60):.0f} min).' if have else '.'))

    # ============================================================ step 4: Strike settings
    def tab_strike(self, nb):
        t = self.page(nb, '4 · Module settings')
        self.instructions(t, 'strike')
        lf = ttk.LabelFrame(t, text='Pads and instruments, per type of drum')
        lf.pack(fill='x', padx=12, pady=(2, 10))
        box = lf
        lf = ttk.Frame(box); lf.pack(anchor='w')                  # the table (grid) – buttons below it
        ttk.Label(lf, text='type', style='Small.TLabel').grid(row=0, column=0, sticky='w', padx=(0, 8))
        saved = self.st.get('layer', {})
        self.v_layer = {}
        for j, (k, title, *_r) in enumerate(LAYER_COLS, 1):
            h = T.tip(ttk.Label(lf, text=title, style='Small.TLabel'), LAYER_TIPS.get(k, ''))
            h.grid(row=0, column=j, padx=2, sticky='w')
            if k in LAYER_ADV:
                self.adv(h)
        for i, r in enumerate(ROLES, 1):
            ttk.Label(lf, text=TYPE_NAMES[r]).grid(row=i, column=0, sticky='w', padx=(0, 8))
            self.v_layer[r] = {}
            for j, (k, title, _kw, lo, hi, dflt) in enumerate(LAYER_COLS, 1):
                v = tk.StringVar(value=saved.get(r, {}).get(k, str(dflt)))
                self.v_layer[r][k] = v
                if k == 'fx':                                  # on / off
                    w = ttk.Checkbutton(lf, variable=v, onvalue='1', offvalue='0')
                else:
                    w = ttk.Spinbox(lf, from_=lo, to=hi, width=4, textvariable=v)
                w.grid(row=i, column=j, padx=(0, 4), pady=1, sticky='w')
                if k in LAYER_ADV:
                    self.adv(w)
        bb = ttk.Frame(box); bb.pack(anchor='w', pady=(8, 0))
        ttk.Button(bb, text='Defaults', command=self.strike_defaults).pack(side='left')
        T.info(bb, STRIKE_HELP).pack(side='left', padx=8)
        simple_note = ttk.Label(bb, text='More settings (pitch, filter, velocity range): View → Advanced.',
                                style='Muted.TLabel')
        simple_note.pack(side='left', padx=8)
        self.view_hooks.append(lambda: (simple_note.pack_forget() if self.advanced() else
                                        simple_note.pack(side='left', padx=8)))

        ff = ttk.LabelFrame(t, text='Kit effects')
        ff.pack(fill='x', padx=12, pady=(0, 12))
        fx = dict(self.st.get('kitfx', {}))
        if not self.st.get('comp00_v18'):
            fx['cout'] = '0'                         # v0.18: compressor threshold 0, output 0 dB (no squashing)
            fx['cthr'] = '0'
        self.v_fx = {}
        self.fx_parts = {}

        def fv(k, d):
            self.v_fx[k] = tk.StringVar(value=fx.get(k, d)); return self.v_fx[k]
        rows = [('Kit level', None, [('level', 'spin', 0, 99, '99')]),
                ('Reverb', 'rtype', [('rtype', REVERB_TYPES, 0, 0, 'OFF'), ('rsize', 'spin', 0, 99, '50', 'size'),
                                     ('rcolor', 'spin', 0, 99, '50', 'colour'), ('rlevel', 'spin', 0, 99, '50', 'level')]),
                ('Compressor', 'ctype', [('ctype', COMP_TYPES, 0, 0, 'OFF'), ('cthr', 'spin', -90, 0, '0', 'threshold'),
                                         ('cout', 'spin', -24, 24, '0', 'output dB')]),
                ('EQ', 'eq', [('eq', ['OFF', 'ON'], 0, 0, 'OFF'), ('lgain', 'spin', -60, 12, '0', 'low dB'),
                              ('lfreq', EQ_FREQS, 0, 0, '98', 'low Hz'), ('hgain', 'spin', -60, 12, '0', 'high dB'),
                              ('hfreq', EQ_FREQS, 0, 0, '8.1k', 'high Hz')])]
        for i, (lab, switch, items) in enumerate(rows):
            ttk.Label(ff, text=lab).grid(row=i, column=0, sticky='w', padx=(0, 12), pady=3)
            c = 1
            parts = []
            for it in items:
                k, kind, lo, hi, d = it[:5]
                if len(it) > 5:
                    l2 = ttk.Label(ff, text=it[5], style='Muted.TLabel')
                    l2.grid(row=i, column=c, sticky='e', padx=(14, 4)); c += 1
                    parts.append(l2)
                if kind == 'spin':
                    w = ttk.Spinbox(ff, from_=lo, to=hi, width=5, textvariable=fv(k, d))
                else:
                    w = ttk.Combobox(ff, values=kind, textvariable=fv(k, d), state='readonly', width=10)
                w.grid(row=i, column=c, sticky='w')
                if k != switch:
                    parts.append(w)
                c += 1
            if switch:
                self.fx_parts[switch] = parts
                self.v_fx[switch].trace_add('write', lambda *a, s=switch: self.fx_enable(s))
                self.fx_enable(switch)
        T.info(ff, 'One reverb, one compressor and one EQ per kit. The compressor and EQ act only on the types '
                   'ticked under EQ/Comp above; the reverb on every pad with a Reverb send. FX1 / FX2 (delays, chorus '
                   "…) are switched off. Each pad sends the plugin's MIDI note for its sound (hi-hat 8 / 7 / 22 like "
                   'the factory kits).').grid(row=0, column=2, sticky='w', padx=8)

    def fx_enable(self, switch):
        on = self.v_fx[switch].get() not in ('OFF', '')
        for w in self.fx_parts.get(switch, []):
            try:
                w.state(['!disabled'] if on else ['disabled'])
                if isinstance(w, ttk.Combobox) and on:
                    w.state(['readonly'])
            except tk.TclError:
                pass

    def strike_defaults(self):
        for r in ROLES:
            for k, title, _kw, lo, hi, dflt in LAYER_COLS:
                self.v_layer[r][k].set(str(dflt))

    def strike_options(self):
        """-> layer_by_role, pad_settings, kit header patch for SK.build_kit"""
        def num(v, lo, hi, d):
            try:
                return max(lo, min(hi, int(float(v.get()))))
            except Exception:
                return d
        layer, pads = {}, {}
        for r in ROLES:
            layer[r], pads[r] = {}, {}
            for k, title, kw, lo, hi, dflt in LAYER_COLS:
                val = num(self.v_layer[r][k], lo, hi, dflt)
                if isinstance(kw, int):
                    pads[r][kw] = val
                else:
                    layer[r][kw] = val
        g = lambda k, lo, hi, d: num(self.v_fx[k], lo, hi, d)
        typ = lambda names, k: 255 if self.v_fx[k].get() in ('OFF', '') else max(0, names.index(self.v_fx[k].get()) - 1)
        fq = lambda k: EQ_FREQS.index(self.v_fx[k].get()) if self.v_fx[k].get() in EQ_FREQS else 0
        hdr = {2: g('level', 0, 99, 99),
               8: typ(REVERB_TYPES, 'rtype'), 9: g('rsize', 0, 99, 50), 10: g('rcolor', 0, 99, 50), 11: g('rlevel', 0, 99, 50),
               12: 255, 13: 0, 24: 255, 25: 0,                           # FX1 / FX2 off
               36: typ(COMP_TYPES, 'ctype'), 37: g('cthr', -90, 0, 0), 38: g('cout', -24, 24, 0),
               39: g('lgain', -60, 12, 0), 40: fq('lfreq'), 41: g('hgain', -60, 12, 0), 42: fq('hfreq'),
               43: 0 if self.v_fx['eq'].get() == 'ON' else 255}
        return layer, pads, hdr

    def pad_notes(self, rows):
        notes = dict(HAT_NOTES)
        for fld in ('pads', 'pads_b'):                 # layer A's sound sends the pad's MIDI note, else layer B's
            for r in rows:
                for p in r.get(fld, []):
                    if len(p) == 3 and p not in notes and not p.startswith('H1'):
                        notes[p] = int(r['note'])
        return notes

    # ============================================================ step 5: record & build
    def tab_build(self, nb):
        t = ttk.Frame(nb); nb.add(t, text='5 · Record & build')
        self.instructions(t, 'build')
        sp = ttk.Frame(t, style='Panel.TFrame', padding=(16, 10)); sp.pack(fill='x', padx=12, pady=(0, 10))
        self.sum = {}
        for j, (k, cap) in enumerate((('sounds', 'SOUNDS IN THE KIT'), ('rec', 'STILL TO RECORD'),
                                      ('mem', 'SAMPLE MEMORY'), ('out', 'GOES TO'))):
            ttk.Label(sp, text=cap, style='PanelMuted.TLabel').grid(row=0, column=j, sticky='w', padx=(0, 36))
            if k == 'mem':
                cell = ttk.Frame(sp, style='Panel.TFrame'); cell.grid(row=1, column=j, sticky='w', padx=(0, 36), pady=(2, 0))
                self.build_bar = T.MemoryBar(cell, width=220, height=20, on_panel=True); self.build_bar.pack(side='left')
                T.tip(ttk.Button(cell, text='Plan', command=lambda: self.do_build(plan_only=True)),
                      'Works out the memory plan now (nothing is written). Details: step 3, Memory planner.'
                      ).pack(side='left', padx=(6, 0))
            else:
                v = ttk.Label(sp, text='–', style='PanelStat.TLabel')
                v.grid(row=1, column=j, sticky='w', padx=(0, 36), pady=(2, 0))
                self.sum[k] = v
        sp.columnconfigure(3, weight=1)
        b = ttk.Frame(t); b.pack(fill='x', padx=12)
        self.v_redo = tk.IntVar(value=0)
        T.tip(ttk.Button(b, text='●  Record + build', style='Accent.TButton', command=self.do_record_build),
              'Records what the plugin still has to play, then builds the kit – the usual button.').pack(side='left')
        T.tip(ttk.Button(b, text='Record sounds', command=self.do_record),
              'Only records (sounds already recorded are skipped).').pack(side='left', padx=(12, 0))
        T.tip(ttk.Button(b, text='Build kit', command=self.do_build),
              'Only builds the kit from the recordings made so far.').pack(side='left', padx=(8, 0))
        self.adv(T.tip(ttk.Checkbutton(b, text='re-record sounds already recorded', variable=self.v_redo),
                       'Records every sound again, e.g. after changing the kit in the plugin.'))
        b.winfo_children()[-1].pack(side='left', padx=12)
        T.tip(ttk.Button(b, text='Clean up…', command=self.cleanup_project),
              "Frees disk space: deletes this kit's recordings and test hits you no longer need.").pack(side='right', padx=(8, 0))
        ttk.Button(b, text='Open output folder',
                   command=lambda: self.open_path(self.v_out.get() or os.path.join(self.project_dir(), 'output'))
                   ).pack(side='right')
        self.pbar2 = ttk.Progressbar(t)                          # only shown while working
        lf = ttk.Frame(t); lf.pack(fill='both', expand=True, padx=12, pady=(10, 12))
        self.log_frame = lf
        ttk.Label(lf, text='LOG', style='HelpHead.TLabel').pack(anchor='w', pady=(0, 4))
        self.logbox = T.register(tk.Text(lf, font=T.F['mono'], height=18, wrap='word'))
        lsb = ttk.Scrollbar(lf, orient='vertical', command=self.logbox.yview); self.logbox.configure(yscrollcommand=lsb.set)
        lsb.pack(side='right', fill='y'); self.logbox.pack(side='left', fill='both', expand=True)
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.after(50, self.refresh_summary), add='+')

    def recording_left(self, rows=None):
        """(sounds, velocities, takes, plugin sounds, hits still to record, total plugin hits, seconds total)"""
        rows = self.used_rows() if rows is None else rows
        vels, reps = self.vels(), int(self.v_reps.get() or 1)
        sec, audio = H.estimate_seconds(rows, vels, reps, self.host.speed or 10) if rows else (0, 0)
        plug = [r for r in rows if not r.get('src')]
        total = len(plug) * len(vels) * reps
        left = sum(len(H.missing_hits(self.render_dir(r), vels, reps)) for r in plug) if not self.v_redo.get() else total
        return dict(rows=rows, vels=vels, reps=reps, plug=plug, left=left, total=total, sec=sec, audio=audio)

    def refresh_summary(self):
        if not hasattr(self, 'sum'):
            return
        try:
            if self.nb.index('current') != 4:
                return
        except tk.TclError:
            return
        rows = self.used_rows()
        self.sum['sounds'].configure(text=str(len(rows)) if rows else 'none yet')
        try:
            r = self.recording_left(rows)
            if not r['plug']:
                txt = 'nothing (samples only)' if rows else '–'
            elif r['left'] == 0:
                txt = 'nothing – all recorded'
            else:
                mins = max(1, r['sec'] * r['left'] / max(1, r['total']) / 60)
                txt = f"{r['left']:,} hits · about {mins:.0f} min"
        except Exception:
            txt = '–'
        self.sum['rec'].configure(text=txt)
        out = self.v_out.get().strip()
        if out and all(os.path.isdir(os.path.join(out, x)) for x in ('Kits', 'Instruments', 'Samples')):
            txt = f'SD card {out}'
        elif out:
            txt = out if len(out) < 34 else '…' + out[-32:]
        else:
            txt = 'project folder (no SD card chosen)'
        self.sum['out'].configure(text=txt)

    def set_memory(self, used, budget, planned=True):
        """Show the kit's memory use (plan or build) on the bars."""
        txt = f"{used:.1f} of {budget:.0f} MB" if used < 100 else f'{used:.0f} of {budget:.0f} MB'
        for bar in (getattr(self, 'mem_bar', None), getattr(self, 'build_bar', None), getattr(self, 'plan_bar', None)):
            if bar is not None:
                bar.set(used, budget, txt)

    def render_dir(self, r):
        return os.path.join((getattr(self, 'proj_dir', None) or self.project_dir()), 'renders', r['key'])

    def do_record_build(self):
        """Record the plugin sounds that still need it, then build the kit – all questions are asked first,
        so nothing waits for an OK after the recording."""
        if not self.build_preflight():
            return
        self.do_record(then=lambda: self.do_build(confirmed=True))

    def do_record(self, then=None):
        self.kit_renamed()
        rows = [r for r in self.used_rows() if not r.get('src')]
        if not rows and then:                    # only sample sounds: nothing to record
            then(); return
        if not rows:
            messagebox.showinfo('SmartKit', 'Nothing to record: no plugin sounds with a Strike pad are switched on in '
                                            'step 2. (Sample sounds need no recording – press Build kit.)'); return
        if not self.need_plugin(): return
        self.save_settings(); self.save_map()
        vels, reps, redo = self.vels(), int(self.v_reps.get() or 2), self.v_redo.get()
        def note_of(r):                          # the MIDI note a recording was made with (older ones: unknown)
            try:
                return int(open(os.path.join(self.render_dir(r), '_note.txt')).read())
            except Exception:
                return None
        fresh = {r['key'] for r in rows if redo or not os.path.isdir(self.render_dir(r)) or note_of(r) != int(r['note'])}
        # sounds recorded before keep their takes; only velocities / takes that are missing are recorded
        need = {r['key']: (len(vels) * reps if r['key'] in fresh else len(H.missing_hits(self.render_dir(r), vels, reps)))
                for r in rows}
        todo = [r for r in rows if need[r['key']]]
        if not todo and then:                    # everything recorded already
            self.log('All plugin sounds are recorded already – building.')
            then(); return
        if not todo:
            messagebox.showinfo('SmartKit', 'Every sound is recorded already at these velocities and takes. '
                                            '(To record them again, tick "re-record sounds already recorded".)'); return
        total = max(1, sum(need[r['key']] for r in todo))

        def job():
            t0, done, retried = time.time(), 0, 0
            self.log(f'Recording {len(todo)} sounds, {len(vels)} velocities × {reps} takes '
                     f'({total} hits still missing) …')
            for r in todo:
                folder = self.render_dir(r)
                if r['key'] in fresh and os.path.isdir(folder):
                    for f in os.listdir(folder):
                        os.remove(os.path.join(folder, f))
                if not r.get('ring'):                   # not measured yet (kit layout read from the plugin)
                    if not self.measure_row(r):
                        self.log(f"  {r['name']}: no sound from the plugin – skipped"); done += need[r['key']]
                        continue
                retried += self.host.render_note(r['note'], vels, reps, r['ring'], folder, self.progress,
                                                 lambda: self.cancel_flag, done, total)
                open(os.path.join(folder, '_note.txt'), 'w').write(str(int(r['note'])))
                done += need[r['key']]
                el = time.time() - t0
                self.log(f"  {r['name']}: done ({el / 60:.1f} min so far, about {el / done * (total - done) / 60:.0f} min left)")
            self.log(f'Recording finished in {(time.time() - t0) / 60:.1f} min ({retried} hits re-recorded '
                     f'because the plugin was still loading them).')
            return True

        def rec_done(ok):
            for r in todo:                               # ring times / levels measured while recording
                self.update_row(r['key'])
            self.save_map()
            if ok and then:
                self.status.set('✔ Recording finished – building the kit …')
                self.after(200, then)
            elif ok:
                self.status.set('✔ Recording finished – press Build kit.')
                self.notify('Recording finished', '✔ All sounds are recorded.\n\nNext: press Build kit.')
        self.run_bg(job, rec_done, 'Recording …')

    def check_pads(self, rows):
        """Pads/hi-hat slots that got sounds from different drums (usually a mistake) -> text, or ''."""
        by = {}
        for r in rows:
            for p in r['pads']:
                if p != INST_ONLY:
                    by.setdefault(p, []).append(r)
        bad = [f"{p}: " + ' + '.join(x['name'] for x in rs) for p, rs in sorted(by.items())
               if len({x['key'].split('_')[0] for x in rs}) > 1]
        return '\n'.join(bad)

    def build_preflight(self):
        """The questions before a build (nothing to build, mixed pads, writing to the card). True = go ahead."""
        self.kit_renamed()
        rows = self.used_rows()
        if not rows:
            ticked = sum(1 for r in self.rows.values() if r['use'])
            messagebox.showinfo('SmartKit', 'Nothing to build: ' + (
                'no sounds are listed for this kit. Add a sample folder on step 1 or press Find sounds on step 2.'
                if not self.rows else
                'no sounds are switched on on step 2.' if not ticked else
                f'{ticked} sounds are switched on, but none has a Strike pad. Give them pads on step 2 '
                '(Suggest pads), or tick "Instruments only".'))
            self.nb.select(1 if self.rows else 0); return False
        out = self.v_out.get().strip() or os.path.join(self.project_dir(), 'output')
        if levelcal.card_root(out) != os.path.normpath(out):     # E:\Kits picked instead of the card itself
            self.v_out.set(levelcal.card_root(out)); out = self.v_out.get()
            self.log(f'Output folder set to {out} (the folder that holds Kits / Instruments / Samples).')
        kit = safe_name(self.v_kit.get())[:26]
        mixed = '' if self.inst_only() else self.check_pads(rows)
        if mixed and not messagebox.askyesno('SmartKit', 'These pads have sounds from different drums on them, which '
                                             'would be mixed into one instrument:\n\n' + mixed +
                                             '\n\nBuild anyway? (No = go back and fix the pads on step 2)'):
            self.nb.select(1); return False
        if len(out.rstrip('\\/')) <= 2:
            fold = {FOLDER_MODES[0]: f'"{kit} KICKS", "{kit} SNARES" … folders in Instruments',
                    FOLDER_MODES[1]: f'a "{kit}" folder in Instruments',
                    FOLDER_MODES[2]: 'the "all KICKS", "all SNARES" … folders in Instruments (instruments with the '
                                     'same name there are replaced)',
                    FOLDER_NESTED: f'a "{kit}" folder in Instruments with CRASH, SNARE, HIHAT … inside'}.get(self.v_folders.get(), '')
            if not messagebox.askyesno('SmartKit', f'Write the kit straight to {out}?\n\nFiles added: Kits\\{kit}.skt, '
                                                   f'{fold}, and a "{kit}" folder in Samples.'):
                return False
        return True

    def do_build(self, confirmed=False, plan_only=False):
        if plan_only:
            if self.busy:
                messagebox.showinfo('SmartKit', 'Still busy – wait or press Stop.'); return
            if not self.used_rows():
                self.plan_info.set('Find the sounds and give them pads first (step 2).'); return
        elif not confirmed and not self.build_preflight():
            return
        rows = self.used_rows()
        out = self.v_out.get().strip() or os.path.join(self.project_dir(), 'output')
        kit = safe_name(self.v_kit.get())[:26]
        self.save_settings(); self.save_map()
        self.log(f"\n===== {'Memory plan' if plan_only else 'Build'} {time.strftime('%Y-%m-%d %H:%M')} – "
                 f"SmartKit {VERSION} =====")
        opts = types.SimpleNamespace(out=out, kit=kit, budget=float(self.v_budget.get() or 196),
                                     template=self.v_template.get().strip() or None, curve=float(self.v_curve.get() or 1),
                                     vel_level=0, hat_closed_from=int(self.v_hat.get() or 127),
                                     hat_fade=int(self.v_hat_fade.get() or 0) if hasattr(self, 'v_hat_fade') else 6,
                                     gain=self.v_gain.get(), include_all=False, auto_pads=False, pads_b={},
                                     extras=[], extra_mb=float(self.v_extra_mb.get() or 0),
                                     levels={LEVEL_MODES[1]: 'instrument', LEVEL_MODES[2]: 'mix'}.get(self.v_levels.get(), 'kit'),
                                     fill_empty=self.v_fill_empty.get().startswith('play'),
                                     folders={FOLDER_MODES[0]: 'type', FOLDER_MODES[1]: 'kit',
                                              FOLDER_MODES[2]: 'shared', FOLDER_NESTED: 'nested',
                                              'Shared type folders: all KICKS, all SNARES … (like your SD card)': 'shared'}.get(self.v_folders.get(), 'nested'),
                                     comp_db=0 if self.v_comp.get() not in COMP_MODES[1:] else float(self.v_comp_db.get() or 0),
                                     comp_restore=self.v_comp.get() == COMP_MODES[2],
                                     pad_notes=self.pad_notes(rows), dry_run=plan_only,
                                     out_sr=48000 if self.v_srate.get().startswith('48') else 44100,
                                     stereo_pos=STEREO_POS_KEYS.get(self.v_stpos.get(), 'centre_pan'),
                                     memory_mode='semi' if self.semi_auto() else 'auto',
                                     manual=self.manual_settings(), hat_positions=self.hat_positions())
        opts.layer_by_role, opts.pad_settings, opts.kit_fx = self.strike_options()
        weights = {r: self.type_weight(r) for r in ROLES}
        stereo = {r: self.v_ster[r].get() for r in ROLES}

        def job():
            self.log('Reading the recordings …')
            hits_of = {}
            for r in rows:
                if r.get('src'):
                    hs = SRC.load_hits(r['src'], self.log)
                    hits_of[r['key']] = (hs, SRC.source_bytes(r['src']))
                    self.log(f"  {r['name']:34s} {len(hs):3d} hits  (samples)")
                    continue
                folder = self.render_dir(r)
                if not os.path.isdir(folder):
                    self.log(f"  {r['name']}: not recorded yet – skipped"); continue
                hs = load_articulation(folder)
                hits_of[r['key']] = (hs, sum(os.path.getsize(os.path.join(folder, f)) for f in os.listdir(folder)))
                self.log(f"  {r['name']:34s} {len(hs):3d} hits")

            def make(name, role, keys):
                hits, src = [], 0
                for k in keys:
                    if k in hits_of:
                        hits += hits_of[k][0]; src += hits_of[k][1]
                n0 = len(hits); hits = dedupe(hits)
                if not hits: return None
                a = Artic(name, '', hits, force_mono=True)
                a.role = role; a.weight = weights.get(role, 0.4)
                wide = np.median([h.side for h in hits]) > 0.15
                mode = stereo.get(role, 'mono')
                a.channels = 2 if (hits[0].a.shape[1] == 2 and (mode == 'stereo' or (mode == 'stereo if wide' and wide))) else 1
                a.stereo_fill = hits[0].a.shape[1] == 2 and mode != 'mono'   # stereo if memory is left over
                a.n_raw, a.src_bytes = n0, src
                return a

            artics, pads, cache = [], {}, {}
            # hi-hats: one articulation per hat slot
            for r in rows:
                for p in r['pads']:
                    if not p.startswith('H1'): continue
                    surf, what = p[:3], p[4:]
                    if surf == 'H1F':
                        name, role = ('Hats Foot Splash' if what == 'splash' else 'Hats Pedal'), 'pedal'
                    else:
                        name, role = f"Hats {'Bow' if surf == 'H1B' else 'Edge'} {what.title()}", 'hihat'
                    a = make(name, role, [r['key']])
                    if a:
                        a.base = r.get('base') if 'name' in r.get('auto', []) else None
                        a.code = r.get('sfx') if a.base else None      # HHBO1, HHPSP … for the sample file names
                        artics.append(a)
            if self.inst_only():
                # every ticked sound is its own instrument (hi-hat slots still make the bow/edge/pedal hats)
                for r in rows:
                    if any(p.startswith('H1') for p in r['pads']):
                        continue
                    a = make(r['name'], r['role'], [r['key']])
                    if a:
                        a.solo = True; artics.append(a)
                opts.no_pads = True
                return SK.build_kit(artics, {}, opts, log=self.log) if artics else None
            # other pads: layer A and layer B; sounds sharing one layer of a pad are combined into one instrument
            by_pad = {'A': {}, 'B': {}}
            for r in rows:
                for lay, fld in (('A', 'pads'), ('B', 'pads_b')):
                    for p in r.get(fld, []):
                        if not p.startswith('H1') and p != INST_ONLY:
                            by_pad[lay].setdefault(p, []).append(r)
            def joined(g):
                if len(g) == 1:
                    return g[0]['name']
                if all('name' in x.get('auto', []) for x in g) and len({x.get('base') for x in g}) == 1 and g[0].get('base'):
                    sf = [sd3names.strike_code(x.get('sfx') or 'PRCHT', x.get('code', '')) for x in g]
                    t = os.path.commonprefix(sf)[:3]         # SNRHD + SNRMU -> SNRHDMU (type once, then each articulation)
                    return sd3names.fit(g[0]['base'], (t + ''.join(c[len(t):][:2] for c in sf))[:7])
                return ' - '.join(x['name'] for x in g)
            for lay in ('A', 'B'):
                for p, g in sorted(by_pad[lay].items()):
                    keys = tuple(sorted(r['key'] for r in g))
                    if keys not in cache:
                        name = joined(g)
                        cache[keys] = make(name, g[0]['role'], keys)
                        if cache[keys]: artics.append(cache[keys])
                    if cache[keys]:
                        (pads if lay == 'A' else opts.pads_b)[p] = cache[keys]
            for r in rows:                              # 'instrument only': built, not put in the kit
                if INST_ONLY in r['pads']:
                    a = make(r['name'], r['role'], [r['key']])
                    if a: opts.extras.append(a)
            if not artics and not opts.extras:
                self.log('Nothing to build: the plugin sounds are not recorded yet (press Record sounds) and no '
                         'sample sound could be read.'); return None
            return SK.build_kit(artics, pads, opts, log=self.log)

        def done(summary):
            if plan_only:
                if summary:
                    self.show_plan(summary)
                    self.status.set(f"Memory plan: {summary['used_mib']} MB of {summary['budget_mib']:g} MB")
                else:
                    self.plan_info.set('Nothing to plan yet: record the plugin sounds first (step 5).')
                    self.status.set('Memory plan: nothing recorded yet.')
                return
            if summary:
                self.log(f"\nDone: {summary['used_mib']} MB of {summary['budget_mib']} MB. Files are in {out}")
                if summary.get('extras'):
                    self.log(f"Also saved {len(summary['extras'])} instrument(s) that are not in the kit: "
                             + ', '.join(summary['extras']))
                self.status.set(f"✔ Done – kit built ({summary['used_mib']} MB)")
                self.set_memory(float(summary['used_mib']), float(summary['budget_mib']))
                rec = self.folder_mb(os.path.join(self.proj_dir, 'renders'))
                tip = (f"\n\nAfter testing it on the module you can free {rec:,.0f} MB of recordings: "
                       "File → Clean up this kit's project files." if rec >= 1 else '')
                self.notify('Kit finished', f"✔ The kit is built ({summary['used_mib']} MB of "
                                            f"{summary['budget_mib']} MB).\n\nFiles are in {out}" + tip)
            else:
                self.status.set('Build stopped – see the log.')
        self.run_bg(job, done, 'Working out the memory plan …' if plan_only else 'Building the kit …')


def ensure_scipy():
    """Install scipy (resampling to 48 kHz) once in the background when it is missing."""
    try:
        import scipy.signal  # noqa: F401
        return
    except ImportError:
        pass
    import subprocess
    py = sys.executable
    if py.lower().endswith('pythonw.exe'):
        py = py[:-len('pythonw.exe')] + 'python.exe'
    try:
        subprocess.call([py, '-m', 'pip', 'install', '--user', 'scipy'],
                        creationflags=0x08000000 if sys.platform == 'win32' else 0)
    except Exception:
        pass


if __name__ == '__main__':
    os.makedirs(PROJECTS, exist_ok=True)
    # pythonw has no console: keep errors and hard crashes (e.g. inside a plugin) in a file
    try:
        import faulthandler
        _ef = os.path.join(HERE, 'smartkit_errors.txt')
        if os.path.exists(_ef) and os.path.getsize(_ef) > 2_000_000:      # keep the crash log small
            _tail = open(_ef, 'rb').read()[-200_000:]
            open(_ef, 'wb').write(_tail)
        _crash = open(_ef, 'a', buffering=1, encoding='utf-8')
        _crash.write(f"\n===== SmartKit {VERSION} started {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        sys.stderr = _crash
        if sys.stdout is None: sys.stdout = _crash
        if not os.environ.get('SMARTKIT_NO_CRASHLOG'):   # some plugins' copy protection trips Windows
            faulthandler.enable(_crash)                  # exceptions on purpose; this switch leaves them alone
    except Exception:
        pass
    app = App()
    app.after(200, app.start_dialog)
    threading.Thread(target=ensure_scipy, daemon=True).start()   # 48 kHz samples need scipy
    app.mainloop()
