"""The Discord side: events in, alerts out, and the moderator's buttons.

Alerts go to `alert_channel_id` if set, else by DM to each moderator. Moderators are `moderator_ids`,
or the server's owner when that is empty. Only moderators can press the buttons; nothing is kicked,
timed out or deleted until one of them does.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import timedelta
from pathlib import Path

import discord

from .checker import AbuseChecker
from .records import Alert, Msg
from .rules import ALERT, URGENT
from .store import ModStore
from .watch import ModWatch

logger = logging.getLogger(__name__)

COLOURS = {URGENT: 0xFF6B7A, ALERT: 0xF2C46D}       # Night Relay danger and attention
QUIET_COLOUR = 0x9B6BFF                              # Night Relay violet
BUTTONS = {
    "delete": ("Delete message", discord.ButtonStyle.secondary),
    "timeout": ("Timeout", discord.ButtonStyle.primary),
    "kick": ("Kick", discord.ButtonStyle.danger),
    "dismiss": ("Dismiss", discord.ButtonStyle.secondary),
}
DONE = {"delete": "Message deleted", "timeout": "Timed out", "kick": "Kicked", "dismiss": "Dismissed"}
FINAL = {"kick", "dismiss"}       # after these the alert has no buttons left
CUSTOM_ID = r"nora:(?P<act>delete|timeout|kick|dismiss):(?P<g>\d+):(?P<u>\d+):(?P<c>\d+):(?P<m>\d+)"


def make_intents() -> discord.Intents:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.members = True                    # privileged: joins
    intents.guild_messages = True
    intents.message_content = True            # privileged: what people say
    intents.auto_moderation_execution = True  # what Discord's own AutoMod catches
    return intents


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def render(alert: Alert) -> discord.Embed:
    parts = []
    if alert.user_id:
        parts.append(f"<@{alert.user_id}> · `{discord.utils.escape_markdown(alert.user_name)}`")
    parts += [discord.utils.escape_markdown(line) for line in alert.lines if line]
    if alert.quote:
        quote = discord.utils.escape_markdown(_clip(alert.quote, 900))
        parts.append("\n".join("> " + line for line in quote.splitlines() or [""]))
    if alert.jump_url:
        parts.append(f"[Go to the message]({alert.jump_url})")
    embed = discord.Embed(title=_clip(alert.title, 250), description="\n".join(parts),
                          colour=COLOURS.get(alert.severity, QUIET_COLOUR))
    embed.set_footer(text=f"{alert.guild_name} · Nora")
    return embed


class ActionButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID):
    """A button that still works after Nora restarts: everything it needs is in its custom_id."""

    def __init__(self, act: str, g: int, u: int, c: int, m: int):
        label, style = BUTTONS[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"nora:{act}:{g}:{u}:{c}:{m}"))
        self.act, self.g, self.u, self.c, self.m = act, g, u, c, m

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match[str], /):
        return cls(match["act"], int(match["g"]), int(match["u"]), int(match["c"]), int(match["m"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.handle_action(interaction, self.act, self.g, self.u, self.c, self.m)


def action_view(actions, g: int, u: int, c: int, m: int) -> discord.ui.View | None:
    if not actions:
        return None
    view = discord.ui.View(timeout=None)
    for act in actions:
        view.add_item(ActionButton(act, g, u, c, m))
    return view


def remaining_actions(message: discord.Message | None, done: str) -> list[str]:
    if done in FINAL or message is None:
        return []
    acts = []
    for row in message.components:
        for child in getattr(row, "children", []):
            match = re.fullmatch(CUSTOM_ID, getattr(child, "custom_id", None) or "")
            if match and match["act"] != done:
                acts.append(match["act"])
    return acts


class NoraDiscord(discord.Client):
    def __init__(self, cfg, store: ModStore, checker: AbuseChecker | None, bus=None):
        super().__init__(intents=make_intents())
        self.cfg = cfg
        self.store = store
        self.bus = bus
        self.watch = ModWatch(cfg, store, self.send_alert, checker)
        self._automod_seen: dict[tuple, float] = {}

    async def setup_hook(self) -> None:
        self.add_dynamic_items(ActionButton)

    # -- who is who -------------------------------------------------------------

    def watching(self, guild: discord.Guild | None) -> bool:
        return guild is not None and (not self.cfg.guild_ids or guild.id in self.cfg.guild_ids)

    def moderators(self, guild: discord.Guild | None) -> list[int]:
        if self.cfg.moderator_ids:
            return list(self.cfg.moderator_ids)
        return [guild.owner_id] if guild and guild.owner_id else []

    def notice(self, text: str, severity: int = 0) -> None:
        if self.bus:
            self.bus.emit("notice", source="discord", text=text, severity=severity)

    # -- events -----------------------------------------------------------------

    async def on_ready(self) -> None:
        names = [g.name for g in self.guilds if self.watching(g)]
        logger.info("Discord watch connected as %s; watching %s", self.user, ", ".join(names) or "no servers yet")
        self.notice(f"Discord watch connected; watching {', '.join(names) or 'no servers yet'}")

    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot or not self.watching(member.guild):
            return
        age = time.time() - member.created_at.timestamp()
        await self.watch.on_join(member.guild.id, member.guild.name, member.id, self._name(member), age)

    async def on_message(self, message: discord.Message) -> None:
        msg = self._record(message)
        if msg:
            await self.watch.on_message(msg)

    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if before.content == after.content:
            return
        msg = self._record(after)
        if msg:
            msg.edited = True
            await self.watch.on_message(msg)

    async def on_automod_action(self, execution: discord.AutoModAction) -> None:
        guild = execution.guild
        if not self.watching(guild) or execution.user_id in self.moderators(guild):
            return
        # A rule with several actions (block and alert) fires once per action: report it once.
        key = (execution.rule_id, execution.user_id, execution.content)
        now = time.monotonic()
        self._automod_seen = {k: t for k, t in self._automod_seen.items() if now - t < 10}
        if key in self._automod_seen:
            return
        self._automod_seen[key] = now
        member = execution.member or guild.get_member(execution.user_id)
        name = self._name(member) if member else str(execution.user_id)
        channel = getattr(execution.channel, "name", "") if execution.channel else ""
        action = execution.action.type.name.replace("_", " ")
        await self.watch.on_automod(guild.id, guild.name, execution.user_id, name, channel,
                                    execution.content or "", execution.matched_keyword or "", action)

    def _record(self, message: discord.Message) -> Msg | None:
        guild = message.guild
        if guild is None or message.author.bot or message.webhook_id or not self.watching(guild):
            return None
        channel = message.channel
        if {channel.id, getattr(channel, "parent_id", None)} & set(self.cfg.ignore_channel_ids):
            return None
        if message.author.id in self.moderators(guild):
            return None
        content = message.clean_content
        everyone = message.mention_everyone or "@everyone" in message.content or "@here" in message.content
        joined = getattr(message.author, "joined_at", None)
        return Msg(
            guild_id=guild.id, guild_name=guild.name,
            channel_id=channel.id, channel_name=getattr(channel, "name", "") or "dm",
            message_id=message.id, author_id=message.author.id, author_name=self._name(message.author),
            content=content, ts=time.time(),
            mentions=len(message.raw_mentions) + len(message.raw_role_mentions) + (5 if everyone else 0),
            new_member=bool(joined and time.time() - joined.timestamp() < 86400),
            jump_url=message.jump_url,
        )

    @staticmethod
    def _name(user) -> str:
        display = getattr(user, "display_name", "") or user.name
        return display if display == user.name else f"{display} (@{user.name})"

    # -- alerts out -------------------------------------------------------------

    async def send_alert(self, alert: Alert) -> None:
        guild = self.get_guild(alert.guild_id)
        embed = render(alert)
        view = action_view(alert.actions, alert.guild_id, alert.user_id, alert.channel_id, alert.message_id)
        mods = self.moderators(guild)
        self.notice(alert.summary(), alert.severity)
        logger.info("Discord alert: %s", alert.summary())

        channel = await self._alert_channel()
        if channel is not None:
            ping = " ".join(f"<@{m}>" for m in mods) if alert.ping else None
            try:
                await channel.send(content=ping, embed=embed, view=view,
                                   allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
                return
            except discord.HTTPException as e:
                logger.warning("Couldn't post to the alert channel (%s); sending by DM instead", e)
        for mod_id in mods:
            try:
                user = self.get_user(mod_id) or await self.fetch_user(mod_id)
                await user.send(embed=embed, view=view)
            except discord.HTTPException as e:
                logger.warning("Couldn't DM moderator %s: %s", mod_id, e)

    async def _alert_channel(self):
        if not self.cfg.alert_channel_id:
            return None
        channel = self.get_channel(self.cfg.alert_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.cfg.alert_channel_id)
            except discord.HTTPException as e:
                logger.warning("Alert channel %s isn't reachable: %s", self.cfg.alert_channel_id, e)
                return None
        return channel

    # -- the buttons ------------------------------------------------------------

    async def handle_action(self, interaction: discord.Interaction, act: str, g: int, u: int, c: int, m: int) -> None:
        guild = self.get_guild(g)
        who = interaction.user
        if guild is None or who.id not in self.moderators(guild):
            await interaction.response.send_message("Only this server's moderators can use these buttons.",
                                                    ephemeral=True)
            return
        await interaction.response.defer()
        reason = f"Nora alert, approved by {who.name}"
        outcome = DONE[act]
        try:
            if act in ("kick", "timeout"):
                member = guild.get_member(u)
                if member is None:
                    try:
                        member = await guild.fetch_member(u)
                    except discord.NotFound:
                        member = None
                if member is None:
                    outcome = "Already gone"
                    act = "kick"     # nothing left to do to them
                elif act == "kick":
                    await member.kick(reason=reason)
                else:
                    minutes = self.cfg.timeout_minutes
                    await member.timeout(timedelta(minutes=minutes), reason=reason)
                    outcome = f"Timed out for {minutes} min"
            elif act == "delete":
                channel = guild.get_channel_or_thread(c) or await guild.fetch_channel(c)
                try:
                    await channel.get_partial_message(m).delete()
                except discord.NotFound:
                    outcome = "Message was already gone"
        except discord.Forbidden:
            self.store.add_action(g, u, act, who.id, who.name, False, "missing permission")
            await interaction.followup.send(
                "Discord refused: I need Kick Members, Timeout Members and Manage Messages, and my role has to"
                " sit above theirs in Server Settings → Roles.", ephemeral=True)
            return
        except discord.HTTPException as e:
            self.store.add_action(g, u, act, who.id, who.name, False, str(e))
            await interaction.followup.send(f"That didn't work: {e}", ephemeral=True)
            return

        self.store.add_action(g, u, act, who.id, who.name, True, outcome)
        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else discord.Embed()
        stamp = discord.utils.format_dt(discord.utils.utcnow(), "t")
        embed.description = (embed.description or "") + f"\n\n**✔ {outcome}** by {who.name} at {stamp}"
        view = action_view(remaining_actions(interaction.message, act), g, u, c, m)
        await interaction.edit_original_response(embed=embed, view=view)
        self.notice(f"{who.name}: {outcome.lower()} · {embed.title or ''}")


class DiscordWatch:
    """Runs the bot and the abuse check next to Nora; a failure here never takes Nora down."""

    def __init__(self, cfg, llm_client, data_dir: Path, bus=None):
        self.cfg = cfg
        self.data_dir = Path(data_dir)
        self.store = ModStore(self.data_dir / "modwatch.db")
        checker = AbuseChecker(llm_client, cfg.rules) if cfg.check_messages else None
        self.bot = NoraDiscord(cfg, self.store, checker, bus)
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []

    def token(self) -> str:
        if self.cfg.token:
            return self.cfg.token
        try:
            return (self.data_dir / "discord-token").read_text().strip()
        except OSError:
            return ""

    def start(self) -> bool:
        token = self.token()
        if not token:
            logger.error("discord.enabled is on but there's no bot token: put it in data/discord-token")
            return False
        self._tasks = [
            asyncio.create_task(self._run_bot(token), name="discord-bot"),
            asyncio.create_task(self.bot.watch.run(self._stop), name="discord-checks"),
        ]
        return True

    async def _run_bot(self, token: str) -> None:
        try:
            await self.bot.start(token)
        except discord.LoginFailure:
            logger.error("Discord rejected the bot token in data/discord-token")
        except discord.PrivilegedIntentsRequired:
            logger.error("Discord watch needs the Server Members and Message Content intents: turn both on under"
                         " Bot → Privileged Gateway Intents in the Discord developer portal")
        except Exception:
            logger.exception("Discord watch stopped")

    async def stop(self) -> None:
        self._stop.set()
        if not self.bot.is_closed():
            await self.bot.close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.store.close()
