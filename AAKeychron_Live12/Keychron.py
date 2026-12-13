from __future__ import absolute_import, print_function, unicode_literals

import Live
from ableton.v2.control_surface import ControlSurface, MIDI_CC_TYPE
from ableton.v2.control_surface.elements import EncoderElement, ButtonElement
from .KeychronControlComponent import KeychronControlComponent

# MIDI Channel 16 (0-indexed 15 in Live framework)
MIDI_CHANNEL = 15

# CC Assignments matching keychron_midi_bridge
CC_VOLUME = 80
CC_PAN = 85
CC_TRACK_NAV = 86
CC_DEVICE_NAV = 88
CC_PLUGIN_TOGGLE = 81
CC_DEVICE_ON_OFF = 87
CC_TIMELINE_SCRUB = 89
CC_CLIP_GAIN = 90
CC_METRONOME = 101
CC_MASTER_MONO = 102
CC_MONITORING_MODE = 103
CC_CUE_VOLUME = 104

# NumPad 1-9 Locators (CC 91 to 99)
LOCATOR_CCS = [91, 92, 93, 94, 95, 96, 97, 98, 99]

class Keychron(ControlSurface):
    """
    Keychron K17 Max MIDI Control Surface Script for Ableton Live 12.
    """

    def __init__(self, c_instance, *a, **k):
        super(Keychron, self).__init__(c_instance, *a, **k)

        with self.component_guard():
            # Setup Encoders (Relative Binary Offset mode)
            self._encoder_volume = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_VOLUME,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Volume_Encoder'
            )

            self._encoder_pan = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_PAN,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Pan_Encoder'
            )

            self._encoder_track_nav = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_TRACK_NAV,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Track_Nav_Encoder'
            )

            self._encoder_device_nav = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_DEVICE_NAV,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Device_Nav_Encoder'
            )

            self._encoder_timeline_scrub = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_TIMELINE_SCRUB,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Timeline_Scrub_Encoder'
            )

            self._encoder_cue_volume = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_CUE_VOLUME,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Cue_Volume_Encoder'
            )

            self._encoder_clip_gain = EncoderElement(
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_CLIP_GAIN,
                Live.MidiMap.MapMode.relative_binary_offset,
                name='Keychron_Clip_Gain_Encoder'
            )

            # Setup Button for Plugin Window Control
            self._button_plugin_toggle = ButtonElement(
                True,
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_PLUGIN_TOGGLE,
                name='Keychron_Plugin_Toggle_Button'
            )

            # Setup Button for Device On/Off (Bypass A/B)
            self._button_device_on_off = ButtonElement(
                True,
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_DEVICE_ON_OFF,
                name='Keychron_Device_On_Off_Button'
            )

            # Setup Button for Metronome Toggle (F14)
            self._button_metronome = ButtonElement(
                True,
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_METRONOME,
                name='Keychron_Metronome_Button'
            )

            # Setup Button for Master Mono Control (F15)
            self._button_master_mono = ButtonElement(
                True,
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_MASTER_MONO,
                name='Keychron_Master_Mono_Button'
            )

            # Setup Button for Monitoring Mode (Ctrl + Cmd + F18 Click)
            self._button_monitoring_mode = ButtonElement(
                True,
                MIDI_CC_TYPE,
                MIDI_CHANNEL,
                CC_MONITORING_MODE,
                name='Keychron_Monitoring_Mode_Button'
            )

            # Setup Buttons for NumPad 1-9 Locators
            self._locator_buttons = [
                ButtonElement(
                    True,
                    MIDI_CC_TYPE,
                    MIDI_CHANNEL,
                    cc,
                    name=f'Keychron_Locator_{idx + 1}_Button'
                ) for idx, cc in enumerate(LOCATOR_CCS)
            ]

            # Initialize and connect Control Component
            self._control = KeychronControlComponent()
            self._control.name = 'Keychron_Control'
            self._control.set_volume_encoder(self._encoder_volume)
            self._control.set_pan_encoder(self._encoder_pan)
            self._control.set_cue_volume_encoder(self._encoder_cue_volume)
            self._control.set_clip_gain_encoder(self._encoder_clip_gain)
            self._control.set_track_nav_encoder(self._encoder_track_nav)
            self._control.set_device_nav_encoder(self._encoder_device_nav)
            self._control.set_timeline_scrub_encoder(self._encoder_timeline_scrub)
            self._control.set_plugin_toggle_button(self._button_plugin_toggle)
            self._control.set_device_on_off_button(self._button_device_on_off)
            self._control.set_metronome_button(self._button_metronome)
            self._control.set_master_mono_button(self._button_master_mono)
            self._control.set_monitoring_mode_button(self._button_monitoring_mode)
            self._control.set_locator_buttons(self._locator_buttons)
            self._control.set_enabled(True)

        self.show_message("Keychron K17 Max Control Surface Initialized")

    def update_display_hook(self):
        super(Keychron, self).update_display_hook()
        if hasattr(self, '_control'):
            self._control.publish_master_mono_status()
