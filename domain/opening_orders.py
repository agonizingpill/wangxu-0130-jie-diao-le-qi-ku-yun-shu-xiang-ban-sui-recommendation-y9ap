"""Alias module matching the freight-order naming for opening shows.

Canonical implementation: :mod:`domain.opening`.
"""
from domain.opening import *  # noqa: F401,F403
from domain.opening import (  # noqa: F401
    plan_opening,
    announce_opening as dispatch_opening_order,
    inspect_opening as inspect_opening_order,
    receive_cancellation as cancel_opening_order,
    register_program,
    catalog_view,
    available,
)
