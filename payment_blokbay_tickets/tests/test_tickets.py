# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
import json
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.payment.tests.common import PaymentCommon
from odoo.addons.payment_blokbay_tickets.models import shares as S
from odoo.addons.payment_blokbay_tickets.models import wallet as W

MAIN = '0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed'
VENUE = '0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359'
ARTIST = '0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB'


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class FakeApi:
    """ Minimal Blokbay API: POST /api/v1/payments with or without "split" (echoed like the real API), GET /api/v1/payments/<id>. """

    def __init__(self, split_on=True, tamper=False):
        self.split_on, self.tamper, self.calls, self.payments, self.n = split_on, tamper, [], {}, 0

    def __call__(self, method, url, json=None, headers=None, **kw):
        self.calls.append((method, url, json, headers))
        if method == 'POST':
            if json.get('split') is not None and not self.split_on:
                return FakeResponse(403, {'error': 'split_unavailable', 'message': 'Split payments are not available for this account yet.'})
            self.n += 1
            pid = 'gp_fake%06d' % self.n
            p = {'id': pid, 'url': 'https://blokbay.com/pay/' + pid, 'status': 'pending', 'reference': json['reference'],
                 'amount': json['amount'], 'currency': json['currency']}
            if json.get('split'):
                rows = [dict(r) for r in json['split']]
                p.update(kind='split', split=rows)
            self.payments[pid] = p
            return FakeResponse(201, p)
        pid = url.rsplit('/', 1)[1]
        p = dict(self.payments[pid], status='paid', coin='USDC', network='Base', tx='0x' + 'cd' * 32)
        if self.tamper and p.get('split'):
            p['split'] = [dict(r) for r in p['split']]
            p['split'][1]['wallet'] = '0x' + 'b' * 40
        return FakeResponse(200, p)


@tagged('post_install', '-at_install', 'blokbay', 'blokbay_extra')
class TestCryptoTickets(PaymentCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref('base.USD')
        cls.usd.active = True
        cls.provider = cls._prepare_provider('blokbay', update_values={
            'blokbay_public_key': 'pk_live_abc123def456', 'blokbay_secret_key': 'sk_live_' + 'a1' * 24,
            'blokbay_webhook_secret': 'whsec_' + 'k' * 40, 'blokbay_main_wallet': MAIN.lower(), 'blokbay_main_name': 'Festival Ltd',
            'blokbay_api_url': 'https://api.test',
        })
        cls.payment_method = cls.env.ref('payment_blokbay.payment_method_blokbay_crypto')
        cls.buyer = cls.env['res.partner'].create({'name': 'Tom Ticket', 'email': 'tom@example.com'})
        cls.ticket = cls.env['product.template'].create({'name': 'Concert ticket', 'list_price': 50.0, 'taxes_id': [(5, 0, 0)]})
        cls.plain = cls.env['product.template'].create({'name': 'T-shirt', 'list_price': 20.0, 'taxes_id': [(5, 0, 0)]})
        cls.plan = cls.env['blokbay.split.plan'].create({
            'target_ref': 'product.template,%s' % cls.ticket.id, 'organizer_name': 'Promoter',
            'share_ids': [(0, 0, {'name': 'Venue', 'wallet': VENUE, 'share': 30}), (0, 0, {'name': 'Artist', 'wallet': ARTIST.lower(), 'share': 12.5})],
        })

    def _order_tx(self, lines):
        order = self.env['sale.order'].create({'partner_id': self.buyer.id, 'order_line': [
            (0, 0, {'product_id': t.product_variant_id.id, 'product_uom_qty': q, 'price_unit': p, 'tax_id': [(5, 0, 0)]}) for t, q, p in lines]})
        tx = self.env['payment.transaction'].create({
            'provider_id': self.provider.id, 'payment_method_id': self.payment_method.id, 'amount': order.amount_total,
            'currency_id': self.usd.id, 'partner_id': self.buyer.id, 'reference': 'T-%s' % order.name, 'operation': 'online_redirect',
            'sale_order_ids': [(6, 0, order.ids)],
        })
        return order, tx

    def _render(self, tx, api):
        with patch('requests.request', side_effect=api):
            return tx._get_specific_rendering_values({})

    def _paid(self, tx, api):
        with patch('requests.request', side_effect=api):
            tx._handle_notification_data('blokbay', {'reference': tx.reference})

    def test_wallets_and_shares(self):
        self.assertEqual(W.keccak256(b''), 'c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470')
        self.assertEqual(W.normalize(MAIN.lower()), MAIN)
        self.assertEqual(W.problem('0x5AAeb6053F3E94C9b9A09f33669435E7Ef1BeAed'), 'checksum')
        self.assertEqual(W.problem('0x' + '0' * 40), 'zero')
        self.assertEqual(self.plan.share_ids[1].wallet, ARTIST, "stored in EIP-55 form")
        self.assertAlmostEqual(self.plan.organizer_share, 57.5)
        with self.assertRaises(ValidationError):
            self.plan.share_ids[0].share = 90  # 90 + 12.5 > 100
        with self.assertRaises(ValidationError):
            self.env['blokbay.split.plan'].create({'target_ref': 'product.template,%s' % self.plain.id, 'share_ids': [(0, 0, {'wallet': '0x123', 'share': 10})]})
        wallets = ['0x' + ('%040x' % (i + 1)) for i in range(7)]
        with self.assertRaises(ValidationError):
            self.env['blokbay.split.plan'].create({'target_ref': 'product.template,%s' % self.plain.id,
                                                   'share_ids': [(0, 0, {'wallet': w, 'share': 5}) for w in wallets]})
        self.assertEqual(S.allocate(1001, [3333, 3333, 3334]), [334, 333, 334])

    def test_split_paid(self):
        order, tx = self._order_tx([(self.ticket, 2, 50.0), (self.plain, 1, 20.0)])
        api = FakeApi()
        values = self._render(tx, api)
        self.assertTrue(values['api_url'].startswith('https://blokbay.com/pay/gp_fake'))
        body = api.calls[0][2]
        self.assertEqual(body['amount'], '120.00')
        split = body['split']
        # 120.00: ticket 100 -> promoter (main) 57.50, venue 30, artist 12.50; t-shirt 20 -> main. Main is the principal (rest).
        self.assertEqual(split[0], {'wallet': MAIN, 'name': 'Promoter', 'rest': True})
        fee = S.fee(12000)
        self.assertEqual({r['wallet']: r['amount'] for r in split[1:]}, {VENUE: S.minor_str(3000 * (12000 - fee) // 12000, 2), ARTIST: S.minor_str(1250 * (12000 - fee) // 12000, 2)})
        self.assertTrue(api.calls[0][3]['Idempotency-Key'].startswith('odoo:' + tx.reference + '-'))
        self.assertEqual(tx.blokbay_split_mode, 'split')
        self._paid(tx, api)
        self.assertEqual(tx.state, 'done')
        lines = self.env['blokbay.split.line'].search([('transaction_id', '=', tx.id)])
        by = {(l.event_name, l.recipient): (l.amount, l.mode) for l in lines}
        self.assertEqual(by[('Concert ticket', 'Venue')], (29.70, 'auto'))
        self.assertEqual(by[('Concert ticket', 'Artist')][1], 'auto')
        self.assertEqual(by[('T-shirt', 'Festival Ltd')][1], 'main')
        self.assertAlmostEqual(sum(lines.mapped('amount')), (12000 - fee) / 100, delta=0.03)

    def test_tampered_split_never_paid(self):
        order, tx = self._order_tx([(self.ticket, 2, 50.0)])
        api = FakeApi(tamper=True)
        self._render(tx, api)
        self._paid(tx, api)
        self.assertNotEqual(tx.state, 'done')

    def test_split_unavailable_fallback(self):
        order, tx = self._order_tx([(self.ticket, 2, 50.0)])
        api = FakeApi(split_on=False)
        values = self._render(tx, api)
        self.assertTrue(values['api_url'])
        self.assertEqual(len(api.calls), 2)
        self.assertNotIn('split', api.calls[1][2])
        self.assertEqual(api.calls[1][3]['Idempotency-Key'], 'odoo:' + tx.reference)
        self.assertEqual((tx.blokbay_split_mode, tx.blokbay_split_reason), ('single', 'split_unavailable'))
        note = order.message_ids.filtered(lambda m: 'pay these parts yourself' in (m.body or ''))
        self.assertTrue(note)
        self.assertIn(VENUE, note.body)
        self.assertTrue(self.provider._blokbay_split_off())
        # for an hour the next orders go straight to a normal payment
        order2, tx2 = self._order_tx([(self.ticket, 1, 50.0)])
        api2 = FakeApi()
        self._render(tx2, api2)
        self.assertEqual(len(api2.calls), 1)
        self.assertNotIn('split', api2.calls[0][2])
        self._paid(tx, api)
        self.assertEqual(tx.state, 'done')
        manual = self.env['blokbay.split.line'].search([('transaction_id', '=', tx.id), ('mode', '=', 'manual')])
        self.assertEqual(set(manual.mapped('recipient')), {'Venue', 'Artist'})

    def test_small_order_manual_and_plain_order(self):
        order, tx = self._order_tx([(self.ticket, 1, 8.0)])
        api = FakeApi()
        self._render(tx, api)
        self.assertNotIn('split', api.calls[0][2])
        self.assertEqual((tx.blokbay_split_mode, tx.blokbay_split_reason), ('single', 'amount'))
        order2, tx2 = self._order_tx([(self.plain, 3, 20.0)])
        api2 = FakeApi()
        self._render(tx2, api2)
        self.assertNotIn('split', api2.calls[0][2])
        self.assertFalse(tx2.blokbay_split_mode)
        self._paid(tx2, api2)
        self.assertEqual(tx2.state, 'done')

    def test_main_wallet_missing(self):
        self.provider.blokbay_main_wallet = False
        order, tx = self._order_tx([(self.ticket, 2, 50.0)])
        api = FakeApi()
        self._render(tx, api)
        self.assertEqual((tx.blokbay_split_mode, tx.blokbay_split_reason), ('single', 'main_wallet'))

    def test_event_tickets(self):
        if 'event.event' not in self.env or 'event_id' not in self.env['sale.order.line']._fields:
            self.skipTest('event_sale not installed')
        event = self.env['event.event'].create({'name': 'Summer Fest', 'date_begin': '2027-07-01 18:00:00', 'date_end': '2027-07-01 23:00:00'})
        reg = self.env.ref('event_product.product_product_event', raise_if_not_found=False) or self.env.ref('event_sale.product_product_event', raise_if_not_found=False)
        ticket = self.env['event.event.ticket'].create({'name': 'Standard', 'event_id': event.id, 'product_id': reg.id, 'price': 40.0})
        self.env['blokbay.split.plan'].create({'target_ref': 'event.event,%s' % event.id, 'share_ids': [(0, 0, {'name': 'Venue', 'wallet': VENUE, 'share': 20})]})
        order = self.env['sale.order'].create({'partner_id': self.buyer.id, 'order_line': [(0, 0, {
            'product_id': reg.id, 'event_id': event.id, 'event_ticket_id': ticket.id, 'product_uom_qty': 2, 'price_unit': 40.0, 'tax_id': [(5, 0, 0)]})]})
        tx = self.env['payment.transaction'].create({
            'provider_id': self.provider.id, 'payment_method_id': self.payment_method.id, 'amount': order.amount_total,
            'currency_id': self.usd.id, 'partner_id': self.buyer.id, 'reference': 'EV-%s' % order.name, 'operation': 'online_redirect',
            'sale_order_ids': [(6, 0, order.ids)]})
        api = FakeApi()
        self._render(tx, api)
        self.assertEqual(tx.blokbay_split_mode, 'split')
        self._paid(tx, api)
        stored = json.loads(tx.blokbay_split_plan)
        self.assertIn('event:%s' % event.id, stored['events'])
        lines = self.env['blokbay.split.line'].search([('transaction_id', '=', tx.id)])
        self.assertEqual(set(lines.mapped('event_name')), {'Summer Fest'})
        self.assertTrue(all(lines.mapped('ticket')))

    def test_status_panel(self):
        """ The status of the account is shown (no key, no connection of its own) with a button that opens the Blokbay provider. """
        provider = self.provider
        provider.write({'state': 'disabled', 'blokbay_secret_key': False})
        plan = self.env['blokbay.split.plan'].new({})
        html = plan.blokbay_status_html
        self.assertIn('id="blokbay-connect-shared"', html)
        self.assertNotIn('id="blokbay-status"', html)
        self.assertNotIn('blokbay-connect-button', html)
        action = plan.action_blokbay_open_provider()
        self.assertEqual((action['res_model'], action['res_id']), ('payment.provider', provider.id))
