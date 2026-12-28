# Roadstar

Roadstar is the contract system behind [roadstar.uz](https://roadstar.uz). Staff look up a client,
choose products and create a sales contract. The system numbers the contract, produces the PDF and
Word files, and sends the client an e-mail and an SMS.

It is a Django 5.2 application with a PostgreSQL database. The pages are in Uzbek.

- [Server steps still to do](#server-steps-still-to-do)
- [What it does](#what-it-does)
- [Run it on your computer](#run-it-on-your-computer)
- [Settings](#settings)
- [E-mail and SMS](#e-mail-and-sms)
- [Project structure](#project-structure)
- [Things to know before changing the code](#things-to-know-before-changing-the-code)

## Server steps still to do

The current version needs these steps on the server. The exact commands are in [DEPLOY.md](DEPLOY.md).

| Step | How to check that it is done |
|---|---|
| Replace the old Eskiz, soliq.uz and ibnux (SMS gateway) keys at the provider. They are in the git history, so treat them as public. | The old keys no longer work. |
| Add `ESKIZ_EMAIL`, `ESKIZ_PASSWORD` and `SOLIQ_API_KEY` to `.env`. | `python manage.py check` prints no `contracts.W001` warning. |
| Back up the database, update the code, install the requirements and migrate. | `python manage.py showmigrations` shows `[X]` on every line. |
| Restart the application. | A new contract opens at once and its page shows the status of each message. |
| Enter an e-mail address and Gmail app password for every department, in the admin panel. | A new contract shows its e-mail as `yuborildi` (sent). |

Remove this section when everything is done.

## What it does

| Section | What staff can do there |
|---|---|
| Bosh sahifa | See contract, product and customer totals, monthly statistics and recent activity. |
| Shartnomalar | Create a contract with a company, a sole trader (YATT) or a person. Filter the list by date and status. |
| Contract page | Edit clauses, add new ones, make additional agreements, mark the contract as signed, cancel or delete it, download PDF and Word, and see whether each message was sent. |
| Yuridik shaxslar, Jismoniy shaxslar | Keep the client lists. |
| Tashkilotlar | Keep the departments that sell. Each has its own bank details and contract numbers. |
| Mahsulotlar | Keep the products, their units and default prices. |
| SMS yuborish | Read an Excel file and list the contracts with a debt or advance of 1,000,000 or more. Only the old `.xls` format works. It does not send SMS yet. |

How client details are filled in today:

| Client | Searched by | Source |
|---|---|---|
| Company | INN | Saved clients first, then soliq.uz and Didox |
| YATT | JSHSHIR, and the passport for soliq.uz | Saved clients first, then soliq.uz and Didox |
| Person | JSHSHIR | Saved clients first, then Didox. A person registered as a YATT can also be found at soliq.uz, with the passport number |
| Department | INN | soliq.uz and Didox |

The search starts by itself when the number is complete, and the message lists the fields left to type.

| Field of a new client | Filled from |
|---|---|
| Name, address, director | soliq.uz, or Didox when soliq.uz has nothing |
| Bank account, MFO, bank name | Didox, when it is turned on. Otherwise staff type them, and the bank name follows from the MFO when a client of that bank was saved before |
| Phone, e-mail | Typed by staff. Live soliq.uz answers for two companies on 28 December 2026 had neither, and Didox does not offer them. They fill in if soliq.uz sends them for another company |

A warning appears if soliq.uz does not list the company as active. `users/lookup.py` combines the two
sources, `users/soliq.py` and `users/didox.py` pick the fields. `python manage.py soliq_fields INN` and
`python manage.py didox_check INN` list what each of them returns.

Didox is off until the top admin (a superuser or a SuperAdmin profile) turns it on under **Didox sozlamalari**
(`/users/didox`), which needs a partner token from Didox. While it is off, nothing is sent to Didox and everything
works without it. While it is on, the site sends it the INN or JSHSHIR that staff type. It was built from the
Didox documentation and has not been tried with a real token yet.

PDF and Word downloads open once the contract has a QR code. The code links to the PDF, which anyone
with the link can open without logging in.

## Run it on your computer

You need Python 3.10 or newer and PostgreSQL.

1. Get the code and install the requirements.

   ```
   git clone https://github.com/imomovbm/roadstar.git
   cd roadstar
   python3 -m venv venv            # Windows: python -m venv venv
   source venv/bin/activate        # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create a database, as a PostgreSQL administrator (on Linux, put `sudo -u postgres` before each
   command). The user needs permission to create databases, because the tests make their own.

   ```
   createuser --createdb --pwprompt roadstar
   createdb --owner=roadstar roadstar
   ```

3. Copy `.env.example` to `.env`. Fill in the `DB_` values, set `DEBUG=True`, and generate a value for
   `DJANGO_SECRET_KEY`:

   ```
   python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
   ```

   If you will load a copy of the real database, also set `NOTIFICATIONS_BACKGROUND=False`. Otherwise
   your computer sends the waiting messages to real clients.

4. Create the tables and an administrator, then start the site at http://127.0.0.1:8000.

   ```
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver
   ```

5. In a new database, open `/admin-panel/` first. Add a department, then a user profile that links your
   user to it. Until the profile exists, the site shows "not found" after login.

**The design files are not in git.** `.gitignore` excludes `static/`, so a fresh clone has only the PDF
fonts and its pages have no styling. Copy `static/assets/` from the server, and keep a backup of it.

### Tests

```
python manage.py test
```

The tests need PostgreSQL. They never send a real e-mail or SMS.

## Settings

All settings are read from `.env`, which is never committed.

| Name | Needed | Meaning |
|---|---|---|
| `DJANGO_SECRET_KEY` | Yes | Random secret, different on every installation |
| `DEBUG` | No | `True` only on your own computer. Default `False` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Yes | PostgreSQL database |
| `DB_HOST`, `DB_PORT` | No | Default `localhost` and `5432` |
| `DB_CONN_MAX_AGE` | No | Seconds to keep a database connection open. Default `60` |
| `ESKIZ_EMAIL`, `ESKIZ_PASSWORD` | For SMS | Eskiz.uz account |
| `SOLIQ_API_KEY` | For lookup | Key for company and YATT lookup at soliq.uz |
| `NOTIFICATIONS_BACKGROUND` | No | `False` stops the automatic sending of e-mail and SMS. Use it for a test copy that has the real database. Default `True` |
| `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | No | Not used for contract e-mails, which go out from each department's own Gmail |

## E-mail and SMS

Creating a contract does not wait for Gmail or Eskiz. The messages are saved in the database together
with the contract, and a background thread of the web process sends them a few seconds later. No cron
job is needed.

A failed message is retried four times over about two and a half hours. After that the contract page
shows it in red with a **Qayta yuborish** (send again) button. The admin panel lists all messages under
Notifications, with the error for each.

If the web process stops while a message is waiting, the next process continues. When Passenger has
stopped the site because nobody uses it, that happens at the next visit to any page.
`python manage.py send_notifications` sends everything that is due by hand.

| Problem | Likely cause |
|---|---|
| `Tashkilot uchun email yoki app parol kiritilmagan` | The department has no e-mail or Gmail app password. Add both in the admin panel, because the site's own form does not have these fields. |
| `.env faylida ESKIZ_EMAIL va ESKIZ_PASSWORD yo'q` | The Eskiz keys are missing from `.env`. |
| `Soliq xizmati sozlanmagan` | `SOLIQ_API_KEY` is missing from `.env`. |
| `Soliq xizmati kalitni qabul qilmadi` | soliq.uz refused `SOLIQ_API_KEY`. Check that the new key is in `.env`. |
| Bank details are not filled in for new clients | Open **Didox sozlamalari**. It shows whether Didox is on and why it last refused. |
| `Soliq xizmati javob bermadi` | soliq.uz is not answering. Type the details by hand or try again later. |
| The search button on a client or contract form does nothing | `collectstatic` was not run after the update. |
| Messages stay at `navbatda` (queued) after refreshing the page | The message is waiting for its next retry, or `NOTIFICATIONS_BACKGROUND` is `False`. |

## Project structure

| Path | Contents |
|---|---|
| `contracts/` | Contracts, clauses, additional agreements and messages |
| `contracts/services.py` | Creating and editing a contract, contract numbers |
| `contracts/notifications.py` | The e-mail and SMS queue |
| `contracts/utils.py` | PDF, Word and QR code files, default clause texts |
| `users/` | Login, staff profiles, departments, clients, soliq.uz lookup, dashboard |
| `products/` | Products |
| `sms_gate/` | The Excel page |
| `roadstar_project/` | Settings and main URLs |
| `static/fonts/` | Fonts for the PDF files |
| `static/roadstar/js/client-lookup.js` | Fills the client fields on all forms |
| `passenger_wsgi.py`, `tmp/restart.txt` | Start and restart the application under Passenger |

Addresses that are not in the menu: `/admin-panel/` is the admin panel, and `/users/create-user/` adds a
staff member (superusers only).

## Things to know before changing the code

- **SMS text:** do not change the wording in `contracts/notifications.py` before Eskiz has approved the
  new text.
- **Domain:** `roadstar.uz` is written in `ALLOWED_HOSTS` in `settings.py`, in the QR code links in
  `contracts/utils.py` and in the SMS link in `contracts/notifications.py`. Change all of them together.
- **Product number 1:** the product with id 1 is left out of the contract page, PDF and Word file. In a
  new database, make the first product a placeholder.
- **Access:** every logged-in user can choose any department. The role in a profile is only displayed and
  does not limit anything.
- **Cancelled contracts:** the QR code of a cancelled contract opens a page that needs a login, so
  clients cannot see it.
- **New files in `static/`:** git ignores them unless you use `git add -f`. After changing static files on
  the server, run `python manage.py collectstatic`.
