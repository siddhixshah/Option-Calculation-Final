import streamlit as st
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple

st.set_page_config(page_title="Algo Market-Maker Demo", layout="wide")

# -----------------------------
# Data structures
# -----------------------------

@dataclass
class Event:
    t: int
    type: str
    desc: str
    book: Dict[str, Dict[int,int]] = field(default_factory=dict)
    exec_price: Optional[int] = None
    exec_qty: Optional[int] = None

    def to_dict(self):
        return {
            "time": self.t,
            "type": self.type,
            "description": self.desc,
            "exec_price": self.exec_price,
            "exec_qty": self.exec_qty,
            "bids": self.book.get("bids"),
            "asks": self.book.get("asks"),
        }


class OrderBook:
    """Very small L1 order book model: track best bid & best ask as price->size dictionaries."""

    def __init__(self, initial_bid: int, initial_ask: int, size: int = 1):
        # use dict price->size for bids and asks
        self.bids: Dict[int, int] = {initial_bid: size}
        self.asks: Dict[int, int] = {initial_ask: size}

    def best_bid(self) -> Optional[int]:
        return max(self.bids.keys()) if self.bids else None

    def best_ask(self) -> Optional[int]:
        return min(self.asks.keys()) if self.asks else None

    def snapshot(self) -> Dict[str, Dict[int,int]]:
        return {"bids": dict(sorted(self.bids.items(), reverse=True)), "asks": dict(sorted(self.asks.items()))}

    def set_bid(self, price: int, size: int = 1):
        if size <= 0:
            self.bids.pop(price, None)
        else:
            self.bids[price] = size

    def set_ask(self, price: int, size: int = 1):
        if size <= 0:
            self.asks.pop(price, None)
        else:
            self.asks[price] = size

    def remove_bid(self, price: int):
        self.bids.pop(price, None)

    def remove_ask(self, price: int):
        self.asks.pop(price, None)

    def clear(self):
        self.bids.clear()
        self.asks.clear()


# -----------------------------
# Simulation logic
# -----------------------------

def simulate(
    fair_price: int = 40,
    init_bid: int = 20,
    init_ask: int = 80,
    revert_ask: int = 100,
    tick: int = 1,
    human_start_price: int = 21,
    human_increment: int = 1,
    algo_step_on_human: int = 1,
    order_size: int = 1,
    max_steps: int = 200,
):
    """Simulates the exact scenario described in the prompt.

    - Human posts a buy limit order at human_start_price. If it is below ask it rests until algo sells.
    - Each time the human updates (increases) their limit, the algo steps its bid upward by algo_step_on_human.
    - When the human's current buy price >= 1.2 * fair_price, the algo posts an ask at that threshold and executes against the human.
    - Afterwards the algo resets quotes to (init_bid, revert_ask).

    Returns a list of Event objects and the human P&L.
    """

    book = OrderBook(initial_bid=init_bid, initial_ask=init_ask, size=order_size)
    events: List[Event] = []

    t = 0

    # Log initial state
    events.append(Event(t, "book_init", f"Initial quotes: bid={init_bid}, ask={init_ask}", book=book.snapshot()))

    human_price = human_start_price
    human_position = 0
    human_avg_price = 0.0

    threshold = int(round(1.2 * fair_price))

    # Human posts first buy limit order
    t += 1
    events.append(Event(t, "human_post", f"Human posts buy limit @ {human_price}", book=book.snapshot()))

    # Simulation loop: human will repeatedly increase buy limit until it executes
    steps = 0
    executed = False
    while steps < max_steps and not executed:
        steps += 1

        # Algo reacts instantly to human action: raise its best bid by algo_step_on_human
        current_best_bid = book.best_bid() or init_bid
        new_bid = current_best_bid + algo_step_on_human
        # remove previous best bid(s) and set only one at new_bid (market-maker re-displays)
        book.bids = {new_bid: order_size}
        t += 1
        events.append(Event(t, "algo_update", f"Algo raises bid to {new_bid} in response to human action", book=book.snapshot()))

        # Check whether human buy limit is >= best ask (would cross and buy from ask) - not expected until final sell
        best_ask = book.best_ask()
        if best_ask is not None and human_price >= best_ask:
            # Execution: human buys against resting ask
            exec_price = best_ask
            human_position += order_size
            human_avg_price = ((human_avg_price * (human_position - order_size)) + exec_price * order_size) / human_position
            # reduce ask size
            book.asks[best_ask] -= order_size
            if book.asks[best_ask] <= 0:
                book.remove_ask(best_ask)
            t += 1
            events.append(Event(t, "execution", f"Human buys {order_size} @ {exec_price} from ask", book=book.snapshot(), exec_price=exec_price, exec_qty=order_size))
            executed = True
            break

        # If human has reached threshold (>= 1.2*fair), algo posts an ask at that level and sells
        if human_price >= threshold:
            sell_price = human_price  # algo posts ask to match human's price (or threshold)
            # Post the ask (replace asks)
            book.asks = {sell_price: order_size}
            t += 1
            events.append(Event(t, "algo_post_ask", f"Algo posts ASK @ {sell_price} and will sell to human when matched", book=book.snapshot()))

            # Now the human's buy order is marketable against the posted ask -> execution
            exec_price = sell_price
            human_position += order_size
            human_avg_price = ((human_avg_price * (human_position - order_size)) + exec_price * order_size) / human_position
            # remove ask
            book.remove_ask(sell_price)

            t += 1
            events.append(Event(t, "execution", f"Algo sells {order_size} to Human @ {exec_price}", book=book.snapshot(), exec_price=exec_price, exec_qty=order_size))

            # Algo reverts quotes
            book.bids = {init_bid: order_size}
            book.asks = {revert_ask: order_size}
            t += 1
            events.append(Event(t, "algo_reset", f"Algo resets quotes to bid={init_bid}, ask={revert_ask}", book=book.snapshot()))

            executed = True
            break

        # If not executed and not threshold, human increases their limit price by human_increment
        human_price += human_increment
        t += 1
        events.append(Event(t, "human_update", f"Human increases buy limit to {human_price}", book=book.snapshot()))

    # Final P&L calculation for human: assume they now hold 'human_position' units bought at human_avg_price
    # P&L = (fair_price - avg_price_paid) * position (negative if avg_price_paid > fair_price)
    human_pnl = (fair_price - human_avg_price) * human_position if human_position > 0 else 0.0

    return events, human_position, human_avg_price, human_pnl, threshold


# -----------------------------
# Streamlit UI
# -----------------------------

st.title("Algo Market-Maker Exploit — Streamlit Demo")
st.markdown(
    """
    This small simulation demonstrates how a single algorithmic market-maker (acting as both buyer and seller) can exploit a lone human trader in an illiquid market.

    **How to use**: change parameters on the left, then click **Run simulation**. The app logs a timeline of events and computes the human P&L.
    """
)

with st.sidebar:
    st.header("Simulation parameters")
    fair_price = st.number_input("Fair price", value=40, step=1)
    init_bid = st.number_input("Initial Algo Bid", value=20, step=1)
    init_ask = st.number_input("Initial Algo Ask", value=80, step=1)
    revert_ask = st.number_input("Algo Revert Ask after sell", value=100, step=1)
    human_start_price = st.number_input("Human start buy limit", value=21, step=1)
    human_increment = st.number_input("Human increment per step", value=1, step=1)
    algo_step = st.number_input("Algo bid step per human action", value=1, step=1)
    tick = st.number_input("Tick size", value=1, step=1)
    order_size = st.number_input("Order size (per order)", value=1, step=1)
    max_steps = st.number_input("Max steps", value=200, step=10)

run = st.button("Run simulation")

if run:
    events, pos, avg_price, pnl, threshold = simulate(
        fair_price=int(fair_price),
        init_bid=int(init_bid),
        init_ask=int(init_ask),
        revert_ask=int(revert_ask),
        tick=int(tick),
        human_start_price=int(human_start_price),
        human_increment=int(human_increment),
        algo_step_on_human=int(algo_step),
        order_size=int(order_size),
        max_steps=int(max_steps),
    )

    # Present results
    st.subheader("Simulation results")
    st.write(f"Threshold for algo to sell (1.2 × fair): {threshold}")
    st.write(f"Human position: {pos} units")
    st.write(f"Human average price paid: {avg_price:.2f}")
    st.write(f"Human P&L vs fair price ({fair_price}): {pnl:.2f} per position")

    # Events table
    df = pd.DataFrame([e.to_dict() for e in events])
    # format bids & asks for readability
    def fmt_book(x):
        if x is None:
            return "{}"
        return ", ".join([f"{p}: {s}" for p, s in x.items()])

    if not df.empty:
        df["bids"] = df["bids"].apply(fmt_book)
        df["asks"] = df["asks"].apply(fmt_book)
        st.dataframe(df[["time", "type", "description", "exec_price", "exec_qty", "bids", "asks"]], height=400)

    # Show a compact, human-readable timeline
    st.subheader("Timeline (readable)")
    for e in events:
        st.markdown(f"**t={e.t}** — *{e.type}* — {e.desc}  ")
        if e.exec_price is not None:
            st.write(f"Executed {e.exec_qty} @ {e.exec_price}")
        st.write(f"Bids: {fmt_book(e.book.get('bids'))} | Asks: {fmt_book(e.book.get('asks'))}")
        st.markdown("---")

    st.success("Simulation complete — results shown above.")

else:
    st.info("Adjust parameters in the sidebar and click 'Run simulation' to see the exploit play out.")

# Footer / notes
st.markdown(
    """
    **Notes & assumptions**:
    - Discrete time steps; single-unit orders by default.
    - The algo sees human updates instantly and modifies its displayed bid.
    - No other participants, no fees, and simple matching rules.
    - This is a pedagogical toy model, not market-proof code.
    """
)
