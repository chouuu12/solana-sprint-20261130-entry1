"""Completion rider for the 6-hour Solana memecoin paper-trading sprint.

Idea: most pump.fun coins die young, but a coin whose real SOL reserve has
already climbed to 30 SOL (on the way to the 85 SOL completion line) with a
real crowd behind it has shown traction. Buy it, ride the momentum toward
completion, and get out on a stop-loss, a trailing stop, or a time expiry --
whichever comes first. There is no fixed take-profit: the completions pay
+130-180%, so winners ride until the trailing stop or the completion itself
takes them out.

Entry (all must hold, checked once per coin at its first crossing):
  * real SOL reserve first reaches ENTRY_RESERVE_SOL,
  * distinct buyers so far inside [BUYERS_MIN, BUYERS_MAX] (a real crowd,
    not a one-wallet push and not a bot swarm),
  * coin age inside [AGE_MIN_SLOTS, AGE_MAX_SLOTS] (wide by default; the
    dev data shows the age filter costs more coins than it saves),
  * curve not complete.

Confirmation: a crossing alone is not enough -- most coins that spike to
the line rug within a few dozen slots. So the buy waits CONFIRM_SLOTS
after the crossing and only fires if the mark is still within 5% of the
crossing price (the coin held its ground instead of dumping). Coins that
fail the check are skipped for good.

Exit (first trigger wins):
  * hard stop-loss at STOP_LOSS_GAIN,
  * trailing stop once the peak gain reaches TRAIL_ARM_GAIN: sell if the
    mark falls TRAIL_DROP from its peak,
  * time exit HOLD_SLOTS after the buy.
(TAKE_PROFIT_GAIN is set far above any reachable gain, so no fixed
take-profit: winners ride to completion or the trailing stop.)

One round trip per coin, at most MAX_OPEN_POSITIONS open at once, one stake
per coin capped by the harness size limit (1% of the real reserve).
Deterministic: no clock, no environment, no randomness; sets are only ever
tested for membership and size, never iterated.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script directory off sys.path)

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL

# --- tuned parameters (see module docstring) ---
ENTRY_RESERVE_LAMPORTS = 30 * LAMPORTS_PER_SOL
BUYERS_MIN = 15
BUYERS_MAX = 200
AGE_MIN_SLOTS = 0
AGE_MAX_SLOTS = 1 << 62
CONFIRM_SLOTS = 50
CONFIRM_MIN_GAIN = -0.05  # mark must still be within 5% of the crossing price
STAKE_LAMPORTS = 60 * LAMPORTS_PER_SOL // 100  # 0.6 SOL; the size cap binds first
HOLD_SLOTS = 750
TAKE_PROFIT_GAIN = 9.99    # effectively off: no fixed take-profit
STOP_LOSS_GAIN = -0.20    # hard stop: sell when mark value is -20%
TRAIL_ARM_GAIN = 0.40     # once the peak gain reaches +40% ...
TRAIL_DROP = 0.40         # ... sell when the mark falls 40% from its peak
MAX_SLIPPAGE_BPS = 10_000
BUYER_CAP = BUYERS_MAX + 1  # stop tracking buyers past this many

# mint -> {"created": slot|None, "buyers": set|None, "decided": bool}
tracked = {}
# mint -> {"cross_slot": int, "ref_price": float} for coins that crossed
# the line and are waiting out the confirmation delay.
pending = {}
# mint -> {"buy_slot": int, "peak": int} for positions we hold (or have a
# buy pending on); "peak" is the highest mark value seen, in lamports.
open_positions = {}


def _mark_price(state, mint):
    """Current mark price (lamports per token unit) of a curve, or None."""
    curve = state.curves.get(mint)
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def _mark_value(state, mint):
    """Current mark value of a held position in lamports, or None."""
    holding = state.positions.get(mint)
    price = _mark_price(state, mint)
    if holding is None or price is None:
        return None
    return int(holding.token_amount * price)


def _note_create(mint, slot):
    info = tracked.get(mint)
    if info is None:
        tracked[mint] = {"created": slot, "buyers": set(), "decided": False}
    elif info["created"] is None:
        info["created"] = slot


def _note_buy(mint, user):
    info = tracked.get(mint)
    if info is None:
        tracked[mint] = {"created": None, "buyers": {user}, "decided": False}
        return
    buyers = info["buyers"]
    if buyers is not None and len(buyers) < BUYER_CAP:
        buyers.add(user)


def on_batch(state, batch):
    slot = batch["slot"]
    orders = []

    # Fold this batch's events into per-coin tracking, in chain order.
    for event in batch["events"]:
        mint = event["mint"]
        kind = event["event"]
        if kind == "CreateEvent":
            _note_create(mint, event["slot"])
        elif kind == "TradeEvent":
            if event["is_buy"]:
                _note_buy(mint, event["user"])
        # CompleteEvent needs no note: the shim marks the curve complete
        # and the harness closes any position on it by itself.

    # Drop bookkeeping for positions the harness closed (completion/flatten):
    # gone from positions and no order of ours still pending on the mint.
    for mint in list(open_positions):
        if mint in state.positions:
            continue
        pending_here = any(p.order["mint"] == mint for p in state.pending.values())
        if not pending_here:
            del open_positions[mint]

    # --- exits first: free cash and position slots for new entries ---
    for mint in list(state.positions):
        info = open_positions.get(mint)
        if info is None:
            # Position we did not record (should not happen): adopt it with
            # this slot as its buy slot so the time exit still applies.
            info = open_positions[mint] = {"buy_slot": slot}
        if info.get("exiting"):
            continue  # sell already sent; wait for the fill
        value = _mark_value(state, mint)
        if value is None:
            continue
        holding = state.positions[mint]
        cost = holding.cost_lamports
        if cost <= 0:
            continue
        if value > info.get("peak", 0):
            info["peak"] = value
        gain = value / cost - 1.0
        peak_gain = info["peak"] / cost - 1.0
        trailing = peak_gain >= TRAIL_ARM_GAIN and value <= info["peak"] * (1.0 - TRAIL_DROP)
        if (
            gain >= TAKE_PROFIT_GAIN
            or gain <= STOP_LOSS_GAIN
            or trailing
            or slot >= info["buy_slot"] + HOLD_SLOTS
        ):
            orders.append(
                {
                    "side": "sell",
                    "mint": mint,
                    "token_amount": holding.token_amount,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }
            )
            info["exiting"] = True

    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots_free = caps["max_open_positions"] - state.committed_position_count()

    # --- entries, part 1: note this batch's first crossings ---
    seen = set()
    candidates = []
    for event in batch["events"]:
        mint = event["mint"]
        if mint not in seen:
            seen.add(mint)
            candidates.append(mint)
    for mark in batch["marks"]:
        mint = mark["mint"]
        if mint not in seen:
            seen.add(mint)
            candidates.append(mint)

    for mint in candidates:
        info = tracked.get(mint)
        if info is None or info["decided"]:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.real_quote_reserves < ENTRY_RESERVE_LAMPORTS:
            continue
        info["decided"] = True  # crossed: judged once, whatever follows
        buyers = info["buyers"]
        n_buyers = len(buyers) if buyers is not None else 0
        if n_buyers < BUYERS_MIN or n_buyers > BUYERS_MAX:
            continue
        created = info["created"]
        if created is None:
            continue
        age = slot - created
        if age < AGE_MIN_SLOTS or age > AGE_MAX_SLOTS:
            continue
        ref_price = _mark_price(state, mint)
        if ref_price is None:
            continue
        pending[mint] = {"cross_slot": slot, "ref_price": ref_price}

    # --- entries, part 2: buy the crossings whose confirmation is due ---
    for mint in list(pending):
        if slots_free <= 0 or free < STAKE_LAMPORTS + tx:
            break
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        wait = pending[mint]
        if slot < wait["cross_slot"] + CONFIRM_SLOTS:
            continue
        del pending[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        info = tracked.get(mint)
        buyers = info["buyers"] if info is not None else None
        n_buyers = len(buyers) if buyers is not None else 0
        if n_buyers > BUYERS_MAX:
            continue
        price = _mark_price(state, mint)
        if price is None:
            continue
        if price / wait["ref_price"] - 1.0 < CONFIRM_MIN_GAIN:
            continue  # dumped after the crossing: the rug filter
        cap = state.max_buy_lamports(mint)
        amount = min(STAKE_LAMPORTS, cap)
        if amount < LAMPORTS_PER_SOL // 100:  # need a >= 0.01 SOL round trip
            continue
        if free < amount + tx:
            continue
        orders.append(
            {
                "side": "buy",
                "mint": mint,
                "quote_lamports": amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }
        )
        open_positions[mint] = {"buy_slot": slot}
        free -= amount + tx
        slots_free -= 1

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
