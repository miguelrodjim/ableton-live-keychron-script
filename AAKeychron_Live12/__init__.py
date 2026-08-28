from __future__ import absolute_import, print_function, unicode_literals
from .Keychron import Keychron

def create_instance(c_instance):
    """
    Creates and returns the Keychron Control Surface instance for Ableton Live 12.
    """
    return Keychron(c_instance)
