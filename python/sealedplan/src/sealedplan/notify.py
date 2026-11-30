"""Alerts for plans whose post-apply check needs a person to look (SPEC §8.5).

Pass a function that takes an :class:`Alert`, or one of the senders here::

    rt = Runtime(store, identity, alert=slack(os.environ["SLACK_WEBHOOK_URL"]))

An alert carries the plan hash, the action name and two counts. It never carries plan
content, observed values, field names or resource ids, which can hold sensitive data.
Look those up with ``sealedplan show <hash>``.

Alerts are sent once, after the outcome is stored. A failed alert is logged and never
changes the outcome. Alerts are not saved or retried, so one can be lost; the result
stays in the store.

A webhook URL is a secret: anyone who has it can post to the channel. Keep it out of
code. Errors raised here never include it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sealedplan.providers.http import Transport, UrllibTransport

__all__ = ["Alert", "AlertError", "slack", "teams"]

_TIMEOUT = 5.0  # seconds; the runtime waits for the alert


class AlertError(Exception):
    """An alert was not accepted. The runtime logs this message, so it holds no secrets."""


@dataclass(frozen=True)
class Alert:
    plan_hash: str
    action: str
    deviations: int  # fields or resources that differ from the plan
    unchecked: int  # resources that could not be checked

    @property
    def text(self) -> str:
        return (
            f"sealedplan: an applied plan needs review. Action: {self.action}. "
            f"Differences from the plan: {self.deviations}. "
            f"Resources not checked: {self.unchecked}. Plan: {self.plan_hash}"
        )


def slack(webhook_url: str, *, transport: Transport | None = None) -> Callable[[Alert], None]:
    """Send alerts to a Slack incoming webhook."""

    def body(alert: Alert) -> dict[str, Any]:
        # Unescaped, text such as <!channel> would notify everyone in the channel.
        text = alert.text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return {"text": text, "mrkdwn": False}

    return _webhook("Slack", webhook_url, body, transport)


def teams(webhook_url: str, *, transport: Transport | None = None) -> Callable[[Alert], None]:
    """Send alerts to a Microsoft Teams Workflows webhook.

    Use the "When a Teams webhook request is received" trigger, set so that anyone can
    call it: this sends no sign-in token. The older Office 365 connectors are retired.
    """

    def body(alert: Alert) -> dict[str, Any]:
        # A TextBlock would render Markdown; a RichTextBlock does not.
        run = {"type": "TextRun", "text": alert.text}
        card = {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard",
            "version": "1.2",
            "body": [{"type": "RichTextBlock", "inlines": [run]}],
        }
        attachment = {
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": card,
        }
        return {"type": "message", "attachments": [attachment]}

    return _webhook("Teams", webhook_url, body, transport)


def _webhook(
    name: str,
    url: str,
    body: Callable[[Alert], dict[str, Any]],
    transport: Transport | None,
) -> Callable[[Alert], None]:
    url = url.strip()  # a secret read from a file often ends in a newline
    try:
        parts = urlsplit(url)
        valid = parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"the {name} webhook URL must be an https URL")
    post = transport or UrllibTransport(timeout=_TIMEOUT)

    def send(alert: Alert) -> None:
        data = json.dumps(body(alert)).encode()
        try:
            status = post("POST", url, {"Content-Type": "application/json"}, data).status
        except Exception as exc:
            # The original message can include the URL, so keep only its type.
            error = f"{name} alert failed: {type(exc).__name__}"
        else:
            if 200 <= status < 300:
                return
            error = f"{name} alert failed: HTTP {status}"
        raise AlertError(error)

    return send
