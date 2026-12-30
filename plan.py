"""Choose velocity layers, round robins and tail lengths for every articulation so the
whole kit fits the Strike's 200 MiB sample pool with the best sound per byte."""
import math, re
import numpy as np
from strikefmt import sample_ram_bytes

# Quality ladder: (velocity layers, round robins, tail cut-off in dB below the articulation's loudest peak)
# Rungs of the memory planner: (velocity layers, round robins, tail cut dB). Fewer layers than before (0.18):
# factory kits use 3–7 velocity groups with 2–4 round robins and long tails; every layer gets round robins and
# the tails get longer before more layers are added.
LADDER = [(3, 1, -54), (4, 2, -60), (5, 2, -60), (6, 2, -66), (6, 3, -66), (7, 3, -72),
          (8, 3, -72), (10, 3, -78), (12, 4, -78), (14, 4, -84)]
SCORE = [0, 3, 5, 6.5, 7.8, 8.8, 9.6, 10.3, 10.9, 11.3]

# Per type (0.20), after the factory PowerStation kit and the user's ear: the snare gets the most layers and
# round robins, the kick fewer, toms fewer round robins than PowerStation, hi-hats 4–5 layers per opening,
# cymbals few layers but long tails (the last rungs only make the tails longer, bought when memory is left).
ROLE_LADDER = {
    'snare': [(3, 2, -60), (4, 2, -66), (6, 3, -66), (8, 3, -72), (10, 4, -72), (12, 4, -78), (14, 5, -78),
              (16, 5, -84)],
    'kick':  [(3, 2, -60), (4, 2, -66), (5, 3, -66), (6, 3, -72), (7, 3, -78), (8, 4, -78), (8, 4, -84)],
    'tom':   [(3, 2, -60), (4, 2, -66), (5, 2, -72), (6, 3, -72), (8, 3, -78), (10, 3, -84)],
    'crash': [(3, 2, -60), (4, 2, -66), (4, 3, -72), (5, 3, -78), (6, 3, -84), (6, 3, -90), (6, 3, -96)],
    'ride':  [(3, 2, -60), (4, 2, -66), (5, 3, -72), (6, 3, -78), (6, 3, -84), (7, 3, -90), (7, 3, -96)],
    'hihat': [(4, 1, -54), (4, 2, -60), (4, 2, -66), (5, 2, -66), (5, 3, -72), (5, 3, -78)],  # 4–5 layers
    'rim':   [(2, 2, -60), (3, 2, -66), (4, 3, -72), (6, 3, -72), (7, 4, -78)],
    'pedal': [(2, 2, -60), (3, 2, -66), (4, 3, -72), (6, 3, -72), (8, 3, -78)],
}


def rung_score(rung):
    """Sound quality of a (layers, round robins, tail) rung, for the planner's quality-per-MB choice."""
    nl, nr, tail = rung
    return 4.0 * math.log2(max(nl, 1)) + 2.5 * math.log2(max(nr, 1)) + (abs(tail) - 48) / 10.0
OUT_SR = 44100      # sample rate written to the card (setting: 44.1 kHz = the plugin's own, or 48 kHz like the
                    # factory samples; build_kit sets it). Other rates are resampled.

# Semi-auto memory: per type the user's own (velocity layers, round robins, tail dB)
MANUAL_DEFAULT = {'kick': (6, 3, -72), 'snare': (10, 4, -78), 'rim': (4, 3, -72), 'tom': (6, 3, -78),
                  'hihat': (5, 3, -72), 'pedal': (4, 3, -72), 'crash': (5, 3, -84), 'ride': (6, 3, -84),
                  'other': (4, 2, -66)}


def manual_ladder(nl, nr, tail):
    """Semi-auto: rungs that climb to exactly the user's (layers, round robins, tail). The planner reaches the
    top when the kit fits; when memory is short the types with the lowest priority stay a rung or two lower."""
    nl, nr, tail = max(1, int(nl)), max(1, int(nr)), -abs(float(tail))
    out = []
    for f in (0.3, 0.45, 0.6, 0.75, 0.9, 1.0):
        r = (max(min(2, nl), round(nl * f)), max(1, round(nr * min(1.0, f + 0.2))),
             round(-54 + (tail + 54) * f) if tail < -54 else tail)
        if not out or rung_score(r) > rung_score(out[-1]):
            out.append(r)
    if out[-1] != (nl, nr, tail):
        out.append((nl, nr, tail))
    return out

# How much each kind of drum matters when memory is short (higher = gets upgraded first)
WEIGHT = {'snare': 1.0, 'hihat': 1.0, 'kick': 0.9, 'ride': 0.8, 'tom': 0.6, 'crash': 0.55,
          'rim': 0.45, 'pedal': 0.5, 'other': 0.4}

FADE_MAX_S = 0.25
MIN_STEP_DB = 1.5   # smallest loudness step worth a separate velocity layer
TOP_SHARE = 0.35    # compressed sounds: share of the velocity layers kept for the hard hits
RR_DB = 1.5         # round robins of sounds without velocities (sample sets): at most this much louder / softer


def out_frames(n, sr):
    """Frames of a sample once written at OUT_SR."""
    return int(round(n * OUT_SR / sr)) if sr and sr != OUT_SR else n


def to_out_sr(a, sr):
    """Resample to OUT_SR (polyphase, scipy) – returns (audio, sr). Without scipy the sample stays as it is."""
    if not sr or sr == OUT_SR:
        return a, sr
    try:
        from scipy.signal import resample_poly
    except ImportError:
        try:                                    # installed while SmartKit was running (user site-packages)
            import importlib, site
            importlib.invalidate_caches(); site.addsitedir(site.getusersitepackages())
            from scipy.signal import resample_poly
        except Exception:
            return a, sr
    from math import gcd
    g = gcd(int(OUT_SR), int(sr))
    y = resample_poly(a, OUT_SR // g, int(sr) // g, axis=0)
    return y.astype(np.float32), OUT_SR


def sample_ids(hits, corr_min=0.9995):
    """Give every hit a .sid: hits whose waveform is the same (only the level differs – the plugin played the
    same sample louder or softer) share an id. Returns the number of distinct samples."""
    reps = []
    for h in hits:
        k = getattr(h, 'key', None)
        sid = None
        if k is not None:
            for j, r in enumerate(reps):
                if len(r) == len(k) and float(np.dot(r, k)) > corr_min:
                    sid = j; break
            if sid is None:
                reps.append(k); sid = len(reps) - 1
        else:
            sid = -1 - id(h) % 10**9
        h.sid = sid
    return len({h.sid for h in hits})


def hs_vel(h):
    return h.vel if h.vel is not None else 0


def find_compression(hits, flat_db=2.0, min_span=20):
    """Heavily compressed / limited renders: above some velocity the loudness stops rising (the plugin's
    mixer squashes the hard hits) although the sound still changes. Returns the 'knee' velocity from which
    the loudness stays within flat_db of the loudest, or None when the sound still gets louder to the top."""
    by_v = {}
    for h in hits:
        if h.vel is not None:
            by_v.setdefault(h.vel, []).append(getattr(h, 'loud0', h.loud))
    if len(by_v) < 6:
        return None
    vs = sorted(by_v)
    L = [float(np.median(by_v[v])) for v in vs]
    top = max(L)
    # first velocity that is within flat_db of the loudest, and (almost) everything above it stays there
    knee = next(v for v, l in zip(vs, L) if l >= top - flat_db)
    above = [l for v, l in zip(vs, L) if v >= knee]
    if vs[-1] - knee < min_span or len(above) < 3 or sum(l >= top - flat_db - 1.5 for l in above) < 0.9 * len(above):
        return None
    return knee


def expand_compressed(a, extra_db=8.0, restore=True):
    """Give a compressed articulation its dynamics back: the hard hits (from the knee velocity up) get an
    'effective loudness' rising by extra_db, so the memory planner spends more velocity layers there and the
    velocity ranges follow the plugin's own velocities. With restore, everything below the loudest hit is
    turned down so the played loudness rises again towards the hardest hits."""
    for h in a.hits:
        if not hasattr(h, 'loud0'):
            h.loud0 = h.loud
        h.loud, h.comp_gain_db = h.loud0, 0.0
    a.knee = None
    knee = find_compression(a.hits) if extra_db > 0 else None
    if knee is not None:
        vmax = max(h.vel for h in a.hits if h.vel is not None)
        for h in a.hits:
            add = extra_db * (h.vel - knee) / (vmax - knee) if h.vel is not None and h.vel >= knee else 0.0
            h.loud = h.loud0 + add
            h.comp_gain_db = (add - extra_db) if restore else 0.0
        a.knee = knee
    a.hits = sorted(a.hits, key=lambda h: h.loud)
    a._cache.clear(); a._cost.clear()
    return knee


def classify(name):
    """Role from an SDSE-style or plain articulation name."""
    n = name.lower()
    code = name.split()[-1] if name.split() else name
    c = code.lower()
    if re.fullmatch(r'k\d?', c) or 'kick' in n:
        return 'kick'
    if c in ('hch', 'hsp') or any(k in n for k in ('pedal', 'chick', 'foot')):
        return 'pedal'
    if c in ('snss', 'sns', 'snr', 'snrs', 'snro') or 'sidestick' in n or 'rim' in n or 'cross' in n:
        return 'rim'
    if c.startswith('sn') or 'snare' in n:
        return 'snare'
    if re.fullmatch(r't\d+r', c):
        return 'rim'
    if re.fullmatch(r't\d+', c) or 'tom' in n:
        return 'tom'
    if c in ('hch', 'hsp') or 'pedal' in n or 'chick' in n:
        return 'pedal'
    if c.startswith('h') and re.fullmatch(r'h[be][co]\d?|hbo\d|heo\d|hbt|het|hbel\w*', c) or 'hat' in n:
        return 'hihat'
    if c.startswith('ri') or 'ride' in n:
        return 'ride'
    if re.match(r'(cr|ch|sp)\d', c) or any(k in n for k in ('crash', 'china', 'splash')):
        return 'crash'
    return 'other'


class Artic:
    def __init__(self, name, piece, hits, stereo_ok=True, force_mono=None):
        self.name, self.piece, self.hits = name, piece, sorted(hits, key=lambda h: h.loud)
        self.role = classify(name)
        self.weight = WEIGHT.get(self.role, 0.4)
        self.sr = hits[0].sr
        self.max_peak = max(h.peak for h in hits)
        src_ch = hits[0].a.shape[1]
        wide = np.median([h.side for h in hits]) > 0.15
        if force_mono is not None:
            self.channels = 1 if force_mono else min(2, src_ch)
        else:
            self.channels = 2 if (src_ch == 2 and wide and stereo_ok and self.role in ('crash', 'ride', 'hihat')) else 1
        self.level = 0
        self._cache = {}
        self.distinct = sample_ids(self.hits)       # plugins often play one sample over several velocities
        self._env, self._trim, self._cost = {}, {}, {}

    @property
    def ladder(self):
        """The memory planner's rungs for this type of sound (semi-auto: the user's own per type), plus the
        'fill' rungs once every sound has reached its type's best setting and memory is left (fit_budget)."""
        base = getattr(self, 'ladder_override', None) or ROLE_LADDER.get(self.role, LADDER)
        return base + getattr(self, 'fill_rungs', [])

    # -------- layer / round-robin selection
    def select(self, n_layers, n_rr):
        key = (n_layers, n_rr)
        if key in self._cache:
            return self._cache[key]
        hs = self.hits                      # sorted soft -> loud
        L = np.array([h.loud for h in hs])
        n_layers = max(1, min(n_layers, len(hs)))
        knee = getattr(self, 'knee', None)
        if all(h.vel is not None for h in hs) and knee is None and not getattr(self, 'by_loudness', False):
            heads = self._heads_by_velocity(hs, L, n_layers)   # plugin recordings: follow its velocities
        elif knee is not None and n_layers >= 3:
            heads = self._heads_compressed(hs, L, n_layers, knee)
        else:
            heads = self._heads(L, n_layers, range(len(hs)))
        heads.sort()
        # 2) round robins: the hits of the nearest velocities (a slightly different stroke, like a drummer
        #    never hits twice the same), played as the plugin played them – no level matching, so the
        #    round robins keep the plugin's own small differences. A repeat of the same velocity only when
        #    no other velocity is left. Sounds without known velocities: nearest loudness within RR_DB.
        used, layers = set(heads), []
        for hd in heads:
            group = [hd]
            vh = hs[hd].vel

            if vh is not None and all(h.vel is not None for h in hs):
                hvs = [hs[x].vel for x in heads]           # only hits whose nearest layer is this one
                near = sorted(((hs[i].vel == vh, abs(hs[i].vel - vh), hs[i].vel < vh), i)
                              for i in range(len(hs)) if i not in used
                              and abs(hs[i].vel - vh) <= min(abs(hs[i].vel - w) for w in hvs))
            else:
                near = sorted((abs(L[i] - L[hd]), i) for i in range(len(hs))
                              if i not in used and abs(L[i] - L[hd]) <= RR_DB)
            sids = {hs[hd].sid}
            first = [i for _, i in near if hs[i].sid not in sids]    # other samples first (a real round robin)
            pick = []
            for i in first:
                if hs[i].sid not in sids and len(pick) < n_rr - 1:
                    pick.append(i); sids.add(hs[i].sid)
            # (the same sample at another level is not a round robin: then the layer simply has fewer)
            for i in pick:
                group.append(i); used.add(i)
            layers.append([hs[i] for i in group])
        if self.follows_velocity(layers):
            layers.sort(key=lambda g: hs_vel(g[0]))                      # zones follow the plugin's velocities
        else:
            layers.sort(key=lambda g: np.mean([h.loud for h in g]))
        self._cache[key] = layers
        return layers

    def follows_velocity(self, layers=None):
        """Velocity zones follow the plugin's own velocities (all hits recorded at known velocities)."""
        hs = self.hits
        return all(h.vel is not None for h in hs) and not getattr(self, 'by_loudness', False)

    @staticmethod
    def _heads_by_velocity(hs, L, n_layers):
        """Layer heads for plugin recordings: spread evenly along the plugin's velocity→loudness curve
        (velocity and loudness both count), so layers sit where the loudness climbs fast (soft hits) AND
        across the hard hits where only the tone changes (squashed plugin mixes). The loudest hit of each
        chosen velocity is the head; the zones later follow the plugin's velocities, so every velocity plays
        about as loud as in the plugin."""
        vels = sorted({h.vel for h in hs})
        if n_layers >= len(vels):
            targets_v = vels
        else:
            lv = {v: max(L[i] for i in range(len(hs)) if hs[i].vel == v) for v in vels}
            lo_l, hi_l = min(lv.values()), max(lv.values())
            span_l = max(hi_l - lo_l, 1e-6)
            x = np.array([(v - vels[0]) / max(vels[-1] - vels[0], 1) for v in vels])
            y = np.array([(lv[v] - lo_l) / span_l for v in vels])
            s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
            targets = np.linspace(0, s[-1], n_layers) if n_layers > 1 else [s[-1]]
            targets_v, taken = [], set()
            for t in targets:
                order = sorted(range(len(vels)), key=lambda k: abs(s[k] - t))
                k = next((k for k in order if vels[k] not in taken), None)
                if k is None:
                    break
                taken.add(vels[k]); targets_v.append(vels[k])
        heads = [max((i for i in range(len(hs)) if hs[i].vel == v), key=lambda i: L[i]) for v in targets_v]
        return sorted(heads)

    def _heads_compressed(self, hs, L, n_layers, knee):
        """Soft part: split by loudness as usual. Hard part (loudness flat): heads spread evenly over the
        plugin's velocities, so the changes in tone between hard hits are kept."""
        hi = [i for i in range(len(hs)) if hs[i].vel is not None and hs[i].vel >= knee]
        lo = [i for i in range(len(hs)) if i not in set(hi)]
        vels = sorted({hs[i].vel for i in hi})
        n_top = min(len(vels), max(1 if n_layers < 5 else 2, round(n_layers * TOP_SHARE)))
        if not lo:
            n_top = min(len(vels), n_layers)
        top = []
        for t in (np.linspace(vels[0], vels[-1], n_top) if n_top > 1 else [vels[-1]]):
            v = min(vels, key=lambda x: abs(x - t))
            cand = [i for i in hi if hs[i].vel == v and i not in top]
            if cand:
                top.append(max(cand, key=lambda i: L[i]))
        bottom = self._heads(L, n_layers - len(top), lo) if lo and n_layers > len(top) else []
        return sorted(set(top + bottom))

    @staticmethod
    def _heads(L, n_layers, idx):
        """Layer heads among the hits idx (sorted soft -> loud): the softest and loudest, then keep splitting
        the biggest loudness gap (steps as even as the source allows, even when the renders have holes)."""
        idx = list(idx)
        if not idx or n_layers <= 0:
            return []
        if n_layers == 1 or len(idx) == 1:
            return [idx[-1]]
        heads = [0, len(idx) - 1]
        while len(heads) < n_layers:
            heads.sort()
            gaps = [(L[idx[b]] - L[idx[a]], a, b) for a, b in zip(heads[:-1], heads[1:]) if b - a > 1]
            if not gaps:
                break
            g, a, b = max(gaps)
            if g < MIN_STEP_DB:          # finer steps than this are not heard: use RR instead
                break
            mid = (L[idx[a]] + L[idx[b]]) / 2
            heads.append(min(range(a + 1, b), key=lambda i: abs(L[idx[i]] - mid)))
        return [idx[i] for i in heads]

    # -------- trimming
    def trim_frames(self, h, tail_db):
        """Frames to keep: until the hit's envelope falls below tail_db relative to the
        articulation's loudest peak (so soft hits get shorter samples), plus fade."""
        from analyse import envelope
        key = (id(h), tail_db)
        if key in self._trim:
            return self._trim[key]
        env = self._env.get(id(h))
        if env is None:
            env = self._env[id(h)] = envelope(h.a, h.sr, 10)
        thr = self.max_peak * 10 ** (tail_db / 20)
        above = np.where(env > thr)[0]
        end = int(above[-1]) + 1 if len(above) else int(0.05 * h.sr)
        r = self._trim[key] = max(int(0.03 * h.sr), min(end, len(h.a)))
        return r

    def cost(self, level):
        return self.cost_as(level, self.channels)

    def cost_as(self, level, channels):
        key = (self.ladder[level], channels)               # by rung, so fill rungs added later stay correct
        if key not in self._cost:
            self._cost[key] = self._cost_calc(level, channels)
        return self._cost[key]

    def _cost_calc(self, level, channels=None):
        n_layers, n_rr, tail_db = self.ladder[level]
        channels = self.channels if channels is None else channels
        total = 0
        for g in self.select(n_layers, n_rr):
            for h in g:
                total += sample_ram_bytes(out_frames(self.trim_frames(h, tail_db), h.sr), channels)
        return total

    def render(self, level):
        """Final audio for each zone: list of layers -> list of (array, sr)."""
        n_layers, n_rr, tail_db = self.ladder[level]
        out = []
        for grp_hits in self.select(n_layers, n_rr):
            grp = []
            for h in grp_hits:
                n = self.trim_frames(h, tail_db)
                a = h.a[:n].copy()
                g = getattr(h, 'comp_gain_db', 0.0)
                if g:
                    a *= 10 ** (g / 20)          # compressed sound: loudness steps restored
                if self.channels == 1 and a.shape[1] == 2:
                    a = a.mean(1, keepdims=True)
                elif self.channels == 2 and a.shape[1] == 1:
                    a = np.repeat(a, 2, 1)
                f = min(int(FADE_MAX_S * h.sr), len(a) // 3)
                if f > 8:
                    a[-f:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, f)))[:, None]
                grp.append((a, h))
            out.append(grp)
        return out


def velocity_ranges(layers, curve=1.0, by_vel=False):
    """Map MIDI velocity 1..127 to layers so that the loudness heard rises evenly
    (in dB) with velocity. layers: list of groups sorted soft -> loud."""
    louds = [float(np.mean([h.loud for h in g])) for g in layers]
    if len(louds) == 1:
        return [(1, 127)]
    if by_vel and all(h.vel is not None for g in layers for h in g):
        # follow the plugin's own velocities: switch half-way between the layers' recorded velocities
        vs = [float(np.mean([h.vel for h in g])) for g in layers]
        ranges, start, n = [], 1, len(vs)
        for k in range(n - 1):
            e = int((vs[k] + vs[k + 1]) / 2)
            e = max(start, min(e, 127 - (n - 1 - k)))
            ranges.append((start, e)); start = e + 1
        ranges.append((start, 127))
        return ranges
    lo, hi = louds[0], louds[-1]
    n = len(louds)
    ends = []
    for k, (a, b) in enumerate(zip(louds[:-1], louds[1:])):
        mid = (a + b) / 2  # switch where loudness is half-way between layers
        x = (mid - lo) / (hi - lo) if hi > lo else (k + 1) / n
        ends.append(int(126 * (max(0.0, x) ** (1 / curve))))   # last velocity of layer k
    ranges, start = [], 1
    for k, e in enumerate(ends):
        e = max(start, min(e, 127 - (n - 1 - k)))   # >= 1 velocity each, leave room for the rest
        ranges.append((start, e)); start = e + 1
    ranges.append((start, 127))
    return ranges


# the most velocity layers a type may get from left-over memory (hi-hats stay at 5 per pedal position)
FILL_MAX_LAYERS = {'hihat': 5, 'kick': 10, 'tom': 12, 'snare': 24, 'rim': 8, 'pedal': 8, 'crash': 8, 'ride': 10}


def fill_rungs(a, layers=False):
    """Rungs past a type's best setting, used only when memory is left over: the tails first (down to -96 dB,
    i.e. the whole recorded decay); with layers=True also more velocity layers (round robins stay as the type has
    them – toms keep few), up to FILL_MAX_LAYERS and the different samples the plugin really has."""
    base = getattr(a, 'ladder_override', None) or ROLE_LADDER.get(a.role, LADDER)
    nl, nr, tail = base[-1]
    out = []
    t = tail
    while t > -96:
        t = max(-96, t - 6)
        out.append((nl, nr, t))
    if layers:
        most = min(FILL_MAX_LAYERS.get(a.role, 8), max(nl, getattr(a, 'distinct', len(a.hits)) // max(nr, 1)))
        while nl < most:
            nl = min(most, nl + 2)
            out.append((nl, nr, t))
    return out


STEREO_ORDER = {'crash': 0, 'ride': 1, 'hihat': 2, 'tom': 3, 'snare': 4, 'kick': 5}


def fit_budget(artics, budget_bytes, start_level=0, fill=False):
    """Greedy: start everything at the lowest rung, then keep buying the upgrade with the
    best (weighted quality gain / extra bytes) until the budget is used.
    fill=True: when every sound has reached its type's best setting and memory is still left, keep going in this
    order – longer tails, stereo for sounds recorded in stereo that were made mono only to save memory
    (a.stereo_fill), then more velocity layers (fill_rungs)."""
    for a in artics:
        a.level = start_level
        a.fill_rungs = []
        if getattr(a, 'filled_stereo', False):           # a stereo upgrade of an earlier plan: start mono again
            a.channels, a.filled_stereo = 1, False
    used = sum(a.cost(a.level) for a in artics)
    if used > budget_bytes:
        return used, False
    used = _climb(artics, budget_bytes, used)
    if fill:
        can = [a for a in artics if a.weight > 0 and not getattr(a, 'ladder_override', None)]
        for a in can:
            a.fill_rungs = fill_rungs(a)                  # 1) whole decays
        used = _climb(artics, budget_bytes, used)
        for a in sorted((a for a in artics if getattr(a, 'stereo_fill', False) and a.channels == 1),
                        key=lambda a: (STEREO_ORDER.get(a.role, 9), -a.weight)):
            extra = a.cost_as(a.level, 2) - a.cost(a.level)   # 2) stereo where it was recorded in stereo
            if used + extra <= budget_bytes:
                a.channels = 2; used += extra
                a.filled_stereo = True
        for a in can:
            a.fill_rungs = fill_rungs(a, layers=True)     # 3) more velocity layers
        used = _climb(artics, budget_bytes, used)
    return used, True


def _climb(artics, budget_bytes, used):
    while True:
        best = None
        for a in artics:
            if a.level + 1 >= len(a.ladder) or a.weight <= 0:
                continue                                  # top rung reached / priority 0 = keep smallest
            nl, nr, _ = a.ladder[a.level + 1]
            if sum(len(g) for g in a.select(nl, nr)) > getattr(a, 'max_zones', 255):
                continue                                  # instrument would exceed 255 zones
            d_cost = a.cost(a.level + 1) - a.cost(a.level)
            d_q = a.weight * (rung_score(a.ladder[a.level + 1]) - rung_score(a.ladder[a.level]))
            if d_cost <= 0:
                ratio = math.inf
            else:
                ratio = d_q / d_cost
            if used + max(d_cost, 0) <= budget_bytes and (best is None or ratio > best[0]):
                best = (ratio, a, d_cost)
        if best is None:
            break
        _, a, d = best
        a.level += 1; used += d
    return used
