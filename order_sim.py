#!/usr/bin/env python3
"""
SENG 363 - Group Project: Discrete-event simulation of an online store's Order Module.

The Order Module runs c identical service instances (an M/M/c queue):
    arrivals  : Poisson, lambda = 20 orders/min  (exponential inter-arrival times)
    service   : exponential, mu = 6 orders/min per instance
    target    : average wait in queue < 30 seconds (0.5 min)

Scenarios (all three course variants are modelled, plus the base case):
    base : plain M/M/c Order Module
    A    : payment validation as a second queue after order processing
    B    : arrival rate doubles for 15 minutes during a flash sale
    C    : each instance fails on 1% of the orders it processes and needs 2 minutes to restart

Usage examples
    python3 order_sim.py                      # all scenarios, c = 3..8, 20 replications, 60 min
    python3 order_sim.py --variant base       # one scenario
    python3 order_sim.py --reps 50 --minutes 120
    python3 order_sim.py --verify             # long single run of c = 5 vs. theory (P2 check)

Outputs are written to ./results (CSV tables and PNG charts).
"""
import argparse
import csv
import math
import os
import random
import statistics

import simpy

# ---------------------------------------------------------------------------
# Model parameters (times are in minutes)
# ---------------------------------------------------------------------------
LAMBDA = 20.0          # orders per minute
MU = 6.0               # orders per minute per instance
TARGET_WAIT = 0.5      # 30 seconds
SIM_MINUTES = 60.0
REPLICATIONS = 20
C_REQUIRED = [3, 4, 5]
C_EXTENDED = [3, 4, 5, 6, 7, 8]

# Variant A - payment validation stage (assumption: 2 validators, 15 orders/min each)
PAY_SERVERS = 2
PAY_MU = 15.0

# Variant B - flash sale (assumption: the surge runs from minute 20 to minute 35)
FLASH_START = 20.0
FLASH_END = 35.0
FLASH_FACTOR = 2.0

# Variant C - failures (assumption: 1% of service attempts crash the instance part-way;
# the order goes back to the head of the queue and the instance restarts for 2 minutes)
FAIL_PROB = 0.01
RESTART_MIN = 2.0

SCENARIOS = {
    "base": "Base M/M/c Order Module",
    "A": "Variant A - payment validation queue",
    "B": "Variant B - 15-minute flash sale (2x arrivals)",
    "C": "Variant C - instance failures (1%, 2-min restart)",
}

# Request priorities on the Order Module (lower number = served first)
PRIO_RESTART, PRIO_RETRY, PRIO_NORMAL = -1, 0, 1


class OrderModule:
    """One replication of the Order Module. State variables are tracked with time integrals."""

    def __init__(self, env, c, scenario, seed, horizon, trace=False):
        self.env = env
        self.c = c
        self.scenario = scenario
        self.horizon = horizon
        # Separate random streams (common random numbers across configurations)
        self.rng_arr = random.Random(seed * 1000 + 1)
        self.rng_svc = random.Random(seed * 1000 + 2)
        self.rng_fail = random.Random(seed * 1000 + 3)
        self.rng_pay = random.Random(seed * 1000 + 4)

        self.instances = simpy.PriorityResource(env, capacity=c)
        self.payment = simpy.Resource(env, capacity=PAY_SERVERS) if scenario == "A" else None

        # State variables
        self.queue_len = 0       # orders waiting for an Order Module instance
        self.busy = 0            # instances processing an order
        self.down = 0            # instances restarting (variant C)
        self.pay_queue_len = 0   # orders waiting for payment validation (variant A)

        # Statistics
        self._last_t = 0.0
        self.area_queue = 0.0
        self.area_busy = 0.0
        self.area_down = 0.0
        self.max_queue = 0
        self.arrived = 0
        self.completed = 0
        self.failures = 0
        self.waits = []          # Order Module queue wait per completed order (min)
        self.pay_waits = []      # payment queue wait per validated order (min)
        self.trace = [(0.0, 0)] if trace else None

    # -- bookkeeping -------------------------------------------------------
    def _update(self):
        now = min(self.env.now, self.horizon)
        dt = now - self._last_t
        if dt > 0:
            self.area_queue += self.queue_len * dt
            self.area_busy += self.busy * dt
            self.area_down += self.down * dt
            self._last_t = now

    def _change(self, dq=0, db=0, dd=0):
        self._update()
        self.queue_len += dq
        self.busy += db
        self.down += dd
        self.max_queue = max(self.max_queue, self.queue_len)
        if self.trace is not None and dq:
            self.trace.append((self.env.now, self.queue_len))

    # -- events ------------------------------------------------------------
    def arrival_rate(self, t):
        if self.scenario == "B" and FLASH_START <= t < FLASH_END:
            return LAMBDA * FLASH_FACTOR
        return LAMBDA

    def arrivals(self):
        """Arrival event generator (thinning handles the time-varying rate of variant B)."""
        lam_max = LAMBDA * (FLASH_FACTOR if self.scenario == "B" else 1.0)
        while True:
            yield self.env.timeout(self.rng_arr.expovariate(lam_max))
            if self.rng_arr.random() <= self.arrival_rate(self.env.now) / lam_max:
                self.arrived += 1
                self.env.process(self.order())

    def order(self):
        waited = 0.0
        priority = PRIO_NORMAL
        while True:
            joined = self.env.now
            self._change(dq=+1)                                 # event: join queue
            req = self.instances.request(priority=priority)
            yield req
            self._change(dq=-1, db=+1)                          # event: start service
            waited += self.env.now - joined
            service = self.rng_svc.expovariate(MU)

            if self.scenario == "C" and self.rng_fail.random() < FAIL_PROB:
                yield self.env.timeout(self.rng_fail.uniform(0, service))
                self._change(db=-1)                             # event: instance fails
                self.failures += 1
                # Claim the restart slot *before* releasing, so the failed instance is the
                # one that goes down (the restart request has the highest priority).
                restart_req = self.instances.request(priority=PRIO_RESTART)
                self.env.process(self.restart(restart_req))
                self.instances.release(req)
                priority = PRIO_RETRY                           # order goes back to queue head
                continue

            yield self.env.timeout(service)
            self._change(db=-1)                                 # event: end of service
            self.instances.release(req)
            break

        self.completed += 1
        self.waits.append(waited)

        if self.payment is not None:                            # variant A second stage
            joined = self.env.now
            self.pay_queue_len += 1
            with self.payment.request() as preq:
                yield preq
                self.pay_queue_len -= 1
                self.pay_waits.append(self.env.now - joined)
                yield self.env.timeout(self.rng_pay.expovariate(PAY_MU))

    def restart(self, req):
        yield req
        self._change(dd=+1)                                     # event: restart begins
        yield self.env.timeout(RESTART_MIN)
        self._change(dd=-1)                                     # event: instance back up
        self.instances.release(req)

    # -- results -----------------------------------------------------------
    def results(self):
        self._update()
        T = self.horizon
        avg_wait = statistics.fmean(self.waits) if self.waits else 0.0
        res = {
            "avg_wait_min": avg_wait,
            "avg_wait_sec": avg_wait * 60,
            "max_queue": self.max_queue,
            "avg_queue": self.area_queue / T,
            "utilization": self.area_busy / (self.c * T),
            "arrived": self.arrived,
            "completed": self.completed,
            "failures": self.failures,
            "downtime_frac": self.area_down / (self.c * T),
            "pay_wait_sec": (statistics.fmean(self.pay_waits) * 60) if self.pay_waits else 0.0,
        }
        res["total_wait_sec"] = res["avg_wait_sec"] + res["pay_wait_sec"]
        return res


def run_replication(c, scenario, seed, horizon=SIM_MINUTES, trace=False):
    env = simpy.Environment()
    model = OrderModule(env, c, scenario, seed, horizon, trace)
    env.process(model.arrivals())
    env.run(until=horizon)
    out = model.results()
    if trace:
        out["trace"] = model.trace
    return out


# ---------------------------------------------------------------------------
# Queueing theory (P1 and verification)
# ---------------------------------------------------------------------------
def utilization(lam, mu, c):
    return lam / (c * mu)


def erlang_c_wq(lam, mu, c):
    """Average wait in queue (min) of a stable M/M/c queue."""
    rho = utilization(lam, mu, c)
    if rho >= 1:
        return math.inf
    a = lam / mu
    s = sum(a ** k / math.factorial(k) for k in range(c))
    top = a ** c / (math.factorial(c) * (1 - rho))
    p_wait = top / (s + top)
    return p_wait / (c * mu - lam)


T_975 = {19: 2.093, 29: 2.045, 49: 2.010, 99: 1.984}


def mean_ci(values):
    n = len(values)
    m = statistics.fmean(values)
    if n < 2:
        return m, 0.0
    t = T_975.get(n - 1, 1.96)
    return m, t * statistics.stdev(values) / math.sqrt(n)


# ---------------------------------------------------------------------------
# Experiments (P3)
# ---------------------------------------------------------------------------
def run_experiments(scenarios, c_values, reps, horizon, outdir):
    os.makedirs(outdir, exist_ok=True)
    rows, summary = [], []
    for sc in scenarios:
        for c in c_values:
            reps_out = [run_replication(c, sc, seed, horizon) for seed in range(1, reps + 1)]
            for seed, r in enumerate(reps_out, start=1):
                rows.append({"scenario": sc, "c": c, "replication": seed, **r})
            s = {"scenario": sc, "c": c, "rho_theory": round(utilization(LAMBDA, MU, c), 4)}
            for key in ["avg_wait_sec", "max_queue", "utilization", "avg_queue",
                        "pay_wait_sec", "total_wait_sec", "failures", "downtime_frac"]:
                m, h = mean_ci([r[key] for r in reps_out])
                s[key] = round(m, 4)
                s[key + "_ci95"] = round(h, 4)
            s["max_queue_worst"] = max(r["max_queue"] for r in reps_out)
            s["meets_target"] = s["avg_wait_sec"] < TARGET_WAIT * 60
            summary.append(s)
            print(f"{sc:>4}  c={c}  wait={s['avg_wait_sec']:8.2f}s (+/-{s['avg_wait_sec_ci95']:.2f})"
                  f"  maxQ={s['max_queue']:6.1f}  util={s['utilization']:.3f}")
    _write_csv(os.path.join(outdir, "replications.csv"), rows)
    _write_csv(os.path.join(outdir, "summary.csv"), summary)
    return summary


def recommend(summary, scenario):
    """Smallest c whose mean wait AND upper 95% CI bound stay under 30 s."""
    for s in sorted((s for s in summary if s["scenario"] == scenario), key=lambda s: s["c"]):
        if s["avg_wait_sec"] + s["avg_wait_sec_ci95"] < TARGET_WAIT * 60 and s["rho_theory"] < 1:
            return s["c"]
    return None


def _write_csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------------------
# Verification (P2)
# ---------------------------------------------------------------------------
def verify(outdir, minutes=10000.0, runs=5):
    """Long base runs (several seeds averaged) compared with M/M/c theory."""
    print(f"\nVerification - {runs} long base runs of {minutes:g} min each vs. M/M/c theory")
    lines = []
    for c in [4, 5]:
        rs = [run_replication(c, "base", seed=900 + k, horizon=minutes) for k in range(runs)]
        r = {k: statistics.fmean(x[k] for x in rs) for k in ["utilization", "avg_wait_sec"]}
        rho, wq = utilization(LAMBDA, MU, c), erlang_c_wq(LAMBDA, MU, c) * 60
        line = (f"c={c}: utilization sim={r['utilization']:.4f} theory={rho:.4f} | "
                f"Wq sim={r['avg_wait_sec']:.2f}s theory={wq:.2f}s")
        print("  " + line)
        lines.append({"c": c, "minutes": minutes, "util_sim": round(r["utilization"], 4),
                      "util_theory": round(rho, 4), "wq_sim_sec": round(r["avg_wait_sec"], 3),
                      "wq_theory_sec": round(wq, 3)})
    os.makedirs(outdir, exist_ok=True)
    _write_csv(os.path.join(outdir, "verification.csv"), lines)


# ---------------------------------------------------------------------------
# Charts (P3)
# ---------------------------------------------------------------------------
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]   # fixed categorical order
MARKERS = ["o", "s", "^", "D"]
INK, INK2, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"


def _style(ax):
    for side in ["top", "right"]:
        ax.spines[side].set_visible(False)
    for side in ["left", "bottom"]:
        ax.spines[side].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def make_charts(summary, scenarios, outdir, horizon, reps=REPLICATIONS):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # 1) Queue length over time - one replication (seed 1) per c, for each scenario
    for sc in scenarios:
        fig, ax = plt.subplots(figsize=(8, 3.6), dpi=150)
        for i, c in enumerate(C_REQUIRED):
            tr = run_replication(c, sc, seed=1, horizon=horizon, trace=True)["trace"]
            xs = [t for t, _ in tr] + [horizon]
            ys = [q for _, q in tr] + [tr[-1][1]]
            ax.step(xs, ys, where="post", color=SERIES[i], linewidth=1.6, label=f"c = {c}")
        if sc == "B":
            ax.axvspan(FLASH_START, FLASH_END, color="#9c9c9c", alpha=0.12, linewidth=0)
            ax.text((FLASH_START + FLASH_END) / 2, ax.get_ylim()[1] * 0.95, "flash sale",
                    ha="center", va="top", fontsize=8, color=INK2)
        ax.set_xlim(0, horizon)
        ax.set_xlabel("Simulated time (minutes)", color=INK2, fontsize=9)
        ax.set_ylabel("Orders waiting", color=INK2, fontsize=9)
        ax.set_title(f"Queue length over time - {SCENARIOS[sc]} (replication 1)",
                     loc="left", fontsize=10, color=INK)
        ax.legend(frameon=False, fontsize=8, loc="upper left")
        _style(ax)
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, f"queue_length_{sc}.png"))
        plt.close(fig)

    c_vals = sorted({s["c"] for s in summary})

    # 2) Average wait by configuration (log scale) with the 30 s target
    fig, ax = plt.subplots(figsize=(8, 4), dpi=150)
    for i, sc in enumerate(scenarios):
        pts = sorted((s for s in summary if s["scenario"] == sc), key=lambda s: s["c"])
        xs = [s["c"] for s in pts]
        key = "total_wait_sec" if sc == "A" else "avg_wait_sec"   # A: order + payment queue
        ys = [max(s[key], 0.01) for s in pts]
        label = SCENARIOS[sc] + (" (order + payment wait)" if sc == "A" else "")
        ax.plot(xs, ys, color=SERIES[i], marker=MARKERS[i], markersize=6, linewidth=2,
                linestyle="--" if sc == "A" else "-", label=label)
    ax.axhline(TARGET_WAIT * 60, color=INK, linestyle="--", linewidth=1)
    ax.text(c_vals[-1], TARGET_WAIT * 60 * 1.15, "30 s target", ha="right", fontsize=8, color=INK)
    ax.set_yscale("log")
    ax.set_xticks(c_vals)
    ax.set_xlabel("Number of instances (c)", color=INK2, fontsize=9)
    ax.set_ylabel("Average wait in queue (seconds, log scale)", color=INK2, fontsize=9)
    ax.set_title(f"Average wait by configuration - mean of {reps} replications x "
                 f"{int(horizon)} min", loc="left", fontsize=10, color=INK)
    ax.legend(frameon=False, fontsize=8)
    _style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "wait_comparison.png"))
    plt.close(fig)

    # 3) Utilization by configuration
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=150)
    for i, sc in enumerate(scenarios):
        pts = sorted((s for s in summary if s["scenario"] == sc), key=lambda s: s["c"])
        ax.plot([s["c"] for s in pts], [s["utilization"] * 100 for s in pts], color=SERIES[i],
                marker=MARKERS[i], markersize=9 if sc == "base" else 6,
                linewidth=4 if sc == "base" else 2, linestyle="--" if sc == "A" else "-",
                label=SCENARIOS[sc] + (" (same as base)" if sc == "A" else ""))
    ax.plot(c_vals, [min(utilization(LAMBDA, MU, c), 1) * 100 for c in c_vals], color=INK2,
            linestyle=":", linewidth=1.2, label="Theory  rho = lambda / (c mu)")
    ax.set_xticks(c_vals)
    ax.set_ylim(0, 105)
    ax.set_xlabel("Number of instances (c)", color=INK2, fontsize=9)
    ax.set_ylabel("Utilization (%)", color=INK2, fontsize=9)
    ax.set_title("Instance utilization by configuration", loc="left", fontsize=10, color=INK)
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "utilization_comparison.png"))
    plt.close(fig)


# ---------------------------------------------------------------------------
def main():
    p = argparse.ArgumentParser(description="SENG 363 Order Module discrete-event simulation")
    p.add_argument("--variant", default="all", choices=["all", "base", "A", "B", "C"])
    p.add_argument("--reps", type=int, default=REPLICATIONS)
    p.add_argument("--minutes", type=float, default=SIM_MINUTES)
    p.add_argument("--c", type=int, nargs="+", default=C_EXTENDED, help="instance counts to test")
    p.add_argument("--out", default="results")
    p.add_argument("--verify", action="store_true", help="only run the P2 verification")
    p.add_argument("--no-charts", action="store_true")
    a = p.parse_args()

    print("P1 - utilization rho = lambda / (c * mu)")
    for c in C_REQUIRED:
        rho = utilization(LAMBDA, MU, c)
        print(f"  c={c}: rho = {LAMBDA:g}/({c}*{MU:g}) = {rho:.3f}  ->  "
              f"{'stable' if rho < 1 else 'UNSTABLE (queue grows without bound)'}")

    verify(a.out)
    if a.verify:
        return

    scenarios = list(SCENARIOS) if a.variant == "all" else [a.variant]
    print(f"\nExperiments: {a.reps} replications x {a.minutes:g} min, c = {a.c}")
    summary = run_experiments(scenarios, a.c, a.reps, a.minutes, a.out)
    print("\nRecommended c (mean wait and its 95% CI upper bound below 30 s):")
    for sc in scenarios:
        print(f"  {SCENARIOS[sc]}: c = {recommend(summary, sc)}")
    if not a.no_charts:
        make_charts(summary, scenarios, a.out, a.minutes, a.reps)
        print(f"\nCharts and CSV files saved in ./{a.out}/")


if __name__ == "__main__":
    main()
