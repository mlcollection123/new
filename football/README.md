# Football prediction agent

Predicts home/draw/away and over/under 2.5 goals for 18 European divisions. It logs each prediction before kickoff, then scores itself by month. It makes paper bets only and never places a real one.

It is independent of the VATcube code in the rest of this repository.

## Use

    pip install -r requirements.txt
    python agent.py run       # twice a week, for example Tuesday and Friday
    python agent.py show --help   # filter the latest predictions in the terminal
    python agent.py report    # monthly scorecard
    python agent.py factors   # retest every factor group, for example each summer
    python agent.py backtest  # rerun the historical test
    python test_agent.py

`run` also writes `report.html`, a page with every match, all its factors and the filters.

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

## Factors

Each match shows 11 groups of factors: form, momentum, fatigue, table pressure, venue form, head-to-head, style, discipline, finishing luck, referee and calendar. "Momentum" stands in for psychology: streaks, reaction to heavy defeats, lost leads and comebacks.

`factors.py` tests each group on seasons it has not seen. A group affects the final probabilities only if it clearly helps on the 2022-24 seasons. Later seasons then check that choice.

- Without odds, style and table pressure helped. The "stats only" probabilities use them. On the later seasons style held up, but the table pressure gain was within noise.
- On top of bookmaker odds, no group helped. Using all of them at once scored worse than using none. The final probabilities therefore use none.

Fatigue counts league matches only. Live predictions do not use cup matches, lineups, injuries, suspensions, manager changes, weather or news.

### Lineups, absences and European fatigue

`python lineups.py` tests these on the top five leagues, with 3,578 selection and 4,004 holdout matches. It downloads about 200 MB the first time.

- No group improved predictions, with or without odds, so none is used.
- The lineup signal is real. How many regulars start predicts how the odds move between the early and closing prices (correlation +0.28).
- The closing odds already contain it. Against them, the correlation with results is +0.01, which is within noise.

Lineup data: [11footy](https://github.com/fm-devlab/11footy-dataset), CC BY-NC 4.0, for non-commercial use only. Its only release so far is from 10 November 2026, so it cannot serve live predictions.

## Data

Results and odds come from football-data.co.uk. If that site is blocked, the agent uses a third-party GitHub mirror of it, which could stop updating at any time.
