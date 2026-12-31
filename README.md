# Grana IR, a Grana Bot app

Shows the person's Grana IR account inside Grana Bot: portfolio and dividends, monthly income tax and the state of the yearly
tax return. The bot reads the same data to answer in the chat.

This repository is a Hermes plugin. Grana Bot clones it to `plugins/app-grana-ir/` on the user's machine.

## Layout
- `plugin.yaml`, `__init__.py`, `skills/` and the code: the plugin. `version` lives only in `plugin.yaml`.
  - `ir_api.py`: the list of allowed calls, made through Grana Bot. `ir_app.py`: what the pages and the bot read.
- `grana_app/`: what is specific to Grana Bot. `app.json` (manifest), icons and `pages/`. The pages use the
  Grana Bot design system (`gb:ds` on the first line lists the pieces) and repeat one `shared` block of style and script: change it in all of them.
- `tests/`

Structure and code are in English; everything the person reads, and the skills, are in Portuguese.
The person authorizes the access on Grana IR's own screen. Grana Bot keeps it, makes the calls and cancels it; this plugin never sees
a password or a token. The addresses and the allowed routes are also in `catalogo.json`, in `grana-bot`: a new route goes in both.

## What it can change
Link or renew B3, set up the portfolio (start year, opening prices, losses), ask for a portfolio review, mark a DARF as already paid or undo it, create the Pix or bank slip of a DARF, pay it with a card already saved in Grana IR, ask for its receipt, keep or drop an optimizer suggestion, delete a notice, ask for a tax return report (it may use one credit), buy one credit, subscribe, renew, change or cancel the plan, save billing data, prefer or remove a saved card, and share with an accountant or stop. Each one starts on a page, and Grana Bot only sends it after the person confirms on its own screen. The bot's tools only read.
For a charge, Grana Bot reads the value from Grana IR itself, shows it, and reads it again right before sending: if it changed, nothing goes out. A charge without an answer is never repeated.
Marking notices as read is the only change without a confirmation. Saving a new card, changing name, e-mail or password, and the prefilled tax return are not in the list of allowed calls.

## Releasing
1. Bump `version` in `plugin.yaml`.
2. Green tests, commit on `main`.
3. In `grana-bot`, change this app's `commit` in `catalogo.json`. That fixed commit is what reaches users.

## Tests
    python3 tests/test_ir.py      # no network, with a fake Grana IR and invented data

## Daily notices

`alerts.py` runs once a day and only reads: B3 permission expired, DARF to pay (plus one reminder up to 3 days before it is due), payment confirmed and report ready. It keeps the last seen status of each in `app-data/<id>/alerts.json`, without amounts or CPF, and saves it only after the message goes out.
