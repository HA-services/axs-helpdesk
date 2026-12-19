from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxdMassUpdate(models.TransientModel):
    _name = 'axd.mass.update'
    _description = 'Helpdesk Mass Update'

    ticket_ids = fields.Many2many('axd.ticket', string='Tickets')
    ticket_count = fields.Integer(compute='_compute_ticket_count')
    team_id = fields.Many2one('axd.team', 'Team')
    user_id = fields.Many2one('res.users', 'Assigned To', domain=[('share', '=', False)])
    stage_id = fields.Many2one('axd.stage', 'Stage')
    priority_id = fields.Many2one('axd.priority', 'Priority')
    type_id = fields.Many2one('axd.ticket.type', 'Type')
    category_id = fields.Many2one('axd.category', 'Category')
    tag_action = fields.Selection([('add', 'Add'), ('remove', 'Remove'), ('replace', 'Replace')], 'Tags',
                                  default='add')
    tag_ids = fields.Many2many('axd.tag', string='Tag List')
    add_user_ids = fields.Many2many('res.users', string='Also Assign To', domain=[('share', '=', False)])
    note = fields.Text('Internal Note', help='Logged on every ticket.')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if self.env.context.get('active_model') == 'axd.ticket' and self.env.context.get('active_ids'):
            values['ticket_ids'] = [(6, 0, self.env.context['active_ids'])]
        return values

    @api.depends('ticket_ids')
    def _compute_ticket_count(self):
        for wizard in self:
            wizard.ticket_count = len(wizard.ticket_ids)

    def action_apply(self):
        self.ensure_one()
        if not self.ticket_ids:
            raise UserError(_('Select the tickets to update.'))
        values = {}
        for name in ('team_id', 'user_id', 'stage_id', 'priority_id', 'type_id', 'category_id'):
            if self[name]:
                values[name] = self[name].id
        if self.category_id:
            values['subcategory_id'] = False
        if self.tag_ids:
            command = {'add': [(4, t.id) for t in self.tag_ids], 'remove': [(3, t.id) for t in self.tag_ids],
                       'replace': [(6, 0, self.tag_ids.ids)]}[self.tag_action]
            values['tag_ids'] = command
        if self.add_user_ids:
            values['user_ids'] = [(4, u.id) for u in self.add_user_ids]
        if not values and not self.note:
            raise UserError(_('Choose at least one value to change.'))
        if values:
            self.ticket_ids.write(values)
        if self.note:
            for ticket in self.ticket_ids:
                ticket.message_post(body=self.note, subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_window_close'}
