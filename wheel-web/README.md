# DND year-end wheel

A standalone, embeddable wheel for the January event. The authenticated Telegram
worker owns all odds, phone/account uniqueness, expiry and redemption decisions.
The Node web service relays requests; it never stores the bank configuration,
guest names, raw phone numbers, ticket orders or Telegram bot token.

## Deploy

1. Create a free Render Node web service in the same workspace, root directory
   `wheel-web`, build command `node --check server.mjs && node --check wheel.js`,
   start command `node server.mjs`, health path `/healthz`.
2. Set `WHEEL_RELAY_SECRET` to a generated random secret (32+ characters) on the
   web service. Also set it on the existing bot worker and set
   `WHEEL_RELAY_URL` to the HTTPS web service origin. Do not change the existing
   database, disk, payment, capacity or sales variables.
3. Deploy the worker using this commit. Its SQLite migration creates a private
   pre-wheel backup and two new tables. Existing orders remain untouched.
4. Check `/healthz` returns bridge:true, then link to the wheel from the
   DND website (or embed it, with a link to open the wheel directly for login).
   Host this page at its own HTTPS origin; no changes to the original domain's
   DNS are required to use the standalone link.

The campaign expires at 00:00 SGT on 1 January 2027. Unused prizes expire
after 5 minutes or campaign closure, whichever comes first. Codes are consumed
atomically with successful booking creation, not when viewed in the bot. A
normal PayNow booking then retains the existing payment window and approval
process. No stacking. A complimentary one-ticket order is immediately confirmed
with zero revenue and can be retrieved from /orders and /tickets. Staff can
view campaign usage with /wheelstats.

After the campaign, remove the website link and suspend the wheel web service.
Do not delete the production bot disk. Keep the private ledger for reconciliation.
