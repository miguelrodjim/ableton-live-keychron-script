import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPONENT_PATH = REPO_ROOT / "AAKeychron_Live12" / "KeychronControlComponent.py"


def load_component_module():
    # Stub Ableton Live runtime modules so tests run outside Live.
    live_mod = types.ModuleType("Live")
    live_chain = types.ModuleType("Live.Chain")

    class FakeChain:
        pass

    live_chain.Chain = FakeChain
    live_mod.Chain = live_chain

    ableton_mod = types.ModuleType("ableton")
    v2_mod = types.ModuleType("ableton.v2")
    cs_mod = types.ModuleType("ableton.v2.control_surface")

    class FakeComponent:
        def __init__(self, *a, **k):
            pass

        def disconnect(self):
            pass

    cs_mod.Component = FakeComponent

    sys.modules["Live"] = live_mod
    sys.modules["Live.Chain"] = live_chain
    sys.modules["ableton"] = ableton_mod
    sys.modules["ableton.v2"] = v2_mod
    sys.modules["ableton.v2.control_surface"] = cs_mod

    spec = importlib.util.spec_from_file_location("KeychronControlComponent", COMPONENT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


KCC = load_component_module()


class FakeParam:
    def __init__(self, value=0.5, name="", original_name="", canonical_parent=None):
        self.value = value
        self.name = name
        self.original_name = original_name
        self.canonical_parent = canonical_parent


class FakeDevice:
    def __init__(self, name="Device", class_name="", parameters=None, can_have_chains=False, chains=None, is_active=True):
        self.name = name
        self.class_name = class_name
        self.parameters = parameters or []
        self.can_have_chains = can_have_chains
        self.chains = chains or []
        self.is_active = is_active
        self.is_editor_open = False


class FakeChain:
    def __init__(self, devices=None, mute=False, muted_via_solo=False):
        self.devices = devices or []
        self.mute = mute
        self.muted_via_solo = muted_via_solo


class FakeTrack:
    def __init__(self, name="Track", devices=None, volume=0.5, pan=0.0, cue_volume=0.5, monitoring_state=0):
        self.name = name
        self.devices = devices or []
        self.monitoring_state = monitoring_state
        self.mixer_device = types.SimpleNamespace(
            volume=FakeParam(volume, name="Volume"),
            panning=FakeParam(pan, name="Panning"),
            cue_volume=FakeParam(cue_volume, name="Cue Volume"),
        )
        self.view = types.SimpleNamespace(selected_device=None)


class FakeCuePoint:
    def __init__(self, time, name):
        self.time = time
        self.name = name
        self.jumped = False

    def jump(self):
        self.jumped = True


class FakeClip:
    def __init__(self, is_audio_clip=True, gain=0.5):
        self.is_audio_clip = is_audio_clip
        self.gain = gain


def make_component(tracks=None, return_tracks=None, master_track=None, visible_tracks=None):
    tracks = tracks or [FakeTrack("Track 1")]
    return_tracks = return_tracks or []
    master_track = master_track or FakeTrack("Master")
    selected_track = tracks[0]

    song_view = types.SimpleNamespace(
        selected_track=selected_track,
        detail_clip=None,
    )

    def select_device(dev):
        song_view.selected_track.view.selected_device = dev

    song_view.select_device = select_device

    song = types.SimpleNamespace(
        tracks=tracks,
        visible_tracks=visible_tracks if visible_tracks is not None else tracks,
        return_tracks=return_tracks,
        master_track=master_track,
        cue_points=[],
        signature_numerator=4,
        signature_denominator=4,
        current_song_time=0.0,
        start_time=0.0,
        metronome=False,
        view=song_view,
    )
    app = types.SimpleNamespace(view=types.SimpleNamespace(show_view=mock.Mock()))

    comp = KCC.KeychronControlComponent()
    comp.song = song
    comp.application = app
    return comp, song, app


class TestRelativeMidiDecoding(unittest.TestCase):
    def test_decode_relative_binary_offset(self):
        self.assertEqual(KCC.decode_relative_binary_offset(0), -64)
        self.assertEqual(KCC.decode_relative_binary_offset(63), -1)
        self.assertEqual(KCC.decode_relative_binary_offset(64), 0)
        self.assertEqual(KCC.decode_relative_binary_offset(65), 1)
        self.assertEqual(KCC.decode_relative_binary_offset(127), 63)

    def test_decode_navigation_step(self):
        self.assertEqual(KCC.decode_navigation_step(0), -1)
        self.assertEqual(KCC.decode_navigation_step(63), -1)
        self.assertEqual(KCC.decode_navigation_step(64), 0)
        self.assertEqual(KCC.decode_navigation_step(65), 1)
        self.assertEqual(KCC.decode_navigation_step(127), 1)

    def test_neutral_64_is_noop_for_all_encoders(self):
        d1 = FakeDevice("EQ Eight")
        t1 = FakeTrack("T1", devices=[d1], volume=0.5, pan=0.1, cue_volume=0.4)
        t2 = FakeTrack("T2")
        comp, song, _ = make_component(tracks=[t1, t2], master_track=t1)
        song.view.selected_track = t2
        song.current_song_time = 8.0
        song.start_time = 8.0
        song.view.detail_clip = FakeClip(is_audio_clip=True, gain=0.4)

        comp._on_track_nav_value(64)
        comp._on_device_nav_value(64)
        comp._on_timeline_scrub_value(64)
        comp._on_volume_value(64)
        comp._on_pan_value(64)
        comp._on_cue_volume_value(64)
        comp._on_clip_gain_value(64)

        self.assertIs(song.view.selected_track, t2)
        self.assertIsNone(t2.view.selected_device)
        self.assertEqual(song.current_song_time, 8.0)
        self.assertEqual(song.start_time, 8.0)
        self.assertEqual(t1.mixer_device.volume.value, 0.5)
        self.assertEqual(t1.mixer_device.panning.value, 0.1)
        self.assertEqual(t1.mixer_device.cue_volume.value, 0.4)
        self.assertEqual(song.view.detail_clip.gain, 0.4)


class TestNavigationAndTimeSignatures(unittest.TestCase):
    def test_track_nav_uses_visible_tracks_for_collapsed_groups(self):
        t_group = FakeTrack("Group")
        t_hidden = FakeTrack("Hidden Child")
        t_next = FakeTrack("Next")
        ret = FakeTrack("Return A")
        master = FakeTrack("Master")
        comp, song, _ = make_component(
            tracks=[t_group, t_hidden, t_next],
            visible_tracks=[t_group, t_next],
            return_tracks=[ret],
            master_track=master,
        )

        comp._on_track_nav_value(65)
        self.assertIs(song.view.selected_track, t_next)
        comp._on_track_nav_value(65)
        self.assertIs(song.view.selected_track, ret)
        comp._on_track_nav_value(65)
        self.assertIs(song.view.selected_track, master)
        comp._on_track_nav_value(65)  # clamped at end
        self.assertIs(song.view.selected_track, master)
        comp._on_track_nav_value(63)
        self.assertIs(song.view.selected_track, ret)

    def test_device_nav_selects_first_device_when_none_selected(self):
        d1 = FakeDevice("D1")
        d2 = FakeDevice("D2")
        t1 = FakeTrack("T1", devices=[d1, d2])
        comp, _, app = make_component(tracks=[t1])

        comp._on_device_nav_value(65)
        self.assertIs(t1.view.selected_device, d1)
        app.view.show_view.assert_called_with("Detail/DeviceChain")

        comp._on_device_nav_value(65)
        self.assertIs(t1.view.selected_device, d2)
        comp._on_device_nav_value(65)  # clamped
        self.assertIs(t1.view.selected_device, d2)
        comp._on_device_nav_value(63)
        self.assertIs(t1.view.selected_device, d1)

    def test_bar_length_and_scrub_across_time_signatures(self):
        cases = [
            (4, 4, 4.0),
            (3, 4, 3.0),
            (6, 8, 3.0),
            (7, 8, 3.5),
        ]
        for num, den, expected_bar in cases:
            with self.subTest(signature="%d/%d" % (num, den)):
                self.assertAlmostEqual(KCC.get_bar_length_beats(num, den), expected_bar)
                comp, song, _ = make_component()
                song.signature_numerator = num
                song.signature_denominator = den
                song.current_song_time = 0.0

                comp._on_timeline_scrub_value(65)
                self.assertAlmostEqual(song.current_song_time, expected_bar)
                self.assertAlmostEqual(song.start_time, expected_bar)

                comp._on_timeline_scrub_value(65)
                self.assertAlmostEqual(song.current_song_time, expected_bar * 2)
                self.assertAlmostEqual(song.start_time, expected_bar * 2)

                comp._on_timeline_scrub_value(63)
                self.assertAlmostEqual(song.current_song_time, expected_bar)

                comp._on_timeline_scrub_value(63)
                self.assertAlmostEqual(song.current_song_time, 0.0)

                # Boundary clamp at 0.0
                comp._on_timeline_scrub_value(63)
                self.assertAlmostEqual(song.current_song_time, 0.0)

    def test_invalid_time_signature_raises(self):
        with self.assertRaises(ValueError):
            KCC.get_bar_length_beats(0, 4)
        with self.assertRaises(ValueError):
            KCC.get_bar_length_beats(4, 0)


class TestLocatorsClipGainMonoAndMonitoring(unittest.TestCase):
    def test_locators_jump_in_chronological_order(self):
        c_late = FakeCuePoint(16.0, "Chorus")
        c_early = FakeCuePoint(4.0, "Intro")
        comp, song, _ = make_component()
        song.cue_points = [c_late, c_early]

        comp._jump_to_locator(0)
        self.assertTrue(c_early.jumped)
        self.assertFalse(c_late.jumped)

        comp._jump_to_locator(1)
        self.assertTrue(c_late.jumped)

        # Out of range does not raise
        comp._jump_to_locator(5)

    def test_clip_gain_audio_clamping_midi_noop_and_multi_clip_request(self):
        comp, song, _ = make_component()
        audio_clip = FakeClip(is_audio_clip=True, gain=0.995)
        song.view.detail_clip = audio_clip
        comp._on_clip_gain_value(65)
        self.assertEqual(audio_clip.gain, 1.0)

        audio_clip.gain = 0.005
        comp._on_clip_gain_value(63)
        self.assertEqual(audio_clip.gain, 0.0)

        midi_clip = FakeClip(is_audio_clip=False, gain=0.5)
        song.view.detail_clip = midi_clip
        comp._on_clip_gain_value(65)
        self.assertEqual(midi_clip.gain, 0.5)

        with tempfile.TemporaryDirectory() as tmpdir:
            song.view.detail_clip = None
            with mock.patch.object(KCC, "MIDID_CACHE_DIRECTORY", Path(tmpdir)), \
                 mock.patch.object(KCC.sys, "platform", "darwin"):
                comp._on_clip_gain_value(65)
            requests = list(Path(tmpdir).glob("clip-gain-*-up.request"))
            self.assertEqual(len(requests), 1)

    def test_clip_gain_multi_clip_noop_on_non_darwin(self):
        comp, song, _ = make_component()
        with tempfile.TemporaryDirectory() as tmpdir:
            song.view.detail_clip = None
            with mock.patch.object(KCC, "MIDID_CACHE_DIRECTORY", Path(tmpdir)), \
                 mock.patch.object(KCC.sys, "platform", "linux"):
                comp._on_clip_gain_value(65)
            self.assertEqual(list(Path(tmpdir).glob("*.request")), [])

    def test_disconnect_detaches_listeners_and_cleans_ipc_files(self):
        class FakeElement:
            def __init__(self):
                self.listeners = []

            def add_value_listener(self, cb):
                self.listeners.append(cb)

            def remove_value_listener(self, cb):
                self.listeners.remove(cb)

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            status_file = cache_dir / "mono-{}.status".format(os.getpid())
            status_file.write_text("MONO", encoding="utf-8")
            stale_req = cache_dir / "clip-gain-{}-123-up.request".format(os.getpid())
            stale_req.touch()
            other_req = cache_dir / "clip-gain-999999-123-up.request"
            other_req.touch()

            comp, _, _ = make_component()
            comp._mono_status_path = status_file
            comp._published_mono_status = True

            vol_enc = FakeElement()
            btn = FakeElement()
            comp.set_volume_encoder(vol_enc)
            comp.set_metronome_button(btn)
            comp.set_locator_buttons([FakeElement()])

            with mock.patch.object(KCC, "MIDID_CACHE_DIRECTORY", cache_dir), \
                 mock.patch.object(KCC.sys, "platform", "darwin"):
                comp.disconnect()

            self.assertEqual(vol_enc.listeners, [])
            self.assertEqual(btn.listeners, [])
            self.assertIsNone(comp._volume_encoder)
            self.assertIsNone(comp._metronome_button)
            self.assertIsNone(comp._published_mono_status)
            self.assertFalse(status_file.exists())
            self.assertFalse(stale_req.exists())
            # Must not touch another PID's request file.
            self.assertTrue(other_req.exists())

    def test_master_mono_priority_and_nested_rack_search(self):
        plain_mono = FakeParam(0.0, name="Mono", original_name="Mono")
        named_mono = FakeParam(0.0, name="Mono", original_name="Mono")
        utility = FakeDevice("Utility", class_name="Utility", parameters=[plain_mono])
        named_in_rack = FakeDevice("Master Mono", class_name="Utility", parameters=[named_mono])
        rack = FakeDevice("Rack", can_have_chains=True, chains=[FakeChain(devices=[named_in_rack])])
        master = FakeTrack("Master", devices=[utility, rack])
        comp, _, _ = make_component(master_track=master)

        found = comp._get_master_mono_parameter()
        self.assertIs(found, named_mono)

        comp._on_master_mono_value(127)
        self.assertEqual(named_mono.value, 1.0)
        comp._on_master_mono_value(0)  # release ignored
        self.assertEqual(named_mono.value, 1.0)
        comp._on_master_mono_value(127)
        self.assertEqual(named_mono.value, 0.0)

    def test_monitoring_mode_cycle(self):
        t1 = FakeTrack("Audio 1", monitoring_state=KCC.MONITORING_IN)
        comp, _, _ = make_component(tracks=[t1])

        comp._on_monitoring_mode_value(127)
        self.assertEqual(t1.monitoring_state, KCC.MONITORING_AUTO)
        comp._on_monitoring_mode_value(127)
        self.assertEqual(t1.monitoring_state, KCC.MONITORING_OFF)
        comp._on_monitoring_mode_value(127)
        self.assertEqual(t1.monitoring_state, KCC.MONITORING_IN)
        comp._on_monitoring_mode_value(0)  # release ignored
        self.assertEqual(t1.monitoring_state, KCC.MONITORING_IN)


if __name__ == "__main__":
    unittest.main()
