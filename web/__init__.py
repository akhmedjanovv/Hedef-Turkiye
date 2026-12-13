"""Team web platform: cash desks, income and expenses, rent contracts, transfers and reports.

It runs in the same process as the bot and keeps its data in the bot's SQLite file.
People sign in with a one-time link from the bot (/panel), so nobody needs a password.
Every section is a module in ``web/modules``; ``web/module.py`` explains how to add one.
"""
