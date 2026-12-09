"""News monitor: NSE corporate filings, upcoming results / board meetings, and
Google News headlines, tagged by what usually moves a stock."""

import datetime
import re

from . import core, data
from .core import NSEError

TAGS = [
    ("results", r"\b(q[1-4]|quarter|results?|earnings|profit|revenue|ebitda|margin)\b"),
    ("order/deal", r"\b(order|contract|wins?|bags?|secures?|deal|partnership|mou|agreement)\b"),
    ("stake", r"\b(block deal|bulk deal|stake|ofs|promoter|pledge|buys? .*shares|sells? .*shares)\b"),
    ("rating", r"\b(upgrade|downgrade|target price|rating|overweight|underweight|buy call|sell call)\b"),
    ("regulator", r"\b(sebi|rbi|cci|nclt|probe|raid|penalty|fine|fraud|ed |cbi|show[- ]cause|ban)\b"),
    ("m&a", r"\b(merger|acqui\w+|demerger|takeover|amalgamation|scheme of arrangement)\b"),
    ("payout", r"\b(dividend|bonus|split|buyback|record date|rights issue)\b"),
    ("people", r"\b(resign\w*|appoint\w*|ceo|cfo|md |managing director|chairman)\b"),
    ("ops", r"\b(fire|shutdown|strike|outage|plant|recall|accident)\b"),
    ("ipo", r"\b(ipo|listing|qip|fund ?rais\w+|ncd)\b"),
]
_TAGS = [(n, re.compile(p, re.I)) for n, p in TAGS]


def tags(text):
    return [n for n, rx in _TAGS if rx.search(text or "")]


def run(args):
    now = core.now_ist()
    try:
        all_events = data.events(now.date() - datetime.timedelta(days=1), now.date() + datetime.timedelta(days=14))
    except NSEError as e:
        all_events = None
        print("NSE results calendar unavailable: %s" % e)
    for raw in args.symbols:
        sym = data.clean_symbol(raw)
        print(core.hr("%s news, last %dh (%s IST)" % (sym, args.hours, now.strftime("%d %b %H:%M"))))
        if all_events is not None:
            ev = [e for e in all_events if e["symbol"] == sym]
            if ev:
                for e in ev:
                    when = (e["date"] - now.date()).days
                    print("! %s %s: %s (%s)" % (
                        e["date"].strftime("%a %d %b"), e["purpose"], e["desc"][:100],
                        "TODAY" if when == 0 else "in %d days" % when if when > 0 else "yesterday"))
            else:
                print("No results / board meeting in the next 14 days.")
        try:
            frm = (now - datetime.timedelta(hours=args.hours)).date()
            ann = [a for a in data.announcements(sym, frm, now.date())
                   if a["time"] >= now - datetime.timedelta(hours=args.hours)]
            print("\nNSE filings (%d):" % len(ann))
            for a in ann[:12]:
                t = tags(a["subject"] + " " + a["text"])
                print("  %s  %-28s %s%s" % (a["time"].strftime("%d %b %H:%M"), a["subject"][:28], a["text"][:80],
                                            "  [%s]" % ", ".join(t) if t else ""))
        except NSEError as e:
            print("\nNSE filings unavailable: %s" % e)
        try:
            q = data.news_query(sym)
            items = data.google_news(q, args.hours)
            print("\nHeadlines (%d, Google News %s):" % (len(items), q))
            for it in items[:15]:
                t = tags(it["title"])
                print("  %s  %s  (%s)%s" % (it["time"].strftime("%d %b %H:%M"), it["title"][:95], it["source"],
                                          "  [%s]" % ", ".join(t) if t else ""))
            moved = sum(1 for it in items if set(tags(it["title"])) & {"results", "regulator", "m&a", "stake",
                                                                       "rating"})
            if moved:
                print("\n%d headline(s) in categories that often move the price. Read them before trading." % moved)
        except Exception as e:
            print("\nHeadlines unavailable: %s" % e)
        print()
