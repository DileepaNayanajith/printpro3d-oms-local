# Customer emails and browser controls

## Email setup (disabled until configured)
Emails go out through [Resend](https://resend.com) over HTTPS. Railway blocks SMTP below its Pro plan, so SMTP is only a fallback for other hosting.

1. Create a Resend account, add the domain `printpro3d.lk`, and add the DNS records Resend shows at the domain's DNS provider. Wait until Resend shows the domain as verified.
2. Create a Resend API key with sending access.
3. Add private Railway variables to the OMS service:
   - OMS_RESEND_API_KEY (never in Git)
   - OMS_EMAIL_FROM (address only, on the verified domain, e.g. orders@printpro3d.lk)
   - OMS_EMAIL_REPLY_TO (optional; an inbox you read)

   - OMS_OWNER_ALERT_EMAIL (optional; gets an alert for every new website order, defaults to OMS_EMAIL_REPLY_TO)

Owner alerts also work before the domain is verified: with only OMS_RESEND_API_KEY and OMS_OWNER_ALERT_EMAIL set, they come from Resend's test sender, which delivers only to the address that owns the Resend account. Customer emails wait for OMS_EMAIL_FROM.

SMTP fallback, used only without a Resend key: OMS_SMTP_HOST, OMS_SMTP_PORT (587, STARTTLS), OMS_SMTP_USER, OMS_SMTP_PASSWORD, plus OMS_EMAIL_FROM.

Any order with an email address gets updates: website checkout, the optional Email field on New order and on the lead page, or an `Email: address` line in the notes. No email means no updates. Statuses: received (website orders), confirmed, booked, packed, dispatched, delivered, collected. Delivered comes from the FDE report refresh and is only sent to customers who already received an earlier update, so old orders are never mailed.

Each order/status is queued once. Messages older than 24 hours are not sent. Resend failures that may be temporary are retried with an idempotency key, so a retry cannot send twice; refused messages and uncertain SMTP sends are held for review. Acceptance is not proof of inbox delivery. See `/email-updates` as owner.

## Mac buttons
The browser controller is a small paired agent. It accepts only FDE or WhatsApp worker launch requests, never arbitrary shell commands. Owner-only buttons are on `/station`, require CSRF and an online controller. Requests expire after five minutes and are consumed once. Existing OS worker locks prevent duplicate browser workers.

From the paired Mac station folder run `.venv/bin/python install_mac_controller.py` once. It installs `~/Library/LaunchAgents/lk.printpro3d.station-controller.plist`, starts at login, and writes logs only under the existing station folder. It does not open browsers until requested. Manual alternative: `start_mac_controller.command`.

To uninstall: `launchctl bootout gui/$(id -u)/lk.printpro3d.station-controller`, then remove that plist. This does not remove orders, logins or the station pairing.

The Mac must be on, logged in and connected to the internet. Browser login expiry/QR sign-in still requires the person at the computer. This does not promise automatic credential login. The Windows source package includes `windows/Start Controller.cmd`; run after pairing (a separate Windows startup shortcut can be configured on that PC).

Mac's existing `confirmation_only` and `confirmation_after` preferences are preserved. The launcher does not remove old-message exclusions or enable bulk historic dispatch sending.
