# Blokbay Crypto Tickets – Decentralized USDT & USDC Payments for Odoo

> **Decentralized crypto payment gateway** by [Blokbay](https://blokbay.com/crypto-payment-gateway): non-custodial, each payment is settled on the blockchain and goes straight to your own wallet, never to a Blokbay wallet. The 1% fee is withheld in the same transaction.

Shares per product or event (up to 7 wallets, organizer receives the rest), paid to each wallet in the same transaction when the split is active on your Blokbay account; otherwise the payment goes in full to your wallet and the order lists the parts to pay by hand. Summary per event.

**All Blokbay crypto payment plugins and guides: https://blokbay.com/crypto-payment-gateway#plugins**

Branches: `17.0` and `18.0` (Odoo 17 and 18, Community and Enterprise). Requires the Blokbay payment provider module: https://github.com/blokbay/odoo-crypto-payments

Install: copy the module folder into your addons path, update the apps list, install it. Download the zip from Releases. Non-custodial: payments go straight to your wallet, Blokbay never holds the money. 1% per payment, no monthly fee, no documents. License LGPL-3.

## Test mode

In the Blokbay dashboard ([Payments on your site](https://blokbay.com/dashboard/gateway)) turn on Test mode. It is off by default and turns off on its own after 24 hours. While it is on, the payments your site creates are test payments: the payment page says TEST, shows no address or QR code and has a "Simulate payment" button, which sends your site the usual payment.paid webhook with "test": true. No money moves and no fee is charged.

Warning: while test mode is on, real orders on your site can also be marked as paid without any payment. Turn it off before you go back to real sales.

Test mode does not cover orders split between several wallets: those are always real payments. To try the split itself, make a small real order.

A real payment of 1 USD with USDC on Polygon or Base also stays available, for a few cents of network fee.
