from nora.parsers.base import Parser


class EmotionParser(Parser):
    """Detects emotional tone, urgency, and conversational energy."""
    name = "emotion"
