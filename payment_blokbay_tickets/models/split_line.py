# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import fields, models


class BlokbaySplitLine(models.Model):
    """ What each wallet received (or must be paid by hand) for each event or product of a paid order: the summary per event. """
    _name = 'blokbay.split.line'
    _description = "Crypto Revenue Split Summary"
    _order = 'date desc, id desc'

    date = fields.Datetime(default=fields.Datetime.now, required=True)
    company_id = fields.Many2one('res.company')
    transaction_id = fields.Many2one('payment.transaction', ondelete='set null', index=True)
    order_id = fields.Many2one('sale.order', string="Order", ondelete='set null', index=True)
    event_key = fields.Char(index=True)
    event_name = fields.Char(string="Event or Product")
    ticket = fields.Boolean(string="Tickets")
    quantity = fields.Integer(string="Qty")
    recipient = fields.Char()
    wallet = fields.Char()
    amount = fields.Monetary(string="Net Amount", currency_field='currency_id')
    currency_id = fields.Many2one('res.currency')
    mode = fields.Selection([('auto', "Paid automatically"), ('manual', "To pay by hand"), ('main', "Main wallet")], required=True)
    reason = fields.Char()
    settled = fields.Boolean(string="Paid by hand", help="Tick when you have sent this part yourself.")
