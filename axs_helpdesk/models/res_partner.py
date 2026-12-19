from odoo import _, fields, models

from .tools import group_count


class ResPartner(models.Model):
    _inherit = 'res.partner'

    axd_ticket_count = fields.Integer('Tickets', compute='_compute_axd_ticket_count')

    def _compute_axd_ticket_count(self):
        counts = group_count(self.env['axd.ticket'], [('commercial_partner_id', 'in', self.commercial_partner_id.ids)],
                             'commercial_partner_id') if self.ids else {}
        for partner in self:
            partner.axd_ticket_count = counts.get(partner.commercial_partner_id.id, 0)

    def action_axd_tickets(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('axs_helpdesk.action_tickets')
        action.update({'name': _('Tickets'), 'domain': [('commercial_partner_id', '=', self.commercial_partner_id.id)],
                       'context': {'default_partner_id': self.id}})
        return action
