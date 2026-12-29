# Running the site on a server

- [Update the site](#update-the-site): for every change of the code
- [E-mail and SMS](#e-mail-and-sms), [Didox](#didox-optional), [soliq.uz](#what-soliquz-returns), [Tests](#tests)
- [Move the site to another hosting](#move-the-site-to-another-hosting): only if you change the hosting

The site runs at webname.uz, on the server `web4.webspace.uz`, in the folder `~/repositories`, with PostgreSQL.

## Update the site

Choose a time when nobody is working on the site. Run the commands in `~/repositories`, after the `source` command that the
hosting panel shows under **Setup Python App**.

1. **Back up the database** into a file that does not exist yet: `python manage.py site_data save ~/roadstar-2027-01-31.jsonl.gz`

2. **Update the code, the tables and the design.**

   ```
   git pull
   pip install --no-cache-dir -r requirements.txt
   python manage.py check
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

   If `check` names something that is missing from `roadstar_project/.env`, add it there before you go on.

3. **Restart the application:** `touch tmp/restart.txt`

4. **Look at the site.** This command prints `immutable` if browsers may keep the design:

   ```
   curl -sI "https://roadstar.uz/static/roadstar/js/app.js?v=1" | grep -i cache-control
   ```

   If the pages have no colours and pictures, delete `staticfiles/roadstar/.htaccess`: the server does not accept this file.

If no administrator can sign in any more, set a new password on the server: `python manage.py changepassword LOGIN`.

## E-mail and SMS

There is no cron job to add. The site sends every message by itself, in the background, seconds
after a contract is saved. If you already added a cron job for `send_notifications`, delete it.

A failed message is repeated after 1 minute, 5 minutes, 30 minutes and 2 hours. After that it is
shown in red on the contract page, with a button to send it again.

The server can stop the site while nobody uses it. A message that was waiting to be repeated then
goes out when somebody next opens any page.

### The site's mailbox

Contract e-mails go out from `shartnomalar@roadstar.uz`, in the name of the organisation. An organisation that has saved its own
Gmail and app password sends from there.

1. Add the password of the mailbox to `.env`:

   ```
   SITE_EMAIL_PASSWORD=
   ```

   `SITE_EMAIL_HOST` is `web4.webspace.uz`, the server at webname.uz, unless `.env` says something else. After a move to another
   hosting, it is the name that the new hosting gives for outgoing mail (SMTP).

2. Try it with an address of your own, best a Gmail one: `python manage.py sendtestemail YOUR_ADDRESS`. It prints nothing about
   sending when the server took the e-mail. An error names the reason:

   | Error | What to do |
   |---|---|
   | `SMTPAuthenticationError` | The password is wrong |
   | `certificate is not valid for` | Put another name of the mail server into `SITE_EMAIL_HOST`, for example `mail.roadstar.uz` |
   | `Connection refused` or `timed out` | Try `SITE_EMAIL_PORT=465`, or ask the hosting for the server and port |

3. Restart the application: `touch tmp/restart.txt`

If the test lands in the spam folder, open it in Gmail, **Show original**: SPF and DKIM must say `PASS`. They only can while the
nameservers of `roadstar.uz` are those of the hosting that sends the mail. Look into the mailbox from time to time: replies of
clients and notes about addresses that do not exist arrive there.

If you make a test copy of the site with the real database, set `NOTIFICATIONS_BACKGROUND=False` in
its `.env`. Otherwise the copy also sends the waiting messages to real clients. Set `DIDOX_URL=https://testapi3.didox.uz`
too, with a test token from Didox, so that the copy never puts a contract into the real Didox.

## Didox (optional)

Nothing has to be done for this. The site works without Didox, and it is off after an update.

If you get a partner token from Didox (https://t.me/Didox_account or +998 50 122 05 18), log in as the top
admin, open **Boshqaruv paneli** in the menu under your name, then **Didox**, and enter the token with the INN or JSHSHIR and the password of
your Didox account. The forms then also fill in the bank account, MFO and bank name of a new client.

The same page then lists your organisations. Connect the Didox account of each one that sends contracts through Didox. Only
its contracts get the button **Didoxga yuborish**. Send one contract that you really need first, and look at the draft on
[didox.uz](https://didox.uz) before you sign it: this part has only been tried against a copy of Didox's documentation.

Didox blocks an account for 10 minutes after 3 wrong passwords in a minute, for 24 hours after 10, and for good
after 25. So the site sends a password once. If Didox refuses it, that account is turned off and the password has to be
typed again.

### Signing on the site (optional)

A contract in Didox is signed on didox.uz until you enter the site key of E-IMZO. This is not the key of your organisation:
the New Technologies centre (“Yangi texnologiyalar” ilmiy-axborot markazi) gives out an API-KEY for one site address.

1. Ask them for an E-IMZO API-KEY for the domain `roadstar.uz`: https://yt.uz/services/5 (a form to be called back),
   (71) 202-32-32 or info@yt.uz. Say that contracts are signed in the browser through Didox. A VPN key and E-IMZO-SERVER are not needed. If people
   also open the site as `www.roadstar.uz`, that address needs a key of its own, so choose one address.
2. Open **Boshqaruv paneli**, **Didox** and paste the key into **Saytning o'zida imzolash**.
3. On the computer that has the key of the organisation, start the E-IMZO program, open a contract that is a draft in Didox and
   press **E-IMZO bilan imzolash**. Chrome may ask once to allow access to programs on the computer.

`python manage.py didox_check 123456789` (any INN) lists the names of the fields that Didox returns. The values
are hidden.

## What soliq.uz returns

`python manage.py soliq_fields 123456789` (an INN), or `python manage.py soliq_fields JSHSHIR PASSPORT`
for a YATT, lists the names of all fields that soliq.uz returns. The values are hidden, so the
list is safe to share. The forms use the fields picked in `users/soliq.py`.

## Tests

`python manage.py test` needs PostgreSQL or MariaDB, whichever `DB_ENGINE` in `.env` names, and a database user that may
create databases.

## Move the site to another hosting

It works on any hosting with Python 3.10 or newer, and PostgreSQL 14 or newer or MariaDB 10.5 or newer. Before you pay for one, run
these two commands in its terminal. Each must print a number within a second or two:

```
curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://my3.soliq.uz/
curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://notify.eskiz.uz/
```

Without soliq.uz staff type every new client by hand. soliq.uz did not answer the server of Namecheap in December 2026. The web
server there, LiteSpeed, has one more trap: with `NOTIFICATIONS_BACKGROUND=True` the site hangs. If the new hosting also uses
LiteSpeed, set it to `False` and tell the developer first, because no e-mail or SMS leaves the site until the code is changed.
Commit `4c560e9` has that change. It was never used on a live site.

Do not delete or cancel anything at the old hosting before step 9.

1. **Get two things from the old hosting:** its `.env` file and all data of the database. There are no other files to copy.

   With a terminal on the old hosting, stop the site there first, so that nobody saves anything after the copy. Back up the
   database with `pg_dump -h localhost -U DB_USER -f ~/roadstar-backup.sql DB_NAME`, using the names from `.env`. Then, in the
   application folder with the virtualenv active:

   ```
   git status --short -uno
   git fetch origin
   git reset --hard origin/main
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py site_data save ~/roadstar.jsonl.gz
   ```

   `git status` must print nothing. If it lists files, save those changes first with `git diff HEAD > ~/server-changes.patch`.

   With only a backup file, do it on a computer that has the site and PostgreSQL 14 or newer
   ([README](README.md#run-it-on-your-computer)). Set `NOTIFICATIONS_BACKGROUND=False` in its `.env` first, or it sends the
   waiting messages to real clients. Load the backup into a new, empty database, put that database in `.env`, and run the last
   two commands.

   The file holds all clients and the passwords of the e-mail accounts. Do not send it by chat or e-mail, and delete it
   everywhere after step 9.

2. **Add the domain** in cPanel, **Domains**, **Create a New Domain**: `roadstar.uz`, with "Share document root" unticked and
   the document root `roadstar.uz`. At webname.uz, change the nameservers of the domain to those of the new hosting only after
   step 7. Visitors move to the new server within hours, some of them later.

3. **Make the database** in cPanel, **MySQL Databases**: a new database, a new user with a generated password, and
   **All Privileges** for this user on this database. cPanel puts your account name before both names.

4. **Get the code.** In cPanel, **Terminal**:

   ```
   cd ~ && git clone https://github.com/imomovbm/roadstar.git roadstar_repo
   ```

   The repository is private. Enter your GitHub username, and as the password a
   [fine-grained token](https://github.com/settings/personal-access-tokens/new) for the `roadstar` repository with the
   permission **Contents: Read-only**.

5. **Make the application** in cPanel, **Setup Python App**, **Create Application**: Python 3.13, application root `roadstar_repo`,
   application URL `roadstar.uz`, startup file `passenger_wsgi.py`, entry point `application`. The page then shows a command that
   begins with `source`. Run it in the terminal before every command below.

   cPanel may put its own `passenger_wsgi.py` in place of ours. That one starts itself again and again, and `stderr.log` fills with
   `RecursionError`. `git checkout passenger_wsgi.py` in `~/roadstar_repo` brings ours back.

6. **Write `.env`** in `~/roadstar_repo/roadstar_project`, starting from `.env.example`, and close it for others with
   `chmod 600 .env`. Take the values from the old one, except these:

   ```
   DJANGO_SECRET_KEY     a new one (command below). Everybody has to sign in again once
   DEBUG=False           with True, error pages show visitors parts of the code and settings
   DB_ENGINE=mysql       for MariaDB or MySQL. For PostgreSQL leave this line out
   DB_NAME, DB_USER, DB_PASSWORD     from step 3
   DB_PORT=              empty
   SOLIQ_API_KEY=        empty if soliq.uz does not answer the server, so that nobody waits for it
   SITE_EMAIL_HOST       the server that the new hosting gives for outgoing mail
   ```

   ```
   python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
   ```

   For the first look set `NOTIFICATIONS_BACKGROUND=False` too. Step 8 turns it on.

7. **Load the data and the design.** Upload `roadstar.jsonl.gz` to your home folder with cPanel's **File Manager** (not into
   `roadstar.uz`, which everybody can read), then:

   ```
   cd ~/roadstar_repo
   pip install -r requirements.txt
   python manage.py check
   python manage.py site_data load ~/roadstar.jsonl.gz
   python manage.py collectstatic --noinput
   ln -sfn ~/roadstar_repo/staticfiles ~/roadstar.uz/static
   touch tmp/restart.txt
   ```

   If **Setup Python App** says `stopped`, start the application there. Until then visitors see an empty list of files.

   `check` may warn about settings that you left empty on purpose, and that MariaDB does not support indexes with conditions.

   `load` makes the tables, reads everything back and compares it with the file. It must end with `every value is the same`. If
   anything differs, it says so and leaves the database empty.

8. **Look at the site,** once `https://roadstar.uz` opens without a warning. If the warning stays, the domain has no certificate
   yet: look at cPanel, **SSL/TLS Status**.

   - Sign in, open a few contracts and their PDF files, and compare the number of contracts with the old site.
   - The pages have the new design. If they have no colours and pictures, delete `staticfiles/roadstar/.htaccess`: the server does
     not accept this file. A wrong address, such as `/abc/`, shows `Sahifa topilmadi` and no code.
   - **Bizning tashkilotlar**: the column **Email yuborish** says for each organisation whether e-mails go out from its own Gmail
     or from [the site's mailbox](#the-sites-mailbox).
   - **Boshqaruv paneli**, in the menu under your name: give every person the right role, and block those who have left. Django's
     own admin panel is for superusers only. Somebody who used it without being one needs the SuperAdmin role.

   Then set `NOTIFICATIONS_BACKGROUND=True` (not with LiteSpeed, see above) and run `touch tmp/restart.txt`. **Create a test
   contract** with your own e-mail and phone, close the browser, and open the contract again after a minute. Both messages must
   show `yuborildi`, and must have arrived before you opened it again. If they leave only when somebody opens a page, this server stops work in the background:
   tell the developer before staff start.

   The test contract takes the next contract number, and keeps it when you delete the contract. To use the number again, open
   **Boshqaruv paneli**, then **Tashkilotlar**, and set the next number there.

9. **Finish.** When staff have worked on the new site for a few days, delete `roadstar.jsonl.gz` and the backup files everywhere, and
   cancel the old hosting. Keep the domain `roadstar.uz` at webname.uz and keep paying for it.
