# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
"""Revenue split of a product or of an event: up to 6 partners besides the organizer (7 wallets with the main one)."""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from . import blokbay_status
from . import shares as S
from . import wallet as W


class BlokbaySplitPlan(models.Model):
    _name = 'blokbay.split.plan'
    _description = "Crypto Revenue Split"
    _order = 'id desc'

    name = fields.Char(compute='_compute_name', store=True)
    blokbay_status_html = fields.Html(string="Status", compute='_compute_blokbay_status', sanitize=False, groups='sales_team.group_sale_manager,base.group_system')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    target_ref = fields.Reference(selection='_selection_target', string="Product or Event", required=True)
    organizer_name = fields.Char(string="Organizer", help="Name shown for the organizer, who receives what the partners leave.")
    organizer_wallet = fields.Char(string="Organizer Wallet", help="EVM address (0x...). Empty = main wallet of the Blokbay payment provider.")
    share_ids = fields.One2many('blokbay.split.share', 'plan_id', string="Partners")
    organizer_share = fields.Float(string="Organizer Share (%)", compute='_compute_organizer_share', digits=(5, 2))

    _sql_constraints = [('target_uniq', 'unique(target_ref)', "This product or event already has a revenue split.")]

    @api.model
    def _selection_target(self):
        out = [('product.template', _("Product"))]
        if 'event.event' in self.env:
            out.append(('event.event', _("Event")))
        return out

    @api.depends_context('uid', 'lang', 'company')
    def _compute_blokbay_status(self):
        html = blokbay_status.status_html(self.env) if self.env.user.has_group('sales_team.group_sale_manager') or self.env.is_superuser() else False
        for plan in self:
            plan.blokbay_status_html = html

    def action_blokbay_open_provider(self):
        return blokbay_status.open_provider(self.env)

    @api.depends('target_ref')
    def _compute_name(self):
        for plan in self:
            plan.name = plan.target_ref.display_name if plan.target_ref else _("New")

    @api.depends('share_ids.share')
    def _compute_organizer_share(self):
        for plan in self:
            plan.organizer_share = max(0.0, 100.0 - sum(plan.share_ids.mapped('share')))

    def _raw(self):
        self.ensure_one()
        return {'organizer_name': self.organizer_name or '', 'organizer_wallet': self.organizer_wallet or '',
                'partners': [{'name': s.name or '', 'wallet': s.wallet or '', 'share': ('%.2f' % s.share).rstrip('0').rstrip('.')} for s in self.share_ids]}

    def _config(self):
        self.ensure_one()
        return S.normalize(self._raw())['config']

    @api.constrains('organizer_wallet', 'share_ids')
    def _check_shares(self):
        messages = {
            'wallet_format': _("the wallet is not an EVM address (0x followed by 40 hexadecimal characters)"),
            'wallet_checksum': _("the wallet has a wrong checksum (check upper and lower case letters)"),
            'wallet_zero': _("the zero address cannot receive payments"),
            'wallet_empty': _("the wallet is missing"),
            'duplicate': _("the same wallet appears twice"),
            'share': _("the share must be more than 0 and less than 100, with at most 2 decimals"),
            'too_many': _("at most 6 partners besides the organizer"),
            'sum': _("the shares of the partners add up to more than 100%"),
        }
        for plan in self:
            res = S.normalize(plan._raw())
            if res['errors']:
                lines = []
                for e in res['errors']:
                    who = _("Organizer") if e['row'] == 0 else _("Partner %s", e['row'])
                    lines.append('%s: %s' % (who, messages.get(e['code'], e['code'])))
                raise ValidationError('\n'.join(lines))
            cfg = res['config']
            if cfg['organizer_wallet'] and cfg['organizer_wallet'] != plan.organizer_wallet:
                plan.organizer_wallet = cfg['organizer_wallet']
            for share, p in zip(plan.share_ids.filtered(lambda s: s.wallet), cfg['partners']):
                if share.wallet != p['wallet']:
                    share.wallet = p['wallet']

    @api.model
    def _for(self, model, res_id):
        return self.search([('target_ref', '=', '%s,%s' % (model, res_id))], limit=1)


class BlokbaySplitShare(models.Model):
    _name = 'blokbay.split.share'
    _description = "Crypto Revenue Split Partner"
    _order = 'sequence, id'

    plan_id = fields.Many2one('blokbay.split.plan', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Partner", help="For example the venue, the artist or the promoter.")
    wallet = fields.Char(required=True, help="EVM address (0x...), the same on every network.")
    share = fields.Float(string="Share (%)", digits=(5, 2), required=True)

    @api.constrains('wallet', 'share')
    def _check_plan(self):
        self.mapped('plan_id')._check_shares()

    @api.onchange('wallet')
    def _onchange_wallet(self):
        for line in self:
            if line.wallet and W.normalize(line.wallet):
                line.wallet = W.normalize(line.wallet)
