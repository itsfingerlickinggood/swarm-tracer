# AI review panel: results

Generated 2026-12-07T21:48:35Z. Models: deepseek = deepseek-v4.1-flash, glm = glm-5.4 (real)

**D1, the AI panel as a second labeller: not trusted.** S2: holds, judge kappa 0.96 (0.85–1.00); S3: fails, judge kappa 0.56 (0.43–0.69) (needs kappa >= 0.6 and its 95% lower end >= 0.4 on both).

S1 use: reported only.

## S2: harness: was it used (56 items)

| method | accuracy (95% Wilson) | kappa vs truth (95% bootstrap) | F1 'yes' |
|---|---|---|---|
| deepseek_r1 | 55/56 = 0.98 (0.91–1.00) | 0.96 (0.85–1.00) | 0.9863 |
| deepseek_r2 | 53/56 = 0.95 (0.85–0.98) | 0.89 (0.74–1.00) | 0.9577 |
| deepseek_final | 54/56 = 0.96 (0.88–0.99) | 0.92 (0.80–1.00) | 0.9722 |
| glm_r1 | 53/56 = 0.95 (0.85–0.98) | 0.89 (0.75–1.00) | 0.9565 |
| glm_r2 | 54/56 = 0.96 (0.88–0.99) | 0.92 (0.79–1.00) | 0.9722 |
| glm_final | 54/56 = 0.96 (0.88–0.99) | 0.92 (0.79–1.00) | 0.9722 |
| agreement | 53/56 = 0.95 (0.85–0.98) | 0.89 (0.74–1.00) | 0.9577 |
| judge | 55/56 = 0.98 (0.91–1.00) | 0.96 (0.85–1.00) | 0.9863 |
| finder_r38 | 24/56 = 0.43 (0.31–0.56) | 0.08 (0.01–0.18) | 0.2 |
| finder_content | 50/56 = 0.89 (0.79–0.95) | 0.78 (0.59–0.93) | 0.9118 |

Both final answers agree on 54 of 56; accuracy there 53/54 = 0.98 (0.90–1.00).
Debate (round 2 minus round 1 accuracy): deepseek -0.0357 (no measurable change), 1 changed; glm 0.0179 (no measurable change), 3 changed
Between the reviewers: kappa round 1 0.85 (0.69–0.96), final 0.92 (0.80–1.00).
Judge on the items where the two disagree: 2/2 = 1.00 (0.34–1.00); picks: {'deepseek': 47, 'glm': 9}.

## S3: Who&When failure attribution (60 items)

| method | accuracy (95% Wilson) | kappa vs truth (95% bootstrap) |
|---|---|---|
| deepseek_r1 | 15/60 = 0.25 (0.16–0.37) | 0.22 (0.12–0.33) |
| deepseek_r2 | 16/60 = 0.27 (0.17–0.39) | 0.23 (0.13–0.34) |
| deepseek_final | 17/60 = 0.28 (0.18–0.41) | 0.25 (0.14–0.35) |
| glm_r1 | 35/60 = 0.58 (0.46–0.70) | 0.53 (0.39–0.65) |
| glm_r2 | 37/60 = 0.62 (0.49–0.73) | 0.56 (0.43–0.69) |
| glm_final | 37/60 = 0.62 (0.49–0.73) | 0.56 (0.43–0.69) |
| agreement | 17/60 = 0.28 (0.18–0.41) | 0.25 (0.14–0.35) |
| judge | 37/60 = 0.62 (0.49–0.73) | 0.56 (0.43–0.69) |

Step accuracy: deepseek_r1 12/60 = 0.20 (0.12–0.32); deepseek_r2 13/60 = 0.22 (0.13–0.34); deepseek_final 14/60 = 0.23 (0.14–0.35); glm_r1 22/60 = 0.37 (0.26–0.49); glm_r2 22/60 = 0.37 (0.26–0.49); glm_final 22/60 = 0.37 (0.26–0.49); judge 22/60 = 0.37 (0.26–0.49)

Both final answers agree on 29 of 60; accuracy there 17/29 = 0.59 (0.41–0.74).
Debate (round 2 minus round 1 accuracy): deepseek 0.0167 (no measurable change), 0 changed; glm 0.0333 (no measurable change), 4 changed
Between the reviewers: kappa round 1 0.26 (0.15–0.37), final 0.45 (0.32–0.57).
Judge on the items where the two disagree: 20/31 = 0.65 (0.47–0.79); picks: {'deepseek': 22, 'glm': 38}.

## S1: Swarm Traces release links (51 items)

the one reader's labels are not truth: this is agreement between labellers, not accuracy.

- deepseek_r1: kappa with the one reader 0.23 (0.09–0.36), raw agreement 0.4706
- deepseek_r2: kappa with the one reader 0.44 (0.26–0.61), raw agreement 0.7059
- deepseek_final: kappa with the one reader 0.48 (0.30–0.65), raw agreement 0.7451
- glm_r1: kappa with the one reader 0.53 (0.35–0.72), raw agreement 0.8039
- glm_r2: kappa with the one reader 0.50 (0.30–0.69), raw agreement 0.7843
- glm_final: kappa with the one reader 0.50 (0.30–0.69), raw agreement 0.7843
- agreement: kappa with the one reader 0.50 (0.33–0.66), raw agreement 0.7451
- judge: kappa with the one reader 0.50 (0.30–0.69), raw agreement 0.7843

