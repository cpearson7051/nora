"""Discord moderation watch: the Discord side (embeds, buttons, who may press them)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from nora.config import DiscordConfig
from nora.modwatch.rules import ALERT
from nora.modwatch.store import ModStore

discord = pytest.importorskip("discord")
from nora.modwatch import bot as botmod  # noqa: E402
from nora.modwatch.records import Alert  # noqa: E402


def test_alerts_render_and_buttons_round_trip():
    alert = Alert("abuse", ALERT, 1, "Studio", "rin in #general", ["harassment: insult"],
                  user_id=7, user_name="rin_*x*", quote="you *idiot*\nsecond line",
                  jump_url="https://discord.com/channels/1/2/3", actions=("delete", "kick", "dismiss"))
    embed = botmod.render(alert)
    assert embed.colour.value == 0xF2C46D
    assert "<@7>" in embed.description and "rin\\_\\*x\\*" in embed.description
    assert "> you \\*idiot\\*\n> second line" in embed.description
    view = botmod.action_view(alert.actions, 1, 7, 2, 3)
    ids = [item.item.custom_id for item in view.children]
    assert ids == ["nora:delete:1:7:2:3", "nora:kick:1:7:2:3", "nora:dismiss:1:7:2:3"]
    assert botmod.action_view((), 1, 7, 2, 3) is None


def test_remaining_buttons_after_an_action():
    rows = [SimpleNamespace(children=[SimpleNamespace(custom_id=f"nora:{a}:1:7:2:3")
                                      for a in ("delete", "timeout", "kick", "dismiss")])]
    message = SimpleNamespace(components=rows)
    assert botmod.remaining_actions(message, "delete") == ["timeout", "kick", "dismiss"]
    assert botmod.remaining_actions(message, "kick") == []
    assert botmod.remaining_actions(message, "dismiss") == []


class FakeResponse:
    def __init__(self):
        self.sent = []
        self.deferred = False

    async def send_message(self, text, ephemeral=False):
        self.sent.append((text, ephemeral))

    async def defer(self):
        self.deferred = True


class FakeInteraction:
    def __init__(self, user_id, message=None):
        self.user = SimpleNamespace(id=user_id, name=f"mod{user_id}")
        self.response = FakeResponse()
        self.followups = []
        self.edits = []
        self.message = message
        self.followup = SimpleNamespace(send=self._followup)

    async def _followup(self, text, ephemeral=False):
        self.followups.append(text)

    async def edit_original_response(self, **kw):
        self.edits.append(kw)


def make_bot(**cfg):
    client = botmod.NoraDiscord(DiscordConfig(enabled=True, **cfg), ModStore(), None)
    return client


async def test_only_moderators_can_press_the_buttons():
    bot = make_bot()
    kicked = []
    member = SimpleNamespace(kick=lambda reason: _record(kicked, reason))
    guild = SimpleNamespace(id=1, owner_id=42, get_member=lambda uid: member)
    bot.get_guild = lambda gid: guild if gid == 1 else None

    stranger = FakeInteraction(5)
    await bot.handle_action(stranger, "kick", 1, 7, 0, 0)
    assert stranger.response.sent and stranger.response.sent[0][1] is True
    assert kicked == []

    embed = discord.Embed(title="rin in #general", description="harassment")
    rows = [SimpleNamespace(children=[SimpleNamespace(custom_id=f"nora:{a}:1:7:0:0") for a in ("kick", "dismiss")])]
    owner = FakeInteraction(42, SimpleNamespace(embeds=[embed], components=rows))
    await bot.handle_action(owner, "kick", 1, 7, 0, 0)
    assert kicked == ["Nora alert, approved by mod42"]
    assert owner.edits[0]["view"] is None
    assert "✔ Kicked" in owner.edits[0]["embed"].description
    assert bot.store.db.execute("SELECT action, ok FROM actions").fetchall() == [("kick", 1)]


async def test_configured_moderators_replace_the_owner():
    bot = make_bot(moderator_ids=[5])
    guild = SimpleNamespace(id=1, owner_id=42)
    assert bot.moderators(guild) == [5]
    assert make_bot().moderators(guild) == [42]


async def test_a_refusal_from_discord_is_explained():
    bot = make_bot()

    async def refuse(reason):
        raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")

    guild = SimpleNamespace(id=1, owner_id=42, get_member=lambda uid: SimpleNamespace(kick=refuse))
    bot.get_guild = lambda gid: guild
    owner = FakeInteraction(42, SimpleNamespace(embeds=[], components=[]))
    await bot.handle_action(owner, "kick", 1, 7, 0, 0)
    assert owner.edits == [] and "Kick Members" in owner.followups[0]
    assert bot.store.db.execute("SELECT ok FROM actions").fetchall() == [(0,)]


async def _record(into, value):
    into.append(value)


class FakeChannel:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    async def send(self, **kw):
        if self.fail:
            raise discord.HTTPException(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
        self.sent.append(kw)


async def test_a_flagged_join_reaches_the_alert_channel_with_a_ping():
    bot = make_bot(alert_channel_id=99, raid_joins=0)
    channel = FakeChannel()
    bot.get_guild = lambda gid: SimpleNamespace(id=1, owner_id=42)
    bot.get_channel = lambda cid: channel if cid == 99 else None
    await bot.watch.on_join(1, "Studio", 7, "zed", 600)
    (sent,) = channel.sent
    assert sent["content"] == "<@42>"
    assert sent["embed"].title == "zed joined" and "10 min" in sent["embed"].description
    assert [i.item.label for i in sent["view"].children] == ["Timeout", "Kick", "Dismiss"]


async def test_alerts_fall_back_to_dms_when_the_channel_fails():
    bot = make_bot(alert_channel_id=99, raid_joins=0)
    dm = FakeChannel()
    bot.get_guild = lambda gid: SimpleNamespace(id=1, owner_id=42)
    bot.get_channel = lambda cid: FakeChannel(fail=True)
    bot.get_user = lambda uid: dm if uid == 42 else None
    await bot.watch.on_join(1, "Studio", 7, "ana", 400 * 86400)
    (sent,) = dm.sent
    assert "content" not in sent and sent["view"] is None


async def test_no_token_means_no_watch(tmp_path):
    watch = botmod.DiscordWatch(DiscordConfig(enabled=True), None, tmp_path)
    assert watch.token() == "" and watch.start() is False
    (tmp_path / "discord-token").write_text("abc\n")
    assert watch.token() == "abc"
    await watch.stop()
