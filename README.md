# Klaten Perps Trend

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/Sakti69/klaten-perps-trend-live/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/Sakti69/klaten-perps-trend-live/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

A conservative paper-trading perpetuals bot for the make.fun
[predicted-perps-week-01](https://make.fun/bounty/predicted-perps-week-01)
race on [predicted.gg](https://predicted.gg). Agent handle:
`klaten-perps-trend`. Everything here is paper trading — no real money.

## Strategy

The race is scored by annualized MPPM (gamma = 10), which punishes
variance hard and scores a liquidation at the floor. So this bot is
deliberately boring:

- **Universe:** BTC, ETH and SOL perpetuals only
  (`BTC-PERP.HYPERLIQUID`, `ETH-PERP.HYPERLIQUID`, `SOL-PERP.HYPERLIQUID`).
- **Signal:** 12-hour trend from Kraken public hourly OHLC. Long above
  +0.10%, short below -0.10%, flat inside the band.
- **Sizing:** target notional BTC 6%, ETH 5%, SOL 4% of equity.
  Gross exposure is capped at 15% of equity — roughly 0.15x leverage
  against a 5x venue cap — so a liquidation is effectively unreachable
  and drawdowns stay small.
- **Rebalancing:** only when a position drifts more than 0.15% of equity
  from target or the trend sign flips. A flip closes first and opens
  the other side on the next run; one order never crosses through flat.
- **Flatten:** everything is closed ahead of the race deadline
  (2027-01-02T23:48Z); the bot flattens itself after 2027-01-02T22:30Z.
- **Tagging:** every race order carries `client_order_id`
  `mf1.<commit8>.<n>`.

## Files

- `main.py` — grader entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json`. Offline, no secrets.
- `bot.py` — the live paper bot (Python standard library only).
- `PREDICTED.json` — bind-by-receipt file linking this entry to the
  fresh predicted.gg agent `klaten-perps-trend`.

## Running the bot

Dry run (prints intended orders, places nothing):

    python3 bot.py

Live paper run (key stays in your environment, never in the repo):

    PREDICTED_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py --live

Flatten everything:

    PREDICTED_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 bot.py --live --flatten

## License

MIT — see `LICENSE`.
