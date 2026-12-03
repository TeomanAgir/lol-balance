"""Yönetim komutları (GÖREV 39; GÖREV 41 dilim C).

    python -m app.cli create-sysadmin --email E [--group G --player-id N]

auth_contract §5.2 "İlk sistem yöneticisi": pod içinde bir kez çalıştırılır.
Hesabı ŞİFRESİZ oluşturur (`is_sysadmin=1`) ve şifre belirleme (sıfırlama)
bağlantısını konsola basar. Sistem yöneticisi atamanın başka yolu yoktur.
Bağlantı yalnız stdout'a yazılır; log'a yazılmaz.

`--group` ve `--player-id` İSTEĞE BAĞLIDIR — ikisi birlikte verilir ya da hiçbiri:
- Verilirse hesap o gruptaki oyuncunun puuid'sine bağlanır (oyuncunun puuid'i
  olmalı ve başka hesaba bağlı olmamalı).
- Verilmezse hesap puuid BAĞI OLMADAN oluşturulur (sıfırdan kurulum: GÖREV 41
  sonrası boş sistemde oyuncu satırı ancak bir admin onayıyla açılabildiği
  için). Süper yönetici her grubun örtük üyesi/adminidir, gönderimleri
  onaylayabilir; kendi oyuncusunu sonradan normal davet akışıyla (oturum
  açıkken davet kabulü) bağlar. Bağsız süper yönetici maç GÖNDEREMEZ
  (admin_contract §4.1 — gönderen maçta olmalı; istisna yok).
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


GROUP_PLAYER_PAIR = "--group ve --player-id birlikte verilmeli (ya da hiçbiri)."


def create_sysadmin(email_raw: str, group_name: Optional[str] = None,
                    player_id: Optional[int] = None,
                    out: Optional[TextIO] = None) -> int:
    """Hesabı oluşturur (grup + oyuncu verildiyse bağlar); bağlantıyı `out`'a
    yazar. Hesap id'sini döner."""
    out = out if out is not None else sys.stdout
    settings = get_settings()
    email = accounts.normalize_email(email_raw)
    if email is None:
        raise CliError("Geçerli bir e-posta adresi verin.")
    if (group_name is None) != (player_id is None):
        raise CliError(GROUP_PLAYER_PAIR)

    puuid: Optional[str] = None
    if group_name is not None:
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
        puuid = player.puuid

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
                if puuid is not None:
                    conn.execute(
                        "INSERT INTO account_links (account_id, puuid) VALUES (?, ?)",
                        (account_id, puuid),
                    )
                token, expires = accounts.create_reset(conn, account_id)
        except sqlite3.IntegrityError as exc:
            if "account_links" in str(exc):
                raise CliError(membership.REASON_LINKED) from None
            raise CliError("Bu e-postayla zaten bir hesap var.") from None
    finally:
        conn.close()

    print(f"Sistem yöneticisi oluşturuldu (profile_id={account_id}).", file=out)
    if puuid is None:
        print("Hesap bir oyuncuya bağlı DEĞİL: kendi oyuncunu sonradan davet "
              "bağlantısıyla (oturum açıkken) bağlayabilirsin; bağ olmadan maç "
              "gönderilemez.", file=out)
    print("Şifre belirleme bağlantısı (tek kullanımlık, "
          f"son geçerlilik {accounts.api_time(expires)}):", file=out)
    print(accounts.reset_url(settings, token), file=out)
    return account_id


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser(
        "create-sysadmin",
        help="İlk sistem yöneticisi hesabını oluşturur.",
        description="Süper yönetici hesabını oluşturur ve şifre belirleme bağlantısını "
                    "basar. --group ve --player-id birlikte verilirse hesap o oyuncuya "
                    "bağlanır; hiçbiri verilmezse bağsız oluşturulur (sıfırdan kurulum).",
    )
    p.add_argument("--email", required=True)
    p.add_argument("--group", default=None,
                   help="İsteğe bağlı: main ya da ek grubun küçük harfli adı "
                        "(--player-id ile birlikte)")
    p.add_argument("--player-id", default=None, type=int,
                   help="İsteğe bağlı: gruptaki oyuncunun id'si (--group ile birlikte)")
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
