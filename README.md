# Evolution ČVUT / Microsoft 365 OAuth2 (Thunderbird App ID)

> **User-space plugin / instalátor bez `sudo`** pro **GNOME Evolution**, který umožní připojit školní/firemní Microsoft 365 účet (např. ČVUT `@cvut.cz`) přes IMAP a SMTP s využitím povoleného Application (Client) ID **Mozilla Thunderbirdu** (`9e5f94bc-e8a4-4e73-b8be-63364c29d753`).
>
> *Zero-root user-space installer using `email-oauth2-proxy` so GNOME Evolution authenticates to Microsoft Entra ID IMAP/SMTP using Mozilla Thunderbird's public Client ID.*

---

## Proč je to potřeba?

1. **Vestavěné IMAP OAuth2 (`Outlook`) v Evolutionu 3.52** cílí natvrdo na osobní účty `login.live.com` (`wl.imap`), takže se školními/firemními účty v Microsoft Entra ID nefunguje.
2. **Vestavěný backend `Microsoft 365` / `EWS` v Evolutionu** používá vlastní Client ID aplikace *GNOME Evolution* (`20460e5d-ce91-49af-a3a5-70b6be7486d1`), které organizace (včetně ČVUT) často blokují chybou:
   ```text
   AADSTS50105: Your administrator has configured the application GNOME Evolution ('20460e5d-ce91-49af-a3a5-70b6be7486d1') to block users unless they are specifically granted access...
   ```
3. **Mozilla Thunderbird** (`9e5f94bc-e8a4-4e73-b8be-63364c29d753`) bývá v Microsoft Entra ID povolený pro IMAP a SMTP (`IMAP.AccessAsUser.All`, `SMTP.Send`, `offline_access`).

### Jak to funguje

```text
GNOME Evolution
  ├── IMAP (PLAIN, 127.0.0.1:1993) ──▶ email-oauth2-proxy ──▶ outlook.office365.com:993 (SSL/TLS + XOAUTH2)
  └── SMTP (PLAIN, 127.0.0.1:1587) ──▶ email-oauth2-proxy ──▶ smtp.office365.com:587 (STARTTLS + XOAUTH2)
                                            ▲
                              Entra ID OAuth2 + MFA pod
                          Client ID Thunderbirdu (9e5f94bc-...)
```

Instalátor vše zařídí automaticky v uživatelském prostoru (`~/.local` a `~/.config`, **žádné `sudo`**):
- nainstaluje [`email-oauth2-proxy`](https://github.com/simonrob/email-oauth2-proxy) do izolovaného Python virtualenvu,
- vytvoří konfiguraci vázanou výhradně na `127.0.0.1` s právy `0600`,
- nastaví a spustí `systemd --user` službu `evolution-cvut-oauth2-proxy.service`,
- vygeneruje v Evolutionu příslušný IMAP + SMTP účet a identitu,
- spustí jednorázovou OAuth2 autorizaci a **sám otevře prohlížeč** pro přihlášení přes ČVUT SSO + MFA.

---

## Požadavky

- Linux se `systemd --user` (Ubuntu, Debian, Fedora, Arch…)
- `python3` (3.10+) s modulem `venv` (`sudo apt install python3-venv`, pokud ještě není)
- GNOME Evolution (nativní balíček nebo Flatpak)

---

## Rychlá instalace (1 příkaz)

```bash
git clone https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2.git
cd evolution-cvut-thunderbird-oauth2
./install.sh
```

Nebo neinteraktivně pomocí parametrů:

```bash
./install.sh \
  --email uzivatel@cvut.cz \
  --name "Jan Novák" \
  --local-password oauth2
```

### Jak probíhá první přihlášení

1. Skript se zeptá na e-mail, zobrazované jméno a **lokální zástupné heslo** (např. `oauth2`).
   - **Nikdy nezadávejte své skutečné ČVUT SSO heslo do lokálního dialogu Evolutionu!** Toto heslo slouží jen mezi Evolutionem a lokální proxy na `127.0.0.1` (proxy jím lokálně chrání uložený OAuth2 token).
2. Instalátor spustí proxy a automaticky otevře výchozí prohlížeč s přihlašovací stránkou Microsoftu pro **Mozilla Thunderbird**.
3. V prohlížeči zadáte své skutečné ČVUT SSO přihlášení + MFA. Po přesměrování na `http://localhost:18080` se token uloží a automaticky obnovuje.
4. V Evolutionu se pak zobrazí účet `uzivatel@cvut.cz`:
   - Při prvním otevření složky (IMAP) nebo prvním odeslání e-mailu (SMTP) zadejte do dialogu pro `127.0.0.1` své lokální zástupné heslo (např. `oauth2`) a zaškrtněte uložení do klíčenky.

---

## Diagnostika a odinstalace

Kontrola stavu služby, portů, DNS a živého připojení k Microsoftu:

```bash
./scripts/status.sh
```

Kompletní odinstalace (odstraní **pouze** soubory, jednotku a `.source` účet vytvořené tímto instalátorem; ostatní účty v Evolutionu zůstanou nedotčené):

```bash
./uninstall.sh
```

Náhlédnutí změn bez zápisu na disk:

```bash
./install.sh --dry-run --email uzivatel@cvut.cz
```

---

## Časté problémy

- **`Caught network error ... [Errno -2] Name or service not known` (pomalé DNS přes VPN):**
  Některé VPN tunely filtrují větší UDP/EDNS0 DNS odpovědi pro `outlook.office365.com`, což způsobí překročení 20s timeoutu `getaddrinfo()`. Řešením je provést první OAuth2 přihlášení mimo VPN nebo na VPN nastavit split-DNS (nepřesměrovávat veřejné dotazy `~.` přes tunel).
- **V Evolutionu už mám starý nefunkční účet typu `Microsoft 365` / `EWS`:**
  Pokud vám stále vyskakuje okno s chybou `AADSTS50105` pro *GNOME Evolution*, odeberte nebo zakažte starý účet v **Evolution → Úpravy → Předvolby → E-mailové účty**.
- **Flatpak verze Evolutionu:**
  Instalátor automaticky hledá `~/.config/evolution/sources` a pokud neexistuje, použije `~/.var/app/org.gnome.Evolution/config/evolution/sources` (případně lze předat `--evolution-sources-dir`).

---

## Licence

[MIT](LICENSE)
