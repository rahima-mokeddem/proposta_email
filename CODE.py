"""
RD Station CRM Sync — Weekly Sales Pipeline Email Alerts

This script fetches deals from RD Station API that are:
- Older than 30 days
- In specific pipeline stages (e.g., "Proposal Sent")
- Without contact for 10+ days

It syncs them to Google Sheets and sends personalized HTML emails to salespeople.

Runs once per week on Monday mornings (configurable time).

Dependencies:
- Python 3.8+
- requests
- gspread
- oauth2client
"""

import os
import json
import requests
import gspread
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from oauth2client.service_account import ServiceAccountCredentials


# ========= CONFIGURATION ==========
# Set these via environment variables or a .env file
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID")
RD_STATION_TOKEN = os.getenv("RD_STATION_TOKEN")  # OAuth2 access token
EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")
EMAIL_SMTP_HOST = os.getenv("EMAIL_SMTP_HOST", "smtp.office365.com")
EMAIL_SMTP_PORT = int(os.getenv("EMAIL_SMTP_PORT", "587"))
GOOGLE_CREDENTIALS = os.getenv("GOOGLE_CREDENTIALS")  # JSON service account key

# RD Station pipeline stage IDs to monitor
PIPELINE_STAGES = {
    "SENT": {
        "id": os.getenv("RD_STAGE_SENT_ID"),
        "name": "Proposal Sent"
    },
    "HOT": {
        "id": os.getenv("RD_STAGE_HOT_ID"),
        "name": "Hot Prospect"
    }
}

# Map RD Station owner IDs to salesperson names
OWNER_ID_MAP = {
    os.getenv("OWNER_ID_1", ""): "Sales Rep 1",
    os.getenv("OWNER_ID_2", ""): "Sales Rep 2",
    # Add more mappings...
}

# Salesperson email addresses
SALESPERSON_EMAIL = {
    "Sales Rep 1": "rep1@company.com",
    "Sales Rep 2": "rep2@company.com",
    # Add more...
}


# ========= SCHEDULING ==========
def should_run_now():
    """
    Check if the job should run now.
    
    Target: Monday 9:00 AM BRT = Monday 12:00 PM UTC
    
    Since Heroku scheduler triggers hourly (:00),
    we only continue if it's the correct day + hour.
    """
    now = datetime.now(timezone.utc)
    is_monday = now.weekday() == 0
    is_target_hour = now.hour == 12  # 12:00 UTC = 9:00 BRT
    
    if not (is_monday and is_target_hour):
        print(f"⏭️ Skipping: not Monday 12:00 UTC (current: {now.strftime('%A %H:%M')})")
        raise SystemExit(0)
    
    print(f"✅ Running: Monday 12:00 UTC")

should_run_now()


# ========= GOOGLE SHEETS ==========
def get_gspread_client():
    """Authenticate with Google Sheets API using service account."""
    creds_dict = json.loads(GOOGLE_CREDENTIALS)
    creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict)
    return gspread.authorize(creds)


def get_or_create_worksheet(spread, title):
    """Get existing worksheet or create a new one with headers."""
    try:
        return spread.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = spread.add_worksheet(title=title, rows="5000", cols="20")
        ws.append_row(["Salesperson", "Manager", "Company", "Last Contact", "Created", "Value"])
        return ws


# ========= RD STATION API ==========
def get_deals_older_than_30_days(stage_id, stage_name):
    """
    Fetch all deals in a specific stage that are:
    - Status: ongoing
    - Created more than 30 days ago
    """
    base_url = "https://api.rd.services/crm/v2/deals"
    cutoff_date = (datetime.utcnow() - timedelta(days=30) + timedelta(days=1)).strftime("%Y-%m-%d")
    
    filter_query = (
        f"status:ongoing stage_id:{stage_id} "
        f"created_at:>=1900-01-01 created_at:<={cutoff_date}"
    )
    
    headers = {
        "Authorization": f"Bearer {RD_STATION_TOKEN}",
        "Accept": "application/json"
    }
    
    all_deals = []
    page = 1
    
    while True:
        url = f"{base_url}?filter={filter_query}&page[number]={page}&page[size]=100"
        resp = requests.get(url, headers=headers, timeout=30)
        
        if resp.status_code == 401:
            raise ValueError("RD Station token expired. Refresh and retry.")
        
        resp.raise_for_status()
        data = resp.json()
        deals = data.get("data", [])
        
        for deal in deals:
            deal["__stage_name"] = stage_name
        
        all_deals.extend(deals)
        
        if not data.get("links", {}).get("next"):
            break
        
        page += 1
    
    print(f"✓ Fetched {len(all_deals)} deals from '{stage_name}' (>30 days old)")
    return all_deals


def filter_no_contact_days(deals, days=10):
    """Filter deals that haven't been updated in N days."""
    result = []
    for deal in deals:
        updated = deal.get("updated_at", "")[:19]
        if not updated:
            result.append(deal)
            continue
        
        try:
            updated_dt = datetime.strptime(updated, "%Y-%m-%dT%H:%M:%S")
            if (datetime.utcnow() - updated_dt).days >= days:
                result.append(deal)
        except ValueError:
            result.append(deal)
    
    return result


def group_deals_by_owner(deals):
    """Group deals by salesperson (RD owner_id)."""
    grouped = {}
    for deal in deals:
        owner_id = deal.get("owner_id", "unknown")
        owner_name = OWNER_ID_MAP.get(owner_id, "Unassigned")
        
        if owner_name not in grouped:
            grouped[owner_name] = []
        grouped[owner_name].append(deal)
    
    return grouped


# ========= DATA FORMATTING ==========
def format_deal_row(deal):
    """Convert deal to spreadsheet row."""
    owner_id = deal.get("owner_id")
    owner_name = OWNER_ID_MAP.get(owner_id, "Unassigned")
    
    company = deal.get("name", "—")
    created = deal.get("created_at", "").replace("T", " ").replace("Z", "")
    updated = deal.get("updated_at", "").replace("T", " ").replace("Z", "")
    value = float(deal.get("total_price") or 0.0)
    
    return [owner_name, company, updated, created, value]


def build_email_html(salesperson, deals):
    """
    Build an HTML email body showing deals without recent contact.
    
    Sorts by deal value (highest first) and includes direct links to RD Station.
    """
    deals = sorted(deals, key=lambda d: float(d.get("total_price") or 0), reverse=True)
    
    rows_html = ""
    for deal in deals:
        company = deal.get("name", "—")
        stage = deal.get("__stage_name", "")
        created = deal.get("created_at", "").replace("T", " ").replace("Z", "")
        updated = deal.get("updated_at", "").replace("T", " ").replace("Z", "")
        value = deal.get("total_price") or 0.0
        deal_id = deal.get("id", "")
        deal_url = f"https://crm.rdstation.com/app/deals/{deal_id}?view=pipeline"
        
        rows_html += f"""
            <tr style="background-color: #ffffff;">
                <td style="padding: 8px; border-bottom: 1px solid #eee;">{company}</td>
                <td style="padding: 8px; border-bottom: 1px solid #eee;">{stage}</td>
                <td style="padding: 8px; border-bottom: 1px solid #eee;">{created}</td>
                <td style="padding: 8px; border-bottom: 1px solid #eee; font-weight: bold;">{updated}</td>
                <td style="padding: 8px; border-bottom: 1px solid #eee;">R$ {value:,.2f}</td>
                <td style="padding: 8px; border-bottom: 1px solid #eee; text-align: center;">
                    <a href="{deal_url}" style="background-color: #007bff; color: white; padding: 5px 12px;
                       border-radius: 4px; text-decoration: none; font-size: 12px; font-weight: bold;">
                        Open
                    </a>
                </td>
            </tr>
        """
    
    if not rows_html:
        rows_html = '<tr><td colspan="6" style="padding: 10px; text-align: center;">No pending deals.</td></tr>'
    
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; background-color: #f7f7f7; padding: 20px;">
        <div style="background-color: #007bff; padding: 18px; color: white; font-size: 20px;
                    font-weight: bold; border-radius: 6px; text-align: center; margin-bottom: 20px;">
            ⚠️ Deals Without Recent Contact
        </div>
        
        <div style="background-color: white; padding: 20px; border-radius: 6px;
                    box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
            
            <p style="font-size: 15px; color: #333;">
                Hi <strong>{salesperson}</strong>,<br><br>
                The deals below were created 30+ days ago and have had
                <strong style="color: #d32f2f;">no contact for 10+ days</strong>.
            </p>
            
            <table cellpadding="0" cellspacing="0" width="100%"
                   style="border-collapse: collapse; margin-top: 10px;">
                <thead>
                    <tr style="background-color: #007bff; color: white; text-align: left;">
                        <th style="padding: 10px;">Company</th>
                        <th style="padding: 10px;">Stage</th>
                        <th style="padding: 10px;">Created</th>
                        <th style="padding: 10px;">Last Contact</th>
                        <th style="padding: 10px;">Value</th>
                        <th style="padding: 10px;">Link</th>
                    </tr>
                </thead>
                <tbody>{rows_html}</tbody>
            </table>
            
            <p style="margin-top: 20px; font-size: 14px; color: #555;">
                Please follow up with these prospects as soon as possible.
            </p>
        </div>
    </body>
    </html>
    """


# ========= EMAIL ==========
def send_email(to_email, subject, html_body):
    """Send HTML email via SMTP."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = EMAIL_USER
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html"))
    
    with smtplib.SMTP(EMAIL_SMTP_HOST, EMAIL_SMTP_PORT) as server:
        server.starttls()
        server.login(EMAIL_USER, EMAIL_PASS)
        server.sendmail(EMAIL_USER, [to_email], msg.as_string())
    
    print(f"✓ Email sent to {to_email}")


# ========= SHEETS SYNC ==========
def save_deals_to_sheet(deals, sheet_name):
    """Save deals to a Google Sheet (overwrites existing data)."""
    print(f"Updating sheet: {sheet_name}")
    
    rows = [format_deal_row(d) for d in deals]
    
    client = get_gspread_client()
    spreadsheet = client.open_by_key(GOOGLE_SHEET_ID)
    worksheet = get_or_create_worksheet(spreadsheet, sheet_name)
    
    # Clear existing rows (keep header)
    all_rows = worksheet.get_all_values()
    if len(all_rows) > 1:
        worksheet.delete_rows(2, len(all_rows))
    
    # Append new rows
    if rows:
        worksheet.insert_rows(rows, row=2)
        print(f"✓ Saved {len(rows)} rows to '{sheet_name}'")
    else:
        print(f"ℹ No data for '{sheet_name}'")


# ========= MAIN ==========
def main():
    """Main job: fetch deals, sync to sheets, send emails."""
    print("=" * 60)
    print("RD Station CRM Sync — Starting")
    print("=" * 60)
    
    all_deals = []
    
    # Fetch deals from each monitored stage
    for key, stage_info in PIPELINE_STAGES.items():
        stage_id = stage_info["id"]
        stage_name = stage_info["name"]
        
        if not stage_id:
            print(f"⚠ Skipping {key}: stage ID not configured")
            continue
        
        deals = get_deals_older_than_30_days(stage_id, stage_name)
        all_deals.extend(deals)
        save_deals_to_sheet(deals, stage_name.upper().replace(" ", "_"))
    
    # Filter deals without recent contact
    stale_deals = filter_no_contact_days(all_deals, days=10)
    
    if not stale_deals:
        print("ℹ No stale deals found")
        return
    
    # Group by salesperson and send emails
    grouped = group_deals_by_owner(stale_deals)
    
    for salesperson, deals in grouped.items():
        email = SALESPERSON_EMAIL.get(salesperson)
        if not email:
            print(f"⚠ No email configured for '{salesperson}', skipping")
            continue
        
        html = build_email_html(salesperson, deals)
        subject = f"{salesperson} — {len(deals)} deals without contact"
        send_email(email, subject, html)
    
    print("=" * 60)
    print("✓ Job completed successfully")
    print("=" * 60)


if __name__ == "__main__":
    main()
