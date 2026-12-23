"""Self-contained panel snapshot using the signed-off track presentation."""

from __future__ import annotations

import html
import json
from pathlib import Path

from agentpace import panel_model


def _json(value):
    return (
        json.dumps(value, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def render(result, plan):
    """Embed scheduler projections as inert JSON; never interpolate plan text as HTML."""
    model = panel_model.build(result, plan)
    template = Path(__file__).with_name("panel_template.html").read_text()
    warnings = (
        '<div class="warnbox" role="alert"><ul>'
        + "".join("<li>" + html.escape(w) + "</li>" for w in model["warnings"])
        + "</ul></div>"
        if model.get("warnings")
        else ""
    )
    template = template.replace(
        '<section class="runnow"', warnings + '<section data-role="summary" class="runnow"'
    )
    snapshot = '<script id="agentpace-state" type="application/json">' + _json(result) + "</script>"
    template = template.replace('<script id="panel-data"', snapshot + '<script id="panel-data"')
    return template.replace("__PANEL_DATA__", _json(model))
