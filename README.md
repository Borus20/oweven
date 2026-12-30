# Oweven

A Telegram bot that keeps track of who paid for what in a group: a trip, a shared flat, a dinner. It splits every
expense and works out the fewest payments that make everybody even.

![A group notes a pizza and a taxi, then asks who owes whom](docs/chat.webp)

The picture is drawn from the bot's own answers in a test, not photographed in Telegram.

## What people write

| Message                           | What happens                                      |
| --------------------------------- | ------------------------------------------------- |
| `/add 24.50 pizza`                | split between everybody                           |
| `/add 24.50 pizza @ann @bo`       | only between the people named                     |
| `/add 24.50 pizza @ann x2 @bo`    | Ann pays two shares                               |
| `/add 24.50 pizza @ann 10 @bo`    | Ann pays 10, Bo the rest                          |
| `/add 3200 JPY ramen`             | another currency                                  |
| `/paid 20 @ann`                   | gave Ann 20                                       |
| `/balance`                        | who owes whom, with a button for each payment     |
| `/list`, `/people`, `/export`     | all expenses, who takes part, an Excel file       |
| `/rate`, `/currency`, `/language` | exchange rate, currency and language of the group |
| `/forget`                         | an administrator deletes everything the bot knows |

Under every expense there is a button to choose who shares it, who paid, or to delete it. Editing the message with
the command corrects the expense. A command can also be the caption of a photo of the receipt.

English, Spanish, Portuguese, French, German, Italian, Russian, Turkish, Chinese, Japanese, Korean, Hindi,
Indonesian and Arabic.

## Run it

You need Python 3.11 or newer and a token from [@BotFather](https://t.me/BotFather).

```
pip install .
OWEVEN_TOKEN=123456:your-token oweven
```

In PowerShell: `$env:OWEVEN_TOKEN = '123456:your-token'; oweven`

The bot asks Telegram for new messages, so it needs no public address and runs behind any router. Everything is kept
in one SQLite file, `oweven.db`; `--db` or `OWEVEN_DB` names another place. Run one copy per token.

## How it counts

- Amounts are whole cents, never fractions. The odd cent of 10.00 split by three goes to a different person each time.
- Amounts are read as people write them: `1,200.50`, `1.200,50`, `1 200`, `12+7.50`, `€24`, `24 zł`, `R$ 40`. Yen have
  no cents and Kuwaiti dinars have three decimals.
- The fewest payments are really the fewest, not an estimate, as long as no more than fourteen people have a balance.
  With more, the largest debts are paired first.
- Currencies stay apart until the group sets a rate. The bot does not fetch rates.
- Two people who press the same payment button do not record it twice.

## What it knows about people

A bot sees only commands and answers to its own messages, not the rest of the conversation. It stores the names and
Telegram numbers of the people who take part, and their expenses. It cannot see the list of members, so everybody
presses a button to join; somebody named with `@name` before that is noted and recognised later. When the bot is
removed from a group, its data are deleted after 30 days.

There can be 40 people in a group. The bot does not move money.

## Files

| File               | Contents                                                        |
| ------------------ | --------------------------------------------------------------- |
| `oweven/money.py`  | currencies, reading and writing amounts                         |
| `oweven/shares.py` | splitting, and the fewest payments                              |
| `oweven/read.py`   | what stands behind a command                                    |
| `oweven/store.py`  | the database                                                    |
| `oweven/cards.py`  | texts and buttons of the messages                               |
| `oweven/bot.py`    | commands and pressed buttons, on [aiogram](https://aiogram.dev) |
| `oweven/sheet.py`  | the Excel file                                                  |
| `oweven/texts/`    | one file per language                                           |

## Tests

`python -m unittest discover -s tests -t .` takes about a minute. The bot runs against a small stand-in for Telegram
(`tests/telegram.py`) that refuses what the real one refuses: texts and buttons that are too long, an edit that
changes nothing, too many requests.

All rights reserved. See [LICENSE](LICENSE).
