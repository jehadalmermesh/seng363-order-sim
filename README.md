# SENG 363 – Order Module Discrete-Event Simulation

Group project for **SENG 363 Software Modeling & Simulation** (University of Ha'il).

An online store's **Order Module** serves checkout requests with `c` identical service
instances. Orders arrive at **λ = 20 orders/min** and each instance serves **μ = 6 orders/min**.
This simulation finds the smallest `c` that keeps the **average wait under 30 seconds**
without paying for idle servers.

The model is an **M/M/c queue** built with **SimPy** (exponential inter-arrival and service times).
All three course variants are modelled on top of the base case:

| Scenario | What is added |
|---|---|
| `base` | Plain M/M/c Order Module |
| `A` | Payment validation as a second queue after order processing (2 validators, μ = 15/min) |
| `B` | Arrival rate doubles (40/min) for 15 minutes, from minute 20 to minute 35 |
| `C` | Each service attempt fails with probability 1%; the instance restarts for 2 minutes and the order goes back to the head of the queue |

## Requirements

- Python 3.9 or newer
- `simpy` and `matplotlib`

```bash
pip3 install -r requirements.txt
```

## How to run

```bash
# Everything: P1 utilization, P2 verification, P3 experiments (20 reps x 60 min, c = 3..8) and charts
python3 order_sim.py

# One scenario only
python3 order_sim.py --variant B

# Change the experiment design
python3 order_sim.py --reps 50 --minutes 120 --c 3 4 5

# Only the P2 verification (long runs compared with M/M/c theory)
python3 order_sim.py --verify

# Redraw the conceptual model figure
python3 draw_model.py
```

Results are written to `results/`:

| File | Content |
|---|---|
| `summary.csv` | Mean and 95% confidence half-width per scenario and `c` |
| `replications.csv` | Every replication's raw output |
| `verification.csv` | Simulated vs. theoretical utilization and wait (P2) |
| `queue_length_<scenario>.png` | Queue length over time for c = 3, 4, 5 |
| `wait_comparison.png` | Average wait by configuration with the 30 s target |
| `utilization_comparison.png` | Utilization by configuration vs. theory |
| `conceptual_model.png` | Conceptual model diagram |

## Model notes

- **Entities:** orders. **Resources:** `c` order instances (and 2 payment validators in A).
- **Events:** arrival, start of service, end of service (plus failure / restart end in C,
  payment start / end in A).
- **State variables:** number waiting, number of busy instances, number of instances restarting.
- **Wait** = time an order spends in the Order Module queue (for A, the report also shows the
  payment-queue wait). Each replication starts empty and idle.
- Separate random-number streams are used for arrivals, service times, failures and payment, so
  each `c` is compared on the same arrival pattern (common random numbers).
- The recommendation rule is: smallest `c` whose mean wait **and** the upper bound of its 95%
  confidence interval are below 30 s.

## Tools

- **Python + SimPy:** free, process-based DES library; readable code that maps directly onto the
  conceptual model.
- **matplotlib:** charts for the report.
- **Git/GitHub:** version control; every member commits their part.
