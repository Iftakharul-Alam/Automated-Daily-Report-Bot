# Automated Daily Report Bot

A local-first Python/Tkinter reporting tool with CSV analytics, daily scheduling, PDF/HTML/CSV exports, SQLite run history, and optional SMTP delivery.

## Install

Python 3.10+ and Tkinter are required.

```bash
python -m pip install -r requirements.txt
python daily_report_bot.py
```

Create a sample CSV with **Create Sample CSV** or run:

```bash
python daily_report_bot.py --sample sample_transactions.csv
```

Your CSV must contain `date`, `type`, and `amount`. Optional columns are `category` and `description`. Dates use `YYYY-MM-DD`; type is `income` or `expense`; amount is a nonnegative decimal. Daily reports only include rows matching the report date.

## Using the app

1. Select the CSV file and output directory.
2. Set the daily run time (local 24-hour clock) and currency display code.
3. Click **Save Settings**.
4. Click **Run Now** to generate today's report, or **Start Scheduler** for automatic daily execution while the app remains open.
5. Reports are saved to the output directory. Run history is stored in `~/.daily_report_bot/history.sqlite3`.

For unattended automation, use your OS scheduler to run `python daily_report_bot.py --once` once daily. Settings must be saved in the GUI first. A scheduled report that fails will be recorded as FAILED and not automatically retried.

## SMTP email (optional)

Set these environment variables before starting the app:

- `REPORT_SMTP_HOST` — mail server hostname
- `REPORT_SMTP_PORT` — 587 (STARTTLS, default) or 465 (SSL)
- `REPORT_SMTP_USER` — sender login/email
- `REPORT_SMTP_PASSWORD` — app password or SMTP secret

Enable **Send report via SMTP** and enter the recipient email. The application does not persist SMTP passwords. Email is sent only if enabled. Test with an address you control.

## Notes

- Reports summarize a local CSV file, not external APIs, MySQL, WhatsApp, or Telegram.
- The sample data is dated November 12–13, 2026. For today's report, add rows with today's date.
- Scheduler uses local time and only runs while the app is open. It runs at most once per calendar date per application session.
- CSV files are assumed to use one currency. Currency selection changes the label, not exchange rates.
- Use a private machine for sensitive business data. SMTP delivery sends the PDF to the configured recipient.

## License

MIT License. See LICENSE.
