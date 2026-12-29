# Updating the server

One update of the server is left. It brings everything that was changed so far in one go. Do it before
1 January 2027: the version without it does not start the contract numbers again in the new year.

Choose a time when nobody is working on the site, because saving can fail between steps 3 and 4. Run the commands in
the application folder, with the virtualenv active, in this order.

1. **Check `.env` on the server.** These names need a value:

   ```
   DJANGO_SECRET_KEY, DB_NAME, DB_USER, DB_PASSWORD
   ESKIZ_EMAIL, ESKIZ_PASSWORD    without them no SMS is sent
   SOLIQ_API_KEY                  without it forms are filled only from clients saved before
   DEBUG=False                    with True, error pages show visitors parts of the code and settings
   ```

   Use the new Eskiz and soliq.uz keys, not the ones that used to be in the code. `DJANGO_SECRET_KEY` and `DB_PASSWORD`
   were in the code once too. If they are still the same, change them now:

   - `DJANGO_SECRET_KEY`: put the output of this command in `.env`. Everybody has to sign in again once.

     ```
     python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
     ```

   - `DB_PASSWORD`: change it in PostgreSQL and in `.env`, then run `touch tmp/restart.txt`. The site does not open
     until all three are done.

2. **Back up the database.** Use the names from `.env`. The command asks for `DB_PASSWORD`.

   ```
   pg_dump -h localhost -U DB_USER -f ~/roadstar-backup.sql DB_NAME
   ```

3. **Update the code, the tables and the design.**

   ```
   git status --short -uno
   git fetch origin
   git reset --hard origin/main
   pip install -r requirements.txt
   python manage.py check
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

   `git status` must print nothing. If it lists files, they were changed on the server itself, and `git reset` would
   throw those changes away. Save them first with `git diff HEAD > ~/server-changes.patch`. A plain `git pull` does not
   work this time, because the history on GitHub was replaced. `.env` and the database are not touched.

   The repository is private now, so `git fetch` may ask you to sign in. Enter your GitHub username, and as the password a
   [fine-grained token](https://github.com/settings/personal-access-tokens/new) for the `roadstar` repository with the
   permission **Contents: Read-only**.

   `check` must say `System check identified no issues`. If it says that a name is missing from `.env`, go back to step 1.

4. **Restart the application:** `touch tmp/restart.txt`

5. **Look at the site.** The pages have the new design. A wrong address, such as `/abc/`, shows `Sahifa topilmadi` and
   no code.

   If the pages have no colours and pictures, the server does not accept the file that tells browsers to keep the
   design. Delete `staticfiles/roadstar/.htaccess`. The site works without it, only a little slower. If all is well, this
   command prints `immutable`:

   ```
   curl -sI "https://roadstar.uz/static/roadstar/js/app.js?v=1" | grep -i cache-control
   ```

6. **Check the e-mail of every organisation:** **Bizning tashkilotlar**, open the organisation, **Email yuborish**. It needs a
   Gmail address and its app password. Only a superuser or a SuperAdmin sees these fields.

   A Gmail app password was in the code once too. If you have not replaced it, delete it in the
   [Google account](https://myaccount.google.com/apppasswords), make a new one and enter it here.

7. **Check the users:** open **Boshqaruv paneli** in the menu under your name, give every person the right role, and block
   those who have left. Django's own admin panel is gone. Somebody who used it without being a superuser needs the
   SuperAdmin role.

8. **Create a test contract** with your own e-mail and phone, wait a few seconds and refresh its page. Both messages
   must show `yuborildi`.

   The test contract takes the next contract number, and keeps it when you delete the contract. To use the number
   again, open **Boshqaruv paneli**, then **Tashkilotlar**, and set the next number there.

9. **Remove the old code history from the server,** when everything works. It still holds the old keys.

   ```
   git reflog expire --expire=now --all
   git gc --prune=now
   ```

Later updates need only steps 2 to 5.

If no administrator can sign in any more, set a new password on the server: `python manage.py changepassword LOGIN`.

## Which static folders to keep

Keep `static/`. Inside it, `static/roadstar/` (the design) and `static/fonts/` (the fonts of the PDF files) come with
the code from GitHub, and the site needs both.

`static/assets/` holds the files of the old design. No page uses it any more. Once the new design is live and you have
checked a few pages and a PDF, you can delete it and its copy `staticfiles/assets/`. Before that, the live site still needs it.

## E-mail and SMS

There is no cron job to add. The site sends every message by itself, in the background, seconds
after a contract is saved. If you already added a cron job for `send_notifications`, delete it.

A failed message is repeated after 1 minute, 5 minutes, 30 minutes and 2 hours. After that it is
shown in red on the contract page, with a button to send it again.

Passenger can stop the site while nobody uses it. A message that was waiting to be repeated then
goes out when somebody next opens any page.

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

`python manage.py test` needs PostgreSQL and a database user that may create databases.
