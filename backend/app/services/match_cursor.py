"""Maç listesi imleci (api_contract §2/§3 sayfalı uçlar): base64url(JSON [played_at, match_id]).

`GET /players/{id}/matches` ve `GET /matches?paged=1` TEK bu kodlamayı paylaşır.
Süzgeçli geçmiş imleciyle (`match_history.encode_cursor`) aynı kodlama ailesidir:
parametresiz istekte o da yalın `[played_at, match_id]` listesini üretir.
"""
from __future__ import annotations

import base64
import binascii
import json

from fastapi import HTTPException


def encode_match_cursor(played_at: str, match_id: int) -> str:
    raw = json.dumps([played_at, match_id], separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_match_cursor(cursor: str) -> tuple[str, int]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        played_at, match_id = json.loads(raw)
        if not (isinstance(played_at, str) and isinstance(match_id, int)
                and not isinstance(match_id, bool)):
            raise ValueError
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Geçersiz imleç.") from None
    return played_at, match_id
