"""Optional demo dataset (synthetic). The application itself works with any CSV."""
from __future__ import annotations

import numpy as np
import pandas as pd


def make_demo(n: int = 3000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    age = np.clip(rng.normal(38, 12, n), 18, 85).round()
    tenure = np.clip(rng.gamma(2.0, 14, n), 0, 120).round(1)
    plan = rng.choice(["Basic", "Standard", "Premium"], n, p=[0.5, 0.35, 0.15])
    base = {"Basic": 25, "Standard": 55, "Premium": 110}
    monthly = np.array([base[p] for p in plan]) * rng.lognormal(0, 0.2, n)
    income = rng.lognormal(10.6, 0.55, n).round(0)
    country = rng.choice(["US", "UK", "DE", "FR", "LB", "us", "U.S."], n, p=[0.4, 0.2, 0.15, 0.1, 0.08, 0.05, 0.02])
    support_calls = rng.poisson(1.5 + (tenure < 6) * 2, n)
    churn_p = 1 / (1 + np.exp(-(-1.2 + 0.35 * support_calls - 0.02 * tenure + (plan == "Basic") * 0.6)))
    churn = np.where(rng.random(n) < churn_p, "Yes", "No")
    signup = pd.Timestamp("2022-01-01") + pd.to_timedelta(rng.integers(0, 900, n) + (rng.random(n) < 0.15) * 60, unit="D")
    df = pd.DataFrame({
        "customer_id": np.arange(10001, 10001 + n), "signup_date": signup.strftime("%Y-%m-%d"), "age": age, "income": income,
        "tenure_months": tenure, "plan": plan, "monthly_charge": monthly.round(2), "country": country, "support_calls": support_calls,
        "total_charges": (monthly * (tenure + 1)).round(2), "churn": churn,
    })
    df.loc[rng.choice(n, int(n * 0.12), replace=False), "income"] = np.nan
    df.loc[rng.choice(n, int(n * 0.03), replace=False), "age"] = np.nan
    df.loc[rng.choice(n, 6, replace=False), "monthly_charge"] = rng.choice([999.0, 1500.0, 4200.0], 6)
    df.loc[rng.choice(n, 4, replace=False), "age"] = -1
    df.loc[rng.choice(n, 25, replace=False), "plan"] = " Basic"
    df = pd.concat([df, df.sample(40, random_state=1)], ignore_index=True)
    return df
