"""Alias module for opening announcements (报幕回执).

Canonical implementation: :mod:`domain.opening`.
"""
from domain.opening import *  # noqa: F401,F403
from domain.opening import (  # noqa: F401
    plan_opening,
    announce_opening,
    announce,
    report_announcement,
    inspect_opening,
    inspect_announcement,
    announcement_result,
    receive_cancellation,
    available,
)
