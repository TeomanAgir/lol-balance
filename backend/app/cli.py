"""Yönetim komutları (GÖREV 39).

    python -m app.cli create-sysadmin --email E --group G --player-id N

auth_contract §5.2 "İlk sistem yöneticisi": pod içinde bir kez çalıştırılır.
Hesabı ŞİFRESİZ oluşturur (`is_sysadmin=1`), gruptaki oyuncunun puuid'sine
bağlar ve şifre belirleme (sıfırlama) bağlantısını konsola basar. Sistem
yöneticisi atamanın başka yolu yoktur. Bağlantı yalnız stdout'a yazılır;
log'a yazılmaz.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from typing import Optional, Sequence, TextIO

from .config import get_settings
from .db import CONTROL_MIGRATIONS_DIR, connect, run_migrations
from .services import accounts, membership
from .services.passwords import UNUSABLE_PASSWORD


class CliError(Exception):
    pass


def create_sysadmin(email_raw: str, group_name: str, player_id: int,
                    out: Optional[TextIO] = None) -> int:
    """Hesabı oluşturur, bağlar; bağlantıyı `out`'a yazar. Hesap id'sini döner."""
    out = out if out is not None else sys.stdout
    settings = get_settings()
    email = accounts.normalize_email(email_raw)
    if email is None:
        raise CliError("Geçerli bir e-posta adresi verin.")
    group = settings.group_by_name(group_name)
    if group is None:
        names = ", ".join(g.public_name for g in settings.groups)
        raise CliError(f"Grup bulunamadı: {group_name!r} (tanımlı gruplar: {names}).")
    run_migrations(group.db_path)
    player = membership.group_player(group, player_id)
    if player is None:
        raise CliError(f"Oyuncu bulunamadı: {group.public_name} grubunda id={player_id}.")
    if not player.puuid:
        raise CliError(membership.REASON_NO_PUUID)

    run_migrations(settings.control_db_path, CONTROL_MIGRATIONS_DIR)
    conn = connect(settings.control_db_path)
    try:
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO accounts (email, password_hash, is_sysadmin) VALUES (?, ?, 1)",
                    (email, UNUSABLE_PASSWORD),
                )
                account_id = cur.lastrowid
                conn.execute(
                    "INSERT INTO account_links (account_id, puuid) VALUES (?, ?)",
                    (account_id, player.puuid),
                )
                token, expires = accounts.create_reset(conn, account_id)
        except sqlite3.IntegrityError as exc:
            if "account_links" in str(exc):
                raise CliError(membership.REASON_LINKED) from None
            raise CliError("Bu e-postayla zaten bir hesap var.") from None
    finally:
        conn.close()

    print(f"Sistem yöneticisi oluşturuldu (profile_id={account_id}).", file=out)
    print("Şifre belirleme bağlantısı (tek kullanımlık, "
          f"son geçerlilik {accounts.api_time(expires)}):", file=out)
    print(accounts.reset_url(settings, token), file=out)
    return account_id


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-sysadmin", help="İlk sistem yöneticisi hesabını oluşturur.")
    p.add_argument("--email", required=True)
    p.add_argument("--group", required=True, help="main ya da ek grubun küçük harfli adı")
    p.add_argument("--player-id", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == "create-sysadmin":
            create_sysadmin(args.email, args.group, args.player_id)
    except CliError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
