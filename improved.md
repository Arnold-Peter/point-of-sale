# Production gaps closed

These are the changes made so a single shop can run this register with fewer ways to lose money or lock a cashier out. Database backups and a real `SECRET_KEY` on the host are still operator setup; this file does not do those for you.

## Void a sale

A completed sale can be reversed from its receipt page.

- A manager or admin can void any sale in their branch or business.
- A cashier can void their own sale from the same day.
- The sale needs a short reason. Stock goes back. A credit sale reduces that customer's debt, and the balance is never taken below zero (a payment already recorded against the debt stays recorded).
- The receipt stays in Sales History with status **Voided**, and it is printed as VOIDED. Revenue, profit, staff totals, stock "top sellers", and charts skip voided sales.
- This is a full void of the receipt. It does not refund one line and leave the rest.

The first start after this deploy adds `sales.voided_at`, `sales.voided_by`, and `sales.void_reason`.

## Money and cost

Totals are calculated with `Decimal` rounded to the nearest cent (half up), then stored in the existing `DECIMAL(15,2)` columns. The browser still receives ordinary JSON numbers for display.

Each sale line now stores `unit_cost`, the buying price at checkout. Profit and loss, the PDF, and the branch overview use that stored cost. Changing a product's buying price later does not rewrite those sales.

The first start copies the current buying price onto older lines that have none, so history is frozen from this deploy onward. That copy is today's price, not a reconstruction of what the item cost on the day it was sold.

## Idle timeout

A signed-in person stays signed in for **30 minutes** without mouse or keyboard activity, on the page and on the server. The "active now" badge still means someone was seen in the last 5 minutes.

## Audit log

These actions are written to `audit_log`, along with the account changes that were already logged:

- `sale` and `sale_void`
- `stock_adjust` and `stock_transfer`
- `expense_add` and `expense_delete`
- `salary_set` and `salary_pay`

If the log write fails, the sale, void, or other change is still kept. A warning is printed.

## Login limits

Failed sign-ins and the other rate limits are stored in `rate_hits`, so a process restart does not clear them. If that table cannot be reached, the limit falls back to memory for that process and a warning is printed once.

## Deploy

- `waitress==3.0.2` is pinned in `requirements.txt`. The app listens on `PORT` (5001 when `PORT` is unset), which is what Render expects.
- `Procfile` runs `python app.py`.
- `render.yaml` builds from `requirements.txt`, generates `SECRET_KEY`, and expects `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE` to be filled in on the host.

## Tests

`tests/test_gaps.py` covers cent rounding, checkout (including stored cost, a short cash payment, two branches, the credit limit, a stock race, and a duplicate receipt number), the void rules and stock/debt reversal, the void form, the 30-minute idle constant, and rate-limit storage. They do not need MySQL.

Run them with:

```bash
python -m unittest tests.test_gaps
```
