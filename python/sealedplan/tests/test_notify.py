from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from typing import Any

import pytest

from sealedplan.notify import Alert, AlertError, slack, teams
from sealedplan.providers.http import Response
from sealedplan.state import State
from test_runtime import make_env

SECRET = "T000-s3cret"
URL = f"https://hooks.example.com/services/{SECRET}"
ALERT = Alert("sha256:" + "ab" * 32, "test.set_low", 2, 1)


@dataclass
class Hook:
    """A webhook that records what it was sent."""

    status: int = 200
    error: Exception | None = None
    sent: list[tuple[str, str, Any]] = field(default_factory=list)

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> Response:
        assert headers["Content-Type"] == "application/json"
        self.sent.append((method, url, json.loads(body or b"")))
        if self.error:
            raise self.error
        return Response(self.status)


def test_slack_body() -> None:
    hook = Hook()
    slack(URL + "\n", transport=hook)(ALERT)
    assert hook.sent == [("POST", URL, {"text": ALERT.text, "mrkdwn": False})]


def test_slack_text_cannot_mention_anyone() -> None:
    hook = Hook()
    slack(URL, transport=hook)(replace(ALERT, action="<!channel> & co"))
    text = hook.sent[0][2]["text"]
    assert "&lt;!channel&gt; &amp; co" in text
    assert "<" not in text


def test_teams_body() -> None:
    hook = Hook(status=202)
    teams(URL, transport=hook)(ALERT)
    [(method, url, body)] = hook.sent
    assert (method, url, body["type"]) == ("POST", URL, "message")
    [attachment] = body["attachments"]
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert attachment["contentUrl"] is None
    assert attachment["content"]["type"] == "AdaptiveCard"
    assert attachment["content"]["body"] == [
        {"type": "RichTextBlock", "inlines": [{"type": "TextRun", "text": ALERT.text}]}
    ]


@pytest.mark.parametrize("sender", [slack, teams])
@pytest.mark.parametrize(
    "url", ["", f"http://example.com/{SECRET}", f"file:///{SECRET}", f"https://[{SECRET}"]
)
def test_url_must_be_https_and_is_not_in_the_error(sender: Callable[..., Any], url: str) -> None:
    with pytest.raises(ValueError, match="https") as caught:
        sender(url)
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize("sender", [slack, teams])
@pytest.mark.parametrize(
    ("hook", "reason"),
    [
        (Hook(status=404), "HTTP 404"),
        (Hook(status=302), "HTTP 302"),
        (Hook(error=ValueError(f"bad URL {URL}")), "ValueError"),
    ],
)
def test_failure_raises_without_the_url(
    sender: Callable[..., Any], hook: Hook, reason: str
) -> None:
    with pytest.raises(AlertError, match=reason) as caught:
        sender(URL, transport=hook)(ALERT)
    assert SECRET not in str(caught.value)
    assert caught.value.__context__ is None  # so a traceback cannot print the URL either


def test_alert_holds_only_the_hash_action_and_counts() -> None:
    assert [f.name for f in fields(Alert)] == ["plan_hash", "action", "deviations", "unchecked"]


def test_alert_after_apply_is_sent_once_the_outcome_is_stored() -> None:
    seen: list[tuple[Alert, State]] = []
    env = make_env()
    env.rt.alert = lambda a: seen.append((a, env.store.get(a.plan_hash).state))
    plan = env.propose("test.set_low")
    env.world.fail_next = "skew"
    env.rt.execute(plan.plan_hash)
    assert seen == [(Alert(plan.plan_hash, "test.set_low", 1, 0), State.APPLIED)]
    for private in ("test://", "/value"):
        assert private not in seen[0][0].text


def test_alert_when_a_resource_could_not_be_checked() -> None:
    seen: list[Alert] = []
    env = make_env(alert=seen.append)
    plan = env.propose("test.set_low")
    env.world.fail_next = "blind"
    env.rt.execute(plan.plan_hash)
    assert seen == [Alert(plan.plan_hash, "test.set_low", 0, 1)]


def test_no_alert_when_the_result_matches_or_nothing_was_applied() -> None:
    seen: list[Alert] = []
    env = make_env(alert=seen.append)
    assert env.rt.execute(env.propose("test.set_low").plan_hash).state is State.APPLIED
    failing = env.propose("test.set_low", key="a")
    env.world.fail_next = "failed"
    assert env.rt.execute(failing.plan_hash).state is State.FAILED
    assert seen == []


def test_alert_after_reconcile() -> None:
    seen: list[Alert] = []
    env = make_env(alert=seen.append)
    plan = env.propose("test.set_low")
    env.world.fail_next = "timeout"
    env.rt.execute(plan.plan_hash)
    assert seen == []  # UNKNOWN has no post-apply check yet
    env.world.put("k", 5)
    env.world.blind = True
    assert env.rt.reconcile(plan.plan_hash) is State.APPLIED
    assert seen == [Alert(plan.plan_hash, "test.set_low", 0, 1)]


@pytest.mark.parametrize(
    ("error", "reason"),
    [(AlertError("Slack alert failed: HTTP 404"), "HTTP 404"), (OSError(URL), "OSError")],
)
def test_failed_alert_is_logged_and_changes_nothing(
    caplog: pytest.LogCaptureFixture, error: Exception, reason: str
) -> None:
    def broken(alert: Alert) -> None:
        raise error

    env = make_env(alert=broken)
    plan = env.propose("test.set_low")
    env.world.fail_next = "skew"
    with caplog.at_level(logging.WARNING):
        result = env.rt.execute(plan.plan_hash)
    assert result.state is State.APPLIED
    assert len(result.deviation) == 1
    assert env.state(plan) is State.APPLIED
    assert "deviation" in env.store.post_apply_check(plan.plan_hash)
    assert reason in caplog.text
    assert plan.plan_hash in caplog.text
    assert SECRET not in caplog.text
