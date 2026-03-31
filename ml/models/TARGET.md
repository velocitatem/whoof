# Bayesian Modeling Target

## Objective

The optimization objective for each simulated day is:

`score = w_high * P(recovery=high) + w_sleep * E[sleep]/100 - w_load * load_penalty`

Default weights:

- `w_high = 1.0`
- `w_sleep = 0.30`
- `w_load = 0.20`

Load penalty is the average penalty of selected daily input states:

- `low = 0.0`
- `medium = 0.5`
- `high = 1.0`

The optimizer selects the route with the highest total objective over the horizon.

## Holdout Validation Target

Train on all but the last 14 days, evaluate on the final 14 days.

Metrics tracked:

- Recovery MAE
- Recovery RMSE
- Sleep MAE
- Brier score for `P(recovery=high)`
- Naive baseline MAE (previous-day persistence)
- MAE lift vs naive baseline

## Run Evaluation

```bash
python -m ml.models.evaluate --holdout-days 14 --horizon 7 --iterations 700
```
