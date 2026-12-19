from __future__ import absolute_import, print_function, unicode_literals

from collections import deque
import logging
import math
import os
from pathlib import Path
import sys
import time
import Live
from ableton.v2.control_surface import Component

logger = logging.getLogger(__name__)

# Ableton Live track.monitoring_state values: 0=IN, 1=AUTO, 2=OFF
MONITORING_IN = 0
MONITORING_AUTO = 1
MONITORING_OFF = 2

BINARY_OFFSET_CENTER = 64

MIDID_CACHE_DIRECTORY = Path.home() / 'Library' / 'Caches' / 'midid'


def decode_relative_binary_offset(value):
    """Decode a MIDI CC relative binary-offset value centered at 64.

    Returns a signed integer delta: 0 for neutral (64), positive for CW, negative for CCW.
    """
    return int(value) - BINARY_OFFSET_CENTER


def decode_navigation_step(value):
    """Decode a relative MIDI CC value into a single-step navigation direction.

    Returns 1 for forward (>64), -1 for backward (<64), or 0 for neutral (64).
    """
    delta = decode_relative_binary_offset(value)
    if delta > 0:
        return 1
    if delta < 0:
        return -1
    return 0


def get_bar_length_beats(signature_numerator, signature_denominator):
    """Return the length of one bar in Live beats (quarter notes)."""
    num = float(signature_numerator)
    den = float(signature_denominator)
    if num <= 0 or den <= 0:
        raise ValueError("Invalid time signature: %s/%s" % (signature_numerator, signature_denominator))
    return num * (4.0 / den)


def compute_scrub_target_time(current_time, step, signature_numerator, signature_denominator, eps=1e-4):
    """Compute the next/previous bar boundary in Live beats.

    Forward (step > 0) jumps to the start of the next bar.
    Backward (step < 0) jumps strictly to the start of the previous bar.
    Neutral (step == 0) returns current_time unchanged.
    """
    current = float(current_time)
    if step == 0:
        return current
    bar_length = get_bar_length_beats(signature_numerator, signature_denominator)
    current_bar = math.floor(current / bar_length + eps)
    target_bar = current_bar + 1.0 if step > 0 else current_bar - 1.0
    return max(0.0, target_bar * bar_length)

class KeychronControlComponent(Component):
    """
    100% Pure Python MIDI Control Component for Keychron K17 Max:
    - Normal Knob: Track Navigation & Selection (Pure MIDI CC 86)
    - CTRL + Knob: Device / Plugin Navigation (Selects & highlights devices via CC 88)
    - CMD + Knob: Selected Track Volume (~0.5 dB steps)
    - CMD + Shift + Knob: Selected Track Pan (5 points steps)
    - Option + Knob: Clip Gain (CC 90)
    - Ctrl + Shift + Knob: Cue Volume (CC 104)
    - Click: Direct Native Toggle Plugin Window (is_editor_open via CC 81)
    - Shift + Click: Direct Native Device On/Off / Bypass A-B (Device On parameter via CC 87)
    - Ctrl + Cmd + Click (CC 103): Cycle Track Monitoring Mode (IN -> AUTO -> OFF)
    - Ctrl + NumPad 1-9: Jump to Locators in timeline order (CC 91-99)
    - F14 Button (CC 101): Toggle Metronome
    - F15 Button (CC 102): Toggle Master Mono (Utility device on Master track)
    """

    def __init__(self, *a, **k):
        super(KeychronControlComponent, self).__init__(*a, **k)
        self._volume_encoder = None
        self._pan_encoder = None
        self._cue_volume_encoder = None
        self._clip_gain_encoder = None
        self._track_nav_encoder = None
        self._device_nav_encoder = None
        self._timeline_scrub_encoder = None
        self._plugin_toggle_button = None
        self._device_on_off_button = None
        self._metronome_button = None
        self._master_mono_button = None
        self._mono_status_path = (
            MIDID_CACHE_DIRECTORY / 'mono-{}.status'.format(os.getpid())
            if sys.platform == 'darwin' else None
        )
        self._published_mono_status = None
        self._next_mono_status_check = 0
        self._last_error_log_times = {}
        self._monitoring_mode_button = None
        self._locator_buttons = []
        self._locator_listeners = []

    def _log_error_throttled(self, key, message, *args, interval=5.0):
        now = time.monotonic()
        last = self._last_error_log_times.get(key, 0.0)
        if now - last >= interval:
            self._last_error_log_times[key] = now
            logger.warning(message, *args)

    def set_volume_encoder(self, encoder):
        if self._volume_encoder:
            self._volume_encoder.remove_value_listener(self._on_volume_value)
        self._volume_encoder = encoder
        if self._volume_encoder:
            self._volume_encoder.add_value_listener(self._on_volume_value)

    def set_pan_encoder(self, encoder):
        if self._pan_encoder:
            self._pan_encoder.remove_value_listener(self._on_pan_value)
        self._pan_encoder = encoder
        if self._pan_encoder:
            self._pan_encoder.add_value_listener(self._on_pan_value)

    def set_cue_volume_encoder(self, encoder):
        if self._cue_volume_encoder:
            self._cue_volume_encoder.remove_value_listener(self._on_cue_volume_value)
        self._cue_volume_encoder = encoder
        if self._cue_volume_encoder:
            self._cue_volume_encoder.add_value_listener(self._on_cue_volume_value)

    def set_clip_gain_encoder(self, encoder):
        if self._clip_gain_encoder:
            self._clip_gain_encoder.remove_value_listener(self._on_clip_gain_value)
        self._clip_gain_encoder = encoder
        if self._clip_gain_encoder:
            self._clip_gain_encoder.add_value_listener(self._on_clip_gain_value)

    def set_track_nav_encoder(self, encoder):
        if self._track_nav_encoder:
            self._track_nav_encoder.remove_value_listener(self._on_track_nav_value)
        self._track_nav_encoder = encoder
        if self._track_nav_encoder:
            self._track_nav_encoder.add_value_listener(self._on_track_nav_value)

    def set_device_nav_encoder(self, encoder):
        if self._device_nav_encoder:
            self._device_nav_encoder.remove_value_listener(self._on_device_nav_value)
        self._device_nav_encoder = encoder
        if self._device_nav_encoder:
            self._device_nav_encoder.add_value_listener(self._on_device_nav_value)

    def set_timeline_scrub_encoder(self, encoder):
        if self._timeline_scrub_encoder:
            self._timeline_scrub_encoder.remove_value_listener(self._on_timeline_scrub_value)
        self._timeline_scrub_encoder = encoder
        if self._timeline_scrub_encoder:
            self._timeline_scrub_encoder.add_value_listener(self._on_timeline_scrub_value)

    def set_plugin_toggle_button(self, button):
        if self._plugin_toggle_button:
            self._plugin_toggle_button.remove_value_listener(self._on_plugin_toggle_value)
        self._plugin_toggle_button = button
        if self._plugin_toggle_button:
            self._plugin_toggle_button.add_value_listener(self._on_plugin_toggle_value)

    def set_device_on_off_button(self, button):
        if self._device_on_off_button:
            self._device_on_off_button.remove_value_listener(self._on_device_on_off_value)
        self._device_on_off_button = button
        if self._device_on_off_button:
            self._device_on_off_button.add_value_listener(self._on_device_on_off_value)

    def set_metronome_button(self, button):
        if self._metronome_button:
            self._metronome_button.remove_value_listener(self._on_metronome_value)
        self._metronome_button = button
        if self._metronome_button:
            self._metronome_button.add_value_listener(self._on_metronome_value)

    def set_master_mono_button(self, button):
        if self._master_mono_button:
            self._master_mono_button.remove_value_listener(self._on_master_mono_value)
        self._master_mono_button = button
        if self._master_mono_button:
            self._master_mono_button.add_value_listener(self._on_master_mono_value)

    def set_monitoring_mode_button(self, button):
        if self._monitoring_mode_button:
            self._monitoring_mode_button.remove_value_listener(self._on_monitoring_mode_value)
        self._monitoring_mode_button = button
        if self._monitoring_mode_button:
            self._monitoring_mode_button.add_value_listener(self._on_monitoring_mode_value)

    def _cleanup_stale_requests(self, max_age_seconds=5.0):
        if sys.platform != 'darwin':
            return
        try:
            if not MIDID_CACHE_DIRECTORY.is_dir():
                return
            now = time.time()
            pid_prefix = 'clip-gain-{}-'.format(os.getpid())
            for entry in MIDID_CACHE_DIRECTORY.glob(pid_prefix + '*.request'):
                try:
                    if max_age_seconds <= 0 or (now - entry.stat().st_mtime) >= max_age_seconds:
                        entry.unlink(missing_ok=True)
                except OSError:
                    pass
        except OSError as e:
            self._log_error_throttled('cleanup_requests', "Could not clean up clip-gain requests: %s", e)

    def disconnect(self):
        if self._mono_status_path is not None:
            try:
                self._mono_status_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not clear the Main Mono indicator")
        self._published_mono_status = None
        self._cleanup_stale_requests(max_age_seconds=0.0)

        self.set_volume_encoder(None)
        self.set_pan_encoder(None)
        self.set_cue_volume_encoder(None)
        self.set_clip_gain_encoder(None)
        self.set_track_nav_encoder(None)
        self.set_device_nav_encoder(None)
        self.set_timeline_scrub_encoder(None)
        self.set_plugin_toggle_button(None)
        self.set_device_on_off_button(None)
        self.set_metronome_button(None)
        self.set_master_mono_button(None)
        self.set_monitoring_mode_button(None)
        self.set_locator_buttons([])
        super(KeychronControlComponent, self).disconnect()

    def set_locator_buttons(self, buttons):
        for btn, listener in self._locator_listeners:
            if btn and listener:
                try:
                    btn.remove_value_listener(listener)
                except Exception:
                    pass
        self._locator_buttons = buttons or []
        self._locator_listeners = []
        for idx, btn in enumerate(self._locator_buttons):
            if btn:
                listener = self._make_locator_listener(idx)
                btn.add_value_listener(listener)
                self._locator_listeners.append((btn, listener))

    def _make_locator_listener(self, index):
        def listener(value):
            if value > 0:
                self._jump_to_locator(index)
        return listener

    def _jump_to_locator(self, index):
        try:
            cue_points = sorted(self.song.cue_points, key=lambda cue: cue.time)
            if index < len(cue_points):
                target_cue = cue_points[index]
                target_cue.jump()
                logger.info("Jumped to Marker %d: '%s'", index + 1, getattr(target_cue, 'name', ''))
            else:
                logger.warning("Marker %d requested, but only %d markers exist", index + 1, len(cue_points))
        except Exception as e:
            logger.error("Error jumping to marker %d: %s", index + 1, e)

    def _get_selected_track(self):
        try:
            return self.song.view.selected_track
        except Exception:
            return None

    def _on_volume_value(self, value):
        delta_val = decode_relative_binary_offset(value)
        if delta_val == 0:
            return

        track = self._get_selected_track()
        if not track or not hasattr(track, 'mixer_device') or not track.mixer_device:
            return

        vol_param = track.mixer_device.volume
        if not vol_param:
            return

        # 0.0125 gives ~0.5 dB increments
        delta = delta_val * 0.0125

        try:
            new_val = max(0.0, min(1.0, vol_param.value + delta))
            vol_param.value = new_val
        except Exception as e:
            self._log_error_throttled('volume', "Error setting track volume: %s", e)

    def _on_pan_value(self, value):
        delta_val = decode_relative_binary_offset(value)
        if delta_val == 0:
            return

        track = self._get_selected_track()
        if not track or not hasattr(track, 'mixer_device') or not track.mixer_device:
            return

        pan_param = track.mixer_device.panning
        if not pan_param:
            return

        # 0.10 gives exact 5 points increments (-50 to +50)
        delta = delta_val * 0.10

        try:
            new_val = max(-1.0, min(1.0, pan_param.value + delta))
            pan_param.value = new_val
        except Exception as e:
            self._log_error_throttled('pan', "Error setting track pan: %s", e)

    def _on_cue_volume_value(self, value):
        delta_val = decode_relative_binary_offset(value)
        if delta_val == 0:
            return

        try:
            master_track = getattr(self.song, 'master_track', None)
            if not master_track or not hasattr(master_track, 'mixer_device') or not master_track.mixer_device:
                return

            cue_param = getattr(master_track.mixer_device, 'cue_volume', None)
            if not cue_param:
                return

            delta = delta_val * 0.01
            new_val = max(0.0, min(1.0, cue_param.value + delta))
            cue_param.value = new_val
        except Exception as e:
            logger.error("Error setting cue volume: %s", e)

    def _on_clip_gain_value(self, value):
        delta_val = decode_relative_binary_offset(value)
        if delta_val == 0:
            return

        try:
            clip = self.song.view.detail_clip
            if not clip:
                # Live exposes no detail_clip for a multi-clip selection.
                # Ask Hammerspoon to use Live's native Clip Gain control (macOS only).
                if sys.platform != 'darwin':
                    self._log_error_throttled(
                        'clip_gain_platform',
                        "Multi-clip gain requires macOS Hammerspoon integration",
                    )
                    return
                self._cleanup_stale_requests(max_age_seconds=5.0)
                MIDID_CACHE_DIRECTORY.mkdir(parents=True, exist_ok=True)
                direction = 'up' if delta_val > 0 else 'down'
                request = 'clip-gain-{}-{}-{}.request'.format(os.getpid(), time.time_ns(), direction)
                (MIDID_CACHE_DIRECTORY / request).touch(exist_ok=False)
                return

            if not getattr(clip, 'is_audio_clip', False):
                return

            multiplier = 0.0125
            delta = delta_val * multiplier
            curr_gain = getattr(clip, 'gain', 1.0)
            new_gain = max(0.0, min(1.0, curr_gain + delta))
            clip.gain = new_gain

            logger.info("Clip gain set to %.4f", clip.gain)
        except Exception as e:
            logger.error("Error setting clip gain: %s", e)

    def _on_track_nav_value(self, value):
        step = decode_navigation_step(value)
        if step == 0:
            return

        try:
            visible = getattr(self.song, 'visible_tracks', None)
            tracks = list(visible) if visible is not None else list(self.song.tracks)
            all_tracks = tracks + list(self.song.return_tracks) + [self.song.master_track]
            if not all_tracks:
                return
            current_track = self.song.view.selected_track

            if current_track in all_tracks:
                current_index = all_tracks.index(current_track)
                new_index = max(0, min(len(all_tracks) - 1, current_index + step))
                self.song.view.selected_track = all_tracks[new_index]
            else:
                self.song.view.selected_track = all_tracks[0]

        except Exception as e:
            logger.error("Track nav error: %s", e)

    def _on_device_nav_value(self, value):
        step = decode_navigation_step(value)
        if step == 0:
            return

        track = self._get_selected_track()
        if not track:
            return

        devices = list(getattr(track, 'devices', []))
        if not devices:
            return

        try:
            # 1. Open Device View in Ableton
            self.application.view.show_view('Detail/DeviceChain')

            # 2. Get currently selected device (select first device if none is selected)
            selected_device = getattr(track.view, 'selected_device', None)
            if selected_device in devices:
                current_idx = devices.index(selected_device)
                new_idx = max(0, min(len(devices) - 1, current_idx + step))
            else:
                new_idx = 0
            target_device = devices[new_idx]

            # 3. Select device cleanly
            try:
                self.song.view.select_device(target_device)
                logger.info("Selected device: %s (%d/%d)", getattr(target_device, 'name', 'Device'), new_idx + 1, len(devices))
            except Exception as e:
                logger.error("Error in select_device: %s", e)
        except Exception as e:
            logger.error("Device nav error: %s", e)

    def _on_timeline_scrub_value(self, value):
        """
        Scrub timeline by bar increments respecting time signature numerator and denominator.
        Forward (value > 64) jumps to the start of the next bar.
        Backward (value < 64) jumps strictly to the start of the previous bar.
        Neutral (value == 64) is a no-op.
        Sets both current_song_time (active playhead position) and start_time (start marker)
        so that stopping and starting playback resumes from the selected point.
        """
        step = decode_navigation_step(value)
        if step == 0:
            return

        try:
            new_time = compute_scrub_target_time(
                self.song.current_song_time,
                step,
                self.song.signature_numerator,
                self.song.signature_denominator,
            )
            self.song.current_song_time = new_time
            self.song.start_time = new_time
            logger.info("Scrubbed to: %s", new_time)
        except Exception as e:
            logger.error("Scrub error: %s", e)

    def _on_plugin_toggle_value(self, value):
        if value == 0:
            return
        track = self._get_selected_track()
        if not track:
            return
        device = getattr(track.view, 'selected_device', None)
        if not device and getattr(track, 'devices', []):
            device = track.devices[0]

        if device and hasattr(device, 'is_editor_open'):
            try:
                curr_open = device.is_editor_open
                device.is_editor_open = not curr_open
                logger.info("Toggled device.is_editor_open to: %s for %s", not curr_open, getattr(device, 'name', 'Device'))
            except Exception as e:
                logger.error("Error setting is_editor_open: %s", e)

    def _on_device_on_off_value(self, value):
        if value == 0:
            return
        track = self._get_selected_track()
        if not track:
            return
        device = getattr(track.view, 'selected_device', None)
        if not device and getattr(track, 'devices', []):
            device = track.devices[0]

        if not device:
            return

        parameters = list(getattr(device, 'parameters', []))
        if not parameters:
            logger.warning("No parameters found on device '%s' for bypass", getattr(device, 'name', 'Device'))
            return

        try:
            on_param = None
            for p in parameters:
                orig_name = (getattr(p, 'original_name', '') or '').strip()
                p_name = (getattr(p, 'name', '') or '').strip()
                if orig_name.lower() == 'device on' or p_name.lower() == 'device on':
                    on_param = p
                    break

            if not on_param:
                logger.warning("No 'Device On' parameter found on device '%s'", getattr(device, 'name', 'Device'))
                return

            curr_val = on_param.value
            new_val = 0.0 if curr_val > 0.0 else 1.0
            on_param.value = new_val
            logger.info("Toggled Device On/Off for '%s' to %s", getattr(device, 'name', 'Device'), new_val > 0.0)
        except Exception as e:
            logger.error("Error setting Device On parameter: %s", e)

    def _on_metronome_value(self, value):
        if value == 0:
            return
        try:
            curr_val = self.song.metronome
            self.song.metronome = not curr_val
            logger.info("Toggled metronome to: %s", not curr_val)
        except Exception as e:
            logger.error("Error toggling metronome: %s", e)

    def _get_master_mono_parameter(self, log_missing=True):
        try:
            devices = deque(self.song.master_track.devices)
            fallback = None
            while devices:
                device = devices.popleft()
                if device.can_have_chains:
                    for chain in device.chains:
                        devices.extend(chain.devices)

                name = device.name.strip().lower()
                preferred = name in ('master mono', 'master_mono')
                if not preferred and 'utility' not in name and device.class_name.lower() != 'utility':
                    continue

                for parameter in device.parameters:
                    if 'mono' in (parameter.name.lower(), parameter.original_name.lower()):
                        if preferred:
                            return parameter
                        if fallback is None:
                            fallback = parameter
                        break

            if fallback is None and log_missing:
                logger.warning("No Utility with a Mono parameter found on Master track")
            return fallback
        except Exception as e:
            if log_missing:
                logger.error("Error finding Master Mono parameter: %s", e)
            return None

    def publish_master_mono_status(self):
        path = self._mono_status_path
        now = time.monotonic()
        if path is None or now < self._next_mono_status_check:
            return
        self._next_mono_status_check = now + 0.25

        active = False
        try:
            parameter = self._get_master_mono_parameter(log_missing=False)
            if parameter and parameter.value > 0:
                device = parameter.canonical_parent
                active = device.is_active
                chain = device.canonical_parent
                while active and isinstance(chain, Live.Chain.Chain):
                    active = not (chain.mute or chain.muted_via_solo)
                    chain = chain.canonical_parent.canonical_parent
        except (RuntimeError, ValueError):
            active = False

        if active == self._published_mono_status:
            return
        try:
            if active:
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix('.tmp')
                temporary.write_text('MONO', encoding='utf-8')
                temporary.replace(path)
            else:
                path.unlink(missing_ok=True)
            self._published_mono_status = active
        except OSError:
            logger.warning("Could not update the Main Mono indicator")
            self._next_mono_status_check = now + 2

    def _on_master_mono_value(self, value):
        if value == 0:
            return
        try:
            mono_param = self._get_master_mono_parameter()
            if not mono_param:
                return

            curr_val = mono_param.value
            new_val = 0.0 if curr_val > 0.0 else 1.0
            mono_param.value = new_val
            logger.info("Toggled Master Mono to %s (CC 102 value: %d)", "ON" if new_val > 0.0 else "OFF", value)
        except Exception as e:
            logger.error("Error toggling Master Mono: %s", e)

    def _on_monitoring_mode_value(self, value):
        if value == 0:
            return
        try:
            track = self._get_selected_track()
            if not track or not hasattr(track, 'monitoring_state'):
                return

            curr_state = track.monitoring_state
            if curr_state == MONITORING_IN:
                next_state = MONITORING_AUTO
            elif curr_state == MONITORING_AUTO:
                next_state = MONITORING_OFF
            else:
                next_state = MONITORING_IN

            track.monitoring_state = next_state

            state_names = {MONITORING_IN: 'IN', MONITORING_AUTO: 'AUTO', MONITORING_OFF: 'OFF'}
            logger.info("Cycled track '%s' monitoring_state from %s (%s) to %s (%s)",
                        getattr(track, 'name', 'Track'),
                        state_names.get(curr_state, str(curr_state)), curr_state,
                        state_names.get(next_state, str(next_state)), next_state)
        except Exception as e:
            logger.error("Error cycling track monitoring mode: %s", e)
