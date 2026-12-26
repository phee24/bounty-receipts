# Bounty Receipts

A personal bounty-hunting agent built during Fly.io Hack-mas 2026
(26 Dec 2026 to 1 Jan 2027). It runs on a Fly.io Sprite and uses a
Sprites connector for live verification, so service keys never live
on the box.

Paste a bounty, hackathon, or reward program. The agent audits it
against hard personal gates and prints a receipt: verdict, every gate
with its evidence quote, a content hash, and an approval gate that
stops before any outward action.

## Gates

1. Free to enter. Any submission or entry fee is a NO-GO.
2. No real-money gas. Paid on-chain steps are a NO-GO.
3. No passport-score KYC. Wallet reputation scores are a NO-GO.
   Document ID check at payout stays allowed.
4. Payout is real. Cash stated, not only credits or points.
5. Still alive. Deadline in the future, not closed or paused.
6. Official source. Audits never run on screenshots or reposts alone.
7. Not a duplicate. Same title already receipted gets flagged.

## Run it

Python 3.10+, standard library only. No install step.

```bash
python3 app.py            # serves on $PORT, default 8080
```

On a Sprite, enable one Sprites connector (for example web search)
and point the agent at its gateway endpoint:

```bash
SPRITES_CONNECTOR_URL=<connector gateway endpoint> python3 app.py
```

Without that variable the agent runs in offline mode and says so on
every receipt. It never fakes a live check.

## Why

Reward programs hide their real price: a $100 submission fee, a
passport score, a prize paid in credits that can never be withdrawn,
a deadline that already passed. Bounty Receipts encodes the gates
once, shows the evidence for each one, and refuses to move from
audit to action without a human approving the exact step.

The UI is deliberately an ugly sweater. The gates are not.
