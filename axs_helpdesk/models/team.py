import ast
import random

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AxdTeam(models.Model):
    _name = 'axd.team'
    _description = 'Helpdesk Team'
    _inherit = ['mail.thread', 'mail.alias.mixin']
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one('res.company', 'Company', default=lambda self: self.env.company)
    leader_id = fields.Many2one('res.users', 'Team Leader', tracking=True, domain=[('share', '=', False)])
    member_ids = fields.Many2many('res.users', 'axd_team_member_rel', 'team_id', 'user_id', 'Members',
                                  domain=[('share', '=', False)])
    is_default = fields.Boolean('Default Team', help='Tickets created without a team are given to this team.')
    resource_calendar_id = fields.Many2one('resource.calendar', 'Working Hours',
                                           default=lambda self: self.env.company.resource_calendar_id,
                                           help='Working schedule used to calculate SLA deadlines in working hours.')
    assign_method = fields.Selection([('manual', 'Manual'), ('balanced', 'Balanced workload'),
                                      ('round_robin', 'Round robin'), ('random', 'Random')], 'Assignment',
                                     default='manual', required=True,
                                     help='How new tickets are assigned to the members of the team.')
    last_assigned_user_id = fields.Many2one('res.users', copy=False)
    portal_visible = fields.Boolean('Customers Can Choose', default=True,
                                    help='Offer this team in the ticket form of the customer portal.')
    description = fields.Text(translate=True)
    ticket_ids = fields.One2many('axd.ticket', 'team_id', 'Tickets')
    open_ticket_count = fields.Integer(compute='_compute_counts')
    unassigned_ticket_count = fields.Integer(compute='_compute_counts')
    overdue_ticket_count = fields.Integer(compute='_compute_counts')
    sla_policy_count = fields.Integer(compute='_compute_counts')

    @api.constrains('is_default', 'company_id')
    def _check_default(self):
        for team in self.filtered('is_default'):
            other = self.search_count([('is_default', '=', True), ('id', '!=', team.id),
                                       ('company_id', 'in', [team.company_id.id, False])])
            if other:
                raise ValidationError(_('Only one team can be the default team of a company.'))

    def _compute_counts(self):
        from .tools import group_count
        Ticket = self.env['axd.ticket']
        open_domain = [('team_id', 'in', self.ids), ('is_closed', '=', False)]
        opened = group_count(Ticket, open_domain, 'team_id')
        unassigned = group_count(Ticket, open_domain + [('user_id', '=', False)], 'team_id')
        overdue = group_count(Ticket, open_domain + [('sla_status', '=', 'failed')], 'team_id')
        policies = group_count(self.env['axd.sla.policy'].with_context(active_test=True),
                               [('team_ids', 'in', self.ids)], 'team_ids')
        for team in self:
            team.open_ticket_count = opened.get(team.id, 0)
            team.unassigned_ticket_count = unassigned.get(team.id, 0)
            team.overdue_ticket_count = overdue.get(team.id, 0)
            team.sla_policy_count = policies.get(team.id, 0)

    # ------------------------------------------------------------------ email alias

    def _alias_get_creation_values(self):
        values = super()._alias_get_creation_values()
        values['alias_model_id'] = self.env['ir.model']._get('axd.ticket').id
        if self.id:
            defaults = ast.literal_eval(self.alias_defaults or '{}') if isinstance(self.alias_defaults, str) \
                else dict(self.alias_defaults or {})
            defaults['team_id'] = self.id
            values['alias_defaults'] = repr(defaults)
        return values

    # ------------------------------------------------------------------ assignment

    def _axd_next_user(self):
        """Member who receives the next ticket of the team, following its assignment method."""
        self.ensure_one()
        members = self.member_ids.filtered(lambda u: u.active)
        if self.assign_method == 'manual' or not members:
            return self.env['res.users']
        if self.assign_method == 'random':
            return random.choice(members)
        if self.assign_method == 'round_robin':
            ordered = members.sorted('id')
            last = self.last_assigned_user_id
            index = (ordered.ids.index(last.id) + 1) % len(ordered) if last in ordered else 0
            return ordered[index]
        from .tools import group_count
        load = group_count(self.env['axd.ticket'].sudo(),
                           [('user_id', 'in', members.ids), ('is_closed', '=', False)], 'user_id')
        return min(members.sorted('id'), key=lambda u: load.get(u.id, 0))

    # ------------------------------------------------------------------ smart buttons

    def _axd_ticket_action(self, domain, name):
        action = self.env['ir.actions.act_window']._for_xml_id('axs_helpdesk.action_tickets')
        action.update({'name': name, 'domain': domain, 'context': {'default_team_id': self.id}})
        return action

    def action_axd_open_tickets(self):
        return self._axd_ticket_action([('team_id', '=', self.id), ('is_closed', '=', False)], _('Open Tickets'))

    def action_axd_unassigned(self):
        return self._axd_ticket_action([('team_id', '=', self.id), ('is_closed', '=', False),
                                        ('user_id', '=', False)], _('Unassigned Tickets'))

    def action_axd_overdue(self):
        return self._axd_ticket_action([('team_id', '=', self.id), ('is_closed', '=', False),
                                        ('sla_status', '=', 'failed')], _('Overdue Tickets'))

    def action_axd_sla_policies(self):
        action = self.env['ir.actions.act_window']._for_xml_id('axs_helpdesk.action_sla_policies')
        action.update({'domain': [('team_ids', 'in', self.ids)], 'context': {'default_team_ids': [(6, 0, self.ids)]}})
        return action
