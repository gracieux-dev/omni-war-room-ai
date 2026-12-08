import re

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$])")


def md_escape(text: str) -> str:
    """Échappe le texte venu des pages concurrentes avant de l'afficher en markdown."""
    return _MD_SPECIAL.sub(r"\\\1", text)
