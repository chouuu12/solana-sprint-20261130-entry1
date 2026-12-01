[![make.fun](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7.svg)](https://make.fun/competitions/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![rank](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/chouuu12/solana-sprint-20261130-entry1/rank.svg)](https://make.fun/competitions/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)
[![reward](https://make.fun/badge/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7/chouuu12/solana-sprint-20261130-entry1/reward.svg)](https://make.fun/competitions/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7)

# Solana Memecoin Sprint Bot — Completion Rider

Entry for the make.fun bounty
[$2 Sprint: 6-Hour Solana Memecoin Paper-Trading Bot](https://make.fun/competitions/u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7):
a bot that trades 10 SOL of paper money on a 6-hour replay of Solana
memecoin (pump.fun) chain data. Places go by net PnL; the entry must beat
holding cash and clear the minimum bar (a round trip of at least 0.01 SOL on
each of at least 20 coins, max drawdown at most 50%).

## Strategy

Most pump.fun coins die young. This bot is a **completion rider**: it buys a
coin only once its real SOL reserve first crosses 30 SOL — about a third of
the way to the 85 SOL completion line — and only when a real crowd is behind
the move (15–200 distinct buyers so far). A crossing alone is not enough:
most coins that spike to the line rug within a few dozen slots, so the buy
waits 50 slots and only fires if the price is still within 5% of the
crossing price. It then rides the momentum toward completion and exits on
whichever comes first:

- **hard stop-loss** at −20%,
- **trailing stop** once the peak gain reaches +40%: sell if the price falls
  40% from its peak,
- **time exit** 750 slots after the buy.

There is no fixed take-profit: completions pay +130–180%, so winners ride
until the trailing stop or the completion itself takes them out (the
harness closes positions on completion). One round trip per coin, at most 5
open positions, 0.6 SOL per buy (the harness size cap is 1% of the real
reserve). Fully deterministic: no clock, no environment, no randomness —
the two grading runs produce byte-identical action logs.

Local dev grade (kit `grade-local`, frozen dev window): net PnL +2.03 SOL
(+20.3% return), 38 coins / 38 round trips, max drawdown 10.0%.

## Layout

- `main.py` — the entrypoint (Python 3.13, standard library only).
- `vendor/makefun_bot.py` — the kit's Python protocol shim (vendored from
  the competition kit).

## Grade locally

With the competition kit unpacked next to this repository:

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver docker
```

## License

MIT. See [LICENSE](LICENSE).
