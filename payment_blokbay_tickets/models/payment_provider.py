# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import hashlib
import json
import logging

import requests

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.payment_blokbay import const

from . import wallet as W

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    blokbay_main_wallet = fields.Char(
        string="Main Wallet (split)",
        help="EVM address of your Blokbay account (0x...). Needed to split ticket revenue: it receives the organizer part when no "
             "organizer wallet is set, shipping and every product without a revenue split.")
    blokbay_main_name = fields.Char(string="Main Wallet Name", help="Name shown for the main wallet in the split.")
    blokbay_split_off_until = fields.Datetime(string="Split Paused Until", readonly=True, copy=False)

    @api.constrains('blokbay_main_wallet')
    def _check_blokbay_main_wallet(self):
        for p in self:
            if p.blokbay_main_wallet and not W.normalize(p.blokbay_main_wallet):
                raise ValidationError(_("Main wallet: enter an EVM address (0x followed by 40 hexadecimal characters) with the right checksum."))

    def _blokbay_main(self):
        self.ensure_one()
        return W.normalize(self.blokbay_main_wallet or '')

    def _blokbay_split_off(self):
        self.ensure_one()
        return bool(self.blokbay_split_off_until and self.blokbay_split_off_until > fields.Datetime.now())

    def _blokbay_request_raw(self, method, path, payload, idempotency_key):
        """ Same call as the gateway client (_blokbay_request: server only, same keys and headers), but it returns the error code of the
        API instead of raising, because the split falls back to a normal payment on some codes (split_unavailable, amount, min...). """
        self.ensure_one()
        base = (self.sudo().blokbay_api_url or const.DEFAULT_API_URL).rstrip('/')
        headers = {
            'Authorization': 'Bearer %s' % (self.sudo().blokbay_secret_key or '').strip(),
            'Accept': 'application/json', 'User-Agent': 'Blokbay-Odoo/1.0',
            'Idempotency-Key': str(idempotency_key)[:100],
        }
        try:
            response = requests.request(method, base + path, json=payload, headers=headers, timeout=20, allow_redirects=False)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            _logger.exception("Blokbay: unable to reach %s", base + path)
            raise ValidationError("Blokbay: " + _("Could not establish the connection to the API."))
        try:
            data = response.json()
        except ValueError:
            data = {}
        return response.status_code, data if isinstance(data, dict) else {}

    def _blokbay_request(self, method, path, payload=None, idempotency_key=None):
        """ Payments of orders with a revenue split: the "split" field is added and, when the API refuses it for a reason that only
        concerns the split, the same order is paid in full (normal payment) and the transaction keeps the reason. """
        split_ctx = self.env.context.get('blokbay_split')
        if not split_ctx or method != 'POST' or path != '/api/v1/payments' or payload is None:
            return super()._blokbay_request(method, path, payload=payload, idempotency_key=idempotency_key)
        tx = self.env['payment.transaction'].sudo().browse(split_ctx['tx_id'])
        split = split_ctx['split']
        body = dict(payload, split=split)
        digest = hashlib.md5(json.dumps(split, sort_keys=True).encode()).hexdigest()[:10]
        status, data = self._blokbay_request_raw('POST', path, body, '%s-%s' % (str(idempotency_key)[:88], digest))
        if 200 <= status < 300 and data.get('id') and data.get('url'):
            from . import shares as S
            got = S.payment_recipients(data)
            if got is not None and got == S.sent_recipients(split):
                self.sudo().blokbay_split_off_until = False
                return data
            reason = 'mismatch'
        else:
            reason = str(data.get('error') or 'error').lower()
            reason = ''.join(c for c in reason if c.isalnum() or c == '_')[:40] or 'error'
        if reason == 'split_unavailable':
            self.sudo().blokbay_split_off_until = fields.Datetime.add(fields.Datetime.now(), hours=1)
        if reason not in tx.FALLBACK_ERRORS:
            _logger.warning("Blokbay tickets: split refused for %s: %s", tx.reference, reason)
            raise ValidationError("Blokbay: " + _("The communication with the API failed. Blokbay gave us the following information: %s", data.get('message') or reason))
        _logger.info("Blokbay tickets: %s not split (%s), paid in full", tx.reference, reason)
        tx._blokbay_split_fallback(reason)
        return super()._blokbay_request(method, path, payload=payload, idempotency_key=idempotency_key)

    def _blokbay_get_payment(self, payment_id):
        """ A payment of an order with a revenue split must have exactly the recipients sent; a normal payment none. Otherwise its status
        is replaced so that the gateway never marks the transaction as paid. """
        data = super()._blokbay_get_payment(payment_id)
        tx = self.env['payment.transaction'].sudo().search([('provider_reference', '=', payment_id), ('provider_id', '=', self.id)], limit=1)
        if tx and tx.blokbay_split_mode and data.get('status') == const.STATUS_PAID and not tx._blokbay_split_matches(data):
            _logger.warning("Blokbay tickets: recipients of %s do not match the order %s", payment_id, tx.reference)
            data = dict(data, status='split_mismatch')
        return data
