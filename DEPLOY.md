# Updating the server

Run these in the application folder, with the virtualenv active, in this order.

1. Add the new keys to `.env` (see `.env.example`). They are no longer in the code:

   ```
   ESKIZ_EMAIL=...
   ESKIZ_PASSWORD=...
   SOLIQ_API_KEY=...
   ```

   Without the Eskiz keys no SMS is sent. Without the Soliq key, company lookup by INN stops working.

2. Back up the database, then update the code and the tables. `check` prints a warning for every missing key.

   ```
   git pull
   pip install -r requirements.txt
   python manage.py check
   python manage.py migrate
   ```

3. Restart the application: `touch tmp/restart.txt`

4. Add a cron job that runs every 5 minutes, with your own paths:

   ```
   */5 * * * * cd /home/USER/roadstar && /home/USER/virtualenv/bin/python manage.py send_notifications
   ```

E-mail and SMS normally go out seconds after a contract is saved. Cron sends whatever was
missed because of a provider error or a restart. If the host does not allow background
threads, set `NOTIFICATIONS_BACKGROUND=False` and run the cron job every minute.

A failed message is retried after 1 minute, 5 minutes, 30 minutes and 2 hours. After that it is
shown in red on the contract page, with a button to send it again.

## Tests

`python manage.py test` needs PostgreSQL and a database user that may create databases.
