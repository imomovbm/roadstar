# Roadstar

Roadstar is the contract system behind [roadstar.uz](https://roadstar.uz). Staff look up a client,
choose products and create a sales contract. The system numbers the contract, produces the PDF and
Word files, and sends the client an e-mail and an SMS.

It is a Django 5.2 application with a PostgreSQL or MariaDB database. The pages are in Uzbek,
Russian and English.

- [Server steps still to do](#server-steps-still-to-do)
- [What it does](#what-it-does)
- [Run it on your computer](#run-it-on-your-computer)
- [Settings](#settings)
- [E-mail and SMS](#e-mail-and-sms)
- [Languages](#languages)
- [Project structure](#project-structure)
- [Admin panel](#admin-panel)
- [Django's own panel](#djangos-own-panel)
- [Things to know before changing the code](#things-to-know-before-changing-the-code)

## Server steps still to do

The site runs at webname.uz. A move to Namecheap was stopped on 29 December 2026, and the server at webname.uz was updated the same
evening. Later updates are in [DEPLOY.md](DEPLOY.md#update-the-site). These steps of that update are left:

1. **Compare the newest contracts with the copy at Namecheap.** Contracts that were saved there on 29 December exist only there.
2. **Boshqaruv paneli**, in the menu under your name: give every person the right role, and block those who have left.
3. **Create a test contract** with your own e-mail and phone, wait a few seconds and refresh its page. Both messages must show
   `yuborildi`. The contract keeps its number when you delete it. To use the number again, set the next number under
   **Boshqaruv paneli**, **Tashkilotlar**.
4. **When everything has worked for a few days,** remove what the update left behind. These files and the old code history hold old
   keys and all clients:

   ```
   rm -f ~/env-backup ~/server-changes.patch ~/roadstar-before-update.sql
   git branch -D before-update
   git reflog expire --expire=now --all
   git gc --prune=now
   ```

Remove this section when they are done.

## What it does

| Section | What staff can do there |
|---|---|
| Bosh sahifa | See this month's contracts, open and closed totals, the last six months, and best-selling products, for the chosen department or for all. A SuperAdmin also sees the latest changes. |
| Shartnomalar | Create a contract with a company, a sole trader (YATT) or a person, or copy an older one. Search by number, client, INN or phone, filter by date and status, and download the list to Excel. With Didox on, also filter by the status there. |
| Contract page | See which stage the contract has reached, edit its text, make [additional agreements](#additional-agreements), mark the contract as signed, cancel or delete it, download PDF and Word, and see whether each message was sent. With Didox on, [send it to Didox](#contracts-in-didox) and see whether the client has signed. |
| Yuridik shaxs va YATT, Jismoniy shaxslar | Keep the client lists, search them, download them to Excel and start a contract from a client's page. |
| Bizning tashkilotlar | Keep the departments that sell. Each has its own bank details, its own [contract template](#contract-templates) and its own contract numbers, which start from 1 every year. |
| Mahsulotlar | Keep the products, their units and default prices. An archived product is not offered in new contracts, and old contracts keep it. The site picks the picture of a product from its name, and you can choose another one on the product form. It is only a picture and does not appear in contracts. |
| Bell, Xabarlar tarixi | The bell counts the e-mails and SMS that did not reach a client. Two ticks mark one, or all, as read, for example when the client gets the contract on paper. The mark is for the whole department. **Xabarlar tarixi** (message history) lists every message of the chosen department with its text, time, error and who marked it. |
| Harakatlar tarixi | Only for SuperAdmin and superusers, in the [admin panel](#admin-panel): who created, changed or deleted what, and when, with the old and the new value. Filters by person, action, kind, department and date. The button **O'zgarishlar tarixi** on a contract shows its own history. |
| Qarzdorlar | Read an Excel file and list the contracts with a debt or advance of 1,000,000 or more. Both `.xls` and `.xlsx` work. It does not send SMS yet. |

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

Didox is off until an administrator (a superuser or a SuperAdmin profile) turns it on in the admin panel
(**Boshqaruv paneli**, **Didox**), which needs a partner token from Didox. While it is off, nothing is sent to Didox and everything
works without it. While it is on, the site sends it the INN or JSHSHIR that staff type, and the contracts that staff
[send to it](#contracts-in-didox). It was built from the Didox documentation and has not been tried with a real token yet.

**Shartnoma matni** shows the whole text of an open contract on one page. Staff can add, remove and move points
and sections there, put back the template's text of one point or of the whole contract, keep a text to use it in
other contracts, and see the finished contract before saving. The numbers follow from the order. If another
point mentions a number that changed ("2.1-банд"), the page shows where and updates it with one click. The site writes section 1 (the goods)
and the values in the last one (the parties).

The editor offers bold, italic, underline, strikethrough, superscript and subscript, lists and
alignment. The page, the PDF and the Word file show the same result. Text pasted from Word keeps these
formats and loses its fonts and colours.

PDF and Word downloads open once the contract has a QR code. The code links to the PDF, which anyone
with the link can open without logging in. Both files have the same text and table, and are named after the number of
the contract and the client: `12 BUXORO AGRO MCHJ.pdf`. After a cancellation the PDF says that the contract is cancelled.

Every product on the contract form has an optional note, **Izoh**, for example a colour or a VIN. It is printed right
after the name of the product in the table of this contract, and nowhere else.

### Contract templates

Every department has its own contract text. Open **Bizning tashkilotlar**, the department, **Shartnoma shabloni**, and change
it in the same editor. Everybody who may work in the department can do this, and the activity log keeps who changed what.

- **A new contract** starts with a copy of its department's template. After that the two are separate: changing the template
  does not change any contract that exists, and changing a contract does not change the template.
- **A department without its own template yet** uses the standard text of the site.
- **Another department's template** can be copied with **Boshqa tashkilotdan ko'chirish** and then changed.
- **The table of products** in section 1 is changed there too, under **Jadval ustunlarini o'zgartirish**: add, delete, move and
  rename columns, and choose what each one shows. The product's name is always one of them. A single contract can have other
  columns: change them on its **Shartnoma matni** page.
- **The last section** has the details of the two sides, and the site fills in their values. Its heading can be changed, and under
  **Qatorlarni o'zgartirish** its lines: add, delete, move and rename them, and choose what each one shows. Both sides have the
  same lines. A line that a side cannot have, such as the bank of a person, is left out. A single contract can have other lines
  too, and its additional agreements follow it.
- **Not in the template:** the title, the introduction and the text of section 1. The site writes them.
- **The names of the two sides** are “СОТУВЧИ” and “СОТИБ ОЛУВЧИ” everywhere. Contracts from before this keep the older names in
  their introduction and section 1 (`ContractNew.old_party_names`), because their clients signed those words.

### Additional agreements

**Qo'shimcha kelishuv tuzish** on the page of a contract opens one form: the table of products at the top, the points of the
contract below. Staff change, add or remove products there, or tick a point and write its new text. Only what changed goes into the
agreement. It is a document of its own, with its own number, PDF, Word file and QR code: `12-1 BUXORO AGRO MCHJ.pdf` is the first
agreement to contract 12.

- **The contract does not change.** Its page, PDF and Word file stay as they were signed, and its page says which agreement has the new table.
- **Which contracts:** open and closed ones, not the cancelled.
- **More than one:** each agreement starts from what the earlier ones left. Only the last one can be changed or deleted. When it is
  deleted, the contract is back to what the one before it says, and its number is not used again.
- **Sums:** the home page, the lists and their Excel files count the sum of the last agreement that has a table. Under the sum, the
  contract page also shows the one in the contract.

### Contracts in Didox

Nothing of this is shown until an administrator enters the partner token and connects the Didox account of the
organisation, both under **Boshqaruv paneli**, **Didox**. An account signs in with the INN of the organisation, or with the
JSHSHIR of an employee who may act for it. The account beside the token counts for the organisation with the same INN.

1. Staff change the contract until it is final, then press **Didoxga yuborish** on its page. Saving a contract never sends it.
2. The site puts the PDF into Didox as an unsigned draft. Without a name, an address and an INN or JSHSHIR of both sides the
   button is not there, and the page says what is missing.
3. Somebody with the E-IMZO key of the organisation signs the draft, [on this page](#signing-with-e-imzo) or on
   [didox.uz](https://didox.uz). Didox then sends it to the client.
4. The contract page and the list show the status: draft, waiting for the client, signed, rejected with the reason, or cancelled.
   A signed document can be downloaded with its signatures.

- **A change after step 2:** the page says that the draft is out of date, and **Qoralamani yangilash** replaces it. If
  somebody signs the old draft anyway, the page says that Didox has another text.
- **After step 3** the client has the text, so the contract cannot be edited or deleted here. Cancel it on didox.uz first, or
  make an additional agreement. A rejected or cancelled contract can be corrected and sent again.
- **Statuses** are asked for after visits to any page, at most every five minutes, and with the button **Holatini tekshirish**.
  When nobody visits the site, they wait for the next visit. Nothing is closed or cancelled here by itself.
- The document is of Didox's type "any document" (`000`). It stays in Didox and does not go to soliq.uz. Every document
  that is signed and sent counts in Didox's [prices](https://didox.uz/tariffs), even when the client rejects it.
- Additional agreements are not sent yet, and a sent document can only be cancelled on didox.uz.

`contracts/didox_documents.py` does the work. `contracts/test_didox.py` has a pretend Didox for tests.

#### Signing with E-IMZO

The button **E-IMZO bilan imzolash** is shown on a draft once the site key is entered under **Boshqaruv paneli**, **Didox**. Without
it, the page sends people to didox.uz. The site key (API-KEY) is not a key that signs. It only lets the pages of one domain talk
to the E-IMZO program, and the New Technologies centre gives it out, see [DEPLOY.md](DEPLOY.md#signing-on-the-site-optional).

The signer needs the E-IMZO program (3.37 or newer) running on a computer, and the key of the organisation there as a file, a USB token or an
ID card. Then:

1. `static/roadstar/js/eimzo.js` asks the program for its keys and offers the ones with the INN of the organisation first.
2. The server fetches the JSON of the draft from Didox, and only when the contract here has not changed since.
3. E-IMZO asks for the password in its own window and signs. The key and the password never leave the signer's computer.
4. The server gets a timestamp from Didox (`/v1/dsvs/timestamp`), so no E-IMZO-SERVER is needed, and passes the signature on
   (`/v1/documents/{id}/sign`). Didox checks it and sends the contract to the client.

Both parts were built from the documentation ([Didox](https://api-docs.didox.uz/ru/integrators-eimzo),
[E-IMZO](https://github.com/qo0p/e-imzo-doc)) and have not been tried with a real key. On your own computer
(`127.0.0.1` or `localhost`) you can use the keys for these two addresses from section 1.1 of the E-IMZO document.

## Run it on your computer

You need Python 3.10 or newer and a database: PostgreSQL 14 or newer, or MariaDB 10.5 or newer. The steps are for PostgreSQL.
For MariaDB, make the database with the character set `utf8mb4` and set `DB_ENGINE=mysql` in `.env`.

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

5. Log in. In a new database the site first asks you to add a department (tashkilot). Then choose it.

The design is in `static/roadstar/` and needs no internet connection: Bootstrap, icons and fonts are stored
there too.

### Tests

```
python manage.py test
```

The tests run on the database that `DB_ENGINE` names. Run them on both when you change a query or a model: the live site uses
MariaDB. They never send a real e-mail or SMS.

## Settings

All settings are read from `.env`, which is never committed.

| Name | Needed | Meaning |
|---|---|---|
| `DJANGO_SECRET_KEY` | Yes | Random secret, different on every installation |
| `DEBUG` | No | `True` only on your own computer. Default `False` |
| `DB_ENGINE` | For MariaDB | `mysql` for MariaDB or MySQL. Default `postgresql` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Yes | The database |
| `DB_HOST`, `DB_PORT` | No | Default `localhost` and the usual port of the database |
| `DB_CONN_MAX_AGE` | No | Seconds to keep a database connection open. Default `60` |
| `ESKIZ_EMAIL`, `ESKIZ_PASSWORD` | For SMS | Eskiz.uz account |
| `SOLIQ_API_KEY` | For lookup | Key for company and YATT lookup at soliq.uz |
| `DIDOX_URL` | No | `https://testapi3.didox.uz`, Didox's test server, on a test copy. Default: the real Didox |
| `NOTIFICATIONS_BACKGROUND` | No | `False` stops the automatic sending of e-mail and SMS, and the automatic look at the statuses in Didox. Use it for a test copy that has the real database. Default `True` |
| `SITE_EMAIL_PASSWORD` | For e-mail | Password of the site's own mailbox. While it is empty, only organisations with their own Gmail send e-mails |
| `SITE_EMAIL`, `SITE_EMAIL_HOST`, `SITE_EMAIL_PORT` | No | Another mailbox, its server and port. Default `shartnomalar@roadstar.uz`, `web4.webspace.uz` and `587` |

## E-mail and SMS

The client gets the e-mail in the name of the organisation that made the contract:

| The organisation has | The e-mail comes from | The client's reply goes to |
|---|---|---|
| A Gmail address and its app password | Its own Gmail | Its own Gmail |
| Only an address | The site's mailbox | That address |
| Neither | The site's mailbox | The site's mailbox |

Both are entered under **Bizning tashkilotlar**, **Email yuborish**. To go back to the site's mailbox, empty the address
there. If Gmail refuses the password, the e-mail does not go out from the site's mailbox instead: the staff see the error.

Creating a contract does not wait for the mail server or Eskiz. The messages are saved in the database together
with the contract, and a background thread of the web process sends them a few seconds later. No cron
job is needed.

A failed message is retried four times over about two and a half hours. After that it is shown in red, and the
bell counts it until somebody marks it as read. **Xabarlar tarixi**, under the bell, lists all messages with the
error for each.

After the first failure every message has its own button, **SMSni qayta yuborish** or **Emailni qayta yuborish**,
on the contract page and in the history. Nobody has to wait for the next retry. The button sends only that one
message: sending an SMS again does not send the e-mail again. When a message was
handed over but no answer came, the client may have it already. The site then does not repeat it, shows it in
red and leaves the decision to the staff.

If the web process stops while a message is waiting, the next process continues. When Passenger has
stopped the site because nobody uses it, that happens at the next visit to any page.
`python manage.py send_notifications` sends everything that is due by hand.

| Problem | Likely cause |
|---|---|
| `Tashkilotning Gmaili ham, saytning umumiy pochtasi ham sozlanmagan` | `SITE_EMAIL_PASSWORD` is missing from `.env`. Or give the organisation its own Gmail under **Bizning tashkilotlar**, as a superuser or SuperAdmin. |
| `Saytning umumiy pochtasi parolni qabul qilmadi` | `SITE_EMAIL_PASSWORD` in `.env` is not the password of the mailbox. |
| `Saytning umumiy pochtasi bilan bog'lanib bo'lmadi` | `SITE_EMAIL_HOST` is not the mail server, its certificate is for another name, or the port is closed. `python manage.py sendtestemail YOUR_ADDRESS` shows the exact reason. |
| The e-mail is `yuborildi`, but the client does not have it | Their spam folder first. Then the inbox of the site's mailbox: a mail server that refuses the e-mail later writes there. |
| `.env faylida ESKIZ_EMAIL va ESKIZ_PASSWORD yo'q` | The Eskiz keys are missing from `.env`. |
| `Eskiz (SMS xizmati) bilan bog'lanib bo'lmadi` | Eskiz is down, or this computer cannot reach `notify.eskiz.uz`. Open that address in its browser, and check the VPN and the firewall. |
| `Gmail bilan bog'lanib bo'lmadi` | No internet, or port 587 to `smtp.gmail.com` is closed. |
| `Soliq xizmati sozlanmagan` | `SOLIQ_API_KEY` is missing from `.env`. |
| `Soliq xizmati kalitni qabul qilmadi` | soliq.uz refused `SOLIQ_API_KEY`. Check that the new key is in `.env`. |
| There is no button **Didoxga yuborish** | The organisation is not connected: **Boshqaruv paneli**, **Didox**. Or the contract is closed or cancelled. |
| There is no button **E-IMZO bilan imzolash** | The site key is not entered (**Boshqaruv paneli**, **Didox**), or the draft is out of date: press **Qoralamani yangilash** first. |
| The page cannot reach E-IMZO | The program is not running on that computer, or the browser asked for access to programs on the computer and somebody refused: allow it in the settings of the site, beside the address. |
| Bank details are not filled in for new clients | Open **Boshqaruv paneli**, **Didox**. It shows whether Didox is on and why it last refused. |
| `Soliq xizmati javob bermadi` | soliq.uz is not answering. Type the details by hand or try again later. |
| A page has no styling or its buttons do nothing | `collectstatic` was not run after the update. |
| Messages stay at `navbatda` (queued) without an error | `NOTIFICATIONS_BACKGROUND` is `False`. |

## Languages

Staff choose Uzbek, Russian or English with the globe at the top of the page, on a phone in the menu under
their name, or on the sign-in page. The browser remembers the choice for a year. Everyone starts in Uzbek.

The language changes only what staff see. The contract, its PDF and Word files, the SMS and the e-mails to clients
are the same in every language.

The texts in the code are the Uzbek ones, and `locale/ru` and `locale/en` hold their translations. To add or change a text:

1. Write it in Uzbek, marked as a text to translate:

   | Where | How |
   |---|---|
   | Template | `{% translate "Saqlash" %}`, or `{% blocktranslate with code=contract.code %}...{% endblocktranslate %}` with a value inside |
   | Python | `_("Mijoz saqlandi.")` with `gettext`, or with `gettext_lazy` outside a view |
   | JavaScript | `gettext("Saqlash")`, and `interpolate(gettext("%s ta"), [n])` with a value inside |
   | Python text that is saved in the database | `gettext_noop("...")`, and `{{ text\|translate_stored }}` in the template |

2. Collect the texts, write the translations in the `.po` files, and compile them. This needs the
   [gettext](https://www.gnu.org/software/gettext/) tools on your computer.

   ```
   python manage.py makemessages -l ru -l en --no-location --no-wrap --no-obsolete
   python manage.py makemessages -l ru -l en -d djangojs --no-location --no-wrap --no-obsolete -i vendor -i admin -i assets
   python manage.py compilemessages -l ru -l en -l uz
   ```

3. Remove the lines marked `fuzzy` after checking those translations: gettext guessed them.
4. Run the tests and commit the `.po` and `.mo` files. The server uses the `.mo` files and needs no gettext tools.

The tests in `roadstar_project/tests.py` open every page in each language and fail if a text has no translation.

## Project structure

| Path | Contents |
|---|---|
| `contracts/` | Contracts, clauses, additional agreements and messages |
| `contracts/services.py` | Creating and editing a contract, contract numbers |
| `contracts/notifications.py` | The e-mail and SMS queue, and what the bell shows |
| `contracts/didox_documents.py`, `didox_views.py` | Contracts in Didox: sending, signing, statuses, and what the contract page shows about them |
| `static/roadstar/js/eimzo.js` | Signing on the contract page with the E-IMZO program of the signer |
| `contracts/message_views.py` | The message history and the "mark as read" ticks |
| `contracts/activity.py`, `users/activity_views.py` | The log of who did what, and its page |
| `contracts/utils.py` | What each document says, QR codes, default clause texts |
| `contracts/paper.py` | How a document is drawn. `PdfPaper` and `WordPaper` have the same methods, so one description gives both files |
| `contracts/goods.py` | The table of products: its lines, columns and totals, for the page, the PDF and the Word file |
| `contracts/columns.py` | Which columns the table of products has, in a template and in a contract |
| `contracts/parties.py` | The last section: its heading, its lines and the details of the two sides |
| `contracts/agreements.py` | What additional agreements change, and what is in force after them |
| `contracts/agreement_views.py` | Their pages and files |
| `contracts/sections.py` | The sections and points of a contract and of the templates |
| `contracts/clauses.py` | Reads the text from the clause editor and writes it to the page, the PDF and the Word file |
| `users/` | Login, staff profiles, departments, clients, soliq.uz lookup, dashboard |
| `products/` | Products |
| `sms_gate/` | The Excel page |
| `roadstar_project/` | Settings and main URLs |
| `roadstar_project/language.py` | The chosen language, and the texts for the scripts |
| `roadstar_project/requests.py` | Compresses the pages, and leads back to a form after the login |
| `roadstar_project/warmup.py` | What a new web process prepares before its first visitor |
| `locale/` | The Russian and English texts. `locale/uz` has only texts of Django that it does not have in Uzbek itself |
| `static/fonts/` | Fonts for the PDF files |
| `static/roadstar/` | The design of the site: `css/app.css`, and `js/app.js` for all pages |
| `static/roadstar/js/contract-form.js` | Product rows, totals and client search on the contract form |
| `static/roadstar/js/agreement-form.js` | The form of an additional agreement. The product rows come from `contract-form.js` |
| `static/roadstar/js/client-lookup.js` | Fills the client fields on all forms |
| `static/roadstar/js/rows.js` | The columns of the table of products and the lines of the last section, on the same page as the points |
| `static/roadstar/js/points.js` | Adds, removes and moves the points of a contract, and follows their numbers |
| `static/roadstar/js/editor.js` | The formatting buttons above the text |
| `static/roadstar/js/city-chart.js` | The 3D city on the home page: a tower for every month and lorries on the streets. It uses `vendor/three/`, a small build of three.js |
| `static/roadstar/js/home-chart.js` | The switch between the city and the line graph, and the line graph itself. Without 3D support the page shows plain columns instead of the city |
| `static/roadstar/js/gate-truck.js` | The 3D lorry on the sign-in page. The form works without it |
| `static/roadstar/js/lorries.js` | The 3D lorry models used by `city-chart.js`, `gate-truck.js` and `models.js` |
| `products/kinds.py` | Guesses from a product's name which picture it gets: a tipper, a tanker, a tyre. The product form can also set the picture by hand. When many products show the wrong one, add a word to the list in this file |
| `static/roadstar/img/things/`, `css/things.css` | The small pictures of products and organisations, and how they move |
| `static/roadstar/js/showroom.js`, `js/models.js` | The 3D model beside the product form. Without 3D support the page shows the flat picture |
| `static/roadstar/js/street.js`, `js/department-form.js` | The street of organisations and the building beside the organisation form |
| `static/roadstar/js/road-truck.js` | The lorry on the contract page |
| `static/roadstar/img/logo.svg` | The Road Star logo |
| `users/templates/users/layout.html` | The frame of every page: menu, search, messages |
| `users/panel.py`, `forms.py`, `panel_urls.py` | The admin panel. A new page of it adds its tab to `users/templates/users/panel/_tabs.html` |
| `apendos/` | [Django's own panel](#djangos-own-panel): `admin.py` its lists, `findings.py` its checks, `recording.py` what the site writes down for it |
| `users/listing.py`, `xlsx.py` | Paging, date filters and Excel export of the lists |
| `users/saving.py` | Saves a form, or says what is wrong with it instead of an error page |
| `passenger_wsgi.py`, `tmp/restart.txt` | Start and restart the application under Passenger |

## Speed

- **Scripts, styles and icons** stay in the browser for a year. Write `{% asset 'roadstar/js/app.js' %}` in a template: it adds a
  number to the address that changes with the file, so nobody sees an old one. `static/roadstar/.htaccess` gives Apache the
  rules, and `collectstatic` copies it with the files.
- **Lists** count their rows once: give the number to `paginate(..., count=...)`. Leave out what a list does not show,
  above all the text of the contracts: `.defer('sections')`.
- **Excel files** are written by `users/xlsx.py`, because openpyxl needs about ten times as long.
- **Messages** to clients are sent, and statuses are asked from Didox, after the page is answered.

Slow for a reason: checking a password, and the questions to soliq.uz and Didox, which take as long as those sites need.

## Admin panel

**Boshqaruv paneli** is in the menu under the name of a superuser or a SuperAdmin, at the top right (`/admin-panel/`).
It keeps the rules of the site. Django's own admin is [for superusers only](#djangos-own-panel), at an address that no page shows.

| Tab | What it does |
|---|---|
| **Foydalanuvchilar** | Add a person, change their login, role and organisations, give them a new password, block and unblock them |
| **Tashkilotlar** | Who works in which organisation, and the number that the next contract gets |
| **Didox** | The partner token: turns the lookup of bank details on or off. Below it, the site key for [signing here](#signing-with-e-imzo) and the Didox account of each organisation that [sends contracts](#contracts-in-didox) |
| **Harakatlar tarixi** | Who created, changed or deleted what, and when. The page of a person links to what that person did |

- **Passwords:** the site keeps only a hash, so an old password cannot be shown. A new one is shown once, right after it
  is set, and signs the person out everywhere. When no administrator can sign in, run
  `python manage.py changepassword LOGIN` on the server.
- **Organisations of a person:** all of them, or a list. Somebody with a list cannot choose, open or change the
  contracts and the details of other organisations. Clients and products are shared by everyone.
- **Roles:** SuperAdmin has the panel, the e-mail settings of the organisations and all organisations. Filial and Moder have the same rights.
- **Leaving staff:** block them. Users are not deleted, because contracts and the log keep their author.
- **Superusers** (`createsuperuser`) are like SuperAdmin, and only another superuser can change them.

## Django's own panel

Type `/apendos/` after the address of the site. It opens for superusers. Anybody else who is signed in, SuperAdmin included, gets
the usual "page not found", and somebody who is signed out gets the sign-in page. No page of the site links to it: keep it so.

- **The start page** looks for bugs and misuse by itself, with 16 checks. Among them are errors of the site, missing server settings, messages
  that did not leave, two contracts with one number, sums that do not match the products, guessed passwords, changed rights,
  deleted contracts, sums that became much lower, and work at night. Below them are what happens at this moment, a map of the hours
  when people work, and what each of them did. **Ko'rdim** puts a finding away until something new is found, in this browser only.
- **The lists** have everything that the site saves, with search and filters. A click on a row opens it beside the list, and the
  arrow keys go through the list. A record shows what belongs to it and who changed it when.
- **What can be changed** is limited to what does not break the documents. Texts, products and sums of a contract are changed on the
  site. A contract that the client has in Didox, and your own account, are locked. Every change is in **Harakatlar tarixi**.
- **What can be deleted for good:** contracts that were deleted on the site before (from here they can also be brought back), clients
  without contracts, products that no contract has, ready clauses, errors and refused sign-ins.
- **Passwords and tokens** are never shown, only whether they are there.

The site writes down its errors (each once, with a counter) and refused sign-ins for 180 days. Of a login that does not exist it
keeps only the first two characters, because people sometimes type their password there.

The code is in `apendos/`. A new check is one function in `findings.py`, and a new list is one class in `admin.py` and a line in the menu at the
end of that file. `fields` can be changed there, `facts` are only shown. Never put a password or a token in either.

## Things to know before changing the code

- **New texts:** every text that staff see needs a Russian and an English translation, see [Languages](#languages).
- **SMS text:** do not change the wording in `contracts/notifications.py` before Eskiz has approved the
  new text.
- **Domain:** `roadstar.uz` is written in `ALLOWED_HOSTS` in `settings.py`, in the QR code links in
  `contracts/utils.py` and in the SMS link in `contracts/notifications.py`. Change all of them together.
- **Contract numbers:** a new contract gets the number after its department's latest contract of the same year, so every
  department starts from 1 on 1 January without a yearly job or a manual change. A contract deleted on the site keeps
  its number. To correct the numbers, set the next one in the admin panel under **Tashkilotlar**. It must be higher than every
  number of this year that is in use.
- **Department of a contract:** the one that was chosen when it was created. Editing the contract while another
  department is chosen changes neither its department nor its number. To move a contract, copy it while the right
  department is chosen, and delete the old one.
- **Product number 1:** the product with id 1 is left out of the contract page, PDF and Word file. In a
  new database, make the first product a placeholder.
- **Sum of a contract:** `ContractNew.summ` is the sum in the contract itself. `current_summ`, and `CURRENT_SUMM` in queries, is the
  one after its additional agreements. Lists and totals use the second. To count the signed sums again, make both return
  `summ`, and let `goods_sold()` in `contracts/agreements.py` read only the products of the contracts.
- **Access:** see [Admin panel](#admin-panel). A new view that opens a contract by its id must use `_contract()` in
  `contracts/views.py`, and one that opens a department `profile.allowed_departments()`. Otherwise it ignores the organisations a person is limited to.
- **Activity log:** it fills itself. `contracts/activity.py` listens to `.save()`, `.create()` and `.delete()` of the
  models and fields in its `TRACKED` list, so add a new field there. `.update()`, `bulk_create()` and many-to-many
  fields are not seen: call `activity.record()` beside them. Passwords and tokens are logged as changed, without the value.
- **Standard contract text:** `get_default_paragraph_text` in `contracts/utils.py` is only the text that a department has until
  it saves its own [template](#contract-templates). Do not change it there: contracts from before the templates, whose text was never saved in the
  points editor, still read it from there, so they would change too, with their PDF.
- **New format in the clause editor:** add it to `contracts/clauses.py` first, for the page, the PDF and the Word
  file. Everything that file does not know is removed when the text is saved.
- **Cancelled contracts:** the QR code of a cancelled contract opens its PDF without a login, marked as cancelled.
- **New files in `static/`:** git keeps only `static/roadstar/` and `static/fonts/` and ignores the rest. After
  changing static files on the server, run `python manage.py collectstatic`.
