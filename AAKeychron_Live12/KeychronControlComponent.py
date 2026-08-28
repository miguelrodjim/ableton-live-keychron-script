from __future__ import absolute_import, print_function, unicode_literals

import logging
import Live
from ableton.v2.control_surface import Component

logger = logging.getLogger(__name__)

class KeychronControlComponent(Component):
    """
    100% Pure Python MIDI Control Component for Keychron K17 Max:
    - Normal Knob: Track Navigation & Selection (Pure MIDI CC 86)
    - CTRL + Knob: Device / Plugin Navigation (Selects & highlights devices via CC 88)
    - CMD + Knob: Selected Track Volume (~0.5 dB steps)
    - CMD + Shift + Knob: Selected Track Pan (5 points steps)
    - Click: Direct Native Toggle Plugin Window (is_editor_open via CC 81)
    - Shift + Click: Direct Native Device On/Off / Bypass A-B (is_active via CC 87)
    - NumPad 1-9: Cubase-style Cue Point / Marker Jump (CC 91-99)
    """

    def __init__(self, *a, **k):
        super(KeychronControlComponent, self).__init__(*a, **k)
        self._volume_encoder = None
        self._pan_encoder = None
        self._track_nav_encoder = None
        self._device_nav_encoder = None
        self._timeline_scrub_encoder = None
        self._plugin_toggle_button = None
        self._device_on_off_button = None
        self._locator_buttons = []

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

    def set_locator_buttons(self, buttons):
        for idx, btn in enumerate(self._locator_buttons):
            if btn:
                btn.remove_value_listener(self._make_locator_listener(idx))
        self._locator_buttons = buttons or []
        for idx, btn in enumerate(self._locator_buttons):
            if btn:
                btn.add_value_listener(self._make_locator_listener(idx))

    def _make_locator_listener(self, index):
        def listener(value):
            if value > 0:
                self._jump_to_locator(index)
        return listener

    def _jump_to_locator(self, index):
        try:
            cue_points = list(self.song.cue_points)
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
        track = self._get_selected_track()
        if not track or not hasattr(track, 'mixer_device') or not track.mixer_device:
            return
            
        vol_param = track.mixer_device.volume
        if not vol_param:
            return
            
        delta_val = value - 64
        # 0.0125 gives ~0.5 dB increments
        delta = delta_val * 0.0125
        
        try:
            new_val = max(0.0, min(1.0, vol_param.value + delta))
            vol_param.value = new_val
        except Exception:
            pass

    def _on_pan_value(self, value):
        track = self._get_selected_track()
        if not track or not hasattr(track, 'mixer_device') or not track.mixer_device:
            return
            
        pan_param = track.mixer_device.panning
        if not pan_param:
            return
            
        delta_val = value - 64
        # 0.10 gives exact 5 points increments (-50 to +50)
        delta = delta_val * 0.10
        
        try:
            new_val = max(-1.0, min(1.0, pan_param.value + delta))
            pan_param.value = new_val
        except Exception:
            pass

    def _on_track_nav_value(self, value):
        step = 1 if value > 64 else -1
        try:
            all_tracks = list(self.song.tracks) + list(self.song.return_tracks) + [self.song.master_track]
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
        track = self._get_selected_track()
        if not track:
            return

        devices = list(getattr(track, 'devices', []))
        if not devices:
            return

        try:
            # 1. Open Device View in Ableton
            self.application.view.show_view('Detail/DeviceChain')
            
            # 2. Get currently selected device
            selected_device = getattr(track.view, 'selected_device', None)
            if selected_device in devices:
                current_idx = devices.index(selected_device)
            else:
                current_idx = 0

            step = 1 if value > 64 else -1
            new_idx = max(0, min(len(devices) - 1, current_idx + step))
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
        try:
            bar_length = float(self.song.signature_numerator)
            delta = bar_length if value > 64 else -bar_length
            
            new_time = max(0.0, self.song.current_song_time + delta)
            self.song.current_song_time = new_time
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
            
        if device and getattr(device, 'parameters', []):
            try:
                # Parameter 0 is always 'Device On' across all Ableton and VST devices
                on_param = None
                for p in device.parameters:
                    if getattr(p, 'original_name', '') == 'Device On' or getattr(p, 'name', '') == 'Device On':
                        on_param = p
                        break
                if not on_param:
                    on_param = device.parameters[0]
                
                curr_val = on_param.value
                new_val = 0.0 if curr_val > 0.0 else 1.0
                on_param.value = new_val
                logger.info("Toggled Device On/Off for '%s' to %s", getattr(device, 'name', 'Device'), new_val > 0.0)
            except Exception as e:
                logger.error("Error setting Device On parameter: %s", e)
