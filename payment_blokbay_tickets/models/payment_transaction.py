# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import json
import logging

from markupsafe import Markup

from odoo import _, fields, models

from odoo.addons.payment_blokbay import const

from . import shares as S

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    # Errors of the API after which the order is paid in full to the main wallet (the split is not possible for that order).
    FALLBACK_ERRORS = ('split_unavailable', 'amount', 'min', 'rest', 'too_many', 'blocked', 'others', 'wallet_reserved', 'wallet_token', 'mismatch')

    blokbay_split_mode = fields.Selection([('split', "Split automatically"), ('single', "Paid in full")], string="Revenue Split",
                                          readonly=True, copy=False)
    blokbay_split_reason = fields.Char(string="Not Split Because", readonly=True, copy=False)
    blokbay_split_plan = fields.Text(string="Split Details", readonly=True, copy=False)

    # === Plan of the order === #

    def _blokbay_order_lines(self, decimals):
        """ Lines of the order with the revenue split of their event (event_sale installed) or of their product. """
        self.ensure_one()
        Plan = self.env['blokbay.split.plan'].sudo()
        lines = []
        for line in self.sale_order_ids.order_line.filtered(lambda l: not l.display_type):
            plan, key, name, ticket = False, 'product:%s' % line.product_id.product_tmpl_id.id, line.product_id.product_tmpl_id.name, False
            event = line.event_id if 'event_id' in line._fields else False
            if event:
                key, name, ticket = 'event:%s' % event.id, event.name, True
                plan = Plan._for('event.event', event.id)
            if not plan:
                plan = Plan._for('product.template', line.product_id.product_tmpl_id.id)
            lines.append({'event': key, 'event_name': name or '', 'ticket': ticket, 'qty': int(line.product_uom_qty),
                          'gross': S.to_minor(line.price_total, decimals), 'config': plan._config() if plan else None})
        return lines

    def _blokbay_plan(self):
        self.ensure_one()
        currency = self.currency_id.name
        decimals = const.CURRENCY_DECIMALS.get(currency, 2)
        provider = self.provider_id
        return S.plan({
            'total': S.to_minor(self.amount, decimals), 'currency': currency, 'main_wallet': provider._blokbay_main(),
            'main_name': provider.blokbay_main_name or self.company_id.name or '', 'lines': self._blokbay_order_lines(decimals),
        }), decimals

    def _blokbay_stored(self, plan, decimals, split, reason):
        main = self.provider_id._blokbay_main()
        recipients = []
        for r in plan['recipients']:
            if not split and (S.same(r['wallet'], main) or r['wallet'] == S.MAIN):
                continue  # not split: the part of the main wallet is the payment itself
            recipients.append({'wallet': r['wallet'], 'name': r['name'], 'rest': bool(split and r['rest']),
                               'amount': None if split and r['rest'] else S.minor_str(r['net'], decimals)})
        events = {k: {'name': e['name'], 'qty': e['qty'], 'ticket': e['ticket'],
                      'parts': [{'wallet': '' if p['wallet'] == S.MAIN else p['wallet'], 'name': p['name'], 'net': p['net']} for p in e['parts']]}
                  for k, e in plan['events'].items()}
        return {'mode': 'split' if split else 'single', 'reason': reason, 'recipients': recipients, 'events': events, 'decimals': decimals,
                'main': main}

    def _get_specific_rendering_values(self, processing_values):
        if self.provider_code != 'blokbay' or not self.sale_order_ids or self.operation == 'validation':
            return super()._get_specific_rendering_values(processing_values)
        plan, decimals = self._blokbay_plan()
        if plan['mode'] == 'single':
            return super()._get_specific_rendering_values(processing_values)
        reason = plan['error'] if plan['mode'] == 'manual' else ''
        if plan['mode'] == 'split' and self.provider_id._blokbay_split_off():
            reason = 'split_unavailable'
        split = plan['mode'] == 'split' and not reason
        self.write({'blokbay_split_mode': 'split' if split else 'single', 'blokbay_split_reason': reason or False,
                    'blokbay_split_plan': json.dumps(self._blokbay_stored(plan, decimals, split, reason))})
        if not split:
            if reason:
                self._blokbay_split_note()
            return super()._get_specific_rendering_values(processing_values)
        ctx = {'blokbay_split': {'tx_id': self.id, 'split': S.api_split(plan, decimals)}}
        tx = self.with_context(**ctx)
        return super(PaymentTransaction, tx)._get_specific_rendering_values(processing_values)

    def _blokbay_split_fallback(self, reason):
        """ The API refused the split: the order is paid in full to the main wallet, the parts are listed to be paid by hand. """
        self.ensure_one()
        plan, decimals = self._blokbay_plan()
        self.write({'blokbay_split_mode': 'single', 'blokbay_split_reason': reason,
                    'blokbay_split_plan': json.dumps(self._blokbay_stored(plan, decimals, False, reason))})
        self._blokbay_split_note()

    def _blokbay_reason_text(self, code):
        return {
            'split_unavailable': _("automatic split is not active on your Blokbay account yet"),
            'main_wallet': _("the main wallet is not set in the Blokbay payment provider"),
            'too_many': _("more than 7 wallets in one order"),
            'amount': _("the order is below 10 USD (or the equivalent)"),
            'min': _("a share is below 1 USD (or the equivalent)"),
            'rest': _("a share is below 1 USD (or the equivalent)"),
            'one_wallet': _("the whole order goes to one wallet that is not the main wallet"),
            'blocked': _("a wallet is blocked by the issuer of the coin"),
            'total': _("the order total is lower than its lines"),
        }.get(code, _("the split was refused by Blokbay"))

    def _blokbay_parts_text(self):
        stored = json.loads(self.blokbay_split_plan or '{}')
        dec = stored.get('decimals', 2)
        out = []
        for r in stored.get('recipients') or []:
            if r['wallet'] == S.MAIN:
                continue
            out.append('%s%s: %s %s' % (r['name'] + ' ' if r['name'] else '', r['wallet'], r['amount'] if r['amount'] is not None else '', self.currency_id.name))
        return '; '.join(out), dec

    def _blokbay_split_note(self):
        self.ensure_one()
        text, _dec = self._blokbay_parts_text()
        if not text:
            return
        body = Markup('<p>%s</p>') % _("Crypto tickets: this order is not split automatically (%(reason)s). The payment goes in full to the wallet of your Blokbay account; pay these parts yourself: %(parts)s", reason=self._blokbay_reason_text(self.blokbay_split_reason), parts=text)
        for order in self.sale_order_ids:
            order.message_post(body=body, message_type='comment', subtype_xmlid='mail.mt_note')

    def _blokbay_split_matches(self, data):
        stored = json.loads(self.blokbay_split_plan or '{}')
        got = S.payment_recipients(data)
        if stored.get('mode') != 'split':
            return got is None
        want = {r['wallet'].lower(): '' if r.get('rest') else str(r['amount']) for r in stored.get('recipients') or []}
        return got == want

    # === Summary per event === #

    def _set_done(self, *args, **kwargs):
        txs = super()._set_done(*args, **kwargs)
        for tx in txs.filtered(lambda t: t.blokbay_split_plan):
            try:
                tx._blokbay_record_summary()
            except Exception:  # noqa: BLE001 - the payment is valid anyway; the summary can be checked by hand
                _logger.exception("Blokbay tickets: summary of %s not recorded", tx.reference)
        return txs

    def _blokbay_record_summary(self):
        self.ensure_one()
        Line = self.env['blokbay.split.line'].sudo()
        if Line.search_count([('transaction_id', '=', self.id)]):
            return
        stored = json.loads(self.blokbay_split_plan)
        split = stored.get('mode') == 'split'
        main = stored.get('main') or ''
        dec = stored.get('decimals', 2)
        order = self.sale_order_ids[:1]
        vals = []
        for key, e in (stored.get('events') or {}).items():
            for p in e['parts']:
                is_main = not p['wallet'] or S.same(p['wallet'], main)
                vals.append({
                    'company_id': self.company_id.id, 'transaction_id': self.id, 'order_id': order.id, 'event_key': key,
                    'event_name': e['name'], 'ticket': e['ticket'], 'quantity': e['qty'], 'recipient': p['name'], 'wallet': p['wallet'],
                    'amount': p['net'] / (10 ** dec), 'currency_id': self.currency_id.id,
                    'mode': 'main' if is_main else ('auto' if split else 'manual'), 'reason': False if split else self.blokbay_split_reason,
                })
        Line.create(vals)
