"""Use-case name in node.yaml -> plugin class."""
from node.plugins.crowd import CrowdPlugin
from node.plugins.fire_smoke import FireSmokePlugin
from node.plugins.spill import SpillPlugin
from node.plugins.housekeeping import HousekeepingPlugin
from node.plugins.man_down import ManDownPlugin
from node.plugins.motion import MotionPlugin
from node.plugins.ppe import PPEPlugin
from node.plugins.test_plugin import TestPlugin
from node.plugins.worker_at_height import WorkerAtHeightPlugin

REGISTRY = {cls.name: cls for cls in (TestPlugin, MotionPlugin, CrowdPlugin, HousekeepingPlugin, PPEPlugin,
                                      ManDownPlugin, FireSmokePlugin, WorkerAtHeightPlugin, SpillPlugin)}
