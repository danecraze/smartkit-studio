"""Mono samples reach full level; the 'Mono PA kit' tick box."""
import glob, os, wave
import numpy as np
import pytest
import smartkit as SK
from analyse import measure
from plan import Artic
from test_build import opts


def wide_hits(sr, amp):
    """A wide cymbal-like sound: left and right are different noise, so the mono sum peaks lower."""
    rng = np.random.default_rng(1)
    n = sr // 2
    env = np.exp(-np.arange(n) / (0.1 * sr))[:, None]
    out = []
    for v in (30, 80, 127):
        x = (rng.standard_normal((n, 2)) * env * amp * v / 127 / 4).astype(np.float32)
        out.append(measure(x, sr, vel=v))
    return out


def tops(out):
    t = {}
    for f in glob.glob(os.path.join(out, 'Samples', '**', '*.wav'), recursive=True):
        with wave.open(f) as w:
            assert w.getnchannels() == 1
            x = np.abs(np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(int)).max()
        k = os.path.basename(f).split(' v')[0]
        t[k] = max(t.get(k, 0), int(x))
    return t


@pytest.mark.parametrize('out_sr', [44100, 48000])
@pytest.mark.parametrize('levels', ['kit', 'instrument', 'mix'])
def test_mono_sum_of_wide_sounds_reaches_full_level(tmp_path, levels, out_sr):
    arts = []
    for name, role, amp in (('CR1ED_Wide', 'crash', 1.0), ('RD1BW_Wide', 'ride', 0.5)):
        a = Artic(name, '', wide_hits(44100, amp), force_mono=True)
        a.role, a.n_raw, a.src_bytes = role, 3, 1
        assert a.channels == 1
        arts.append(a)
    out = str(tmp_path / 'card')
    SK.build_kit(arts, {'C1E': arts[0], 'R1B': arts[1]}, opts(out, levels=levels, out_sr=out_sr, comp_db=0),
                 log=lambda *a: None)
    t = tops(out)
    assert t['CR1ED_Wide'] >= 32600
    if levels == 'kit':                                            # one gain: the ride stays 6 dB quieter
        assert abs(20 * np.log10(t['RD1BW_Wide'] / t['CR1ED_Wide']) + 6) < 0.3
    else:
        assert t['RD1BW_Wide'] >= 32600


def test_mono_pa_tick(tmp_path, monkeypatch):
    tk = pytest.importorskip('tkinter')
    try:
        r = tk.Tk(); r.destroy()
    except tk.TclError:
        pytest.skip('no display')
    import smartkit_app as A
    from test_app import new_app
    monkeypatch.setattr(A, 'PROJECTS', str(tmp_path / 'Projects'))
    monkeypatch.setattr(A, 'SETTINGS_FILE', str(tmp_path / 'studio_settings.json'))
    app = new_app(A)
    try:
        assert not app.v_monopa.get()
        for v in app.v_ster.values(): v.set('stereo')
        app.v_stpos.set(A.STEREO_POS_MODES[1])
        app.monopa_cb.invoke(); app.update()
        assert app.v_monopa.get() and all(v.get() == 'mono' for v in app.v_ster.values())
        assert app.v_stpos.get() == A.STEREO_POS_MODES[2]
    finally:
        app.destroy()
    app = new_app(A)                                               # remembered after a restart, and undone from there
    try:
        assert app.v_monopa.get()
        app.monopa_cb.invoke(); app.update()
        assert not app.v_monopa.get() and all(v.get() == 'stereo' for v in app.v_ster.values())
        assert app.v_stpos.get() == A.STEREO_POS_MODES[1]
        app.monopa_cb.invoke(); app.v_ster['ride'].set('stereo'); app.update()
        assert not app.v_monopa.get()                              # changing one type by hand clears the tick
    finally:
        app.destroy()
