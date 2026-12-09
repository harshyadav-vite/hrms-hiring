"""Counts of what a seed run made and what it found already there (runs-twice, brief C2)."""

from __future__ import annotations

from collections import defaultdict


class Tally:
    def __init__(self) -> None:
        self._rows: dict[str, dict[str, list[int]]] = defaultdict(
            lambda: defaultdict(lambda: [0, 0])
        )

    def created(self, company: str, what: str, n: int = 1) -> None:
        self._rows[company][what][0] += n

    def existing(self, company: str, what: str, n: int = 1) -> None:
        self._rows[company][what][1] += n

    def total_created(self) -> int:
        return sum(c for rows in self._rows.values() for c, _e in rows.values())

    def total_existing(self) -> int:
        return sum(e for rows in self._rows.values() for _c, e in rows.values())

    def companies(self) -> list[str]:
        return list(self._rows)

    def rows(self, company: str) -> list[tuple[str, int, int]]:
        return [(what, c, e) for what, (c, e) in self._rows[company].items()]

    def as_dict(self) -> dict:
        return {
            co: {w: {"created": c, "existing": e} for w, c, e in self.rows(co)} for co in self._rows
        }
