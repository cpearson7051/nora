from nora.parsers.base import Parser


class IntentParser(Parser):
    """Classifies intent, topic, and whether action is needed."""
    name = "intent"
