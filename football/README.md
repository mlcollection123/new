# Football prediction agent

Predicts home/draw/away and over/under 2.5 goals for 38 leagues in 27 countries, and shows live scores. It logs each prediction before kickoff, then scores itself by month. It makes paper bets only and never places a real one.

It is independent of the VATcube code in the rest of this repository.

## Use

    pip install -r requirements.txt
    python agent.py run       # twice a week, for example Tuesday and Friday
    python agent.py live      # live scores now
    python agent.py show --help   # filter the latest predictions in the terminal
    python agent.py report    # monthly scorecard
    python agent.py factors   # retest every factor group, for example each summer
    python agent.py backtest  # rerun the historical test
    python test_agent.py

`run` also writes `report.html`, a page with every match, all its factors, the filters and live scores. Open it in a normal browser, because the scores load from the internet.

Fixtures and odds are published only a few days ahead, so one run a month would miss most matches. Commit `predictions.csv` after each run, because it is the track record.

## Method

1. Rate each team's attack and defence from recent goals and shots on target.
2. Turn the ratings into outcome probabilities.
3. Blend them with the average bookmaker odds, after removing the bookmaker margin.
4. Flag a paper bet when the blended probability beats the best available price by more than 5%.

## Leagues

`leagues.py` lists them. There are two kinds:

- **Full data (22 divisions):** England 1-5, Scotland 1-4, Germany, Italy, Spain and France 1-2, Netherlands, Belgium, Portugal, Turkey and Greece. These have early odds and match statistics.
- **Results and closing odds only (16 leagues):** Argentina, Austria, Brazil, China, Denmark, Finland, Ireland, Japan, Mexico, Norway, Poland, Romania, Russia, Sweden, Switzerland and USA. Predictions here are weaker. They have no shot data, and over/under predictions have no odds behind them. The source has published no Russian results since 2 August 2026.

Live scores cover these leagues plus others, including European and domestic cups. They come from ESPN's public scoreboard, which is undocumented and could change or stop. It has no Polish league, and no matches for Scottish League One and Two when checked.

## Backtest

The holdout covers July 2024 to December 2026. Model settings were tuned on earlier seasons, and every prediction uses only earlier matches. Lower log loss is better.

| Home/draw/away, 18,594 matches with full data | Log loss | Most likely outcome correct |
|---|---|---|
| Our model, no odds | 1.0158 | 49.5% |
| Bookmaker average, before the match | 0.9984 | 50.8% |
| Blend (what the agent uses) | 0.9979 | 50.9% |
| Bookmaker average, closing | 0.9949 | 51.2% |

In the 16 other leagues (11,245 matches), our model scored 1.0277 and the closing odds 1.0059.

- The model alone loses to the bookmakers. Betting on it at Bet365 prices lost 13% per unit staked.
- The blend's gain over the bookmaker average is within noise (+0.00042, +/- 0.00047).
- Home/draw/away paper bets at the 5% threshold returned +11.4% over 412 bets, with a 95% range of -1.3% to +24.1%. That does not prove a profit.
- That result assumes the best price across all bookmakers on every bet. The 5% threshold was also chosen after seeing an earlier run, so only new logged predictions can confirm it.

### Do the percentages hold up?

On the 2024-26 holdout, predicted chances matched what happened:

| Filter | Matches | Average chance given | Came true |
|---|---|---|---|
| Home win 70%+ | 1,418 | 79% | 79% |
| Away win 70%+ | 395 | 77% | 75% |
| Over 1.5 goals 80%+ | 5,186 | 84% | 84% |
| Over 2.5 goals 60%+ | 3,461 | 66% | 65% |
| Both teams score 60%+ | 2,252 | 63% | 63% |
| Not both teams score 60%+ | 778 | 63% | 59% |

Honest percentages are not the same as profit, because bookmaker prices already reflect them.

## Factors

Each match shows 11 groups of factors: form, momentum, fatigue, table pressure, venue form, head-to-head, style, discipline, finishing luck, referee and calendar. "Momentum" stands in for psychology: streaks, reaction to heavy defeats, lost leads and comebacks.

`factors.py` tests each group on seasons it has not seen. A group affects the final probabilities only if it clearly helps on the 2022-24 seasons. Later seasons then check that choice.

- Without odds, style, form and table pressure helped, plus venue form for over/under. The "stats only" probabilities use them. `admitted.json` lists them.
- On top of bookmaker odds, no group helped. Using all of them at once scored worse than using none. The final probabilities therefore use none.

Fatigue counts league matches only. Live predictions do not use cup matches, lineups, injuries, suspensions, manager changes, weather or news.

### Lineups, absences and European fatigue

`python lineups.py` tests these on the top five leagues, with 3,578 selection and 4,004 holdout matches. It downloads about 200 MB the first time.

- No group improved predictions, with or without odds, so none is used.
- The lineup signal is real. How many regulars start predicts how the odds move between the early and closing prices (correlation +0.28).
- The closing odds already contain it. Against them, the correlation with results is +0.01, which is within noise.

Lineup data: [11footy](https://github.com/fm-devlab/11footy-dataset), CC BY-NC 4.0, for non-commercial use only. Its only release so far is from 10 November 2026, so it cannot serve live predictions.

## Data

Results and odds come from football-data.co.uk. If that site fails, the agent uses a third-party GitHub mirror, which covers only 18 of the divisions and could stop updating.
