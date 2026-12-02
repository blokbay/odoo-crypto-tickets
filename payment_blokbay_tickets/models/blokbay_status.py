# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
"""Status of the Blokbay account at the top of the settings of this module.

A shop has ONE Blokbay account, one secret key and one webhook: this module depends on the Blokbay payment provider (payment_blokbay)
and uses its keys. The connection ("Connect with Blokbay", wallet-only start) is therefore made once, in the payment provider; a second
connection started here would replace the secret key and switch the provider off. This module shows the status of the account (keys,
wallet, payment notifications, last payment) in the language of the user and a button that opens the provider.

Same file in the three Blokbay extra modules (the texts are translated with the translation files of each module).
"""
import json
import re
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlparse

from odoo import _

COINS = ('USDT', 'USDC', 'ETH', 'BTC', 'SOL')


class BlokbayStatus:
    """ Status panel of the Blokbay account for the user of an environment. """

    def __init__(self, env):
        self.env = env

    def provider(self):
        """ The Blokbay payment provider of the company, never the one of another company; administrator rights for the status call. """
        Provider = self.env['payment.provider'].sudo()
        return Provider.search([('code', '=', 'blokbay'), ('company_id', '=', self.env.company.id)], limit=1)

    def open_provider(self):
        """ Action that opens the Blokbay payment provider (where the account is connected, once for all the Blokbay modules). """
        record = self.provider()
        action = {'type': 'ir.actions.act_window', 'res_model': 'payment.provider', 'view_mode': 'form', 'target': 'current', 'name': _("Blokbay")}
        if record:
            action['res_id'] = record.id
        else:
            action['view_mode'] = 'list,form'
        return action

    def only_my_coins(self, text):
        """ Replaces the default list of coins of a text with the coins the Blokbay account can receive (saved by the provider). """
        record = self.provider()
        try:
            coins = json.loads(record.blokbay_coins or '[]') if record else []
        except ValueError:
            coins = []
        return record._blokbay_only_my_coins(text, coins) if record else text

    def _row(self, base, key, ok, text, label='', url=''):
        link = ''
        if label and url:
            external = url.startswith(base)
            link = ' <a href="%s"%s>%s</a>' % (escape(url), ' target="_blank" rel="noopener noreferrer"' if external else '', escape(label))
        color = '#00a32a' if ok else '#d63638'
        return ('<li id="blokbay-status-%s" data-ok="%d" style="display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-top:1px solid #f0f0f1;'
                'list-style:none"><span style="flex:none;width:12px;height:12px;border-radius:50%%;margin-top:4px;background:%s"></span><span>%s%s</span></li>'
                % (key, 1 if ok else 0, color, escape(text), link))

    def _panel(self, base, rows, button):
        out = ('<div id="blokbay-status" style="border:1px solid #c3c4c7;padding:14px 20px;margin:0 0 14px"><h3 style="margin:0 0 8px">%s</h3>'
               '<ul style="margin:0;padding:0">%s</ul>' % (escape(_("Status")), ''.join(rows)))
        if button:
            out += ('<p style="margin:12px 0 0"><a class="btn btn-secondary" id="blokbay-test-payment" href="%s/dashboard/gateway#first-pay" target="_blank" '
                    'rel="noopener noreferrer">%s</a></p>' % (escape(base), escape(_("Make a 1 USD test payment"))))
        return out + '</div>'

    def _status_rows(self, record, acc):
        base = record._blokbay_base()
        code = acc.get('_code') or 0
        if code != 200 or not acc.get('public_key'):
            if code == 401:
                return [self._row(base, 'keys', False, _("Blokbay does not accept the saved secret key (it was replaced or mistyped): payments cannot be created."))], False
            return [self._row(base, 'keys', False, _("Blokbay could not be reached right now, so the status cannot be shown. Reload this page in a minute."))], False
        rows = [self._row(base, 'keys', True, _("Connected: the API keys are valid."))]
        coins = [c for c in (acc.get('coins') or []) if c in COINS]
        if acc.get('can_receive') and coins:
            rows.append(self._row(base, 'wallet', True, _("Wallet set: your customers can pay with %s.", ', '.join(coins))))
        else:
            rows.append(self._row(base, 'wallet', False, _("No wallet address yet: customers cannot pay until you add the address where you want to be paid."), _("Add your wallet"), base + '/dashboard/settings'))
        webhook = acc.get('webhook') if isinstance(acc.get('webhook'), dict) else {}
        here = urlparse(record._blokbay_site()).netloc.lower()
        wh_host = webhook.get('host') if isinstance(webhook.get('host'), str) else ''
        seen = record.blokbay_webhook_seen
        if not webhook.get('set'):
            rows.append(self._row(base, 'webhook', False, _("Payment notifications are not set up: Blokbay does not know the address of this site, so payments are confirmed only when the customer comes back.")))
        elif wh_host and wh_host.lower() != here:
            rows.append(self._row(base, 'webhook', False, _("Payment notifications go to another site (%s), not to this site.", wh_host)))
        elif seen:
            rows.append(self._row(base, 'webhook', True, _("Payment notifications work: last event received on %s.", seen.strftime('%Y-%m-%d %H:%M') + ' UTC')))
        else:
            rows.append(self._row(base, 'webhook', False, _("No payment notification has reached this site yet. Send a test event from your Blokbay dashboard and reload this page."), _("Send a test event"), base + '/dashboard/gateway#webhook'))
        last = acc.get('last_paid_payment') if isinstance(acc.get('last_paid_payment'), dict) else {}
        amount, currency, paid_at = str(last.get('amount') or ''), str(last.get('currency') or ''), last.get('paid_at')
        when = None
        if isinstance(paid_at, str):
            try:
                when = datetime.fromisoformat(paid_at.replace('Z', '+00:00')).astimezone(timezone.utc)
            except ValueError:
                when = None
        if re.match(r'^\d{1,12}(\.\d{1,8})?$', amount) and re.match(r'^[A-Z]{3,5}$', currency) and when:
            rows.append(self._row(base, 'payment', True, _("Last payment received: %(amount)s %(currency)s on %(date)s.", amount=amount, currency=currency, date=when.strftime('%Y-%m-%d %H:%M') + ' UTC')))
        else:
            rows.append(self._row(base, 'payment', False, _("No payment received yet. Make a real test payment of 1 USD and watch it arrive in your wallet.")))
        return rows, True

    def status_html(self):
        """ HTML of the status panel and of the note that sends to the Blokbay payment provider (no key and no secret in it). """
        record = self.provider()
        html = ''
        key = (record.blokbay_secret_key or '').strip() if record else ''
        if key:
            acc = record._blokbay_call('GET', '/api/v1/account', secret_key=key)
            if acc.get('_code') == 200:
                coins = [c for c in (acc.get('coins') or []) if c in COINS]
                if json.dumps(coins) != (record.blokbay_coins or ''):
                    record.blokbay_coins = json.dumps(coins)
                    record._blokbay_sync_method_name(coins)
            rows, button = self._status_rows(record, acc)
            html += self._panel(record._blokbay_base(), rows, button)
            note = _("This module uses the keys and the webhook of the Blokbay payment provider: connect or reconnect your account there (one click), once for all.")
        else:
            note = _("Connect your Blokbay account in the Blokbay payment provider (one click): this module uses its keys.")
        html += '<div id="blokbay-connect-shared" class="alert alert-info" role="status">%s</div>' % escape(note)
        return html


def status_html(env):
    return BlokbayStatus(env).status_html()


def open_provider(env):
    return BlokbayStatus(env).open_provider()


def only_my_coins(env, text):
    return BlokbayStatus(env).only_my_coins(text)
