# proposta_email


Automated weekly job that fetches stale deals from [RD Station](https://www.rdstation.com) CRM, syncs them to Google Sheets, and sends personalized email alerts to salespeople.

## Features

✨ **Smart Filtering**
- Identifies deals created 30+ days ago
- Flags deals without contact for 10+ days
- Sorts by deal value (highest first)

📊 **Google Sheets Sync**
- Automatic sync to Google Sheets (one sheet per pipeline stage)
- Overwrites with fresh data each run
- Includes salesperson, company, dates, and values

📧 **Email Alerts**
- HTML-formatted emails with deal summaries
- Direct links to RD Station for quick access
- Customizable recipient per salesperson

⏰ **Scheduled Execution**
- Runs once per week (default: Monday 9 AM BRT / 12 PM UTC)
- Hourly Heroku scheduler with smart filtering
- No duplicate runs

## Setup

### Prerequisites

- Python 3.8+
- RD Station API access (OAuth2 token)
- Google Cloud service account (for Sheets API)
- SMTP credentials (Office 365, Gmail, etc.)
- Heroku account (optional, for scheduling)

### Installation

1. **Clone the repo**
   ```bash
   git clone https://github.com/yourusername/rd-station-crm-sync.git
   cd rd-station-crm-sync
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Set environment variables**

   Create a `.env` file (see `example.env`):
   ```bash
   # RD Station
   RD_STATION_TOKEN=your_oauth2_token_here
   RD_STAGE_SENT_ID=your_stage_id_here
   RD_STAGE_HOT_ID=your_hot_stage_id_here
   
   # Google Sheets
   GOOGLE_SHEET_ID=your_spreadsheet_id_here
   GOOGLE_CREDENTIALS={"type":"service_account",...}
   
   # Email (Office 365)
   EMAIL_USER=your_email@company.com
   EMAIL_PASS=your_app_password_here
   EMAIL_SMTP_HOST=smtp.office365.com
   EMAIL_SMTP_PORT=587
   ```

4. **Update configuration**

   Edit `rd_station_crm_sync.py`:
   - Map RD Station owner IDs to salesperson names (`OWNER_ID_MAP`)
   - Add salesperson email addresses (`SALESPERSON_EMAIL`)
   - Adjust pipeline stages (`PIPELINE_STAGES`)

5. **Test locally**
   ```bash
   python rd_station_crm_sync.py
   ```

### Deploy to Heroku

1. **Create Heroku app**
   ```bash
   heroku create your-app-name
   heroku addons:create scheduler:standard
   ```

2. **Set environment variables**
   ```bash
   heroku config:set RD_STATION_TOKEN=your_token
   heroku config:set GOOGLE_SHEET_ID=your_id
   # ... etc
   ```

3. **Add to scheduler**
   ```bash
   heroku addons:open scheduler
   ```
   
   Create a new job:
   - **Command**: `python rd_station_crm_sync.py`
   - **Frequency**: Every hour (the script filters to run only on Monday 12:00 UTC)
   - **Timezone**: UTC

## Configuration

### Owner ID Mapping

Map RD Station `owner_id` values to salesperson names:

```python
OWNER_ID_MAP = {
    "owner_id_from_rd": "Sales Rep Name",
    "another_id": "Another Rep",
}
```

Find owner IDs in RD Station API responses or via the RD Station dashboard.

### Pipeline Stages

Add or modify the stages you want to monitor:

```python
PIPELINE_STAGES = {
    "SENT": {
        "id": "stage_id_from_rd",
        "name": "Proposal Sent"
    },
    "HOT": {
        "id": "another_stage_id",
        "name": "Hot Prospect"
    }
}
```

### Schedule

Default: **Monday 9:00 AM BRT (12:00 PM UTC)**

To change, edit `should_run_now()`:
```python
def should_run_now():
    now = datetime.now(timezone.utc)
    is_monday = now.weekday() == 0
    is_target_hour = now.hour == 12  # Change this
    # ...
```

## Troubleshooting

### "Skipping: not Monday 12:00 UTC"
The job runs but exits early. This is expected on non-target times. Make sure Heroku scheduler is set to run hourly.

### RD Station API errors
- Verify `RD_STATION_TOKEN` is valid and not expired
- Check RD Station stage IDs in `PIPELINE_STAGES`
- Ensure the OAuth2 token has `crm` scope

### Google Sheets not updating
- Verify `GOOGLE_SHEET_ID` (the spreadsheet ID from the URL)
- Check that the service account email is invited to the sheet
- Ensure `GOOGLE_CREDENTIALS` is a valid JSON key (no line breaks)

### Emails not sending
- Verify `EMAIL_USER` and `EMAIL_PASS` (use app-specific passwords for Office 365/Gmail)
- Check firewall allows outbound SMTP (port 587)
- Test SMTP credentials: `python -m smtplib`

## License

MIT

## Contributing

Contributions welcome! Please open an issue or PR.

## Author

Your Name — [@Rahima]([https://twitter.com/yourhandle](https://github.com/rahima-mokeddem))
