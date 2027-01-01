# Football prediction agent

Predicts home/draw/away and over/under 2.5 goals for 18 European divisions. It logs each prediction before kickoff, then scores itself by month. It makes paper bets only and never places a real one.

It is independent of the VATcube code in the rest of this repository.

## Use

    pip install -r requirements.txt
    python agent.py run       # twice a week, for example Tuesday and Friday
    python agent.py report    # monthly scorecard
    python agent.py backtest  # rerun the historical test
    python test_agent.py

Fixtures and odds are published only a few days ahead, so one run a month would miss most matches. Commit `predictions.csv` after each run, because it is the track record.

## Method

1. Rate each team's attack and defence from recent goals and shots on target.
2. Turn the ratings into outcome probabilities.
3. Blend them with the average bookmaker odds, after removing the bookmaker margin.
4. Flag a paper bet when the blended probability beats the best available price by more than 5%.

## Backtest

The test covers 16,199 matches from July 2024 to December 2026. Model settings were tuned on earlier seasons, and every prediction uses only earlier matches. Lower log loss is better.

| Home/draw/away | Log loss | Most likely outcome correct |
|---|---|---|
| Our model, no odds | 1.0100 | 49.6% |
| Bookmaker average, before the match | 0.9952 | 51.0% |
| Blend (what the agent uses) | 0.9946 | 50.9% |
| Bookmaker average, closing | 0.9918 | 51.4% |

- The model alone loses to the bookmakers. Betting on it at Bet365 prices lost 13% per unit staked.
- The blend's gain over the bookmaker average is within noise (+0.00056, +/- 0.00060).
- Home/draw/away paper bets at the 5% threshold returned +7.2% over 698 bets, with a 95% range of -2.2% to +16.6%. That does not prove a profit.
- That result assumes the best price across all bookmakers on every bet. The 5% threshold was also chosen after seeing it, so only new logged predictions can confirm it.

## Data

Results and odds come from football-data.co.uk. If that site is blocked, the agent uses a third-party GitHub mirror of it, which could stop updating at any time.
