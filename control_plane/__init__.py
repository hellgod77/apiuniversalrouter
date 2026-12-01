"""Tank v15 control-plane singleton."""

from .app import CONTROL_VERSION, ControlPlane


control_plane = ControlPlane()

__all__ = ["CONTROL_VERSION", "ControlPlane", "control_plane"]
