"""Zero-dependency SQLite FTS5 searchable transcript database for media-intel-toolkit."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mediaintel.subtitles import SubtitleCue


class TranscriptIndex:
    """Lightweight SQLite FTS5 index for timestamped subtitle/transcript search."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._conn = sqlite3.connect(str(db_path))
        self._conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS transcript_cues USING fts5(
                media_id UNINDEXED,
                cue_index UNINDEXED,
                start_s UNINDEXED,
                end_s UNINDEXED,
                text
            )
            """
        )
        self._conn.commit()

    def index_cues(self, media_id: str, cues: list[SubtitleCue]) -> int:
        rows = [(media_id, c.index, c.start_s, c.end_s, c.text) for c in cues]
        self._conn.executemany(
            "INSERT INTO transcript_cues (media_id, cue_index, start_s, end_s, text) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        self._conn.commit()
        return len(rows)

    def search(self, query: str, *, limit: int = 20) -> list[dict]:
        cur = self._conn.execute(
            """
            SELECT media_id, cue_index, start_s, end_s, text, bm25(transcript_cues) AS rank
            FROM transcript_cues
            WHERE transcript_cues MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (query, limit),
        )
        return [
            {
                "media_id": r[0],
                "cue_index": int(r[1]),
                "start_s": float(r[2]),
                "end_s": float(r[3]),
                "text": r[4],
                "bm25": round(float(r[5]), 6),
            }
            for r in cur.fetchall()
        ]

    def close(self) -> None:
        self._conn.close()
