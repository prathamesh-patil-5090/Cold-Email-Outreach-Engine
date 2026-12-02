"""Multi-inbox outreach engine for the Client Leads spreadsheet.

Packages:
  core      config, columns, models, calendar
  sheet     Google Sheets repository + Postgres mirror
  pipeline  verify, assemble, QA, templates
  send      plan, mailer, worker, send state
  discover  prospect finding + Brave search
  web       FastAPI JSON API for the Next.js UI
"""

__version__ = "0.1.0"
