# Updating the server

Run these in the application folder, with the virtualenv active, in this order.

1. Add the new keys to `.env` (see `.env.example`). They are no longer in the code:

   ```
   ESKIZ_EMAIL=...
   ESKIZ_PASSWORD=...
   SOLIQ_API_KEY=...
   ```

   Without the Eskiz keys no SMS is sent. Without the Soliq key, forms are filled only from clients saved before.

2. Back up the database, then update the code and the tables. `check` prints a warning for every missing key.

   ```
   git pull
   pip install -r requirements.txt
   python manage.py check
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

   Without `collectstatic` the search button on the client and contract forms does nothing,
   because its code is in `static/roadstar/js/client-lookup.js`.

3. Restart the application: `touch tmp/restart.txt`

4. Create a test contract with your own e-mail and phone, wait a few seconds and refresh its page.
   Both messages must show `yuborildi`.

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

With a Didox partner token the forms also fill in the bank account, MFO and bank name of a new client.

1. Ask the Didox account manager for a partner token: https://t.me/Didox_account or +998 50 122 05 18.
2. Add three lines to `.env`. The login is the INN or JSHSHIR of your Didox account, with the
   password chosen when it was registered:

   ```
   DIDOX_PARTNER_TOKEN=...
   DIDOX_LOGIN=...
   DIDOX_PASSWORD=...
   ```

3. Restart the application, then run `python manage.py didox_check 123456789` (any INN) as the user that
   runs the site. It must print `Login: OK` and the names of the returned fields. The values are hidden.

**Do not repeat a refused login.** Didox blocks an account for 10 minutes after 3 wrong passwords in a
minute, for 24 hours after 10, and for good after 25. The site sends a refused password only once, and
tries again after `.env` changes. `didox_check` sends it every time you run it.

The site keeps the Didox login in `tmp/cache/`, so it must be able to write to that folder. If it cannot, it
does not log in, and the rest of the form is filled as before.

## What soliq.uz returns

`python manage.py soliq_fields 123456789` (an INN), or `python manage.py soliq_fields JSHSHIR PASSPORT`
for a YATT, lists the names of all fields that soliq.uz returns. The values are hidden, so the
list is safe to share. The forms use the fields picked in `users/soliq.py`.

## Tests

`python manage.py test` needs PostgreSQL and a database user that may create databases.
