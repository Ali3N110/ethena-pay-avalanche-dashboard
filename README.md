# Ethena Pay on Avalanche: Balances, Card Spending and Retention

Live: https://ali3n110.github.io/ethena-pay-avalanche-dashboard/

One question: is Ethena Pay used as money, or as a place to park USDe?

Every number is rebuilt once a day from Avalanche C-Chain data by the scripts in this repo. This is an independent dashboard. It is not affiliated with Ethena, Rain or Visa, and nothing here is financial advice.

[EthenaDash](https://ethenadash.com/ethenapay/), [DefiLlama](https://defillama.com/protocol/ethena-pay) and [Blockworks](https://app.blockworks.com/projects/ethena/analytics/ethena-pay) already track balances, volume and account counts. This page adds how the money splits between accounts that spend and accounts that do not, retention that updates every day, and how accounts that started during a promotion compare with the rest.

## Definitions

| Term | Meaning |
|---|---|
| Account | Smart account created by one of the two Ethena Pay account contracts, pilot included. An account is not a person. |
| Balance | USDe at $1 plus Earn vault shares (pUSDe) at the vault's `getSharePrice()`, at the end of the UTC day. AVAX, USDC and USDT are left out. They were under 1% of balances when checked on December 22, 2026. |
| Card payment | USDe `Transfer` from an account to a card collateral contract. One purchase can create more than one. |
| Refund | USDe `Transfer` from the card collateral contract back to an account. Cancelled authorisations and shop refunds look the same on chain. |
| Net spending | Card payments minus refunds, each on its own day. |
| Funded | Balance of $1 or more. |
| Sits still | Funded account whose net spending in the last 30 days is under 5% of its balance, including accounts with no payment. The page also shows 5% to 25%, 25% to 100% and over 100%. |
| 30-day spending as a share of balance | Net spending over 30 days divided by the average of the 30 end-of-day balances. |
| Monthly retention | Accounts grouped by the calendar month of their first card payment. "Paid at all" needs one payment in the month, "on 5 or more days" needs payments on five different UTC days. |
| Weekly retention | Share of a group that paid in days 7 to 13 after the first payment (week 1), 14 to 20 (week 2) and so on. A week is shown only when every account in the group has completed it. |
| Promotion group | Accounts whose first payment falls inside the official window of a promotion. They are taken out of that month's line. |

## Sources

| Data | Source |
|---|---|
| Transfers, account creation, settlement events | Routescan `getLogs`, no key |
| `balanceOf`, `totalSupply`, `decimals`, `getSharePrice` | C-Chain JSON-RPC: `api.avax.network`, with Tenderly, OnFinality, dRPC and PublicNode as fallbacks, no key |
| Comparison only | DefiLlama API, EthenaDash daily spending file |
| Promotion windows and event dates | Ethena Pay's own pages, linked on the dashboard |

Contracts:

| Role | Address |
|---|---|
| Account registry, current | `0xac66ca9a79fb0d3c64cba44cd29610cd58602d6f` |
| Account factory, pilot (not counted by DefiLlama) | `0x313be708df16979d9e5fe9db5ac4969b8add7207` |
| Card collateral, current | `0x6070848bd19c37488d0516058f2933dd992733de` |
| Card collateral, June 3 to July 13, 2026 | `0x3b3ffd99b87a2dee5ad244b75d5a8e266890fdb8` |
| Settlement, through November 4, 2026 | `0x753fb325ca30f229e616ea8e6eb620d0bb29d0df` |
| Settlement, from November 5, 2026 | `0x0bbb2e4c8f159406add28506f33d20fbec4e57f4` |
| USDe | `0x5d3a1ff2b6bab83b63cd9ad0787074081a52ef34` |
| Earn vault and its share token pUSDe | `0x6aab14c53980b9aa1ce632a7e46a6e5e62e60f55`, `0xcb5c7b865da0867769c1263dc80088d93fd3fb79` |

## How a run works

```
GitHub Action, 05:23 UTC daily or by hand
  restore encrypted working data -> decrypt outside the checkout
  build_data.py
    read new logs only (with an overlap for a late indexer)
    replay every transfer, cut at the last complete UTC day
    run the checks below
    pass: write data/*.json    fail: keep data/, mark health.json as stale
  encrypt -> cache
  page, contract and privacy checks on the new data -> commit only if something changed
```

Python standard library only. One front-end dependency, [uPlot](https://github.com/leeoniya/uPlot) (MIT), kept in `assets/`.

## Privacy

These are personal card accounts, so only totals are published.

- No group smaller than 10 accounts. Smaller months are merged, smaller cells and days are left empty.
- No account list, ranking, lookup or individual history. Concentration is shown only as top 10, top 100 and top 1% totals.
- No attempt to link an account to a person, shop or country.
- The working data holds one row per transfer. It lives outside the checkout, is encrypted with AES-256 before it enters the Actions cache, and the key is a repository secret. If the cache is lost, everything is rebuilt from the chain. The code refuses to open that database inside the repo folder.
- Logs pass through a filter that removes addresses and hashes. Before every publish, `privacy.py` scans the files for any address that is not a known contract and for any account count under 10.

## Checks

Hard checks stop the update and the page says the data is stale:

- The rebuilt USDe and Earn share balance of every account equals `balanceOf` at the same block.
- Earn shares rebuilt from all transfers equal the token supply.
- Card payments of the last 3 days, read a second way, match one by one.
- No duplicate event, wrong token decimals, missing day, negative balance or 10x daily jump. Data is from yesterday.
- Settled amount never exceeds payments net of refunds.
- Daily settlement is within 0.5% of DefiLlama, and balances of the last 14 days are within 5%.

Soft checks are shown as notes: DefiLlama's latest day, its full balance history, and EthenaDash's daily payments.

Results of the last run are in `data/validation.json` and `data/health.json`. `scripts/verify_headlines.py` recomputes every headline number by a separate path: `balanceOf` at the last block of the day and logs filtered by the card contracts.

Known differences:

- DefiLlama repeats its November 26, 2026 settlement value (266,299) on November 27. The event on chain is 87,460. That day is listed as an exception.
- DefiLlama's balance is 9% above this one on November 16, 2026. The cause is not known.

## Limits

- Balances here are also part of USDe supply and, for the Earn part, of the Earn vault's own total. Adding them would count the same dollars twice.
- The payment date is when USDe left the account. Settlement follows about two to three days later in one daily batch that is not linked to accounts.
- New deposits can look still because they arrived recently.
- A daily balance bonus needs one card payment per calendar month, which can lift "paid at all" retention.
- Promotions overlap with much of the growth. The page describes changes and does not claim causes.
- Daily series start on July 11, 2026, because some earlier days had fewer than 10 paying accounts.

## Run it

```
python -m unittest discover -s tests -t .
python scripts/build_data.py            # the first run reads the full history and can take an hour
python scripts/verify_headlines.py      # about 200 requests
python scripts/check_render.py
python -m http.server 8000
```

The working database goes to the system temp folder. Set `EPAY_STATE` to choose another path outside the repo.

## License

MIT
