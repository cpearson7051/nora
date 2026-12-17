"""Discord moderation watch: Nora tells you who joined and who is out of line, and asks before acting.

Layout:
  rules.py    mechanical checks (new accounts, join raids, floods, mass mentions, invite links)
  checker.py  the abuse check: a batch of messages in, one schema-constrained 9B call, verdicts out
  store.py    what was flagged and what was done about it (data/modwatch.db)
  watch.py    ties those together and decides what becomes an alert; knows nothing of Discord
  bot.py      the Discord side: events in, alerts out with Kick / Timeout / Delete / Dismiss buttons

Messages from Discord never reach Nora's chat brain or her tools. The only model call made over them is
the abuse check, which has no tools and can only answer in the schema.
"""
