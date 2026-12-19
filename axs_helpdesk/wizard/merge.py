from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxdMerge(models.TransientModel):
    _name = 'axd.merge'
    _description = 'Merge Helpdesk Tickets'

    ticket_ids = fields.Many2many('axd.ticket', string='Tickets')
    target_id = fields.Many2one('axd.ticket', 'Keep Ticket', required=True,
                                domain="[('id', 'in', ticket_ids)]",
                                help='The other tickets are merged into this one and archived.')
    merge_description = fields.Boolean('Add the Descriptions', default=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        ids = self.env.context.get('active_ids') or []
        if self.env.context.get('active_model') == 'axd.ticket' and ids:
            tickets = self.env['axd.ticket'].browse(ids)
            values['ticket_ids'] = [(6, 0, tickets.ids)]
            values['target_id'] = min(tickets, key=lambda t: (t.create_date, t.id)).id
        return values

    def action_merge(self):
        self.ensure_one()
        target = self.target_id
        others = self.ticket_ids - target
        if not others:
            raise UserError(_('Select at least two tickets to merge.'))
        if len(self.ticket_ids.mapped('company_id')) > 1:
            raise UserError(_('Tickets of different companies cannot be merged.'))
        description = target.description or Markup('')
        for ticket in others:
            if self.merge_description and ticket.description:
                description += Markup('<hr/><p><b>%s</b></p>') % _('From %s: %s', ticket.name, ticket.subject)
                description += ticket.description
            # conversation, attachments and followers move to the ticket that is kept
            ticket.message_ids.sudo().write({'res_id': target.id})
            self.env['ir.attachment'].sudo().search([('res_model', '=', 'axd.ticket'),
                                                     ('res_id', '=', ticket.id)]).write({'res_id': target.id})
            target.message_subscribe(partner_ids=ticket.message_partner_ids.ids)
        target.write({
            'description': description,
            'tag_ids': [(4, t.id) for t in others.mapped('tag_ids')],
            'product_ids': [(4, p.id) for p in others.mapped('product_ids')],
            'user_ids': [(4, u.id) for u in (others.mapped('user_id') | others.mapped('user_ids')) - target.user_id],
        })
        others.with_context(axd_no_mail=True).write({'merged_into_id': target.id, 'active': False})
        for ticket in others:
            ticket.message_post(body=_('Merged into %s.', target.name), subtype_xmlid='mail.mt_note')
        target.message_post(body=_('Merged tickets: %s.', ', '.join(others.mapped('name'))),
                            subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_window', 'res_model': 'axd.ticket', 'res_id': target.id, 'view_mode': 'form',
                'views': [(False, 'form')], 'target': 'current'}
