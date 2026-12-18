"""What the assistant knows about the dashboard itself: its pages, their filters, and how the screen works.

Everything here describes the dashboard's own features (taken from the frontend and the API); no company facts.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Page:
    key: str                     # assistant name of the page (app.main maps it to the endpoint function)
    label: str                   # sidebar label
    path: str                    # frontend route
    words: tuple[str, ...]       # how people refer to the page
    about: str                   # one-paragraph description
    filters: dict[str, str] = field(default_factory=dict)   # API filter parameter -> entity type
    order: int = 0               # tie-break: lower wins when two pages show the same figure


PAGES: dict[str, Page] = {p.key: p for p in [
    Page("orders", "Orders", "/orders", ("orders page", "order page", "order sheet", "open orders"),
         "Every open order from the Order Sheet: the client, order date, sales person, channel, the step it is "
         "waiting for (Mona's reply, PO, billing), who must act, days open, on time / late, and the reason when an "
         "order is on hold.",
         {"month": "month", "channel": "channel", "sales_person": "sales_person", "stage": "stage"}, 1),
    Page("home", "Today", "/", ("today", "today page", "home", "home page", "overview", "main page", "summary"),
         "The owner's one screen: orders today, orders this month, open orders and late orders, where orders are "
         "waiting (the pipeline), the daily close by channel, and who needs to act now (orders and SO follow-up).",
         {"month": "month", "channel": "channel", "sales_person": "sales_person"}, 2),
    Page("team", "Team", "/team", ("team page", "team", "sales team", "staff"),
         "One row per sales person (orders, sets, clients, open, late, average days to bill), one row per step owner "
         "(waiting now, late now, oldest, on-time %), and rows in the sheet that someone should fix.",
         {"month": "month", "channel": "channel"}, 3),
    Page("clients", "Clients", "/clients", ("clients page", "client page", "clients", "customers"),
         "One row per client: orders, sets, open orders, sales person, last order and days since the last order, "
         "plus how many clients ordered more than once and how many have been quiet for 30+ days.",
         {"channel": "channel", "sales_person": "sales_person"}, 4),
    Page("payments", "SO follow-up", "/payments", ("payments page", "so follow up", "payment follow up", "payment followup",
                                               "pending payments", "collections"),
         "The CRM payment follow-up sheet: pending payments (₹), orders not followed up, collected and cancelled this "
         "month, one row per CRM member and every pending payment with its client, SO, amount and last follow-up.",
         {"owner": "crm", "sales_person": "sales_person"}, 5),
    Page("po", "SO follow-up", "/payments", ("so follow up", "sofollow up", "po follow up", "po followup", "po page", "escalation", "callers"),
         "SO follow-up: open POs, those due in 7 days, overdue and past the limit, the escalation levels, POs whose "
         "PO was not sent, and one row per caller (CRM member) and per sales person.",
         {}, 6),
    Page("enquiries", "Enquiries", "/enquiries", ("enquiries page", "enquiry page", "enquiries", "enquiry",
                                                  "customer enquiries", "customer care"),
         "Customer-care enquiries: enquired today, total open, not picked up yet, older than 30 days, and the open "
         "ones grouped by what they are about and by source.",
         {}, 7),
    Page("returns", "Sales returns", "/returns", ("returns page", "sales returns", "returns", "return", "gr"),
         "Sales returns (GR): pieces returned, QC pass and fail, calls still to be made, returns outside the 90-day "
         "policy, and returns by month, client and reason.",
         {"client": "client"}, 8),
    # ------------------------------------------------------------------ Merch (purchase side)
    Page("vendors", "Vendor visits", "/vendors", ("vendor visits", "vendor visit", "supplier visits", "visits page",
                                                  "orders to vendors", "order to vendors"),
         "The purchase-visit log (Order to vendors sheet): suppliers contacted and selected, how far each selected "
         "supplier has got (PO details, order placed, PO issued, PO sent), who is stuck or being reworked, and which "
         "suppliers sent a PO have a purchase order in Easy Trade. Also selection rates by city and by how the "
         "supplier was found.",
         {}, 9),
    Page("po_tracker", "PO tracker", "/po-tracker", ("po tracker", "purchase orders", "vendor pos", "vendor po",
                                                     "po lines", "pending delivery", "past delivery"),
         "Every open purchase-order line from Easy Trade (1 Oct 2026 onward): pieces ordered, received and pending, "
         "lines past their delivery date (the vendor call list), lines due soon, rate differences, and the order "
         "book by vendor, city, month, department, fabric and cut.",
         {"vendor": "vendor"}, 10),
    Page("bills_no_po", "Bills without PO", "/bills-no-po", ("bills without po", "bill without po", "bills no po",
                                                             "unlinked bills", "not linked", "bills to link"),
         "Purchase bills in Easy Trade that are not linked to a PO: those where a PO exists and only the link is "
         "missing, those with no PO at all, and FLO Jaipur's own bills, by vendor with the oldest bill first.",
         {}, 11),
    Page("purchase", "Purchase tracker", "/purchase", ("purchase tracker", "purchase page", "purchases", "purchase",
                                                       "total purchase"),
         "Everything bought since 1 Oct from the Easy Trade purchase bills: total purchase, how much had a PO, a PO "
         "that was not linked, or no PO; by vendor, month, department, fabric, cut and city.",
         {"vendor": "vendor", "month": "month"}, 12),
    Page("inventory", "Inventory report", "/inventory", ("inventory", "inventory report", "stock", "live stock", "stock in hand",
                                                         "stuck stock", "dead stock", "slow moving", "slow movers", "fast moving",
                                                         "fast movers", "fast selling", "designs to repeat", "what to repeat",
                                                         "reorder", "re-order", "repeat order", "godown", "maal", "ageing"),
         "Live stock from Easy Trade (this financial year, opening stock counted from 1 April): pieces and value in "
         "stock, sold in the last 30 days, days of cover, stuck stock (no sale for 60+ days, or under 30% sold); what to repeat (fast movers that "
         "are selling out, with a top-up quantity), what is stuck (10+ pcs and no sale for 60+ days), designs shops "
         "send back, and how stock sells by outfit (cordset, 3 pc suit, kurti...), fabric, price band, colour, "
         "department and vendor. It has a vendor filter and a Download report button (PDF).",
         {"vendor": "vendor"}, 13),
]}

# Option lists in the API -> entity type. Other option lists are not used as names.
OPTION_TYPES = {"month": "month", "channel": "channel", "sales_person": "sales_person", "stage": "stage",
                "owner": "crm", "client": "client", "vendor": "vendor"}

# First column of a table -> what each row is.
ROW_TYPES = {"client": "client", "sales person": "sales_person", "crm member": "crm", "month": "month",
             "who": "person", "who should fix": "person", "so": "po", "vendor": "vendor", "supplier": "vendor"}

DIMENSION_WORDS = {"client": "client", "month": "month", "channel": "channel", "stage": "stage",
                   "salesperson": "sales_person", "crm": "crm", "caller": "crm", "po": "po", "vendor": "vendor"}

# Plural words that ask about every row of a kind ("har client ka", "orders of clients").
DIMENSION_PLURALS = {"clients": "client", "customers": "client", "parties": "client", "buyers": "client",
                     "channels": "channel", "stages": "stage", "salespersons": "sales_person",
                     "salespeople": "sales_person", "callers": "crm", "vendors": "vendor", "suppliers": "vendor"}

# "Best" / "worst" with no measure named: what makes a row good (higher is better).
QUALITY = {"crm": "on time %"}

TYPE_NAMES = {"client": "client", "month": "month", "channel": "channel", "stage": "stage",
              "sales_person": "sales person", "crm": "CRM member", "person": "person", "po": "SO", "vendor": "vendor"}
PLURALS = {"sales person": "sales people", "CRM member": "CRM members", "SO": "SOs", "vendor": "vendors"}

# The page that "owns" a kind of row, used when a ranking names no measure ("top client").
HOME_PAGE = {"client": "clients", "sales_person": "team", "crm": "payments", "month": "orders", "channel": "orders",
             "stage": "orders", "vendor": "purchase"}

# Questions about how to use the screen. Each entry: trigger words -> answer.
FEATURES = [
    ({"filter", "filters", "filtr"},
     "Pages have filter buttons at the top (month, channel, sales person, stage and so on). Pick one or more values "
     "and the numbers and tables update straight away. Clear a filter to see everything again."),
    ({"download", "csv", "export", "excel"},
     "Tables have a **CSV** button under them; it saves exactly the rows you see with the current filters."),
    ({"refresh", "reload", "sync", "update", "updated", "live", "latest"},
     "The dashboard checks for new data when you open a page or come back to it (the sheets are re-read at most every 3 minutes). The ↻ button in the top bar reads them "
     "right now, and the live light next to it shows when the data was last read."),
    ({"dark", "light", "theme", "mode"},
     "Use the moon / sun button in the top bar to switch between dark and light mode. By default it follows your "
     "device."),
    ({"sidebar", "menu", "collapse", "navigation", "nav"},
     "Pages are in the sidebar on the left: Today, Orders, Enquiries, SO follow-up, Sales returns, Team and "
     "Clients under CRM, and Vendor visits, PO tracker, Bills without PO, Purchase tracker and Inventory report under Merchandise. On a "
     "phone, open it with the ☰ menu button."),
    ({"whatsapp", "nudge", "nudges", "send", "remind", "reminder"},
     "The **Send** buttons add a WhatsApp reminder for the right people to the nudges sheet, and Iris sends it from "
     "the company number. They appear only when the nudges sheet is set up."),
    ({"login", "passcode", "password", "signin", "sign"},
     "The dashboard asks for the team password when it opens, and again every 24 hours."),
    ({"edit", "change", "add", "delete", "modify", "write"},
     "The dashboard only reads the sheets (orders, payments, enquiries, returns, vendor visits and the Easy Trade "
     "purchase tabs). To change a number, edit the Google Sheet or Easy Trade; the dashboard shows the change "
     "after the next read or sync."),
]

HELP = ("I answer questions about the numbers and pages of this dashboard, in English or Hinglish. Ask about "
        "orders (today, this month, open, late, on hold), who must act, a sales person, client, channel or month, "
        "pending payments and SO follow-up, customer enquiries and sales returns, and on the purchase side vendor "
        "visits, vendor POs (ordered, received, pending, late), bills without a PO, total purchase, and stock: what is in stock, what to repeat and what is stuck. Add “in one word” for just the "
        "number, or “in detail” for a breakdown.")
