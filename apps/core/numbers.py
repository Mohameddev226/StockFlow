import re


class Numbered:
    """Gives a document a readable number made from its key, such as SAL-00012."""

    prefix = ""

    @property
    def number(self):
        return f"{self.prefix}-{self.pk or 0:05}"

    @classmethod
    def key_from(cls, text):
        """The key in "SAL-00012", "sal 12" or "12", or None."""
        match = re.fullmatch(rf"(?:{cls.prefix}[\s-]*)?0*(\d{{1,18}})", text.strip(), re.I)
        return int(match[1]) if match else None
