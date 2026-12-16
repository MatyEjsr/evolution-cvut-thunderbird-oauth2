# Evolution ČVUT / Microsoft 365 OAuth2 (Thunderbird App ID)

> **User-space plugin / instalátor bez `sudo`** pro **GNOME Evolution**, který umožní připojit školní/firemní Microsoft 365 účet (např. ČVUT `@cvut.cz`) přes IMAP a SMTP s využitím povoleného Application (Client) ID **Mozilla Thunderbirdu** (`9e5f94bc-e8a4-4e73-b8be-63364c29d753`).
>
> *Zero-root user-space installer using `email-oauth2-proxy` so GNOME Evolution authenticates to Microsoft Entra ID IMAP/SMTP using Mozilla Thunderbird's public Client ID.*

---

## Motivace

Tento projekt vznikl z frustrace okolo přihlašování k firemním a univerzitním účtům **Microsoft 365 (Entra ID)** na Linuxu. Pokud chcete používat rychlý, čistý a systémově integrovaný e-mailový klient, narážíte často na umělé blokace ze strany IT politik:

- **Proč GNOME Evolution:** Evolution je nativní aplikace v C/GTK — je znatelně rychlejší a úspornější na paměť než webmail nebo těžkopádnější klienty postavené na prohlížečovém jádru. Má čisté, stabilní rozhraní bez nánosu pochybných doplňků třetích stran, hlubokou integraci s GNOME (sdílený kalendář, úkoly a kontakty v celém systému) a silný důraz na bezpečnost: hesla i tokeny ukládá do systémové klíčenky (**GNOME Keyring**), nativně používá systémové **GnuPG** (včetně hardwarových klíčů) a ve výchozím nastavení blokuje JavaScript i vzdálené obrázky.
- **Frustrace s firemním Microsoft 365:** Mnoho organizací (včetně ČVUT) v Microsoft Entra ID povoluje jen úzký seznam schválených aplikací (typicky Outlook a **Mozilla Thunderbird**) a ostatní klienty jako *GNOME Evolution* tvrdě blokuje chybou `AADSTS50105`. Vestavěné IMAP OAuth2 v Evolutionu 3.52 navíc cílí jen na osobní účty `login.live.com`. Tento nástroj proto čistě a bez nutnosti sahat do zdrojových kódů nebo mít `root` práva přemostí Evolution na povolené Application ID Thunderbirdu.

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
- vygeneruje v Evolutionu příslušný IMAP + SMTP účet a uloží náhodné lokální heslo rovnou do **GNOME Keyring** (bez otravných dotazů na heslo),
- spustí jednorázovou OAuth2 autorizaci a **sám otevře prohlížeč** pro přihlášení přes ČVUT SSO + MFA.

### Proč ne jiná „jednodušší“ řešení?

Empiricky ověřeno proti tenantu `cvut.cz` a balíčkům Evolutionu 3.52:
- **Microsoft 365 (Graph API) s přepsáním na Client ID Microsoft Office (`d3590ed6-...`):** Microsoft přihlašovací brána spustí ochranu proti phishingu a přesměruje na `/common/wrongplace` (*„This is not the right page“*).
- **Exchange Web Services (EWS):** Microsoft tento protokol v Exchange Online postupně vypíná (10/2026–04/2027).
- **Nativní C modul pro `evolution-data-server`:** vyžaduje `sudo` a vývojové `-dev` hlavičky, nefunguje ve Flatpaku a rozbije se při změně ABI v novějších verzích Evolutionu.

---

## Požadavky

- Linux se `systemd --user` (Ubuntu, Debian, Fedora, Arch…)
- `python3` (3.10+) s modulem `venv` (`sudo apt install python3-venv`, pokud ještě není)
- GNOME Evolution (nativní balíček nebo Flatpak)

---

## Rychlá instalace (1 příkaz)

Přímo bez ručního klonování repozitáře:

```bash
curl -fsSL https://raw.githubusercontent.com/MatyEjsr/evolution-cvut-thunderbird-oauth2/main/bootstrap.sh | bash -s -- \
  --email uzivatel@cvut.cz \
  --name "Jan Novák"
```

Nebo klasicky přes `git clone`:

```bash
git clone https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2.git
cd evolution-cvut-thunderbird-oauth2
./install.sh
```

### Jak probíhá první přihlášení

1. Skript se zeptá na e-mail a zobrazované jméno (pokud je nepředáte přes `--email` a `--name`).
   - Náhodné lokální zástupné heslo se automaticky vygeneruje a uloží do **GNOME Keyring** (`gi.repository.Secret`), takže Evolution nebude chtít žádné heslo ani pro IMAP, ani při prvním odeslání přes SMTP.
   - *(Pokud by na systému nebyl GNOME Keyring dostupný, skript se zeptá na lokální heslo — **nikdy tam nezadávejte své skutečné ČVUT SSO heslo!**)*
2. Instalátor spustí proxy a automaticky otevře výchozí prohlížeč s přihlašovací stránkou Microsoftu pro **Mozilla Thunderbird**.
3. V prohlížeči zadáte své skutečné ČVUT SSO přihlášení + MFA. Po přesměrování na `http://localhost:18080` se token uloží a automaticky obnovuje.
4. V Evolutionu se ihned zobrazí a synchronizuje účet `uzivatel@cvut.cz`.

---

## Instalace pomocí AI agenta

Pokud chcete instalaci svěřit AI agentovi v terminálu nebo IDE (Antigravity, Claude Code, Codex, Gemini CLI, Cursor apod.), můžete mu rovnou předat tento prompt *(doplňte svůj e-mail a jméno)*:

> Nainstaluj mi podle repozitáře `https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2` lokální OAuth2 proxy s Client ID Thunderbirdu pro můj účet `uzivatel@cvut.cz` (jméno `"Jan Novák"`) v GNOME Evolution. Použij neinteraktivní postup (`--dry-run`, pak `--skip-auth`), ověř stav přes `./scripts/status.sh`, nikdy po mně nechtěj skutečné ČVUT SSO heslo (jako lokální zástupné heslo použij `oauth2`) a nakonec spusť `scripts/authorize.py`, abych mohl dokončit SSO + MFA v prohlížeči.

### Doporučená sekvence příkazů pro AI agenta

```bash
# 1. Naklonovat repozitář
git clone https://github.com/MatyEjsr/evolution-cvut-thunderbird-oauth2.git
cd evolution-cvut-thunderbird-oauth2

# 2. Náhled změn bez zápisu na disk (ověření cest a parametrů)
./install.sh --dry-run --email uzivatel@cvut.cz --name "Jan Novák" --local-password oauth2

# 3. Instalace virtualenvu, konfigurace proxy, systemd --user služby a Evolution účtu
./install.sh --email uzivatel@cvut.cz --name "Jan Novák" --local-password oauth2 --skip-auth

# 4. Kontrola stavu služby, lokálních portů 1993/1587, DNS a bannerů
./scripts/status.sh

# 5. Spuštění jednorázové OAuth2 autorizace (vypíše URL a otevře prohlížeč pro uživatele)
python3 scripts/authorize.py --email uzivatel@cvut.cz --password oauth2
```

**Bezpečnostní pravidla pro agenta:**
- Nikdy od uživatele nepožadujte ani do příkazů/souborů neukládejte skutečné ČVUT / Microsoft SSO heslo — parametr `--local-password` slouží výhradně pro lokální spojení mezi Evolutionem a `127.0.0.1`.
- Krok 5 (`authorize.py`) vyžaduje interaktivní přihlášení a MFA v prohlížeči samotným uživatelem.
- Pokud `status.sh` nebo `authorize.py` nahlásí pomalé či selhávající DNS pro `outlook.office365.com`, zkontrolujte `resolvectl status` (častý problém při zapnuté VPN přesměrovávající veškeré DNS dotazy `~.`).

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

- **Chybí `python3-venv` (Ubuntu / Debian / Mint):**
  Minimální instalace Pythonu neobsahuje modul `venv`. Nainstalujte ho přes `sudo apt install python3-venv`.
- **Nový účet se v Evolutionu neobjevil nebo píše `Socket I/O timed out`:**
  Pokud Evolution běžel už během instalace, nemusí nově vytvořené zdroje hned převzít — nebo zobrazuje starou chybu ze spojení, které vypršelo během MFA v prohlížeči. Pomůže úplný restart Evolutionu (`evolution --force-shutdown` a znovu spustit), zavřít chybovou lištu a kliknout na **Odeslat / Přijmout**.
- **Evolution se ptá na heslo pro `127.0.0.1` (KDE / jiný desktop, chybějící `python3-gi` nebo zamčená klíčenka):**
  Když není dostupný GNOME Keyring (`gi.repository.Secret`), nelze heslo předvyplnit automaticky. Do dialogu zadejte svoje lokální zástupné heslo (nikdy ne skutečné ČVUT SSO heslo!) a nechte ho uložit do klíčenky. Stejné heslo pak zadejte i při prvním odeslání e-mailu přes SMTP.
- **Obsazený port (`Address already in use` — např. Proton Mail Bridge, DavMail nebo dev server na `18080`):**
  Spusťte instalátor s vlastními volnými porty: `./install.sh --imap-port 2993 --smtp-port 2587 --redirect-port 18081`.
- **Prohlížeč se neotevře automaticky (Wayland, tiling WM nebo instalace přes SSH):**
  Otevřete vypsané přihlašovací URL z terminálu ručně (případně ho kdykoli vypíšete přes `journalctl --user -u evolution-cvut-oauth2-proxy -f`).
- **Stále vyskakuje chyba `AADSTS50105` (*GNOME Evolution*):**
  V Evolutionu zůstal starý účet typu `Microsoft 365` nebo `Exchange Web Services`. Odeberte nebo zakažte ho v **Evolution → Úpravy → Předvolby → E-mailové účty**.
- **Přihlašovací jméno vs. fakultní alias (ČVUT):**
  Jako `--email` zadejte vždy hlavní přihlašovací tvar `uzivatel@cvut.cz` (ne alias jako `@fel.cvut.cz` nebo `@fit.cvut.cz`). Preferovanou odesílací adresu (From) pak můžete nastavit přímo v identitě účtu v Evolutionu.
- **Výpadek po probuzení notebooku, změně sítě / VPN nebo po delší nečinnosti (90 dní):**
  Po změně hesla nebo vypršení refresh tokenu spusťte znovu `./install.sh` pro obnovení OAuth2 autorizace. Pokud po přepnutí Wi-Fi / VPN proxy hlásí chybu sítě, zkontrolujte `./scripts/status.sh` a případně službu restartujte (`systemctl --user restart evolution-cvut-oauth2-proxy.service`). *(Pozn.: u vlastních VPN/DNS jako Pi-hole nebo WireGuard může při dlouhých DNS řetězcích `*.cloud.microsoft` pomoci vypnutí redundantního `dns.dnssec` v Pi-hole a nižší `MTU = 1280` / `PersistentKeepalive = 25` u WireGuardu.)*
- **Flatpak verze Evolutionu:**
  Instalátor automaticky hledá `~/.config/evolution/sources` a pokud neexistuje, použije `~/.var/app/org.gnome.Evolution/config/evolution/sources` (případně lze předat `--evolution-sources-dir`).

---

## Licence

[MIT](LICENSE)
