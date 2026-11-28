"""The licence policy of the third-party notices: no GPL-only component (docs/ai/plans/m8.md, M8.3).

Used by `scripts/build_desktop_notices_entries.py`. A licence expression passes when at least
one of its alternatives contains no GPL or AGPL licence: the expression is parsed with
parentheses grouping, AND binding tighter than OR and WITH staying with its licence, so
`GPL-2.0-only AND (MIT OR BSD-3-Clause)` fails while `GPL-2.0-or-later OR Apache-2.0` passes.
Licence names as rpm, Debian and package metadata write them are understood: SPDX identifiers
and old Fedora names (`GPLv2+`), the lower-case `and`/`or` of rpm and Debian, a bare comma as
AND, Debian's comma before an operator as that operator at the lowest precedence (DEP-5: "A, and
B or C" is "A and (B or C)"), "or later" and its variants (`GNU General Public License v3 or
later (GPLv3+)`, `GPLv2 or any later version`, `GPLv2 or higher`) and a version after a comma
(`Apache License, Version 2.0`) as part of the licence's name, and the spelled-out names (`GNU
Affero General Public License v3`, `GNU Public License v2`). The LGPL (the Lesser or Library
General Public License) is not the GPL. An alternative that is no free licence is never
GPL-free: a bare version (`GPL v2 or v3`, `version 3 of the License`), a commercial or
proprietary licence. An expression that cannot be parsed passes only when no GPL, commercial or
proprietary licence appears in it at all. Standard library only.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

# "or later" and its variants, which belong to the licence before them rather than separating alternatives.
OR_LATER = re.compile(
    r"\s+or\s+(?:\(at\s+your\s+option\)\s+)?(?:any\s+)?(?:later|newer|higher|greater|above)(?:\s+version)?\b",
    re.IGNORECASE,
)
# A comma before a version ("Apache License, Version 2.0"), which joins the version to the name before it.
COMMA_VERSION = re.compile(r",\s*(?=v(?:ersion)?\s*[\d.])", re.IGNORECASE)
# A comma before an operator (Debian's "GPL-2+ or Academic, and Expat"): that operator at the lowest precedence.
COMMA_OPERATOR = re.compile(r",\s*(and|or)\b", re.IGNORECASE)
# A name that is only a version (the "v3" of "GPL v2 or v3", "version 3 of the License"), which names no licence.
VERSION_ONLY = re.compile(r"(v(ersion)?\s*)?[\d.]+\+?(-or-later)?(\s+of\s+the\s+licen[cs]e)?", re.IGNORECASE)
# Licences that are not free software licences: an alternative under one is never GPL-free.
NOT_FREE = re.compile(r"\b(commercial|proprietary)\b", re.IGNORECASE)
# A GPL or AGPL licence by abbreviation (`GPL-2.0-only`, `GPL-2+`, `AGPL-3.0`; never `LGPL`).
GPL_ABBREVIATION = re.compile(r"\bA?GPL", re.IGNORECASE)
# A GPL or AGPL licence by its spelled-out name, also the loose "GNU Public License" (the Lesser and Library GPL are the LGPL).
GPL_NAME = re.compile(
    r"(?<!lesser )(?<!library )general\s+public\s+licen[cs]e|GNU\s+Public\s+Licen[cs]e", re.IGNORECASE
)
# The tokens of an expression: Debian's comma operators, parentheses, a bare comma, and the words of a licence name.
TOKENS = re.compile(r",AND|,OR|\(|\)|,|[^\s(),]+")
# The operators by their upper-case spelling.
AND, OR, WITH = "AND", "OR", "WITH"
# Debian's comma operators, which bind loosest.
COMMA_AND, COMMA_OR = ",AND", ",OR"
# Tokens that end a licence name.
OPERATORS = frozenset((AND, OR, WITH, COMMA_AND, COMMA_OR, ",", "(", ")"))


class ExpressionError(ValueError):
    """The expression is not well-formed (unbalanced parentheses, an operator without operands)."""


def is_free_of_gpl(licence: str) -> bool:
    """Return whether one licence name is a free licence other than the GPL or AGPL.

    A bare version names no licence, and a commercial or proprietary licence is no free one.
    """
    bare = VERSION_ONLY.fullmatch(licence.strip()) is not None
    return not (bare or NOT_FREE.search(licence) or is_gpl(licence))


def is_gpl(licence: str) -> bool:
    """Return whether one licence name (an exception included) is a GPL or AGPL licence."""
    abbreviated = GPL_ABBREVIATION.search(licence) is not None
    return abbreviated or GPL_NAME.search(licence) is not None


@dataclass
class Parser:
    """A recursive-descent parser of a licence expression that answers whether some alternative is GPL-free."""

    tokens: Sequence[str]
    position: int = 0

    def comma_free(self) -> bool:
        """Parse `alternatives ((, and | , or) alternatives)*`, Debian's loosest operators; return whether it is GPL-free."""
        free = self.any_free()
        while self._peek() in {COMMA_AND, COMMA_OR}:
            both = self._take() == COMMA_AND
            right = self.any_free()
            free = (free and right) if both else (free or right)
        return free

    def any_free(self) -> bool:
        """Parse `term (OR term)*`; return whether at least one alternative is GPL-free."""
        free = self._all_free()
        while self._peek() == OR:
            self._take()
            # Both sides are parsed whatever the left side says.
            right = self._all_free()
            free = free or right
        return free

    def finish(self) -> None:
        """Raise when tokens are left after the expression."""
        if self.position != len(self.tokens):
            msg = f"unexpected {self.tokens[self.position]!r}"
            raise ExpressionError(msg)

    def _peek(self) -> str | None:
        if self.position >= len(self.tokens):
            return None
        token = self.tokens[self.position]
        return token.upper() if token.upper() in OPERATORS else token

    def _take(self) -> str:
        token = self.tokens[self.position]
        self.position += 1
        return token

    def _all_free(self) -> bool:
        """Parse `factor ((AND | ,) factor)*`; return whether every part is GPL-free."""
        free = self._factor()
        while self._peek() in {AND, ","}:
            self._take()
            right = self._factor()
            free = free and right
        return free

    def _factor(self) -> bool:
        """Parse `( expression )` or a licence name with its optional `WITH` exception."""
        if self._peek() == "(":
            self._take()
            free = self.comma_free()
            if self._peek() != ")":
                msg = "unbalanced parentheses"
                raise ExpressionError(msg)
            self._take()
            return free
        name = self._name()
        if self._peek() == WITH:
            self._take()
            self._name()
        return is_free_of_gpl(name)

    def _name(self) -> str:
        words = []
        while self._peek() is not None and self._peek() not in OPERATORS:
            words.append(self._take())
        if not words:
            msg = "an operator without a licence"
            raise ExpressionError(msg)
        return " ".join(words)


def _comma_operator(match: re.Match[str]) -> str:
    """Return Debian's comma operator as one token (`,AND`, `,OR`)."""
    return f" ,{match.group(1).upper()} "


def has_gpl_free_alternative(expression: str) -> bool:
    """Return whether at least one alternative of the expression contains no GPL or AGPL licence."""
    named = COMMA_VERSION.sub(" ", OR_LATER.sub("-or-later", expression))
    joined = COMMA_OPERATOR.sub(_comma_operator, named)
    parser = Parser(TOKENS.findall(joined))
    try:
        free = parser.comma_free()
        parser.finish()
    except (ExpressionError, IndexError):
        return not (is_gpl(joined) or NOT_FREE.search(joined))
    return free
