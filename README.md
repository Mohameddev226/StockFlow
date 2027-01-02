# StockFlow

Inventory management system built with Django and PostgreSQL: products,
warehouses, purchases, sales, returns, expenses, reports, user roles and an audit log,
with a public website and sign-in in front of them.

## Setup

You need Python 3.12 or newer and Docker (or your own PostgreSQL server).
Commands are for PowerShell. On macOS or Linux, use `.venv/bin/python`.

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env    # then fill it in, with DJANGO_DEBUG=True
docker compose up -d --wait
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py createsuperuser
.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000/. `createsuperuser` makes the first administrator.
After the first setup on Windows, double-click `start-stockflow.bat` to start
Docker, the database and the site together.
Public registration can never create one.

Then fill in **Settings** (company name, currency), add your suppliers and
products, or import products from Excel.

## Google sign-in

1. In the [Google Cloud console](https://console.cloud.google.com/), create a
   project and configure the OAuth consent screen with the `openid`, `email` and
   `profile` scopes.
2. Create an OAuth client ID of type **Web application**.
3. Add these authorized redirect URIs:
   - `http://127.0.0.1:8000/accounts/google/login/callback/`
   - `https://YOUR-DOMAIN/accounts/google/login/callback/`
4. Put the client ID and secret in `.env` as `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`, then restart the server.

The address must match exactly, so open the site at `127.0.0.1`, not
`localhost`, unless you register that address too. Without credentials the
button is disabled in development and hidden in production.

## How access works

| Status | Can sign in | An administrator can |
| --- | --- | --- |
| Active | Yes | Change role, suspend |
| Suspended | No, and open sessions end | Reactivate |

- Registering, by form or Google, creates an **Active** account with the
  **Staff** role and signs the person in. No approval is needed, so anyone who
  can reach the site can use the store. `REGISTRATION_OPEN=False` in `.env`
  stops this: only administrators can then add people.
- Administrators change roles and suspend accounts at `/accounts/users/`.
- If a Google address matches an existing account, the person enters that
  account's password once to link the two.
- Five failed sign-ins lock an address for five minutes.

Roles and their permissions are defined in `apps/accounts/roles.py`. Run
`migrate` after changing them or `ROLE_LIMITS`.

## Who can do what

Every account can use the whole system. Only administrators open user management
and see the sign-in details of other people in the audit log.

Set `ROLE_LIMITS=True` in `.env` and run `migrate` to give each role only its own
part:

| Area | Administrator | Inventory Manager | Staff / Salesperson |
| --- | --- | --- | --- |
| Dashboard | Everything | Everything | Own sales, stock alerts |
| Products | Manage | Manage | View, without costs |
| Categories, units, warehouses | Manage | Manage | No |
| Stock, transfers, adjustments | Yes | Yes | No |
| Suppliers, purchases | Yes | Yes | No |
| Customers | Manage | No | Manage |
| Sales, invoices, receipts | All | No | Own sales |
| Customer returns | Yes | No | No |
| Supplier returns | Yes | Yes | No |
| Reports | Yes | Yes, except net profit | No |
| Expenses, net profit | Yes | No | No |
| Users, audit logs, settings | Yes | No | No |

The menu shows only what a person may open, and every page checks the same
permission on the server.

## How stock works

- Stock is never typed in. Opening stock, purchases, sales, returns, transfers
  and adjustments each write a `StockMovement` and update the warehouse's
  `StockLevel` in one database transaction. `apps/inventory/stock.py` is the only
  code that does this.
- Stock can't go below zero. The code refuses it and so does the database. Two
  people can't sell the last item at the same time.
- A purchase adds stock when its goods are **received**, in one or more parts. An
  order alone changes nothing.
- A product's cost is the average paid for the units in stock. A sale keeps the
  cost of that moment, so later price changes don't alter past profit.
- Returned goods are taken off the sale or purchase they belong to, on its own
  date.
- To correct a count, use **Adjust stock**. Movements and audit entries can't be
  edited or deleted.
- **Low stock** means at or below the product's low stock level.
- Until the first sale is recorded, the dashboard shows the four steps to get a store
  ready. After that it shows the figures.
- Dashboard figures and changes cover the chosen period and compare with the same
  number of days before, up to the same time of day. The page behind a figure
  opens with the same dates.

## How profit is calculated

- **Gross profit** is sales minus what those goods cost, after returns.
- **Net profit** is gross profit minus the expenses dated in the same period. An
  expense counts in full on its own date and is not spread over a month.
- Goods for sale are purchases, not expenses. Recording them as both would take
  their cost off twice.

Set `DJANGO_TIME_ZONE` in `.env`: it decides when a day starts. The currency
symbol is changed under **Settings**.

Not included: taxes, discounts, part payments, fractional quantities, and PDF
invoices in non-Latin scripts such as Arabic.

## Where things are

| App | Contents |
| --- | --- |
| `accounts` | Users, roles, sign-in, user management |
| `inventory` | Products, categories, units, warehouses, stock, Excel import |
| `trading` | Suppliers, customers, purchases, sales, returns, PDF files |
| `expenses` | Rent, salaries and other costs, for net profit |
| `reports` | Reports and their Excel downloads |
| `dashboard` | Dashboard figures and the menu |
| `audit` | Audit log |
| `company` | Settings page |
| `core` | Shared list, form and delete pages, Excel export, test helpers |
| `public` | Landing page, contact form, terms |

## Adding a module

Every view requires sign-in unless it is marked `@login_not_required`. Check
permissions in the view as well. `apps/core/views.py` has the usual pages:

```python
class CategoryAddPage(AddPage):
    permission_required = "accounts.manage_products"
    model = Category
    form_class = CategoryForm
    noun = "category"
    list_url = "category_list"
```

Add the page to the menu in `apps/dashboard/navigation.py`, and to the list of
addresses and roles in `apps/core/tests.py`. A test fails until you do.

## Tests

```powershell
.venv\Scripts\python run_tests.py
```

This runs the test modules in parallel on separate PostgreSQL test databases,
which takes about a minute.

## Production

Set `DJANGO_DEBUG=False`, `DJANGO_ALLOWED_HOSTS` and the `EMAIL_*` values, run
`collectstatic`, and serve `config.wsgi` with a WSGI server behind HTTPS. If
there is a reverse proxy, set `DJANGO_PROXY_COUNT`, and make sure the proxy
overwrites `X-Forwarded-Proto` and `X-Forwarded-For`. Raise
`DJANGO_HSTS_SECONDS` once HTTPS works.

Back up the database before every `migrate`:

```powershell
docker compose exec db pg_dump -U stockflow -Fc -f /tmp/stockflow.dump stockflow
docker compose cp db:/tmp/stockflow.dump .
```

## Putting it online with Render and Netlify

Django and PostgreSQL run on Render. Netlify gives the public address, serves the
design files and passes everything else on to Render. Netlify can't run Django
itself.

1. **GitHub.** Put the project in a **private** repository. `.gitignore` keeps
   `.env` out of it. Never upload `.env`.
2. **Render.** Choose New, Blueprint, and pick the repository. `render.yaml`
   creates the server and an empty database. Render asks for:
   - `ADMIN_EMAIL` and `ADMIN_PASSWORD`: the first administrator, made while the
     site is built. Delete `ADMIN_PASSWORD` from Render after the first sign-in.
   - `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, as in `.env`.
3. **Netlify.** Import the same repository. Before the first deploy, add two
   environment variables:
   - `RENDER_URL`: Render's address, `https://NAME.onrender.com`.
   - `PROXY_SECRET`: the value Render made, found under Environment.
4. **Connect them.** On Render, add `SITE_ADDRESS` with the Netlify address,
   `https://NAME.netlify.app`. From then on Render's own address leads there.
5. **Google.** Add `https://NAME.netlify.app/accounts/google/login/callback/` to
   the authorized redirect URIs.

Things to know about the free plans:

- Render's free server sleeps after 15 minutes without visitors and needs about a
  minute to start. Netlify visits it every 7 minutes to prevent that
  (`netlify/functions/keep-awake.mjs`). This uses up to 744 of the 750 free hours
  that Render gives each month, so a second free web service in the same
  workspace would stop both before the month ends.
- The server still restarts for a new version or when Render moves it. Netlify
  keeps a copy of the front page for that time, which opens at once and waits for
  the server (`static/js/wake.js`). Other addresses show Render's waiting page.
- Render deletes a free database 30 days after it is made, unless it is upgraded.
  It makes no backups of it.
- Render's free server can't send email through ports 25, 465 and 587, which
  includes Gmail. Without `EMAIL_HOST`, "Forgot password" tells people to ask an
  administrator, who sets a new password at `/admin/` under Users. Contact
  messages are stored there too. A paid server, or a mail service that accepts
  port 2525, can use the `EMAIL_*` settings from `.env.example`.
- `REGISTRATION_OPEN` is `true` in `render.yaml`, so anyone with the address can
  create an account and use the whole store. Set it to `false` there, in `netlify.toml` and under
  Environment on Render to let only administrators add people. `ROLE_LIMITS`
  under Environment on Render limits each role to its own part.

## Images

The design examples in `images/` are only on the development PC. The two photos in `static/images/`, used
on the password pages, are by the
U.S. Department of Agriculture and are in the public domain:
[warehouse.webp](https://commons.wikimedia.org/wiki/File:Food_box_packing_facility_during_covid.jpg)
and [barcode.webp](https://commons.wikimedia.org/wiki/File:20200417-FNS-LSC-0410_(49785830128).jpg).
The dashboard preview on the front page is HTML with sample data, not a picture of
the real one. Headings and buttons use the
[Alexandria](https://fonts.google.com/specimen/Alexandria) font, and the
front page, the menu and the dashboard [Montserrat](https://fonts.google.com/specimen/Montserrat);
their licenses are in `static/fonts/`. Icons are a subset of [Lucide](https://lucide.dev/), kept in
`static/vendor/lucide/sprite.svg`. The menu and the dashboard have their own, in
`apps/dashboard/icons.py`. PDF files use the
[Inter](https://rsms.me/inter/) fonts in `apps/trading/fonts/`.
