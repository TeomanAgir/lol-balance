"""Collector i18n (GÖREV 6) — docs/i18n_contract.md §1/§3/§4.

Kullanıcıya görünen TÜM print/input metinleri buradaki `msg()` üzerinden akar.
Log/debug satırları (geliştiriciye dönük) kapsam dışıdır ve İngilizce'dir.

Dil çözümü (contract §1):
- Config'de (`.env`) `LANGUAGE` alanı varsa sessizce kullanılır.
- Yoksa, sihirbazın diğer sorularından ÖNCE İngilizce sorulur:
  ``Select language / Dil secin [tr/en]: `` — geçersiz girişte aynı soru
  tekrarlanır, yanıt aynı config dosyasına yazılır (mevcut alanların yanına;
  dosya yeniden yapılandırılmaz).
- Varsayılan: ``tr``.

Sözlük kuralları (contract §4): tr/en anahtar kümeleri birebir aynı, boş değer
yok, `en` değerlerinde Türkçe'ye özgü karakter yok — `tests/test_i18n.py` zorlar.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from .config import _load_env_file, find_env_file

log = logging.getLogger("collector.i18n")

DEFAULT_LANGUAGE = "tr"
SUPPORTED_LANGUAGES = ("tr", "en")

#: Config anahtarı (.env'de mevcut alanların yanına yazılır).
LANGUAGE_KEY = "LANGUAGE"

#: Contract §1: dil bilinmeden sorulur, bu yüzden tek ve sabit metin.
LANGUAGE_PROMPT = "Select language / Dil secin [tr/en]: "

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        # -- language selection (identical in both languages by design) --
        "lang.prompt": LANGUAGE_PROMPT,
        # -- CLI banner / modes --
        "cli.banner": "LoL Balance Collector v{version} — {mode}",
        "cli.workdir": "Working folder: {path}",
        "cli.mode.setup": "setup wizard",
        "cli.mode.backfill_positions": "role backfill",
        "cli.mode.backfill_items": "item backfill",
        "cli.mode.backfill": "match history backfill",
        "cli.mode.live": "live mode",
        "cli.mode.dry_run_suffix": " (dry-run)",
        # -- argparse texts --
        "cli.description": "LoL custom match collector",
        "cli.help.backfill": "Scan match history backwards (with the roster filter)",
        "cli.help.since": "During backfill, ignore matches older than this date",
        "cli.help.dry_run": "backfill-positions / backfill-items: print what would be "
                            "sent, do not send",
        "cli.help.setup": "Re-run the setup wizard (rewrites .env)",
        "cli.help.console": "Live mode in the console, without the window "
                            "(the old no-argument behaviour)",
        "cli.since_format": "--since must be in YYYY-MM-DD format: {value}",
        # -- CLI runtime --
        "cli.setup_done": "Setup complete. To start collecting, run the program "
                          "normally (without arguments).",
        "cli.live_hint": "Open the LoL client and play custom matches — each match "
                         "is sent automatically as soon as it ends.",
        "cli.live_stop_hint": "To stop: Ctrl+C (or close the window).",
        # -- auto catch-up (limited backfill before the live loop) --
        "catchup.start": "Catching up: scanning the last {days} days of match history "
                         "(since {since}) for matches played while the collector was "
                         "closed...",
        "catchup.done": "Catch-up finished: {scanned} matches scanned, {sent} sent. "
                        "Switching to live mode.",
        "catchup.failed": "Catch-up could not be completed ({error}) - live mode starts "
                          "anyway; you can run it later with `--backfill`.",
        "cli.stopped": "Stopped.",
        "cli.press_enter": "\nPress Enter to close...",
        "cli.no_env_no_tty": "No settings file ({path}) and the setup wizard cannot "
                             "run (stdin is closed). Copy .env.example and fill it in.",
        # -- config --
        "config.missing": "Missing config: {keys}. Fill in {path} "
                          "(see collector/.env.example).",
        # -- first-run wizard --
        "wizard.title": " LoL Balance Collector — first-time setup",
        "wizard.target": "Settings will be written to: {path}",
        "wizard.enter_hint": "(Press Enter to accept the default shown in brackets.)",
        "wizard.ask_backend_url": "Backend address [{default}]: ",
        "wizard.scheme_added": "  (scheme was missing, https:// added → {url})",
        "wizard.ask_api_key": "API key (ask Teoman): ",
        "wizard.api_key_empty": "  API key cannot be empty, try again.",
        "wizard.api_key_aborted": "No API key entered, setup aborted.",
        "wizard.lol_dir_found": "LoL folder found ({source}): {path}",
        "wizard.lol_dir_confirm": "  Is this correct? [Y/n]: ",
        "wizard.lol_dir_unclear": "  (answer not understood, using the detected folder)",
        "wizard.lol_dir_manual": "  OK, enter the folder manually.",
        "wizard.lol_dir_not_found": "Could not find the LoL folder automatically.",
        "wizard.ask_lol_dir": "LoL folder (e.g. C:\\Riot Games\\League of Legends): ",
        "wizard.lol_dir_empty": "  Cannot be empty, try again.",
        "wizard.lol_dir_no_marker": "  WARNING: the folder exists but contains no marker "
                                    "like LeagueClient.exe / lockfile. Saving anyway — "
                                    "fix .env if it is wrong.",
        "wizard.lol_dir_missing": "  No such folder: {path}",
        "wizard.lol_dir_aborted": "No valid LoL folder entered, setup aborted.",
        "wizard.ask_client_id": "Device name (shown on the collector status page) "
                                "[{default}]: ",
        "wizard.saved": "Saved:",
        "wizard.saved_file": "  file        : {path}",
        "wizard.saved_language": "  LANGUAGE    : {lang}",
        "wizard.saved_backend": "  BACKEND_URL : {url}",
        "wizard.saved_api_key": "  API_KEY     : {masked}",
        "wizard.saved_lol_dir": "  LOL_DIR     : {path}",
        "wizard.saved_client_id": "  CLIENT_ID   : {client_id}",
        "wizard.fix_hint": "To fix the settings you can edit the .env file by hand "
                           "or run the program again with `--setup`.",
        # -- LOL_DIR detection source labels --
        "wizard.source.registry": "registry",
        "wizard.source.riot_metadata": "Riot metadata",
        "wizard.source.known_paths": "known paths",
        # -- .env file comments written by the wizard --
        "env.header": "# LoL Balance Collector — created by the first-run setup wizard",
        "env.comment_language": "# UI language (tr|en)",
        "env.comment_lol_dir": "# LoL install folder (the 'lockfile' appears here "
                               "while the client is running)",
        "env.comment_backend": "# Backend address (without trailing /) and the shared API key",
        "env.comment_client_id": "# Device name (shown on the collector status page)",
        "env.comment_optional": "# Optional:",
        # -- backend check --
        "check.ok_prefix": "OK  ",
        "check.fail_prefix": "ERROR  ",
        "check.ok": "Backend verified ({url}): {count} registered players.",
        "check.unreachable": "Could NOT reach the backend ({url}): {error}\n"
                             "  → Is BACKEND_URL correct, do you have an internet "
                             "connection? You can open the address in a browser to check.",
        "check.not_json": "The backend responded but not with JSON (HTTP {status}) — "
                          "BACKEND_URL may not belong to this system: {url}",
        "check.key_rejected": "API key REJECTED (HTTP {status}). "
                              "→ API_KEY in .env is wrong; ask Teoman for the correct key.",
        "check.not_found": "Address not found (HTTP 404): {url}{path}\n"
                           "  → BACKEND_URL may be wrong (it must NOT end with /api/v1).",
        "check.unexpected": "The backend returned an unexpected response "
                            "(HTTP {status}): {body}",
        # -- window (GOREV 16 phase C) --
        "gui.title": "LoL Balance Collector v{version}",
        "gui.banner": "LoL Balance Collector v{version} started.",
        "gui.first_run": "No settings file yet - the setup wizard is starting (after it, "
                         "sign in with your account).",
        "gui.unavailable": "The window could not be opened (tkinter is missing), "
                           "starting live mode in the console.",
        "gui.need_setup": "Settings are incomplete: run 'Settings' first.",
        "gui.config_error": "Settings could not be read: {error}",
        "gui.status_line": "Status: {state}   |   Last match: {match}",
        "gui.last_match_none": "-",
        "gui.status.idle": "waiting",
        "gui.status.stopping": "stopping...",
        "gui.status.stopped": "stopped",
        "gui.status.waiting_client": "waiting for the LoL client",
        "gui.status.connected": "connected to the client",
        "gui.status.catchup": "catching up (recent matches)",
        "gui.status.live": "live - watching for matches",
        "gui.status.reconnecting": "connection lost, reconnecting",
        "gui.status.backfill": "scanning match history",
        "gui.status.settings": "setup wizard",
        "gui.btn.live_start": "Start live",
        "gui.btn.live_stop": "Stop live",
        "gui.btn.backfill": "Scan matches",
        "gui.btn.settings": "Settings",
        "gui.job.name.live": "live mode",
        "gui.job.name.backfill": "match scan",
        "gui.job.name.settings": "setup",
        "gui.job.started": "{job} started.",
        "gui.job.done": "{job} finished.",
        "gui.job.failed": "{job} failed: {error}",
        "gui.live.stopping": "Stop requested, the live loop is winding down...",
        "gui.backfill.no_lockfile": "The LoL client does not seem to be running "
                                    "(no lockfile in {path}). Open the client, or fix "
                                    "the LoL folder in Settings.",
        "gui.dry_run.cancelled": "Cancelled, nothing was sent.",
        "gui.summary.backfill": "{scanned} matches scanned, {customs} customs, "
                                "{sent} sent, {errors} errors",
        "gui.update.banner": "New version {version} is available - Download",
        "gui.update.button": "Download",
        "gui.update.open_failed": "Could not open the browser ({error}). "
                                  "Download address: {url}",
        "gui.wizard.title": "Collector setup",
        "gui.wizard.cancelled": "Setup cancelled, settings were not changed.",
        "gui.close.title": "Close?",
        "gui.close.question": "{job} is still running. Stop it and close the window?",
        # -- multiple groups (GOREV 36) --
        "cli.groups": "Groups: {groups}",
        "cli.groups_selected": " (selected)",
        "groups.default_label": "Group {number}",
        "groups.error.label_empty": "The group name cannot be empty.",
        "groups.error.label_too_long": "The group name can be at most {max} characters.",
        "groups.error.label_taken": "There is already a group called \"{label}\".",
        "groups.error.key_empty": "The API key cannot be empty.",
        "groups.error.key_taken": "This API key is already saved in another group.",
        "groups.error.unknown": "No such group.",
        "groups.error.first_not_deletable": "The first group cannot be deleted (its key "
                                            "lives in the settings file; change it via "
                                            "Settings). You can rename it.",
        "gui.groups.label": "Group:",
        "gui.groups.selected": "Selected group: {label}",
        "gui.groups.save_failed": "Group settings could not be saved: {error}",
        "gui.groups.orphan_outbox": "WARNING: {count} pending record(s) belong to a "
                                    "deleted group ({group_id}) - they are not sent and "
                                    "not deleted (outbox/groups/{group_id}).",
        # -- first-setup scan (GOREV 36) --
        "gui.btn.first_setup": "First-setup scan",
        "gui.job.name.first_setup": "first-setup scan",
        "gui.status.first_setup": "first-setup scan",
        "gui.first_setup.intro": "First-setup scan: the custom Summoner's Rift matches of "
                                 "the last {days} days are listed WITHOUT the roster "
                                 "filter. Nothing is sent until you confirm.",
        "gui.first_setup.listed": "{count} matches listed ({scanned} scanned) - nothing "
                                  "was sent.",
        "gui.first_setup.empty": "No custom Summoner's Rift match found to list.",
        "gui.first_setup.title": "First-setup scan - tick the matches to send",
        "gui.first_setup.target": "Ticked matches are sent in chronological order to "
                                  "the group \"{label}\". Players are created there "
                                  "automatically.",
        "gui.first_setup.row": "{date}   {duration}   {team1}   vs   {team2}",
        "gui.first_setup.select_all": "Tick all",
        "gui.first_setup.select_none": "Untick all",
        "gui.first_setup.send": "Send ticked",
        "gui.first_setup.cancel": "Cancel",
        "gui.first_setup.confirm_title": "Send?",
        "gui.first_setup.confirm": "Send {count} matches to the group \"{label}\"?",
        "gui.first_setup.none_selected": "No match ticked, nothing was sent.",
        "gui.first_setup.done": "{sent} matches sent to the group \"{label}\".",
        # -- account sign-in (GOREV 39) --
        "account.error.missing_fields": "Enter your e-mail and password.",
        "account.error.unreachable": "Could not reach the server ({url}): {error}. "
                                     "Check your internet connection.",
        "account.error.rate_limited": "Too many attempts. Wait {seconds} seconds and "
                                      "try again.",
        "account.error.bad_credentials": "Wrong e-mail or password.",
        "account.error.unexpected": "Unexpected answer from the server (HTTP {status}). "
                                    "Try again later.",
        "account.error.session_expired": "Your sign-in is no longer valid (expired or "
                                         "revoked). Please sign in again.",
        "account.error.storage": "The sign-in could not be saved securely on this "
                                 "computer (Windows data protection is unavailable).",
        "account.session_expired_log": "Your sign-in is no longer valid - matches are kept "
                                       "in the outbox and sent as soon as you sign in again.",
        "account.session_renewed_log": "New sign-in found - pending matches are being sent.",
        "account.forbidden_log": "Your account is not a member of the group \"{group}\" - "
                                 "the match is kept in the outbox. Ask the group admin.",
        "account.rate_limited_log": "The server is limiting requests, retrying in about "
                                    "{seconds} seconds (match kept in the outbox).",
        "account.no_player": "no player of yours",
        "account.group_line": "{label} - player: {players}",
        "wizard.account_next": "Next step: sign in with your account (e-mail + password). "
                               "No API key is needed.",
        # -- account sign-in: CLI --
        "cli.help.email": "login: e-mail address (asked if omitted)",
        "cli.help.label": "login: device name shown on your account page "
                          "(default: CLIENT_ID / computer name)",
        "cli.mode.login": "account sign-in",
        "cli.mode.logout": "sign out",
        "cli.login.email": "E-mail: ",
        "cli.login.password": "Password (not shown, not saved): ",
        "cli.login.ok": "Signed in as {email}. Your password was not saved.",
        "cli.login.groups": "Your groups:",
        "cli.login.no_tty": "Sign-in needs an interactive terminal (e-mail and password "
                            "are asked).",
        "cli.logout.done": "Signed out: the sign-in was removed from this computer.",
        "cli.logout.none": "You were not signed in.",
        "cli.account.signed_in": "Account: {email}",
        "cli.account.expired": "WARNING: your sign-in is no longer valid. Matches are "
                               "kept in the outbox; run `collector login` to sign in again.",
        "cli.account.offline": "Account groups could not be refreshed ({problem}) - "
                               "continuing with the last known groups.",
        "cli.account.no_groups": "Your account has no groups yet (you need to have played "
                                 "at least one match in a group).",
        # -- account sign-in: window --
        "gui.login.heading": "Sign in with your account (e-mail + password). No API key "
                             "is needed; your password is not saved.",
        "gui.login.email": "E-mail:",
        "gui.login.password": "Password:",
        "gui.login.label": "Device name:",
        "gui.login.button": "Sign in",
        "gui.login.working": "Signing in...",
        "gui.account.heading": "Account: {email}",
        "gui.account.groups_none": "No groups yet (play a match in a group first).",
        "gui.account.logout": "Sign out",
        "gui.account.relogin": "Sign in again",
        "gui.account.logout_title": "Sign out?",
        "gui.account.logout_question": "Sign out of {email} on this computer?",
        "gui.account.logout_pending": "\n\n{count} pending match(es) stay in the outbox "
                                      "and are sent when you sign in again.",
        "gui.account.logged_out": "Signed out.",
        "gui.account.signed_in": "Signed in as {email}.",
        "gui.account.expired": "Your sign-in is no longer valid - sign in again. Matches "
                               "are kept in the outbox until then.",
        "gui.account.need_login": "Sign in with your account first.",
        "gui.account.no_groups": "Your account has no groups yet - nothing to send to.",
        "gui.account.offline": "Account groups could not be refreshed ({problem}) - "
                               "using the last known groups.",
        "gui.account.restart_job": "Signed in. Stop and restart the running job so that "
                                   "it uses your account.",
        "gui.account.busy": "Wait until the running job finishes.",
        "gui.job.name.sync": "sending pending matches",
        "gui.status.sync": "sending pending matches",
        "gui.job.name.logout": "sign out",
        "gui.status.logout": "signing out",
        # -- GOREV 41: hesap-oncelikli calisma, onay katmani --
        "cli.help.command": "backfill: same as --backfill; backfill-positions / backfill-items "
                            "(group admins only): write the roles / end-of-game inventories of "
                            "the matches in raw_archive to the backend; login / logout: sign "
                            "in with your account / sign out",
        "cli.need_login": "Not signed in. The collector works with your account: sign in first "
                          "with `collector login` (e-mail + password).",
        "cli.need_login_key": "Since version 0.5.0 the collector works only with your account; "
                              "the API key in the settings is no longer used (your settings "
                              "were not deleted). Sign in: `collector login`. {count} pending "
                              "record(s) from the key setup will be sent after you sign in.",
        "cli.setup_login_hint": "Next step: sign in with `collector login`.",
        "cli.account.legacy_outbox": "NOTE: {count} pending record(s) from the old API key "
                                     "setup will be sent through your account's groups (a "
                                     "record whose group cannot be determined stays in the "
                                     "outbox; nothing is deleted).",
        "account.error.not_supported": "This server ({url}) does not support account sign-in "
                                       "yet.",
        "account.error.suspended": "This account has been suspended, you cannot sign in. "
                                   "Contact the site admin.",
        "account.group_admin_suffix": " (admin - your matches are approved automatically)",
        "account.unlinked_summoner": "WARNING: the Riot account open in the LoL client "
                                     "({riot_id}) is NOT linked to your site account (for "
                                     "example a second account you have not linked). You can "
                                     "only send matches you played with a linked account - "
                                     "matches from this one will be refused.",
        "send.status.pending": "awaiting approval",
        "send.status.approved": "processed",
        "send.status.rejected": "rejected",
        "send.status.sent": "sent",
        "send.result": "Match {game} sent: {status}.",
        "send.result_duplicate": "Match {game} had already been sent: {status}.",
        "send.match_with_status": "{game} ({status})",
        "send.forbidden.not_participant": "Match {game} was NOT accepted: you can only send "
                                          "matches you played. The Riot account open in the "
                                          "LoL client is probably not linked to your site "
                                          "account (for example a second account you have not "
                                          "linked). The record was moved to outbox/rejected.",
        "send.forbidden.submit_banned": "Match {game} was NOT accepted: this account is "
                                         "blocked from sending matches. The record was moved "
                                         "to outbox/rejected. Contact the site admin.",
        "key.closed": "The API key is turned off for this group - sign in with your account "
                      "instead.",
        "key.invalid": "The API key is wrong (it belongs to no group). Ask the site admin for "
                       "the correct key.",
        "groups.legacy_sending": "Sending match {game} (left from the API key setup) to the "
                                 "group \"{label}\".",
        "groups.legacy_unroutable": "{count} record(s) left from the API key setup could not "
                                    "be matched to any of your groups (too few known players) "
                                    "- they stay in the outbox, nothing is deleted.",
        "backfill.admin_only": "Only a group admin can correct the roles/items of matches (the "
                               "Manage tab on the site). Stopped - nothing else was sent.",
        "backfill.not_member": "Your account is not a member of this group - nothing was "
                               "changed. Stopped.",
        "backfill.auth_required": "This command needs a signed-in group admin (`collector "
                                  "login`). Stopped.",
        "gui.btn.key_setup": "New group setup (with key)...",
        "gui.job.name.key_setup": "new group setup (with key)",
        "gui.status.key_setup": "new group setup (with key)",
        "gui.key_setup.title": "New group setup (with API key)",
        "gui.key_setup.explain": "ADVANCED - only for starting a NEW group whose members do "
                                 "not have accounts yet.\n\nYou enter the group's API key, the "
                                 "custom matches of the last days are listed and the ones you "
                                 "tick are sent with that key.\n\n- Matches sent this way "
                                 "always wait for an admin's approval on the site and the "
                                 "sender shows as unknown.\n- The key is not saved on this "
                                 "computer.\n- If you already have an account in the group, "
                                 "sign in instead.\n\nContinue?",
        "gui.key_setup.ask_key": "API key of the new group (ask the site admin):",
        "gui.key_setup.target": "Ticked matches are sent in chronological order WITH THE API "
                                "KEY. They wait for an admin's approval on the site and the "
                                "sender shows as unknown.",
        "gui.key_setup.confirm": "Send {count} matches with the API key? They will wait for "
                                 "approval.",
        "gui.key_setup.done": "{sent} matches sent with the API key (waiting for approval), "
                              "{failed} not sent.",
        "gui.account.key_migration": "Since version 0.5.0 the collector works only with your "
                                     "account; the API key setup is no longer used (your "
                                     "settings were not deleted). Sign in below. {count} "
                                     "pending record(s) from the key setup will be sent after "
                                     "you sign in.",
        "gui.account.legacy_outbox": "NOTE: {count} pending record(s) from the old API key "
                                     "setup will be sent through your groups (a record whose "
                                     "group cannot be determined stays in the outbox; nothing "
                                     "is deleted).",
        "gui.result.pending": "{count} awaiting approval",
        "gui.result.approved": "{count} processed",
        "gui.result.rejected": "{count} rejected earlier",
        "gui.result.sent": "{count} sent",
        "gui.result.refused": "{count} refused (moved to outbox/rejected)",
        "gui.result.queued": "{count} kept in the outbox",
    },
    "tr": {
        # -- dil seçimi (bilerek iki dilde de aynı) --
        "lang.prompt": LANGUAGE_PROMPT,
        # -- CLI banner / modlar --
        "cli.banner": "LoL Balance Collector v{version} — {mode}",
        "cli.workdir": "Çalışma klasörü: {path}",
        "cli.mode.setup": "kurulum sihirbazı",
        "cli.mode.backfill_positions": "rol backfill",
        "cli.mode.backfill_items": "eşya backfill",
        "cli.mode.backfill": "geçmiş maç backfill",
        "cli.mode.live": "canlı mod",
        "cli.mode.dry_run_suffix": " (dry-run)",
        # -- argparse metinleri --
        "cli.description": "LoL custom maç toplayıcı",
        "cli.help.backfill": "Match history'yi geriye tara (roster filtresiyle)",
        "cli.help.since": "Backfill'de bu tarihten eski maçlara bakma",
        "cli.help.dry_run": "backfill-positions / backfill-items: ne gönderileceğini "
                            "yazdır, gönderme",
        "cli.help.setup": "Kurulum sihirbazını yeniden çalıştır (.env'i yeniden yazar)",
        "cli.help.console": "Canlı modu pencere açmadan konsolda çalıştır "
                            "(eski argümansız davranış)",
        "cli.since_format": "--since YYYY-MM-DD formatında olmalı: {value}",
        # -- CLI çalışma zamanı --
        "cli.setup_done": "Kurulum bitti. Toplamayı başlatmak için programı normal "
                          "(argümansız) çalıştır.",
        "cli.live_hint": "LoL client'ini aç ve custom maç oyna — maç biter bitmez "
                         "otomatik gönderilir.",
        "cli.live_stop_hint": "Durdurmak için: Ctrl+C (ya da pencereyi kapat).",
        # -- oto-yetişme (canlı döngüden önceki sınırlı backfill) --
        "catchup.start": "Yetişiliyor: son {days} günün maç geçmişi taranıyor "
                         "({since} sonrası) — collector kapalıyken oynanan maçlar "
                         "için...",
        "catchup.done": "Yetişme bitti: {scanned} maç tarandı, {sent} maç gönderildi. "
                        "Canlı moda geçiliyor.",
        "catchup.failed": "Yetişme tamamlanamadı ({error}) — canlı mod yine de "
                          "başlıyor; daha sonra `--backfill` ile çalıştırabilirsin.",
        "cli.stopped": "Durduruldu.",
        "cli.press_enter": "\nKapatmak için Enter'a bas...",
        "cli.no_env_no_tty": "Ayar dosyası yok ({path}) ve kurulum sihirbazı "
                             "çalıştırılamıyor (stdin kapalı). .env.example'ı "
                             "kopyalayıp doldurun.",
        # -- config --
        "config.missing": "Eksik config: {keys}. {path} dosyasını doldurun "
                          "(bkz. collector/.env.example).",
        # -- ilk açılış sihirbazı --
        "wizard.title": " LoL Balance Collector — ilk kurulum",
        "wizard.target": "Ayarlar buraya yazılacak: {path}",
        "wizard.enter_hint": "(Köşeli parantezdeki varsayılanı kabul etmek için "
                             "Enter'a bas.)",
        "wizard.ask_backend_url": "Backend adresi [{default}]: ",
        "wizard.scheme_added": "  (şema eksikti, https:// eklendi → {url})",
        "wizard.ask_api_key": "API anahtarı (Teoman'dan al): ",
        "wizard.api_key_empty": "  API anahtarı boş olamaz, tekrar dene.",
        "wizard.api_key_aborted": "API anahtarı girilmedi, kurulum iptal edildi.",
        "wizard.lol_dir_found": "LoL klasörü bulundu ({source}): {path}",
        "wizard.lol_dir_confirm": "  Doğru mu? [E/h]: ",
        "wizard.lol_dir_unclear": "  (cevap anlaşılmadı, bulunan klasör kullanılıyor)",
        "wizard.lol_dir_manual": "  Tamam, klasörü elle gir.",
        "wizard.lol_dir_not_found": "LoL klasörü otomatik bulunamadı.",
        "wizard.ask_lol_dir": "LoL klasörü (ör. C:\\Riot Games\\League of Legends): ",
        "wizard.lol_dir_empty": "  Boş olamaz, tekrar dene.",
        "wizard.lol_dir_no_marker": "  UYARI: klasör var ama içinde LeagueClient.exe / "
                                    "lockfile gibi bir işaret yok. Yine de kaydediliyor "
                                    "— yanlışsa .env'i düzelt.",
        "wizard.lol_dir_missing": "  Böyle bir klasör yok: {path}",
        "wizard.lol_dir_aborted": "Geçerli bir LoL klasörü girilmedi, kurulum iptal edildi.",
        "wizard.ask_client_id": "Cihaz adı (collector durum sayfasında görünür) "
                                "[{default}]: ",
        "wizard.saved": "Kaydedildi:",
        "wizard.saved_file": "  dosya       : {path}",
        "wizard.saved_language": "  LANGUAGE    : {lang}",
        "wizard.saved_backend": "  BACKEND_URL : {url}",
        "wizard.saved_api_key": "  API_KEY     : {masked}",
        "wizard.saved_lol_dir": "  LOL_DIR     : {path}",
        "wizard.saved_client_id": "  CLIENT_ID   : {client_id}",
        "wizard.fix_hint": "Ayarları düzeltmek için .env dosyasını elle düzenleyebilir "
                           "ya da programı `--setup` ile yeniden çalıştırabilirsin.",
        # -- LOL_DIR arama kaynağı etiketleri --
        "wizard.source.registry": "kayıt defteri",
        "wizard.source.riot_metadata": "Riot metadata",
        "wizard.source.known_paths": "bilinen yollar",
        # -- sihirbazın yazdığı .env yorumları --
        "env.header": "# LoL Balance Collector — ilk açılış sihirbazı tarafından oluşturuldu",
        "env.comment_language": "# Arayüz dili (tr|en)",
        "env.comment_lol_dir": "# LoL kurulum dizini (içinde client açıkken 'lockfile' oluşur)",
        "env.comment_backend": "# Backend adresi (sondaki / olmadan) ve paylaşılan API anahtarı",
        "env.comment_client_id": "# Cihaz adı (collector durum sayfasında görünür)",
        "env.comment_optional": "# Opsiyonel:",
        # -- backend doğrulaması --
        "check.ok_prefix": "OK  ",
        "check.fail_prefix": "HATA  ",
        "check.ok": "Backend doğrulandı ({url}): {count} kayıtlı oyuncu.",
        "check.unreachable": "Backend'e ULAŞILAMADI ({url}): {error}\n"
                             "  → BACKEND_URL doğru mu, internet bağlantın var mı? "
                             "Adresi tarayıcıda açıp kontrol edebilirsin.",
        "check.not_json": "Backend yanıt verdi ama JSON değil (HTTP {status}) — "
                          "BACKEND_URL bu sisteme ait olmayabilir: {url}",
        "check.key_rejected": "API anahtarı REDDEDİLDİ (HTTP {status}). "
                              "→ .env içindeki API_KEY yanlış; Teoman'dan doğru anahtarı iste.",
        "check.not_found": "Adres bulunamadı (HTTP 404): {url}{path}\n"
                           "  → BACKEND_URL yanlış olabilir (sonunda /api/v1 OLMAMALI).",
        "check.unexpected": "Backend beklenmedik yanıt verdi (HTTP {status}): {body}",
        # -- arayüz (GÖREV 16 Faz C) --
        "gui.title": "LoL Balance Collector v{version}",
        "gui.banner": "LoL Balance Collector v{version} başlatıldı.",
        "gui.first_run": "Henüz ayar dosyası yok — kurulum sihirbazı açılıyor (ardından "
                         "hesabınla giriş yap).",
        "gui.unavailable": "Pencere açılamadı (tkinter yok), canlı mod konsolda "
                           "başlatılıyor.",
        "gui.need_setup": "Ayarlar eksik: önce 'Ayarlar'ı çalıştır.",
        "gui.config_error": "Ayarlar okunamadı: {error}",
        "gui.status_line": "Durum: {state}   |   Son maç: {match}",
        "gui.last_match_none": "—",
        "gui.status.idle": "bekliyor",
        "gui.status.stopping": "durduruluyor...",
        "gui.status.stopped": "durduruldu",
        "gui.status.waiting_client": "LoL client bekleniyor",
        "gui.status.connected": "client'a bağlanıldı",
        "gui.status.catchup": "yetişiliyor (son maçlar)",
        "gui.status.live": "canlı — maç bekleniyor",
        "gui.status.reconnecting": "bağlantı koptu, yeniden bağlanılıyor",
        "gui.status.backfill": "maç geçmişi taranıyor",
        "gui.status.settings": "kurulum sihirbazı",
        "gui.btn.live_start": "Canlı Başlat",
        "gui.btn.live_stop": "Canlı Durdur",
        "gui.btn.backfill": "Maçları Tara",
        "gui.btn.settings": "Ayarlar",
        "gui.job.name.live": "canlı mod",
        "gui.job.name.backfill": "maç tarama",
        "gui.job.name.settings": "kurulum",
        "gui.job.started": "{job} başladı.",
        "gui.job.done": "{job} bitti.",
        "gui.job.failed": "{job} başarısız: {error}",
        "gui.live.stopping": "Durdurma istendi, canlı döngü kapanıyor...",
        "gui.backfill.no_lockfile": "LoL client açık görünmüyor ({path} içinde lockfile "
                                    "yok). Client'i aç ya da Ayarlar'dan LoL klasörünü "
                                    "düzelt.",
        "gui.dry_run.cancelled": "Vazgeçildi, hiçbir şey gönderilmedi.",
        "gui.summary.backfill": "{scanned} maç tarandı, {customs} custom, "
                                "{sent} gönderildi, {errors} hata",
        "gui.update.banner": "Yeni sürüm {version} çıktı — İndir",
        "gui.update.button": "İndir",
        "gui.update.open_failed": "Tarayıcı açılamadı ({error}). İndirme adresi: {url}",
        "gui.wizard.title": "Collector kurulumu",
        "gui.wizard.cancelled": "Kurulum iptal edildi, ayarlar değişmedi.",
        "gui.close.title": "Kapatılsın mı?",
        "gui.close.question": "{job} hâlâ çalışıyor. Durdurulup pencere kapatılsın mı?",
        # -- çoklu grup (GÖREV 36) --
        "cli.groups": "Gruplar: {groups}",
        "cli.groups_selected": " (seçili)",
        "groups.default_label": "Grup {number}",
        "groups.error.label_empty": "Grup adı boş olamaz.",
        "groups.error.label_too_long": "Grup adı en fazla {max} karakter olabilir.",
        "groups.error.label_taken": "\"{label}\" adında bir grup zaten var.",
        "groups.error.key_empty": "API anahtarı boş olamaz.",
        "groups.error.key_taken": "Bu API anahtarı zaten başka bir grupta kayıtlı.",
        "groups.error.unknown": "Böyle bir grup yok.",
        "groups.error.first_not_deletable": "İlk grup silinemez (anahtarı ayar dosyasında; "
                                            "Ayarlar'dan değiştirilir). Adını "
                                            "değiştirebilirsin.",
        "gui.groups.label": "Grup:",
        "gui.groups.selected": "Seçili grup: {label}",
        "gui.groups.save_failed": "Grup ayarları kaydedilemedi: {error}",
        "gui.groups.orphan_outbox": "UYARI: silinmiş bir grubun ({group_id}) {count} "
                                    "bekleyen kaydı var — gönderilmiyor, silinmiyor "
                                    "(outbox/groups/{group_id}).",
        # -- ilk kurulum taraması (GÖREV 36) --
        "gui.btn.first_setup": "İlk Kurulum Taraması",
        "gui.job.name.first_setup": "ilk kurulum taraması",
        "gui.status.first_setup": "ilk kurulum taraması",
        "gui.first_setup.intro": "İlk kurulum taraması: son {days} günün özel Sihirdar "
                                 "Vadisi maçları roster filtresi OLMADAN listelenir. "
                                 "Onaylamadan hiçbir şey gönderilmez.",
        "gui.first_setup.listed": "{count} maç listelendi ({scanned} tarandı) — hiçbir "
                                  "şey gönderilmedi.",
        "gui.first_setup.empty": "Listelenecek özel Sihirdar Vadisi maçı bulunamadı.",
        "gui.first_setup.title": "İlk kurulum taraması — gönderilecek maçları işaretle",
        "gui.first_setup.target": "İşaretlenen maçlar kronolojik sırayla \"{label}\" "
                                  "grubuna gönderilir. Oyuncular orada otomatik oluşur.",
        "gui.first_setup.row": "{date}   {duration}   {team1}   vs   {team2}",
        "gui.first_setup.select_all": "Tümünü İşaretle",
        "gui.first_setup.select_none": "İşaretleri Kaldır",
        "gui.first_setup.send": "İşaretlileri Gönder",
        "gui.first_setup.cancel": "Vazgeç",
        "gui.first_setup.confirm_title": "Gönderilsin mi?",
        "gui.first_setup.confirm": "{count} maç \"{label}\" grubuna gönderilsin mi?",
        "gui.first_setup.none_selected": "Hiç maç işaretlenmedi, hiçbir şey gönderilmedi.",
        "gui.first_setup.done": "{sent} maç \"{label}\" grubuna gönderildi.",
        # -- hesapla giriş (GÖREV 39) --
        "account.error.missing_fields": "E-posta ve şifreni gir.",
        "account.error.unreachable": "Sunucuya ulaşılamadı ({url}): {error}. İnternet "
                                     "bağlantını kontrol et.",
        "account.error.rate_limited": "Çok fazla deneme. {seconds} saniye bekleyip "
                                      "tekrar dene.",
        "account.error.bad_credentials": "E-posta veya şifre hatalı.",
        "account.error.unexpected": "Sunucudan beklenmeyen yanıt (HTTP {status}). Daha "
                                    "sonra tekrar dene.",
        "account.error.session_expired": "Girişin artık geçerli değil (süresi doldu ya da "
                                         "iptal edildi). Yeniden giriş yap.",
        "account.error.storage": "Giriş bu bilgisayarda güvenli biçimde saklanamadı "
                                 "(Windows veri koruması kullanılamıyor).",
        "account.session_expired_log": "Girişin artık geçerli değil — maçlar outbox'ta "
                                       "tutuluyor, yeniden giriş yapınca gönderilecek.",
        "account.session_renewed_log": "Yeni giriş bulundu — bekleyen maçlar gönderiliyor.",
        "account.forbidden_log": "Hesabın \"{group}\" grubunun üyesi değil — maç "
                                 "outbox'ta tutuluyor. Grup yöneticisine danış.",
        "account.rate_limited_log": "Sunucu istekleri sınırlıyor, yaklaşık {seconds} saniye "
                                    "sonra yeniden denenecek (maç outbox'ta).",
        "account.no_player": "oyuncun yok",
        "account.group_line": "{label} — oyuncu: {players}",
        "wizard.account_next": "Sıradaki adım: hesabınla giriş yap (e-posta + şifre). API "
                               "anahtarı gerekmez.",
        # -- hesapla giriş: CLI --
        "cli.help.email": "login: e-posta adresi (verilmezse sorulur)",
        "cli.help.label": "login: hesap sayfanda görünecek cihaz adı "
                          "(varsayılan: CLIENT_ID / bilgisayar adı)",
        "cli.mode.login": "hesapla giriş",
        "cli.mode.logout": "çıkış",
        "cli.login.email": "E-posta: ",
        "cli.login.password": "Şifre (görünmez, saklanmaz): ",
        "cli.login.ok": "{email} olarak giriş yapıldı. Şifren saklanmadı.",
        "cli.login.groups": "Grupların:",
        "cli.login.no_tty": "Giriş için etkileşimli bir terminal gerekir (e-posta ve "
                            "şifre sorulur).",
        "cli.logout.done": "Çıkış yapıldı: giriş bu bilgisayardan silindi.",
        "cli.logout.none": "Zaten giriş yapılmamıştı.",
        "cli.account.signed_in": "Hesap: {email}",
        "cli.account.expired": "UYARI: girişin artık geçerli değil. Maçlar outbox'ta "
                               "tutuluyor; yeniden giriş için `collector login` çalıştır.",
        "cli.account.offline": "Hesabın grupları yenilenemedi ({problem}) — bilinen son "
                               "gruplarla devam ediliyor.",
        "cli.account.no_groups": "Hesabının henüz grubu yok (bir grupta en az bir maç "
                                 "oynamış olman gerekir).",
        # -- hesapla giriş: pencere --
        "gui.login.heading": "Hesabınla giriş yap (e-posta + şifre). API anahtarı gerekmez; "
                             "şifren saklanmaz.",
        "gui.login.email": "E-posta:",
        "gui.login.password": "Şifre:",
        "gui.login.label": "Cihaz adı:",
        "gui.login.button": "Giriş yap",
        "gui.login.working": "Giriş yapılıyor...",
        "gui.account.heading": "Hesap: {email}",
        "gui.account.groups_none": "Henüz grubun yok (önce bir grupta maç oyna).",
        "gui.account.logout": "Çıkış",
        "gui.account.relogin": "Yeniden giriş",
        "gui.account.logout_title": "Çıkış yapılsın mı?",
        "gui.account.logout_question": "Bu bilgisayarda {email} hesabından çıkılsın mı?",
        "gui.account.logout_pending": "\n\n{count} bekleyen maç outbox'ta kalır, yeniden "
                                      "giriş yapınca gönderilir.",
        "gui.account.logged_out": "Çıkış yapıldı.",
        "gui.account.signed_in": "{email} olarak giriş yapıldı.",
        "gui.account.expired": "Girişin artık geçerli değil — yeniden giriş yap. O zamana "
                               "kadar maçlar outbox'ta tutulur.",
        "gui.account.need_login": "Önce hesabınla giriş yap.",
        "gui.account.no_groups": "Hesabının henüz grubu yok — gönderilecek yer yok.",
        "gui.account.offline": "Hesabın grupları yenilenemedi ({problem}) — bilinen son "
                               "gruplar kullanılıyor.",
        "gui.account.restart_job": "Giriş yapıldı. Çalışan işin hesabını kullanması için "
                                   "işi durdurup yeniden başlat.",
        "gui.account.busy": "Çalışan iş bitene kadar bekle.",
        "gui.job.name.sync": "bekleyen maçların gönderimi",
        "gui.status.sync": "bekleyen maçlar gönderiliyor",
        "gui.job.name.logout": "çıkış",
        "gui.status.logout": "çıkış yapılıyor",
        # -- GÖREV 41: hesap-öncelikli çalışma, onay katmanı --
        "cli.help.command": "backfill: --backfill ile aynı; backfill-positions / "
                            "backfill-items (yalnız grup yöneticileri): raw_archive'daki "
                            "maçların rollerini / maç sonu eşyalarını backend'e yazar; login / "
                            "logout: hesabınla giriş / çıkış",
        "cli.need_login": "Giriş yapılmamış. Collector hesabınla çalışır: önce `collector "
                          "login` ile giriş yap (e-posta + şifre).",
        "cli.need_login_key": "0.5.0 sürümünden itibaren collector yalnız hesabınla çalışır; "
                              "ayarlardaki API anahtarı artık kullanılmıyor (ayarların "
                              "silinmedi). Giriş: `collector login`. Anahtarlı kurulumdan "
                              "kalan {count} bekleyen kayıt girişten sonra gönderilir.",
        "cli.setup_login_hint": "Sıradaki adım: `collector login` ile giriş yap.",
        "cli.account.legacy_outbox": "NOT: eski API anahtarlı kurulumdan kalan {count} "
                                     "bekleyen kayıt hesabının grupları üzerinden gönderilecek "
                                     "(grubu belirlenemeyen kayıt outbox'ta kalır; hiçbir şey "
                                     "silinmez).",
        "account.error.not_supported": "Bu sunucu ({url}) hesapla girişi henüz desteklemiyor.",
        "account.error.suspended": "Bu hesap askıya alındı, giriş yapamazsın. Site "
                                   "yöneticisiyle görüş.",
        "account.group_admin_suffix": " (yönetici - maçların kendiliğinden onaylanır)",
        "account.unlinked_summoner": "UYARI: LoL client'ta açık Riot hesabı ({riot_id}) site "
                                     "hesabına BAĞLI DEĞİL (ör. bağlamadığın ikinci bir "
                                     "hesap). Yalnız bağlı bir hesapla oynadığın maçları "
                                     "gönderebilirsin - bu hesaptan gelen maçlar reddedilir.",
        "send.status.pending": "onay bekliyor",
        "send.status.approved": "işlendi",
        "send.status.rejected": "reddedilmiş",
        "send.status.sent": "gönderildi",
        "send.result": "{game} maçı gönderildi: {status}.",
        "send.result_duplicate": "{game} maçı daha önce gönderilmişti: {status}.",
        "send.match_with_status": "{game} ({status})",
        "send.forbidden.not_participant": "{game} maçı KABUL EDİLMEDİ: yalnız kendi oynadığın "
                                          "maçı gönderebilirsin. LoL client'ta açık Riot "
                                          "hesabı büyük ihtimalle site hesabına bağlı değil "
                                          "(ör. bağlamadığın ikinci bir hesap). Kayıt "
                                          "outbox/rejected altına taşındı.",
        "send.forbidden.submit_banned": "{game} maçı KABUL EDİLMEDİ: bu hesabın maç "
                                         "göndermesi engellendi. Kayıt outbox/rejected altına "
                                         "taşındı. Site yöneticisiyle görüş.",
        "key.closed": "Bu grupta API anahtarı kapalı - bunun yerine hesabınla giriş yap.",
        "key.invalid": "API anahtarı hatalı (hiçbir gruba ait değil). Doğru anahtarı site "
                       "yöneticisinden iste.",
        "groups.legacy_sending": "API anahtarlı kurulumdan kalan {game} maçı \"{label}\" "
                                 "grubuna gönderiliyor.",
        "groups.legacy_unroutable": "API anahtarlı kurulumdan kalan {count} kayıt hiçbir "
                                    "grubuna eşleştirilemedi (tanınan oyuncu az) - outbox'ta "
                                    "kalıyor, hiçbir şey silinmedi.",
        "backfill.admin_only": "Maçların rol/eşya düzeltmesini yalnız grup yöneticisi "
                               "yapabilir (sitede Yönetim sekmesi). Durduruldu - başka bir şey "
                               "gönderilmedi.",
        "backfill.not_member": "Hesabın bu grubun üyesi değil - hiçbir şey değiştirilmedi. "
                               "Durduruldu.",
        "backfill.auth_required": "Bu komut giriş yapmış bir grup yöneticisi ister (`collector "
                                  "login`). Durduruldu.",
        "gui.btn.key_setup": "Yeni grup kurulumu (anahtarla)...",
        "gui.job.name.key_setup": "yeni grup kurulumu (anahtarla)",
        "gui.status.key_setup": "yeni grup kurulumu (anahtarla)",
        "gui.key_setup.title": "Yeni grup kurulumu (API anahtarıyla)",
        "gui.key_setup.explain": "GELİŞMİŞ - yalnız üyelerinin henüz hesabı olmayan YENİ bir "
                                 "grubu başlatmak için.\n\nGrubun API anahtarını girersin, son "
                                 "günlerin custom maçları listelenir, işaretlediklerin o "
                                 "anahtarla gönderilir.\n\n- Bu yoldan giden maçlar sitede HER "
                                 "ZAMAN bir yöneticinin onayını bekler ve gönderen bilinmiyor "
                                 "görünür.\n- Anahtar bu bilgisayara kaydedilmez.\n- Grupta "
                                 "zaten hesabın varsa bunun yerine giriş yap.\n\nDevam edilsin "
                                 "mi?",
        "gui.key_setup.ask_key": "Yeni grubun API anahtarı (site yöneticisinden iste):",
        "gui.key_setup.target": "İşaretlenen maçlar kronolojik sırayla API ANAHTARIYLA "
                                "gönderilir. Sitede yönetici onayı beklerler ve gönderen "
                                "bilinmiyor görünür.",
        "gui.key_setup.confirm": "{count} maç API anahtarıyla gönderilsin mi? Onay "
                                 "bekleyecekler.",
        "gui.key_setup.done": "{sent} maç API anahtarıyla gönderildi (onay bekliyor), {failed} "
                              "maç gönderilemedi.",
        "gui.account.key_migration": "0.5.0 sürümünden itibaren collector yalnız hesabınla "
                                     "çalışır; API anahtarlı kurulum artık kullanılmıyor "
                                     "(ayarların silinmedi). Aşağıdan giriş yap. Anahtarlı "
                                     "kurulumdan kalan {count} bekleyen kayıt girişten sonra "
                                     "gönderilir.",
        "gui.account.legacy_outbox": "NOT: eski API anahtarlı kurulumdan kalan {count} "
                                     "bekleyen kayıt grupların üzerinden gönderilecek (grubu "
                                     "belirlenemeyen kayıt outbox'ta kalır; hiçbir şey "
                                     "silinmez).",
        "gui.result.pending": "{count} onay bekliyor",
        "gui.result.approved": "{count} işlendi",
        "gui.result.rejected": "{count} daha önce reddedilmiş",
        "gui.result.sent": "{count} gönderildi",
        "gui.result.refused": "{count} reddedildi (outbox/rejected altına taşındı)",
        "gui.result.queued": "{count} outbox'ta bekliyor",
    },
}

_current_language: str = DEFAULT_LANGUAGE


# --------------------------------------------------------------------------- #
# Sözlük erişimi
# --------------------------------------------------------------------------- #


def get_language() -> str:
    return _current_language


def set_language(lang: str) -> str:
    """Geçerli dili ayarlar (tr|en, büyük/küçük harf duyarsız)."""
    global _current_language
    normalized = (lang or "").strip().lower()
    if normalized not in SUPPORTED_LANGUAGES:
        raise ValueError(f"unsupported language: {lang!r}")
    _current_language = normalized
    return normalized


def reset_language() -> None:
    """Testler için: dili varsayılana döndürür."""
    global _current_language
    _current_language = DEFAULT_LANGUAGE


def msg(key: str, **params: object) -> str:
    """Geçerli dildeki metin; `{ad}` yer tutucuları `params`'tan doldurulur.

    Contract §2 ile aynı davranış: anahtar yoksa uyarı loglanır ve anahtarın
    kendisi döner (asla boş string değil).
    """
    text = MESSAGES.get(_current_language, MESSAGES[DEFAULT_LANGUAGE]).get(key)
    if text is None:
        log.warning("missing i18n key: %s (lang=%s)", key, _current_language)
        return key
    return text.format(**params) if params else text


# --------------------------------------------------------------------------- #
# Dil çözümü (contract §1/§3)
# --------------------------------------------------------------------------- #


def language_from_env_file(path: Path) -> Optional[str]:
    """Config dosyasındaki geçerli `LANGUAGE` değeri; yoksa/geçersizse None."""
    raw = (_load_env_file(path).get(LANGUAGE_KEY) or "").strip().lower()
    return raw if raw in SUPPORTED_LANGUAGES else None


def persist_language(lang: str, env_path: Path) -> None:
    """`LANGUAGE`'i mevcut config dosyasına ekler (dosya yeniden yapılandırılmaz).

    Var olan bir `LANGUAGE=` satırı yerinde güncellenir; yoksa dosyanın sonuna
    tek satır eklenir. Dosya yoksa hiçbir şey yapılmaz (sihirbaz `.env`'i kendi
    yazar, dil satırı oraya `render_env` ile girer).
    """
    if not env_path.is_file():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.split("=", 1)[0].strip() == LANGUAGE_KEY:
            lines[index] = f"{LANGUAGE_KEY}={lang}"
            break
    else:
        lines.append(f"{LANGUAGE_KEY}={lang}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def prompt_language(input_fn: Optional[Callable[[str], str]] = None) -> str:
    """Contract §1'deki İngilizce soru; tr/en dışındaki her girişte tekrar sorar.

    Girdi tükenirse (EOF) sonsuz döngüye girmemek için varsayılan dil döner.
    `input_fn` verilmezse `input` ÇAĞRI anında çözülür (geç bağlama) — böylece
    testler `builtins.input`'u monkeypatch'leyebilir, import sırası fark etmez.
    """
    read = input_fn if input_fn is not None else input
    while True:
        try:
            answer = read(LANGUAGE_PROMPT)
        except EOFError:
            return DEFAULT_LANGUAGE
        normalized = (answer or "").strip().lower()
        if normalized in SUPPORTED_LANGUAGES:
            return normalized


def resolve_language(
    env_path: Optional[Path] = None,
    input_fn: Optional[Callable[[str], str]] = None,
    *,
    allow_prompt: bool = True,
) -> str:
    """Dil çözümü: config'deki `LANGUAGE` → yoksa (izin varsa) prompt + persist.

    - Config dosyasında geçerli bir `LANGUAGE` varsa sessizce kullanılır.
    - Dosya var ama alan yoksa ve `allow_prompt` ise soru sorulur, yanıt aynı
      dosyaya yazılır.
    - Dosya hiç yoksa geçerli dil (varsayılan `tr`) korunur — ilk `.env`'i
      sihirbaz yazar ve dil sorusunu ilk soru olarak kendisi sorar.
    """
    path = env_path if env_path is not None else find_env_file()
    if path is not None and path.is_file():
        existing = language_from_env_file(path)
        if existing:
            return set_language(existing)
        if allow_prompt:
            lang = set_language(prompt_language(input_fn))
            persist_language(lang, path)
            return lang
    return get_language()
