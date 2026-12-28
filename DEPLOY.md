# Updating the server

Run these in the application folder, with the virtualenv active, in this order.

1. Add the new keys to `.env` (see `.env.example`). They are no longer in the code:

   ```
   ESKIZ_EMAIL=...
   ESKIZ_PASSWORD=...
   SOLIQ_API_KEY=...
   ```

   Without the Eskiz keys no SMS is sent. Without the Soliq key, forms are filled only from clients saved before.

   Set `DEBUG=False` in the same file. With `True`, error pages show visitors parts of the code and settings.

2. Back up the database, then update the code and the tables. `check` prints a warning for every missing key.

   ```
   git pull
   pip install -r requirements.txt
   python manage.py check
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

   `collectstatic` copies the design of the site (`static/roadstar/`). Run it after every update.

3. Restart the application: `touch tmp/restart.txt`

4. Create a test contract with your own e-mail and phone, wait a few seconds and refresh its page.
   Both messages must show `yuborildi`.

   The test contract takes the next contract number, and keeps it when you delete the contract. To use the number
   again, open **Boshqaruv paneli** in the menu under your name, then **Tashkilotlar**, and set the next number there.

5. Open **Boshqaruv paneli** and check the list of users: give every person the right role, and block those who have left.
   Django's own admin panel is gone. Somebody who used it without being a superuser needs the SuperAdmin role.

If no administrator can sign in any more, set a new password on the server: `python manage.py changepassword LOGIN`.

## Which static folders to keep

Keep `static/`. Inside it, `static/roadstar/` (the design) and `static/fonts/` (the fonts of the PDF files) come with
`git pull`, and the site needs both.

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
its `.env`. Otherwise the copy also sends the waiting messages to real clients.

## Bank details from Didox (optional)

Nothing has to be done for this. The site works without Didox, and it is off after an update.

If you get a partner token from Didox (https://t.me/Didox_account or +998 50 122 05 18), log in as the top
admin, open **Boshqaruv paneli** in the menu under your name, then **Didox**, and enter the token with the INN or JSHSHIR and the password of
your Didox account. The forms then also fill in the bank account, MFO and bank name of a new client.

Didox blocks an account for 10 minutes after 3 wrong passwords in a minute, for 24 hours after 10, and for good
after 25. So the site sends a password once. If Didox refuses it, Didox is turned off and the password has to be
typed again.

`python manage.py didox_check 123456789` (any INN) lists the names of the fields that Didox returns. The values
are hidden.

## What soliq.uz returns

`python manage.py soliq_fields 123456789` (an INN), or `python manage.py soliq_fields JSHSHIR PASSPORT`
for a YATT, lists the names of all fields that soliq.uz returns. The values are hidden, so the
list is safe to share. The forms use the fields picked in `users/soliq.py`.

## Tests

`python manage.py test` needs PostgreSQL and a database user that may create databases.
