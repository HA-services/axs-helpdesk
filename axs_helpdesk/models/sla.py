from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxdSlaPolicy(models.Model):
    _name = 'axd.sla.policy'
    _description = 'Helpdesk SLA Policy'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    description = fields.Text(translate=True)
    company_id = fields.Many2one('res.company', 'Company', default=lambda self: self.env.company)
    team_ids = fields.Many2many('axd.team', 'axd_sla_team_rel', 'policy_id', 'team_id', 'Teams',
                                help='Teams the policy applies to. Leave empty for every team.')
    type_ids = fields.Many2many('axd.ticket.type', 'axd_sla_type_rel', 'policy_id', 'type_id', 'Ticket Types',
                                help='Ticket types the policy applies to. Leave empty for every type.')
    priority_ids = fields.Many2many('axd.priority', 'axd_sla_priority_rel', 'policy_id', 'priority_id',
                                    'Priorities', help='Priorities the policy applies to. Leave empty for every '
                                                       'priority.')
    category_ids = fields.Many2many('axd.category', 'axd_sla_category_rel', 'policy_id', 'category_id',
                                    'Categories', help='Categories the policy applies to. Leave empty for every '
                                                       'category.')
    stage_id = fields.Many2one('axd.stage', 'Target Stage', required=True,
                               help='The policy is met when the ticket reaches this stage or a later one.')
    time_hours = fields.Float('Time to Reach', required=True, default=8.0, help='In hours.')
    working_hours = fields.Boolean('Count Working Hours Only', default=True,
                                   help='Count only the working hours of the team. Otherwise the deadline is '
                                        'calculated in calendar hours.')

    _sql_constraints = [('time_positive', 'CHECK (time_hours > 0)', 'The time to reach must be positive.')]

    def _axd_applies(self, ticket):
        self.ensure_one()
        return ((not self.team_ids or ticket.team_id in self.team_ids)
                and (not self.type_ids or ticket.type_id in self.type_ids)
                and (not self.priority_ids or ticket.priority_id in self.priority_ids)
                and (not self.category_ids or ticket.category_id in self.category_ids)
                and (not self.company_id or not ticket.company_id or self.company_id == ticket.company_id))

    def _axd_deadline(self, ticket, start):
        """Deadline of the policy for a ticket opened at start (naive UTC)."""
        self.ensure_one()
        calendar = ticket.team_id.resource_calendar_id or ticket.company_id.resource_calendar_id
        if self.working_hours and calendar:
            start_utc = fields.Datetime.to_datetime(start)
            import pytz
            planned = calendar.plan_hours(self.time_hours, pytz.utc.localize(start_utc), compute_leaves=True)
            if planned:
                return planned.astimezone(pytz.utc).replace(tzinfo=None)
        return fields.Datetime.to_datetime(start) + timedelta(hours=self.time_hours)


class AxdTicketSla(models.Model):
    _name = 'axd.ticket.sla'
    _description = 'Helpdesk Ticket SLA'
    _order = 'deadline, id'
    _rec_name = 'policy_id'

    ticket_id = fields.Many2one('axd.ticket', 'Ticket', required=True, ondelete='cascade', index=True)
    policy_id = fields.Many2one('axd.sla.policy', 'SLA Policy', required=True, ondelete='cascade')
    stage_id = fields.Many2one(related='policy_id.stage_id', string='Target Stage')
    team_id = fields.Many2one(related='ticket_id.team_id', store=True, string='Team')
    user_id = fields.Many2one(related='ticket_id.user_id', store=True, string='Assigned To')
    company_id = fields.Many2one(related='ticket_id.company_id', store=True, string='Company')
    deadline = fields.Datetime(required=True)
    reached_date = fields.Datetime('Reached On')
    status = fields.Selection([('ongoing', 'Ongoing'), ('reached', 'Reached'), ('failed', 'Failed')],
                              default='ongoing', required=True, index=True)
    approved = fields.Boolean(readonly=True, copy=False)
    approved_by_id = fields.Many2one('res.users', 'Approved By', readonly=True, copy=False)
    approved_date = fields.Datetime(readonly=True, copy=False)
    delay_hours = fields.Float('Delay (hours)', compute='_compute_delay', store=True,
                               help='Hours between the deadline and the moment the target stage was reached. '
                                    'Negative when reached early.')

    @api.depends('deadline', 'reached_date')
    def _compute_delay(self):
        for sla in self:
            if sla.deadline and sla.reached_date:
                sla.delay_hours = round((sla.reached_date - sla.deadline).total_seconds() / 3600.0, 2)
            else:
                sla.delay_hours = 0.0

    def _axd_reach(self, when=None):
        when = when or fields.Datetime.now()
        for sla in self.filtered(lambda s: not s.reached_date):
            sla.write({'reached_date': when, 'status': 'reached' if when <= sla.deadline else 'failed'})

    def action_axd_approve(self):
        if not self.env.user.has_group('axs_helpdesk.group_leader'):
            raise UserError(_('Only team leaders and helpdesk managers can approve SLA policies.'))
        self.filtered(lambda s: not s.approved).write({
            'approved': True, 'approved_by_id': self.env.user.id, 'approved_date': fields.Datetime.now()})
        for ticket in self.mapped('ticket_id'):
            ticket.message_post(body=_('SLA approved: %s', ', '.join(self.filtered(
                lambda s: s.ticket_id == ticket).mapped('policy_id.name'))))
            if ticket.sla_ids and all(ticket.sla_ids.mapped('approved')) and not ticket.is_closed:
                stage = ticket._axd_closing_stage()
                if stage:
                    ticket.with_context(axd_skip_stage_check=True).write({'stage_id': stage.id})
        return True

    @api.model
    def _axd_cron_failed(self):
        """Ongoing SLAs past their deadline become failed."""
        late = self.search([('status', '=', 'ongoing'), ('deadline', '<', fields.Datetime.now())])
        late.write({'status': 'failed'})
        return late
