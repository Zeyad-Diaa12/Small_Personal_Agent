"""Tier 1 watch checks and the anti-nagging gate (ADR-0060)."""

from spa_core.services.sensors.base import Reading, Sensor, SensorError, TargetRefused
from spa_core.services.sensors.fs_sensor import FolderSensor
from spa_core.services.sensors.gate import NoticeGate, Verdict, in_quiet_hours
from spa_core.services.sensors.http_sensor import Fetched, PageSensor
from spa_core.services.sensors.mcp_sensor import McpSensor
from spa_core.services.sensors.schedule_sensor import ScheduleSensor
from spa_core.services.sensors.spa_sensor import SPA_EVENTS, SpaEvents, SpaSensor

__all__ = [
    "SPA_EVENTS",
    "Fetched",
    "FolderSensor",
    "McpSensor",
    "NoticeGate",
    "PageSensor",
    "Reading",
    "ScheduleSensor",
    "Sensor",
    "SensorError",
    "SpaEvents",
    "SpaSensor",
    "TargetRefused",
    "Verdict",
    "in_quiet_hours",
]
