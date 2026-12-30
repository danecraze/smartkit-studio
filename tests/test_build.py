"""End-to-end: sample library -> sounds -> memory plan -> Strike files."""
import glob, os, types
import numpy as np
import pytest
import sources, smartkit as SK, strikefmt as SF
from plan import Artic, find_compression, expand_compressed


def opts(out, **kw):
    o = types.SimpleNamespace(out=out, kit='Test Kit', budget=20.0, template=None, curve=1.0, vel_level=0,
                              hat_closed_from=127, gain='unity', include_all=False, auto_pads=False, pads_b={},
                              extras=[], extra_mb=0, levels='instrument', fill_empty=True, folders='nested',
                              comp_db=8, comp_restore=True, pad_notes={})
    o.__dict__.update(kw)
    return o


def test_scan_converter_library(converter_library):
    snds = sources.scan_any(converter_library, log=lambda *a: None)
    codes = sorted(s['sfx'] for s in snds)
    assert codes == sorted(['KCKHD', 'SNRHD', 'SNRRI', 'TOMHD', 'TOMHD', 'TOMHD', 'HHBCL', 'HHECL', 'HHEO1',
                            'HHEO2', 'HHPCL', 'HHPSP', 'CRSED', 'RIDBW', 'RIDBL'])
    toms = sorted((s['note'], s['base']) for s in snds if s['sfx'] == 'TOMHD')
    assert [b for _, b in toms] == ['16 Maple Tom', '12 Maple Tom', '10 Maple Tom']   # smallest = highest note
    hits = sources.load_hits(next(s for s in snds if s['sfx'] == 'SNRHD')['src'])
    assert len(hits) == 5 and all(h.sr == 48000 for h in hits)          # 44.1 kHz converted to 48 kHz
    assert sorted(h.vel for h in hits) == [15, 40, 70, 100, 127]


def test_build_kit_from_samples(converter_library, tmp_path):
    snds = sources.scan_any(converter_library, log=lambda *a: None)
    pick = {'KCKHD': 'K1H', 'SNRHD': 'S1H', 'SNRRI': 'S1R', 'CRSED': 'C1E', 'RIDBW': 'R1B', 'RIDBL': 'R1D'}
    artics, pads = [], {}
    for s in snds:
        if s['sfx'] in pick or s['sfx'] == 'TOMHD':
            hits = sources.load_hits(s['src'])
            a = Artic(sources.sd3names.fit(s['base'], s['sfx']), '', hits)
            a.role, a.n_raw, a.src_bytes = s['role'], len(hits), sources.source_bytes(s['src'])
            artics.append(a)
            pads[pick.get(s['sfx']) or {50: 'T1H', 48: 'T2H', 47: 'T3H'}[s['note']]] = a
    out = str(tmp_path / 'card')
    summary = SK.build_kit(artics, pads, opts(out), log=lambda *a: None)
    assert summary and summary['used_mib'] <= 20.0
    kits = glob.glob(os.path.join(out, 'Kits', '*.skt'))
    assert len(kits) == 1
    kit = SF.read_skt(open(kits[0], 'rb').read())
    assert len(kit['pads']) == 24
    for path in kit['paths']:                                       # every instrument the kit uses exists …
        assert path.startswith(':')
        sin = os.path.join(out, 'Instruments', *path[1:].split('/'))
        assert os.path.exists(sin), path
        inst = SF.read_sin(open(sin, 'rb').read())
        assert 0 < len(inst['zones']) <= 255
        for sp in inst['paths']:                                    # … and every sample it plays
            assert os.path.exists(os.path.join(out, 'Samples', *sp[1:].split('/'))), sp
        assert len(os.path.basename(sin)[:-4]) <= 26
    assert any('/SNARE/SNRHD_' in p for p in kit['paths'])          # Instruments/<kit>/<TYPE>/<CODE_name>


def test_mix_levels_on_pads(converter_library, tmp_path):
    """'mix' mode: instruments at full level, the loudest one at pad Level 99, quieter ones lower."""
    import levelcal
    snds = sources.scan_any(converter_library, log=lambda *a: None)
    pick = {'KCKHD': 'K1H', 'SNRHD': 'S1H', 'CRSED': 'C1E'}
    artics, pads = [], {}
    for s in snds:
        if s['sfx'] in pick:
            hits = sources.load_hits(s['src'])
            if s['sfx'] == 'CRSED':
                for h in hits:                                  # make the crash 12 dB quieter than the rest
                    h.a = h.a * 0.25; h.peak *= 0.25
            a = Artic(sources.sd3names.fit(s['base'], s['sfx']), '', hits)
            a.role, a.n_raw, a.src_bytes = s['role'], len(hits), sources.source_bytes(s['src'])
            artics.append(a); pads[pick[s['sfx']]] = a
    curve = {99: 0.0, 90: -3.6, 80: -7.6, 70: -11.6, 60: -15.6, 50: -19.6, 40: -23.6, 30: -27.6, 20: -31.6}
    out = str(tmp_path / 'card')
    SK.build_kit(artics, pads, opts(out, levels='mix', level_curve=curve), log=lambda *a: None)
    kit = SF.read_skt(open(glob.glob(os.path.join(out, 'Kits', '*.skt'))[0], 'rb').read())
    lv = {pid: d[6] for pid, (ia, ib, d) in kit['pads'].items() if ia != 0xFFFF}
    assert max(lv.values()) == 99
    assert lv['C1E'] < lv['S1H']
    pk = {pid: a.out_peak for pid, a in pads.items()}      # peaks as written (mono sum)
    for pid in pk:                                                  # each pad turned down by its distance to the loudest
        want = 20 * np.log10(pk[pid] / max(pk.values()))
        got = levelcal.db_for_level(curve, lv[pid]) - levelcal.db_for_level(curve, 99)
        assert abs(got - want) < 0.5, (pid, lv[pid], want)
    assert levelcal.level_for_db(curve, -3.6) == 90 and levelcal.level_for_db(None, 0) == 99
    import wave                                                     # loudest hit of every instrument at 0 dBFS
    for f in glob.glob(os.path.join(out, 'Samples', '**', '*.wav'), recursive=True):
        with wave.open(f) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), '<i2')
        assert np.abs(x.astype(int)).max() <= 32767
    tops = {}
    for f in glob.glob(os.path.join(out, 'Samples', '**', '*.wav'), recursive=True):
        with wave.open(f) as w:
            x = np.abs(np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(int)).max()
        k = os.path.basename(f).split(' v')[0]
        tops[k] = max(tops.get(k, 0), x)
    assert tops and all(v >= 32700 for v in tops.values()), tops


def test_compressed_sound_gets_hard_layers():
    """Loudness flat above velocity 51 (like a squashed plugin snare): ~1/3 of the layers go to the hard hits."""
    from analyse import measure
    hits = []
    for v in range(1, 128, 4):
        level = min(v, 51) / 51
        t = np.arange(4800) / 48000
        a = (level * np.exp(-t * 20) * np.sin(2 * np.pi * (200 + v) * t))[:, None].astype(np.float32)
        hits.append(measure(a, 48000, f'v{v}', v))
    a = Artic('SNRHD_test', '', hits, force_mono=True)
    knee = find_compression(a.hits)
    assert 37 <= knee <= 53
    assert expand_compressed(a, 8.0) == knee
    layers = a.select(12, 1)
    hard = [g for g in layers if g[0].vel >= knee]
    assert len(hard) >= 3
    assert [g[0].vel for g in layers] == sorted(g[0].vel for g in layers)


@pytest.mark.parametrize('kind', ['sfz', 'hydrogen'])
def test_sampler_files(tmp_path, kind):
    from conftest import write_wav
    for v in (40, 127):
        write_wav(str(tmp_path / 's' / f'snare_v{v}.wav'), amp=v / 127)
        write_wav(str(tmp_path / 's' / f'snare_oh_v{v}.wav'), amp=v / 254, ch=2)
    if kind == 'sfz':
        (tmp_path / 'kit.sfz').write_text(
            '<control> default_path=s/\n<group> key=38\n<region> sample=snare_v40.wav hivel=40\n'
            '<region> sample=snare_v127.wav lovel=41\n<group> key=38\n<region> sample=snare_oh_v40.wav hivel=40\n'
            '<region> sample=snare_oh_v127.wav lovel=41\n')
        snds = sources.scan_any(str(tmp_path / 'kit.sfz'), log=lambda *a: None)
    else:
        (tmp_path / 'drumkit.xml').write_text(
            '<drumkit_info><name>T</name><instrumentList><instrument><name>Snare</name>'
            '<layer><filename>s/snare_v40.wav</filename><min>0</min><max>0.3</max></layer>'
            '<layer><filename>s/snare_v127.wav</filename><min>0.3</min><max>1</max></layer>'
            '</instrument></instrumentList></drumkit_info>')
        snds = sources.scan_any(str(tmp_path), log=lambda *a: None)
    assert len(snds) == 1 and snds[0]['sfx'] == 'SNRHD'
    hits = sources.load_hits(snds[0]['src'])
    assert len(hits) == 2
    if kind == 'sfz':
        assert all(h.a.shape[1] == 2 for h in hits)                 # close mic + stereo overhead mixed


def test_level_test_kit_goes_to_card_root(tmp_path):
    """Picking the card's Kits folder must still put the files in Kits / Instruments / Samples of the card."""
    import levelcal
    card = tmp_path / 'card'
    for d in ('Kits', 'Instruments', 'Samples'):
        (card / d).mkdir(parents=True)
    tpl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'template.skt')
    levelcal.build_test_kit(str(card / 'Kits'), tpl)
    kit = SF.read_skt(open(card / 'Kits' / f'{levelcal.KIT}.skt', 'rb').read())
    assert kit['paths'] == [f':{levelcal.KIT}/LEVEL TONE.sin']
    sin = SF.read_sin(open(card / 'Instruments' / levelcal.KIT / 'LEVEL TONE.sin', 'rb').read())
    assert sin['paths'] == [f':{levelcal.KIT}/LEVEL TONE.wav']
    assert (card / 'Samples' / levelcal.KIT / 'LEVEL TONE.wav').exists()
    assert not (card / 'Kits' / 'Kits').exists()


def test_level_analysis_and_builtin_curve(tmp_path):
    """analyse() reads the 12 steps of a test-kit recording; the built-in curve maps dB to Levels."""
    import levelcal
    from analyse import write_wav16
    sr, true = 48000, {L: -0.4 * (99 - L) for L in levelcal.LEVELS}
    t = np.arange(int(sr * levelcal.TONE_S)) / sr
    tone = 0.25 * np.sin(2 * np.pi * 997 * t)
    rng = np.random.default_rng(1)
    parts = [rng.normal(0, 3e-5, sr)]
    for L in levelcal.LEVELS:
        for _ in range(levelcal.REPEATS):
            parts += [tone * 10 ** (true[L] / 20), rng.normal(0, 3e-5, sr)]
    sig = np.concatenate(parts)
    p = str(tmp_path / 'rec.wav'); write_wav16(p, np.stack([sig, sig], 1), sr)
    curve, rep = levelcal.analyse(p)
    for L in levelcal.LEVELS:
        assert abs(curve[L] - true[L]) < 0.2, (L, curve[L], true[L])
    assert levelcal.level_for_db(None, -4.33) == 90 and levelcal.level_for_db(None, -19.87) == 50
    assert levelcal.level_for_db(None, 0) == 99 and levelcal.level_for_db(None, -60) == 1


def test_round_robins_come_from_the_nearest_velocities_unchanged():
    """Round robins of a layer: hits of the neighbouring velocities (not a repeat of the same velocity), played
    exactly as the plugin played them."""
    import types
    import numpy as np
    from plan import Artic
    hits = []
    for v in range(127, 0, -2):                                # 64 velocities, one take each
        loud = -40 + v * 0.3
        a = np.full((4410, 1), 10 ** (loud / 20), np.float32)
        hits.append(types.SimpleNamespace(vel=v, loud=loud, peak=float(a.max()), a=a, sr=44100, side=0.0))
    art = Artic('Snare SnareR', 'snare', hits)
    layers = art.select(6, 3)
    for g in layers:
        vs = [h.vel for h in g]
        assert len(set(vs)) == len(vs)                         # never the same velocity twice
        assert max(vs) - min(vs) <= 6                          # neighbours of the layer's velocity
    for grp in art.render(3):                                  # LADDER[3] = 6 layers, 2 round robins
        for x, h in grp:                                       # played as recorded: no level matching
            assert abs(float(np.abs(x).max()) - h.peak) < 1e-6


def test_eq_comp_send_per_type(tmp_path):
    """Pad byte 46 (EQ/Comp send, 1 = on like factory kits 001-022) is written from the per-type settings."""
    import strikefmt as SF
    tpl = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'template.skt'), 'rb').read()
    skt = SF.write_skt_from_template(tpl, {'K1H': ':K/KICK.sin', 'S1H': ':K/SNARE.sin', 'C1E': ':K/CRASH.sin'},
                                     pad_patch={'K1H': {46: 1}, 'S1H': {46: 1}, 'C1E': {46: 0}})
    pads = SF.read_skt(skt)['pads']
    assert pads['K1H'][2][46] == 1 and pads['S1H'][2][46] == 1 and pads['C1E'][2][46] == 0


def test_layers_follow_plugin_velocities_and_48k(tmp_path):
    """Plugin recordings: velocity layers spread along the plugin's velocity/loudness curve and each
    zone plays the hit recorded at about that velocity – also for a squashed snare whose loudness is flat
    from velocity 40 up. Samples are written at 48 kHz."""
    import types, wave
    from plan import Artic, velocity_ranges, LADDER
    hits = []
    for v in range(1, 128, 2):
        loud = -40 + min(v, 41)                                   # flat above 41
        a = np.full((4410, 1), 10 ** (loud / 20), np.float32)
        hits.append(types.SimpleNamespace(vel=v, loud=loud, peak=float(a.max()), a=a, sr=44100, side=0.0))
    art = Artic('Snare SnareR', 'snare', hits)
    layers = art.select(7, 3)
    heads = [g[0].vel for g in layers]
    assert len(layers) == 7 and heads[-1] == 127 and heads[0] <= 3
    assert sum(1 for v in heads if v >= 64) >= 2                  # layers also across the flat hard hits
    ranges = velocity_ranges([[h for h in g] for g in layers], by_vel=True)
    for (lo, hi), g in zip(ranges, layers):
        assert all(lo - 12 <= h.vel <= hi + 12 for h in g)        # zone ~ where the hits were played
    z75 = next(g for (lo, hi), g in zip(ranges, layers) if lo <= 75 <= hi)
    assert z75[0].loud == hits[-1].loud                           # as loud as the plugin plays velocity 75
    pytest.importorskip('scipy')
    import plan
    from plan import to_out_sr
    assert plan.OUT_SR == 44100                                    # 0.21: 44.1 kHz by default, 48 kHz on request
    try:
        plan.OUT_SR = 48000
        y, sr = to_out_sr(np.zeros((44100, 2), np.float32), 44100)
    finally:
        plan.OUT_SR = 44100
    assert sr == 48000 and abs(len(y) - 48000) <= 1


def test_round_robins_are_different_samples_and_type_ladders():
    """0.20: a plugin that plays one sample over several velocities (only the level differs) – those count as
    one sample and are never used as round robins of each other. Each type has its own memory ladder."""
    import types
    from plan import Artic, ROLE_LADDER, rung_score
    rng = np.random.default_rng(1)
    waves = [rng.standard_normal(256) for _ in range(12)]
    hits = []
    for v in range(1, 128, 2):
        k = waves[(v // 11) % 12]                           # each sample covers ~6 velocities
        k = k / np.linalg.norm(k)
        a = np.full((4410, 1), 10 ** ((-40 + v / 4) / 20), np.float32)
        hits.append(types.SimpleNamespace(vel=v, loud=-40 + v / 4, peak=float(a.max()), a=a, sr=44100,
                                          side=0.0, key=k))
    art = Artic('Snare SnareC', 'snare', hits)
    assert art.distinct == 12
    for g in art.select(6, 4):
        assert len({h.sid for h in g}) == len(g)            # no fake round robin (same sample, other level)
    assert ROLE_LADDER['hihat'] and max(r[0] for r in ROLE_LADDER['snare']) > max(r[0] for r in ROLE_LADDER['kick'])
    assert max(r[1] for r in ROLE_LADDER['tom']) <= 3
    assert all(4 <= r[0] <= 5 for r in ROLE_LADDER['hihat'])          # hi-hat: 4–5 layers per opening
    for lad in ROLE_LADDER.values():                       # every rung sounds better than the one before
        assert all(rung_score(b) > rung_score(a) for a, b in zip(lad, lad[1:]))


def test_mono_samples_keep_plugin_pan():
    import types
    from smartkit import source_pan
    x = np.zeros((4410, 2), np.float32); x[:, 0] = 0.2; x[:, 1] = 0.6       # right louder
    h = types.SimpleNamespace(a=x, loud=-10.0)
    assert source_pan([types.SimpleNamespace(channels=1, hits=[h])]) > 20
    assert source_pan([types.SimpleNamespace(channels=2, hits=[h])]) == 0    # stereo sample keeps L/R itself


def test_semi_auto_memory_reaches_the_users_settings():
    from plan import manual_ladder, rung_score
    lad = manual_ladder(8, 3, -78)
    assert lad[-1] == (8, 3, -78) and len(lad) >= 3
    assert all(rung_score(b) > rung_score(a) for a, b in zip(lad, lad[1:]))
    assert manual_ladder(1, 1, -60)[-1] == (1, 1, -60)


def test_semi_auto_build(converter_library, tmp_path):
    """Semi-auto with enough memory: every instrument gets exactly the chosen layers / round robins / tail."""
    snds = sources.scan_any(converter_library, log=lambda *a: None)
    artics, pads = [], {}
    for s in snds:
        if s['sfx'] in ('KCKHD', 'SNRHD'):
            hits = sources.load_hits(s['src'])
            a = Artic(sources.sd3names.fit(s['base'], s['sfx']), '', hits)
            a.role, a.n_raw, a.src_bytes = s['role'], len(hits), 1
            artics.append(a); pads['K1H' if s['role'] == 'kick' else 'S1H'] = a
    res = SK.build_kit(artics, pads, opts(str(tmp_path / 'c'), dry_run=True, memory_mode='semi',
                                          manual={'kick': (2, 1, -60), 'snare': (3, 1, -66)}), log=lambda *a: None)
    got = {p['role']: (p['layers'], p['rr'], p['tail_db']) for p in res['plan']}
    assert got == {'kick': (2, 1, -60), 'snare': (3, 1, -66)}


def test_hihat_five_pedal_positions():
    """Every opening by default; with the 5-position setting: closed + 4 spread-out openings (like factory hats)."""
    import types
    hits = [types.SimpleNamespace(vel=100, loud=-10, peak=0.5, a=np.zeros((10, 1), np.float32), sr=44100,
                                  side=0.0, key=None)]
    arts = [Artic('Hats Bow Closed', '', list(hits))] + [Artic(f'Hats Bow Open {i}', '', list(hits)) for i in range(1, 6)]
    for a in arts:
        a.role = 'hihat'
    assert len(SK.build_instruments(arts, {}, 127)[0]['parts']) == 6      # 0.26 default: every opening kept
    for a in arts:
        a.dropped = False
    insts = SK.build_instruments(arts, {}, 127, max_positions=5)
    hat = insts[0]
    assert len(hat['parts']) == 5
    names = [a.name for a, *_ in hat['parts']]
    assert 'Hats Bow Open 1' in names and 'Hats Bow Open 5' in names and 'Hats Bow Open 3' not in names
    assert len(insts) == 1                                   # the dropped opening is not a separate instrument


def test_stereo_position_modes():
    import types
    def art():
        x = np.zeros((4410, 2), np.float32); x[:, 0] = 0.2; x[:, 1] = 0.6
        h = types.SimpleNamespace(a=x, loud=-10.0, peak=0.6)
        return types.SimpleNamespace(channels=2, hits=[h], max_peak=0.6)
    a = art(); assert SK.place_stereo([a], 'plugin') == 0 and a.hits[0].a[0, 1] == np.float32(0.6)
    a = art(); assert SK.place_stereo([a], 'centre') == 0
    assert abs(a.hits[0].a[0, 0] - a.hits[0].a[0, 1]) < 1e-6          # sample centred
    a = art(); assert SK.place_stereo([a], 'centre_pan') > 20          # …and the right goes on the pad pan
    m = art(); m.channels = 1
    assert SK.place_stereo([m], 'plugin') > 20 and SK.place_stereo([m], 'centre') == 0


def test_hat_blend_factory_pattern():
    assert SK.hat_fades(0, 16, 6) == (0, 4)          # most open
    assert SK.hat_fades(17, 66, 6) == (6, 6)         # in between
    assert SK.hat_fades(127, 127, 6) == (0, 0)       # closed
    assert SK.hat_fades(0, 127, 6) == (0, 0)         # one position only
    assert SK.hat_fades(17, 66, 0) == (0, 0)
    z = SF.make_zone(0, 1, 127, pedal_lo=17, pedal_hi=66, fade_lo=6, fade_hi=6)
    assert z[12] == 6 and z[13] == 6 and z[10] == 17 and z[11] == 66


def test_hat_blend_written_to_instrument(tmp_path):
    """A built hi-hat .sin carries the factory-style blend bytes (+12 / +13) on every zone."""
    import types
    sr = 44100
    def hit(v, f):
        t = np.arange(int(0.3 * sr)) / sr
        a = (np.sin(2 * np.pi * f * t) * np.exp(-t * 12) * v / 127).astype(np.float32)[:, None]
        return types.SimpleNamespace(vel=v, loud=20 * np.log10(v / 127) - 6, peak=float(np.abs(a).max()), a=a,
                                     sr=sr, side=0.0, key=None)
    arts = []
    for name, f in [('Hats Bow Closed', 900), ('Hats Bow Open 1', 700), ('Hats Bow Open 2', 600),
                    ('Hats Bow Open 3', 500)]:
        a = Artic(name, '', [hit(v, f) for v in (40, 80, 120)]); a.role = 'hihat'; a.n_raw = 3; a.src_bytes = 1; arts.append(a)
    SK.build_kit(arts, {'H1B': arts[0]}, opts(str(tmp_path / 'c')), log=lambda *a: None)
    sins = glob.glob(str(tmp_path / 'c' / 'Instruments' / '**' / '*.sin'), recursive=True)
    hats = [SF.read_sin(open(p, 'rb').read()) for p in sins]
    hats = [h for h in hats if any(z[10] or z[11] != 127 for z in h['zones'])]
    assert hats
    got = sorted({(z[10], z[11], z[12], z[13]) for z in hats[0]['zones']})
    assert (127, 127, 0, 0) in got                                  # closed: crisp
    assert any(lo == 0 and (fl, fh) == (0, 4) for lo, hi, fl, fh in got)   # most open
    assert any(lo > 0 and hi < 127 and (fl, fh) == (6, 6) for lo, hi, fl, fh in got)


def test_memory_is_filled_when_every_sound_is_at_its_best():
    """0.26: when every sound reached its type's best setting and memory is left, the planner keeps going:
    longer tails, more velocity layers, then stereo for sounds recorded in stereo – instead of leaving it empty."""
    import types
    from plan import Artic, fit_budget, ROLE_LADDER
    rng = np.random.default_rng(2)
    sr = 44100

    def art(name, dur, ch):
        n = int(dur * sr); env = np.exp(-np.arange(n) / sr / (dur / 6.9)).astype(np.float32)
        base = rng.standard_normal((n, ch)).astype(np.float32) * env[:, None]
        hits = []
        for v in range(1, 128, 2):
            g = (v / 127) ** 2; k = rng.standard_normal(32); k /= np.linalg.norm(k)
            a = base * g
            hits.append(types.SimpleNamespace(vel=v, loud=20 * np.log10(g), peak=float(np.abs(a).max()), a=a, sr=sr,
                                              side=0.0, key=k))
        return Artic(name, '', hits)
    kit = [art('kick', 0.6, 1), art('snare', 0.8, 1), art('crash 1 edge', 3.0, 2)]
    kit[2].channels = 1; kit[2].stereo_fill = True                       # mono to save memory, recorded in stereo
    top = sum(a.cost_as(len(ROLE_LADDER[a.role]) - 1, a.channels) for a in kit)
    budget = int(top * 3)
    used0, _ = fit_budget(kit, budget)                                  # old behaviour: stops at the ceilings
    assert used0 <= top + 1
    used, ok = fit_budget(kit, budget, fill=True)
    assert ok and used > used0 * 1.5 and used <= budget
    assert kit[2].channels == 2 and kit[2].filled_stereo                 # stereo where it was recorded in stereo
    assert any(a.level >= len(ROLE_LADDER[a.role]) for a in kit)        # past the type's best rung
    used2, _ = fit_budget(kit, budget)                                  # a new plan starts from mono again
    assert kit[2].channels == 1 and used2 == used0
