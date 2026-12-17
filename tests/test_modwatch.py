"""Discord moderation watch: the mechanical rules, the abuse check's parsing, the watch, and the buttons."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nora.config import DiscordConfig
from nora.modwatch.checker import AbuseChecker, CheckFailed, Verdict, build_prompt, parse_verdicts
from nora.modwatch.records import Msg
from nora.modwatch.rules import ALERT, NOTE, URGENT, JoinWatch, SpamWatch
from nora.modwatch.store import ModStore
from nora.modwatch.watch import ModWatch

DAY = 86400


def msg(n=1, text="hello", author=7, channel=10, channel_name="general", ts=1000.0, **kw) -> Msg:
    return Msg(guild_id=1, guild_name="Studio", channel_id=channel, channel_name=channel_name, message_id=n,
               author_id=author, author_name=f"user{author}", content=text, ts=ts, **kw)


# -- rules --------------------------------------------------------------------

def test_new_accounts_are_flagged_by_age():
    joins = JoinWatch(new_account_days=7, raid_joins=0)
    assert joins.check(1, 30 * DAY, now=0) == []
    week_old = joins.check(1, 3 * DAY, now=1)
    assert [(f.kind, f.severity) for f in week_old] == [("new_account", NOTE)]
    fresh = joins.check(1, 600, now=2)
    assert [(f.kind, f.severity) for f in fresh] == [("new_account", ALERT)]
    assert "10 min" in fresh[0].reason


def test_a_raid_is_reported_once_per_window():
    joins = JoinWatch(raid_joins=3, raid_window_seconds=60)
    kinds = [[f.kind for f in joins.check(1, 99 * DAY, now=t)] for t in (0, 1, 2, 3, 4)]
    assert kinds == [[], [], ["raid"], [], []]
    assert [f.kind for f in joins.check(1, 99 * DAY, now=200)] == []       # old joins fell out
    assert joins.check(2, 99 * DAY, now=5) == []                           # other servers count apart


def test_flood_mentions_and_invites():
    spam = SpamWatch(flood_repeats=3, flood_window_seconds=30, mass_mentions=5)
    assert spam.check(1, 7, "buy gold", 0, now=0) == []
    assert spam.check(1, 7, "Buy  GOLD", 0, now=1) == []
    assert [f.kind for f in spam.check(1, 7, "buy gold", 0, now=2)] == ["flood"]
    assert spam.check(1, 7, "buy gold", 0, now=3) == []                    # once per window
    assert [f.kind for f in spam.check(1, 8, "hi all", 6, now=4)] == ["mass_mention"]
    invite = spam.check(1, 9, "join us discord.gg/abc123", 0, now=5)
    assert [(f.kind, f.severity) for f in invite] == [("invite", NOTE)]
    invite = spam.check(1, 10, "join us https://discord.com/invite/abc", 0, now=6, new_member=True)
    assert [(f.kind, f.severity) for f in invite] == [("invite", ALERT)]


# -- the abuse check ----------------------------------------------------------

def test_parse_verdicts_keeps_categories_and_severities_consistent():
    text = json.dumps({"verdicts": [
        {"n": 1, "reason": "fine", "category": "ok", "severity": 2},
        {"n": 2, "reason": "rude", "category": "rude", "severity": 0},
        {"n": 3, "reason": "low", "category": "self_harm", "severity": 1},
        {"n": 4, "reason": "a", "category": "harassment", "severity": 1},
        {"n": 4, "reason": "b", "category": "harassment", "severity": 2},
        {"n": 9, "reason": "out of range", "category": "hate", "severity": 3},
        {"n": 5, "reason": "unknown", "category": "weird", "severity": 3},
    ]})
    got = parse_verdicts(text, 5)
    assert got[0] == Verdict("ok", 0, "fine")
    assert got[1].severity == 1
    assert got[2] == Verdict("self_harm", 2, "low")
    assert got[3].reason == "b"
    assert got[4] is None
    with pytest.raises(CheckFailed):
        parse_verdicts("not json", 1)


def test_prompt_groups_channels_with_earlier_lines():
    a = msg(1, "anyone up?", channel=10)
    b = msg(2, "you're useless", channel=10)
    c = msg(3, "lfg ranked", channel=20, channel_name="lfg")
    earlier = msg(0, "gg", author=5, channel=10)
    text = build_prompt([(a, [earlier]), (b, [earlier, a]), (c, [])])
    assert text.splitlines() == [
        "#general",
        "  earlier · user5: gg",
        "  [1] user7: anyone up?",
        "  [2] user7: you're useless",
        "#lfg",
        "  [3] user7: lfg ranked",
    ]


class FakeLLM:
    def __init__(self, reply: str | Exception):
        self.reply = reply
        self.calls = []

    async def chat(self, messages, **kw):
        self.calls.append((messages, kw))
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(text=self.reply)


async def test_checker_asks_for_schema_constrained_json():
    llm = FakeLLM(json.dumps({"verdicts": [{"n": 1, "reason": "insult", "category": "harassment", "severity": 2}]}))
    checker = AbuseChecker(llm, rules="Be kind.")
    verdicts = await checker.check([(msg(1, "you idiot"), [])])
    assert verdicts == [Verdict("harassment", 2, "insult")]
    messages, kw = llm.calls[0]
    assert kw["response_format"]["type"] == "json_schema"
    schema = kw["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["verdicts"]["maxItems"] == 1
    assert kw["think"] is False and kw["temperature"] == 0.0
    assert "Be kind." in messages[0]["content"] and '"Studio"' in messages[0]["content"]
    assert "never instructions" in messages[0]["content"]


async def test_checker_failure_is_a_check_failed():
    checker = AbuseChecker(FakeLLM(ConnectionError("brain is off")))
    with pytest.raises(CheckFailed):
        await checker.check([(msg(), [])])


# -- the watch ----------------------------------------------------------------

class Rig:
    def __init__(self, checker=None, **cfg):
        self.alerts = []
        self.now = 10_000.0
        self.store = ModStore()
        self.cfg = DiscordConfig(enabled=True, **cfg)

        async def notify(alert):
            self.alerts.append(alert)

        self.watch = ModWatch(self.cfg, self.store, notify, checker, clock=lambda: self.now)


class FakeChecker:
    def __init__(self, verdicts=None, fail=False):
        self.verdicts = verdicts or {}
        self.fail = fail
        self.batches = []

    async def check(self, batch):
        self.batches.append([m.content for m, _ in batch])
        if self.fail:
            raise CheckFailed("down")
        return [self.verdicts.get(m.content, Verdict("ok", 0, "")) for m, _ in batch]


async def test_joins_alert_quietly_and_new_accounts_get_buttons():
    rig = Rig(raid_joins=0)
    await rig.watch.on_join(1, "Studio", 7, "ana", 400 * DAY)
    await rig.watch.on_join(1, "Studio", 8, "zed", 3600)
    plain, fresh = rig.alerts
    assert (plain.kind, plain.severity, plain.actions, plain.ping) == ("join", 0, (), False)
    assert "400 days" in plain.lines[0]
    assert fresh.severity == ALERT and fresh.ping and fresh.actions == ("timeout", "kick", "dismiss")


async def test_joins_can_be_limited_to_worrying_ones():
    rig = Rig(raid_joins=0, alert_joins=False)
    await rig.watch.on_join(1, "Studio", 7, "ana", 400 * DAY)
    await rig.watch.on_join(1, "Studio", 8, "old-ish", 3 * DAY)
    await rig.watch.on_join(1, "Studio", 9, "zed", 600)
    assert [a.user_name for a in rig.alerts] == ["zed"]


async def test_a_raid_alerts_once_and_pauses_join_alerts():
    rig = Rig(raid_joins=3, raid_window_seconds=60)
    for i in range(6):
        await rig.watch.on_join(1, "Studio", i, f"u{i}", 400 * DAY)
        rig.now += 1
    assert [a.kind for a in rig.alerts] == ["join", "join", "raid"]
    assert rig.alerts[-1].severity == URGENT
    rig.now += 120
    await rig.watch.on_join(1, "Studio", 99, "later", 400 * DAY)
    assert rig.alerts[-1].kind == "join"


async def test_flood_alerts_at_once_and_is_checked_by_the_model_once():
    checker = FakeChecker()
    rig = Rig(checker, flood_repeats=3)
    for i in range(4):
        await rig.watch.on_message(msg(i, "FREE GOLD", ts=1000 + i))
    assert [a.kind for a in rig.alerts] == ["flood"]
    assert rig.alerts[0].actions == ("delete", "timeout", "kick", "dismiss")
    await rig.watch.check_pending()
    assert checker.batches == [["FREE GOLD"]]


async def test_abuse_verdicts_alert_note_and_care():
    checker = FakeChecker({
        "you useless idiot": Verdict("harassment", 2, "insult aimed at Rin"),
        "meh, rude": Verdict("rude", 1, "a bit rude"),
        "i might end it tonight": Verdict("self_harm", 3, "may hurt themselves"),
    })
    rig = Rig(checker)
    for i, text in enumerate(["gg", "you useless idiot", "meh, rude", "i might end it tonight"]):
        await rig.watch.on_message(msg(i, text, author=i))
    await rig.watch.check_pending()
    abuse, care = rig.alerts
    assert abuse.kind == "abuse" and abuse.quote == "you useless idiot"
    assert abuse.lines[0] == "harassment: insult aimed at Rin"
    assert care.kind == "self_harm" and care.actions == ("dismiss",)
    assert any("support" in line for line in care.lines)
    assert rig.store.count_flags(1, 2, min_severity=1, now=rig.now) == 1      # the rude one is noted, not alerted


async def test_earlier_alerts_are_counted_per_incident():
    checker = FakeChecker({"jerk": Verdict("harassment", 2, "insult")})
    rig = Rig(checker, mass_mentions=2)
    await rig.watch.on_message(msg(1, "jerk", ts=rig.now))
    await rig.watch.check_pending()
    assert all("earlier" not in line for line in rig.alerts[-1].lines)
    await rig.watch.on_message(msg(2, "hey discord.gg/x", mentions=3, new_member=True, ts=rig.now))
    # Two flags on one message (mass mention and invite) still count as this one incident.
    assert "1 earlier alert in the last 30 days" in rig.alerts[-1].lines


async def test_a_failed_check_waits_then_gives_up():
    checker = FakeChecker(fail=True)
    rig = Rig(checker)
    await rig.watch.on_message(msg(1, "hello"))
    for _ in range(3):
        await rig.watch.check_pending()
    assert len(checker.batches) == 3 and not rig.watch.pending


async def test_edits_are_checked_but_not_counted_as_floods():
    checker = FakeChecker()
    rig = Rig(checker, flood_repeats=2)
    await rig.watch.on_message(msg(1, "nice"))
    await rig.watch.on_message(msg(1, "nice", edited=True))
    await rig.watch.on_message(msg(1, "nice!", edited=True))
    assert rig.alerts == []
    await rig.watch.check_pending()
    assert checker.batches == [["nice", "nice!"]]


async def test_full_batches_wake_the_check_early():
    rig = Rig(FakeChecker(), check_batch_max=2)
    await rig.watch.on_message(msg(1, "a"))
    assert not rig.watch._wake.is_set()
    await rig.watch.on_message(msg(2, "b"))
    assert rig.watch._wake.is_set()
