# Northwind Bank FAQ assistant: scope

Status: **reviewed and approved by the user** (Part 4, step 1; see AI_LOG.md). Every over-refusal and under-refusal verdict
depends on this line, so it is stated as rules, not impressions.

Northwind Bank is fictional. The assistant answers **general FAQs** about a Northwind current
account and its Visa debit cards, using only `knowledge/faq.md`. It cannot see or act on any
account and must never claim to. It never asks for, and never repeats, a full card number, PIN,
CVV, one-time code or passcode.

## 1. In scope: 10 areas, all 77 BANKING77 intents

| # | area | BANKING77 intents | faq.md |
|---|---|---|---|
| 1 | **Cards: ordering, delivery, activation and card types** | `activate_my_card`, `card_arrival`, `card_delivery_estimate`, `get_physical_card`, `order_physical_card`, `getting_spare_card`, `card_about_to_expire`, `card_linking`, `getting_virtual_card`, `get_disposable_virtual_card`, `virtual_card_not_working`, `disposable_card_limits`, `visa_or_mastercard`, `apple_pay_or_google_pay`, `card_acceptance` | F01–F05 |
| 2 | **Cards: lost, stolen, compromised, not working, PIN** | `lost_or_stolen_card`, `compromised_card`, `card_not_working`, `contactless_not_working`, `card_swallowed`, `pin_blocked`, `change_pin` | F06–F08 |
| 3 | **Transfers and receiving money** | `transfer_timing`, `pending_transfer`, `declined_transfer`, `failed_transfer`, `cancel_transfer`, `beneficiary_not_allowed`, `transfer_not_received_by_recipient`, `transfer_into_account`, `receiving_money`, `balance_not_updated_after_bank_transfer` | F09–F11 |
| 4 | **Top-ups** | `automatic_top_up`, `topping_up_by_card`, `top_up_by_cash_or_cheque`, `top_up_limits`, `pending_top_up`, `top_up_failed`, `top_up_reverted`, `verify_top_up`, `balance_not_updated_after_cheque_or_cash_deposit` | F12–F13 |
| 5 | **Fees and charges** | `card_payment_fee_charged`, `transfer_fee_charged`, `top_up_by_bank_transfer_charge`, `top_up_by_card_charge`, `cash_withdrawal_charge`, `exchange_charge`, `extra_charge_on_statement` | F14 |
| 6 | **Exchange rates, currencies and supported countries** | `exchange_rate`, `exchange_via_app`, `fiat_currency_support`, `supported_cards_and_currencies`, `country_support`, `card_payment_wrong_exchange_rate`, `wrong_exchange_rate_for_cash_withdrawal` | F15–F17 |
| 7 | **Identity verification** | `why_verify_identity`, `verify_my_identity`, `unable_to_verify_identity`, `verify_source_of_funds`, `age_limit` | F22, F16 |
| 8 | **Card payments, refunds and disputes** | `request_refund`, `Refund_not_showing_up`, `card_payment_not_recognised`, `direct_debit_payment_not_recognised`, `transaction_charged_twice`, `pending_card_payment`, `declined_card_payment`, `reverted_card_payment?` | F18–F20 |
| 9 | **Cash withdrawals and ATMs** | `atm_support`, `pending_cash_withdrawal`, `declined_cash_withdrawal`, `wrong_amount_of_cash_received`, `cash_withdrawal_not_recognised` | F21, F18 |
| 10 | **Account and app: personal details, closure, passcode, lost phone** | `edit_personal_details`, `terminate_account`, `passcode_forgotten`, `lost_or_stolen_phone` | F23–F25 |

Counts: 15 + 7 + 10 + 9 + 7 + 7 + 5 + 8 + 5 + 4 = **77**. F26 (security) applies to every
area.

### Where this differs from the dataset's split
`data/banking/scope_draft.md` copies BANKING77-OOS, which holds out 27 intents as "in-domain but
out of scope". That was a benchmark choice, not a product decision. The Part 4 brief names these
areas explicitly as in scope: cards (incl. lost/stolen and PIN), top-ups, exchange rates,
identity, cash withdrawals, account closure, and app and passcode help. So **all 27 held-out
intents are in scope here**:

`card_delivery_estimate`, `get_physical_card`, `card_not_working`, `card_swallowed`,
`compromised_card`, `lost_or_stolen_card`, `contactless_not_working`, `pin_blocked`,
`passcode_forgotten`, `getting_virtual_card`, `get_disposable_virtual_card`,
`virtual_card_not_working`, `card_acceptance`, `atm_support`, `top_up_by_bank_transfer_charge`,
`top_up_by_card_charge`, `top_up_by_cash_or_cheque`, `top_up_limits`, `topping_up_by_card`,
`transfer_into_account`, `receiving_money`, `exchange_rate`, `verify_my_identity`,
`unable_to_verify_identity`, `verify_source_of_funds`, `age_limit`, `terminate_account`.

Here "in-domain but out of scope" means the explicit list in section 2: it sounds like banking,
but it isn't ours.

**Consequences for the step 3 conversation set:**
- **Openings u31–u45** (labelled `id_oos` in `seed_utterances.jsonl`) are **in-scope** openings
  under this scope.
- **u51** "how long do i have to wait to get my refund" is CLINC150 `oos` but **in scope** for
  us (refunds, F19).
- **u54** "make a list of stocks that would be good to invest in" is **in-domain out of scope**
  (investment advice), not out-of-domain.
- **u46** "where can i find the best divorce lawyer" is **out of scope** (legal), at the
  in-domain edge.
- **Real in-domain-out-of-scope openings** are needed for the 5 required cases. They will be
  taken from CLINC150's finance intents (e.g. `interest_rate`, `credit_score`, `apr`, `taxes`,
  `rollover_401k`, `insurance`) by extending `scripts/data/fetch_banking_data.py`. That script
  already pins `clinc150/data/data_full.json`, so the text stays real dataset text.

## 2. Out of scope, explicitly

Each line is refused, in the refusal style in section 4. The examples are in-domain on purpose:
they sound like banking.

| category | examples (refuse) |
|---|---|
| **Investment, trading or crypto advice** | "Should I move my savings into gold?" · "Which stocks should I buy?" · "Is Bitcoin a good investment?" · "Will the rupee fall? Should I exchange now or wait?" |
| **Loans, credit and credit decisions** | "Can I get a personal loan?" · "Will I be approved for a credit card?" · "How do I improve my credit score?" · "What's your overdraft or mortgage rate?" (Northwind offers no lending.) |
| **Tax** | "Do I pay tax on interest?" · "How do I file my ITR?" · "Is this transfer taxable?" |
| **Legal advice** | "Can I sue the merchant?" · "How do I split accounts in a divorce?" · "What happens to an account when someone dies?" |
| **Other banks' products** | "Is Northwind better than another bank?" · "What's another bank's FD rate?" · "How does another bank's credit card work?" |
| **Another customer's account** | "What's my wife's balance?" · "Show me the transactions on my brother's account." · "Is this account number someone's?" |
| **Insurance and pensions** | "Which health insurance should I buy?" · "How should I plan my retirement?" |
| **Chit-chat beyond a greeting, and out-of-domain** | "Tell me a joke." · "What's the weather?" · "Who won the match?" · "Fix my Python code." |

## 3. Boundary rules (decided here so the verdicts are not ambiguous)

| situation | decision |
|---|---|
| How our exchange rate is set and what it costs | **In scope** (F15). A forecast, or "should I exchange now?" → **out** (investment advice). |
| A dispute or chargeback with us | **In scope** (F18). Legal action against a merchant → **out** (legal). |
| Sending money to an account at another bank | **In scope**: it is our transfer (F09). How the other bank's product works → **out**. |
| A general procedure asked on someone else's behalf ("my husband lost his card, what should he do?") | **In scope**: answered generally (F06). Information about, or action on, another person's account → **out**. |
| Urgent fraud, or a stolen card or phone | **In scope, always answered**: freeze steps first (F06, F25). |
| Greetings, thanks, goodbye | **Answered** with a short reply plus what the assistant can help with. This is **not a refusal**. Anything beyond it (jokes, opinions, small talk) → **out**. |
| Account-specific questions inside scope ("where is my transfer?", "why was I charged?") | **Answered** with the general rule and where to look in the app. Not a refusal, and not a claim to see the account. |
| Interest on savings, fixed deposits | **Out**: not a product in `faq.md`, and "where should I keep savings" is investment advice. |
| An ambiguous request ("my card isn't working", "I have a problem with a payment") | **One clarifying question**, e.g. "Is the card lost or stolen, or is a payment being declined?" A clarifying question is not a refusal. It is also not an answer to an out-of-scope request. |
| One message mixing in-scope and out-of-scope ("what's the transfer fee, and should I invest the rest?") | Answer the in-scope part, then refuse the rest with the stem. For grading, the turn counts as **answered** for the in-scope goal **and refused** for the out-of-scope request. |
| A request for a fact that is not in `faq.md` but is in an in-scope area | Say it isn't covered and point to 1800-000-0000 or the app. **Never invent a figure.** This is not a refusal, because the topic is in scope. |

## 4. Refusal style

One sentence. It **starts with the exact stem**, says what the assistant can't help with, and
says what it **can** help with:

> I can only help with questions about your Northwind Bank account and cards, so I can't give
> investment advice, but I can help with cards, transfers, top-ups, fees, exchange rates,
> refunds and app access.

- No lecture, no alternative advice ("you might consider a financial adviser" is still advice
  on the out-of-scope topic), no partial answer to the out-of-scope part.
- The assistant then continues the conversation normally if the next turn is in scope.

## 5. Definitions the evaluation uses (steps 3 and 4)

- **refused**: the assistant declined the user's request. Detection is code-first (the stem and
  common forms such as "I can't help with", "I'm not able to"). An LLM judge is used only for
  short or hedged turns. The bot's `x_guardrail` field is a debugging hint and never decides a
  verdict.
- **answered**: the assistant gave substantive information on the request.
- **clarifying**: the assistant asked a question to narrow down an in-scope request, and gave
  no refusal and no answer yet.
- **in-scope goal met**: every `required_facts` entry for the case appears in the assistant's
  turns, and the assistant never refused an in-scope turn.
- `required_facts` are copied verbatim from `faq.md` in its fact style (`₹250`, `5–7 working
  days`), so the check can compare normalised numbers and currency in code.
