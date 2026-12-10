"""Alias module for the opening-show (场号报幕) feature.

Canonical implementation: :mod:`domain.opening`.
"""
from domain.opening import *  # noqa: F401,F403
from domain.opening import (  # noqa: F401
    plan_opening,
    plan,
    announce_opening,
    announce,
    inspect_opening,
    inspect_show,
    show_result,
    query_show,
    receive_cancellation,
    cancel_show,
    stop_show,
    available,
    register_program,
    catalog_view,
    show_payload,
    show_key_of,
)

# 语义化别名：把“场”当作聚合根。
plan_show = plan_opening
announce_show = announce_opening
inspect_show_number = inspect_opening
stop_this_show = receive_cancellation
