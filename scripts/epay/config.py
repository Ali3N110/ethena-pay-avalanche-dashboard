"""Addresses, topics, windows and tolerances. Everything here is public contract data, never a user account."""

START_BLOCK = 85_000_000            # 2026-05-15, before the first Ethena Pay account was created
SERIES_START = "2026-07-11"         # earlier days had fewer than 10 paying accounts, so they are only shown merged
MIN_GROUP = 10                      # no published group is smaller than this many accounts

USDE = "0x5d3a1ff2b6bab83b63cd9ad0787074081a52ef34"
PUSDE = "0xcb5c7b865da0867769c1263dc80088d93fd3fb79"   # receipt token of the Earn vault
VAULT = "0x6aab14c53980b9aa1ce632a7e46a6e5e62e60f55"
USDC = "0xb97ef9ef8734c71904d8002f8b6bc66dd9c48a6e"
MULTICALL3 = "0xca11bde05977b3631167028862be2a173976ca11"

REGISTRIES = {"registry": "0xac66ca9a79fb0d3c64cba44cd29610cd58602d6f",   # current
              "pilot": "0x313be708df16979d9e5fe9db5ac4969b8add7207"}      # pilot, not counted by DefiLlama
ACCOUNT_CREATED = ("0x26894cd0aa4e77862bb98a9a46a9ff691846b052f0695e107d3cab1788865184",
                   "0x4c35b713f0d2330199e6e15fa5381c737a9c83f5bc0c9eeb4804a2d71d585d3c")
COLLATERAL = ("0x6070848bd19c37488d0516058f2933dd992733de",               # card collateral, current
              "0x3b3ffd99b87a2dee5ad244b75d5a8e266890fdb8")               # card collateral, Jun 3 to Jul 13
SETTLEMENT = {"settle_old": ("0x753fb325ca30f229e616ea8e6eb620d0bb29d0df",
                             "0x246873b6476f9c2a33e0de31e3a9a0d3d6e9268b413d04928209351193ed31fb"),
              "settle_new": ("0x0bbb2e4c8f159406add28506f33d20fbec4e57f4",
                             "0x8ffbf5b0226477a4783d04864504c4387123a733c097c607511ad62050434a66")}
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
PUBLIC_CONTRACTS = {USDE, PUSDE, VAULT, USDC, MULTICALL3, *REGISTRIES.values(), *COLLATERAL,
                    *(a for a, _ in SETTLEMENT.values())}

DECIMALS = {USDE: 18, PUSDE: 18, USDC: 6}

# Promotions with official start and end times (UTC). First payments inside a window form their own retention group.
PROMOS = [
    {"id": "bf", "name": "Black Friday offer", "start": "2026-11-26T16:00:00Z", "end": "2026-11-30T16:00:00Z",
     "source": "https://pay.ethena.fi/promotions"},
    {"id": "xmas", "name": "Christmas offer", "start": "2026-12-21T16:00:00Z", "end": "2026-12-31T16:00:00Z",
     "source": "https://pay.ethena.fi/promotions"},
]
EVENTS = [
    {"date": "2026-09-01", "name": "Public beta", "source": "https://pay.ethena.fi/blog"},
    {"date": "2026-10-28", "name": "Earn+ vault opens", "source": "https://pay.ethena.fi/blog"},
    {"date": "2026-11-20", "name": "Referrals", "source": "https://pay.ethena.fi/blog/account-tiers"},
    {"date": "2026-11-26", "end": "2026-11-30", "name": "Black Friday offer", "source": "https://pay.ethena.fi/promotions"},
    {"date": "2026-12-07", "name": "US opening, 31 states", "source": "https://pay.ethena.fi/jurisdictions"},
    {"date": "2026-12-21", "end": "2026-12-31", "name": "Christmas offer", "source": "https://pay.ethena.fi/promotions"},
]

# Share of an account's own balance that it spent (net) in the last 30 days.
BUCKETS = [("none", "No card payment"), ("lt5", "Under 5%"), ("b5_25", "5% to 25%"), ("b25_100", "25% to 100%"), ("gt100", "Over 100%")]
PARKED_BELOW = 0.05

TOL_SETTLEMENT_PCT = 0.5
TOL_BALANCE_PCT = 5.0
# Days where DefiLlama itself is wrong, checked by hand against the settlement event. Listed in validation.json.
LLAMA_SETTLEMENT_EXCEPTIONS = {
    "2026-11-27": "DefiLlama repeats the Nov 26 value (266,299). The settlement event on chain is 87,460."}