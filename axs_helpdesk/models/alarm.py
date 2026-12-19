from datetime import timedelta

from odoo import _, api, fields, models

from .tools import notify_popup


class AxdAlarm(models.Model):
    _name = 'axd.alarm'
    _description = 'Helpdesk Ticket Alarm'
    _order = 'duration_minutes desc, id'

    name = fields.Char(compute='_compute_name', store=True, readonly=False)
    active = fields.Boolean(default=True)
    alarm_type = fields.Selection([('email', 'Email'), ('popup', 'Pop-up')], 'Type', default='popup', required=True)
    duration = fields.Integer('Remind Before', default=1, required=True)
    interval = fields.Selection([('minutes', 'Minutes'), ('hours', 'Hours'), ('days', 'Days')], default='hours',
                                required=True)
    duration_minutes = fields.Integer(compute='_compute_minutes', store=True)
    team_ids = fields.Many2many('axd.team', 'axd_alarm_team_rel', 'alarm_id', 'team_id', 'Teams',
                                help='Teams whose tickets get this reminder. Leave empty for every team.')

    _sql_constraints = [('duration_positive', 'CHECK (duration > 0)', 'The reminder time must be positive.')]

    @api.depends('duration', 'interval')
    def _compute_minutes(self):
        factor = {'minutes': 1, 'hours': 60, 'days': 1440}
        for alarm in self:
            alarm.duration_minutes = alarm.duration * factor.get(alarm.interval, 60)

    @api.depends('duration', 'interval', 'alarm_type')
    def _compute_name(self):
        labels = dict(self._fields['interval']._description_selection(self.env))
        types = dict(self._fields['alarm_type']._description_selection(self.env))
        for alarm in self:
            alarm.name = _('%(type)s %(duration)s %(interval)s before the SLA deadline', type=types.get(
                alarm.alarm_type), duration=alarm.duration, interval=(labels.get(alarm.interval) or '').lower())

    @api.model
    def _axd_cron_alarms(self):
        """Send the reminders that are due, once per ticket and alarm."""
        self.env['axd.ticket.sla']._axd_cron_failed()
        now = fields.Datetime.now()
        Ticket = self.env['axd.ticket']
        sent = Ticket
        template = self.env.ref('axs_helpdesk.mail_ticket_alarm', raise_if_not_found=False)
        for alarm in self.search([]):
            limit = now + timedelta(minutes=alarm.duration_minutes)
            domain = [('is_closed', '=', False), ('sla_deadline', '!=', False), ('sla_deadline', '>', now),
                      ('sla_deadline', '<=', limit), ('alarm_sent_ids', 'not in', alarm.ids)]
            if alarm.team_ids:
                domain.append(('team_id', 'in', alarm.team_ids.ids))
            for ticket in Ticket.search(domain):
                users = (ticket.user_id | ticket.user_ids) or ticket.team_id.leader_id
                if alarm.alarm_type == 'email' and template and users:
                    template.with_context(axd_recipients=','.join(str(p) for p in users.partner_id.ids)) \
                        .sudo().send_mail(ticket.id, force_send=False)
                elif users:
                    notify_popup(self.env, users, _('Ticket %s is due soon', ticket.name),
                                 _('%(subject)s: SLA deadline %(deadline)s (UTC)', subject=ticket.subject,
                                   deadline=fields.Datetime.to_string(ticket.sla_deadline)[:16]))
                ticket.alarm_sent_ids = [(4, alarm.id)]
                sent |= ticket
        return sent
