# DND Nights live bot

## Guest order navigation and expired cancellations

`/orders` shows a separate order card for each booking (eight per page), with the full order serial in bold, quantity, bold total, expected payer and current status. Order details are message text so long button labels cannot hide them. Pending orders keep their payment actions; each expired order has its own **I already paid — request review** and **Void [full order serial]** buttons directly below its details. Voiding requires a second confirmation stating that the guest has not paid. Older order-selection buttons still open the matching card.

Guests can void only their own expired orders. The ledger checks ownership and current status inside one write transaction, retains the order/ticket/audit history as `cancelled`, and blocks old payment/review buttons from reopening it. Paid, pending and review orders cannot be guest-voided. The existing staff `/void` command remains separate. No refund is performed. Repeated confirmations are idempotent.

The promoter seed already includes `DHRUVFREE` and `DHRUV10`; startup does not duplicate them. Existing campaign cutoff and discount-phase rules still apply.

Regression checks: `python -m unittest -v test_order_controls.py test_campaign.py`, plus the scripts in `tests/`.

Public Telegram bookings with PayNow and **manual verification in the receiving bank account**. No TEST_USER_IDS setting. This version is separate from the earlier prototype; start `app.py`, not the parent `bot.py`.

Confirmed configuration: event 28 November 2026, early bird S$25 until 100 tickets have been approved across all sources, then General S$30; event-day walk-in S$35, maximum 230 tickets. One to ten tickets per order. The approval limit replaces the old calendar-based early-bird cutoff. See [PROMOTIONS.md](PROMOTIONS.md) for campaign rules and codes. Price values are defined in the ledger's `sales_offer()`; changing price env vars alone does not change them.

## What is ready

- Guest Q&A with menu pages for date/location, prices and terms. PayNow QRs are sent as Telegram photos with the exact total prefilled; the guest's name should match the bank sender. If someone else pays, ask for the order serial in remarks where supported and record the actual sender with `/payer ORDER FULL_BANK_SENDER_NAME`; a missing remark does not prevent manual review.
- Guests selecting Promoter enter a confirmed code, case insensitive, or use Back to choose another source. `NAMEFREE` requests one free drink for each eligible ticket among the first 100 approvals; it does not discount admission. At 100 approved tickets it closes, General S$30 activates for new bookings, and `NAME10` gives 10% off (S$27 General; S$31.50 walk-in). The later discount is not advertised in public menus. Existing orders keep their quoted total; group bookings crossing 100 only receive drinks for their eligible tickets. Old NAME20 codes remain historical and cannot start new bookings. `/promoters` reports phase, approval/drink counts and promoter attribution. `/addpromoter NAME Name` creates both code variants. There is no live Google Sheets sync.
- One active unpaid booking per Telegram user, 30-minute unpaid holds, atomic capacity enforcement. Submitted payments hold capacity for review. Expired payments can be reported and are explicitly reviewed against remaining capacity.
- Staff approve only after checking the actual incoming UOB credit against the declared bank sender, amount and bank date. The receiving list showed no transaction ID, so the bot stores a clearly labelled internal match key instead of pretending one exists. The same sender, amount and bank date cannot approve two orders automatically; staff must separately resolve a genuine second identical credit. Screenshots and claims alone are insufficient.
- One secret QR per guest; ticket labels are unique. Public order IDs include `DND26-` followed by DDMM + daily sequence + first label. Labels are not the QR secret.
- QR contains a Telegram link: staff camera scan -> open bot -> Start -> validation -> explicit Admit. Ordinary guests cannot validate/admit. Repeated or concurrent admission blocked.
- `/tickets` resends existing tickets. Undelivered tickets retry every minute after approval. A crash between a successful Telegram send and recording delivery can resend the same ticket, never create an additional entitlement.
- Separate `/var/data/dnd-live.sqlite3`; old test databases and personal UOB receipts are not migrated or used as live sales.
- Audit trail for staff actions. Daily local backups, last seven retained, plus staff `/backup` download for an off-server copy.

## Deploy on Render

Hosting is a paid background worker with a 1 GB persistent disk, one instance. Review the current price in Render before creating it. No hosting account or paid service is created merely by adding these files to GitHub.

1. Create a Render account using the `ayodhruv` GitHub account.
2. New -> Blueprint -> connect `ayodhruv/dnd-nights`, branch `main`, Blueprint Path `render.yaml`.
3. Review the worker/disk charges. The blueprint uses `rootDir: telegram-bot/live`, build `pip install -r requirements.txt`, start `python app.py`, Singapore region, disk `/var/data`.
4. Set the secret `TELEGRAM_BOT_TOKEN` in Render, privately. Configure `ADMIN_USER_IDS` with your authorised staff IDs in Render; do not publish numeric IDs in setup notes.
5. Add private `PAYNOW_QR_PAYLOAD` in Render. On your desktop, in the folder containing your paynow.png, run:

   In the desktop's existing telegram-bot folder, install the extraction helper (desktop only):

   ```powershell
   .\.venv\Scripts\python.exe -m pip install zxing-cpp
   Set-Clipboard (.\.venv\Scripts\python.exe -c "import zxingcpp; from PIL import Image; r=zxingcpp.read_barcode(Image.open('paynow.png')); assert r is not None, 'QR not readable'; print(r.text)")
   ```

   Paste the clipboard into Render's PAYNOW_QR_PAYLOAD variable. DELETE any old PAYNOW_QR_BASE64 variable before building: a full image as a variable can exceed Linux exec limits and cause `argument list too long` before Python even starts. The payload is the much smaller original QR text. The server checks its CRC, changes the amount and PayNow amount setting, then recalculates its checksum. Using the organiser's original editable UOB QR, all ten early bird amounts were compared byte-for-byte against UOB-generated QRs. No receiving proxy or recipient is changed. The image/payload are not in the public repo. A private payload is required even for local use.

   Keep `PAYNOW_RECIPIENT_NAME` set privately to the exact name verified when scanning your QR. It is never printed in the guest bot chat, but a personal PayNow payment reveals the bank-registered recipient name inside the guest's banking app. Terms are available through `/terms`: guest cancellation is non-refundable; organiser cancellation is refunded; for rescheduling guests may keep the ticket or request a refund. Refunds are handled manually through the bank.
6. Keep `SALES_OPEN=false` for the first deployment. Stop every local bot using this token before starting the worker. An existing webhook blocks startup; do not delete it without first stopping its backend.
7. In Render logs, look for `Connected @...; live ledger; sales CLOSED; capacity 230.` This is the deployment success check. No public website URL is needed for a polling bot; guests use your existing Telegram bot link.
8. In Telegram send `/start`. It is public, but /buy says bookings are closed. Send `/whoami` to check your admin ID. Staff /review should work. Do not copy the laptop test DB to the live disk.
9. Set `SALES_OPEN=true` in Render and redeploy when the receiving name, terms and service/storage configuration are confirmed. Anyone can now /buy. The first live payment must be checked against UOB before approval.
10. Verify a ticket arrives, scan with staff Telegram account and check one-time admission; keep that check-in test separate from a paying guest's entry entitlement. Do not test-admit an actual guest's ticket prematurely.
11. Run `/backup`, store it privately outside Render, and repeat after sales sessions/before event check-in. On-disk copies do not protect against losing the whole disk/account.

Automatic deploys are off: later GitHub pushes need a deliberate Render deploy. Never run a second worker/replica or local copy against a separate live ledger. GitHub does not synchronise SQLite databases.

## Staff commands

- `/review`: up to 50 claimed payments with booker, declared bank sender, contact and expected amount.
- `/approve ORDER YYYY-MM-DD AMOUNT FULL_BANK_SENDER_NAME`: attests staff matched a real incoming UOB credit. Date and sender must be copied from the bank view; the amount must match the order. The bot compares the name against the guest's declared payer, records an internal reconciliation key, and issues real tickets. The key is **not** a bank-issued transaction reference. Exact same date/name/amount cannot be used for two orders without separate reconciliation.
- Guests use `/payer ORDER FULL_BANK_SENDER_NAME` if the sender differs from their booking name. Only that guest may change their pending or review order, and not after approval.
- `/reject ORDER reason`: resolve unpaid/incorrect claims and release their hold. If money actually arrived, arrange a refund or resolve with the guest; this command does not move money.
- `/void ORDER reason`: invalidate an unadmitted paid booking. Does not refund money. Bookings with admitted guests cannot be voided to release capacity.
- `/resend ORDER`: send the same paid QRs again.
- `/check TOKEN`, or scan the ticket's Telegram link: verify paid/active/unused, then explicit Admit.
- On that same Telegram check, a full admin can tap **Redeem free drink** when serving an awarded drink. Redemption and admission are separate one-time actions. The web door scanner still performs admission only.
- `/promoters`: campaign phase, approved ticket count, awarded drinks and promoter statistics. `/promodiscounts on|off` controls the later 10% phase without bypassing the 100-approval threshold.
- `/reply TELEGRAM_USER_ID message`: respond to a guest who booked or used /help.
- `/backup`: private database copy containing contact details and ticket secrets; never commit it.

Guests use `/help` for a link to message an admin on Telegram. Check /review regularly even if a payment notification fails.

## Payment limitations

The UOB email reader in the parent folder is **not connected to live approvals** and is not run by this worker. Gmail credentials are not needed here. The email lacks payer identity and order reference; amount/date matching without the receiving bank's sender name is unreliable. Staff verify in UOB. A guest may give a different payer name, and an order remark can help identify it, but neither substitutes for a real incoming credit. If the same sender sends the same amount on the same bank date twice, the automatic duplicate guard intentionally blocks the second booking until staff can establish that a second credit really exists. Never invent a bank ID or approve from a guest screenshot.

No card or Apple Pay, automatic refund, chargeback workflow, name transfer, offline check-in or automated bank reconciliation is provided. Check-in needs internet and Telegram. The SQLite ledger is suitable for one persistent worker; horizontally scaling it needs a shared database. Holds and submitted-payment abuse can temporarily consume capacity: monitor /review and resolve false claims. No public bank data or secrets are included in the repository.

## Local use

Create a new `.venv` in this folder and install requirements. Copy `.env.example` to `.env`, set credentials locally, and leave SALES_OPEN=false until ready. Run `python app.py`. Never point a local instance at a second live database while server sales are open. Keep `.env`, `data/` and all database backups out of GitHub.

## Fast door scanner

Staff send `/scanner` in their private bot chat. Open the returned private link in Safari/Chrome, enable the camera once, then scan guest entry QRs continuously. A paid unused ticket is admitted immediately. Green means the admission transaction committed in the live Render SQLite database. Red blocks used/invalid tickets. Amber means do not admit until a live result is confirmed. Admins can use Telegram `/check` as the fallback, with the same ticket state.

The page also provides a fresh guest table: ticket number, booker name, order serial, payment status, entry status, used time and staff Telegram ID. Multi-ticket bookings currently share the booker's name; individual guest names were not collected. No ticket secrets, bank references or contacts are returned by this view.

`SCANNER_URL` optionally overrides the event Site origin (HTTPS only); the default is the existing DND Nights Site. Render polls its secure door queue. `DOOR_BRIDGE_KEY` is a secret on the Site equal to SHA-256 of `dnd-door-bridge-v1:` followed by this bot's token. The token itself is never sent to the Site. Keep the Site and bot bridge configuration in sync after a token rotation. Do not add the key to this repository.

SQLite remains the ticket authority. The Site temporarily holds authenticated requests/results, not a second ticket ledger. Scanner sessions expire in 8 hours. `/scanner revoke` invalidates scanner sessions for that person. Admins can use `/grantdoor TELEGRAM_ID`, `/revokedoor TELEGRAM_ID`, and `/doorstaff` to manage scanner-only users in the same Render database. Staff first send `/whoami` in a private bot chat and give their numeric ID to an organiser. A granted user sends `/scanner` in their own private chat; they cannot approve payments, read `/backup`, or use other admin commands. Do not put door-only staff IDs in `ADMIN_USER_IDS`, which grants full admin powers. Use individual authorised staff IDs for attribution. Links grant scanner access: keep them private, sign out shared devices, and revoke them if lost.

The bot stores each scanner result transactionally with entry so a response lost during a connection interruption can be recovered with the same request ID. Concurrent scans can admit a ticket only once. Expired queued scans cannot cause delayed admissions. No offline admissions, automatic refunds, payment approvals, or drink redemptions are added by the scanner.

Tests: `python tests/test_storage.py`, `python tests/test_payment_match.py`, `python tests/test_door.py`, `python tests/test_promoter_discount.py`, and `python -m unittest -v test_campaign.py` (temporary fictional ledgers and fake Telegram transports only).


