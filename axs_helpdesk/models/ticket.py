from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError, ValidationError

from .tools import get_param, param_record


class AxdStageHistory(models.Model):
    _name = 'axd.stage.history'
    _description = 'Helpdesk Stage History'
    _order = 'date desc, id desc'

    ticket_id = fields.Many2one('axd.ticket', 'Ticket', required=True, ondelete='cascade', index=True)
    stage_id = fields.Many2one('axd.stage', 'Stage', required=True, ondelete='restrict')
    previous_stage_id = fields.Many2one('axd.stage', 'From Stage', ondelete='set null')
    user_id = fields.Many2one('res.users', 'Changed By', default=lambda self: self.env.user)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    hours_in_previous = fields.Float('Hours in Previous Stage', help='Time the ticket spent in the stage it left.')


class AxdTicket(models.Model):
    _name = 'axd.ticket'
    _description = 'Helpdesk Ticket'
    _inherit = ['portal.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'priority_sequence, id desc'
    _rec_names_search = ['name', 'subject', 'partner_email']
    _mail_post_access = 'read'
    _primary_email = 'partner_email'

    name = fields.Char('Number', required=True, readonly=True, copy=False, default='/', index=True)
    subject = fields.Char(required=True, tracking=True)
    description = fields.Html()
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one('res.company', 'Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', 'Customer', tracking=True, index=True)
    partner_name = fields.Char('Customer Name', compute='_compute_partner_info', store=True, readonly=False)
    partner_email = fields.Char('Email', compute='_compute_partner_info', store=True, readonly=False)
    partner_phone = fields.Char('Phone', compute='_compute_partner_info', store=True, readonly=False)
    commercial_partner_id = fields.Many2one(related='partner_id.commercial_partner_id', store=True,
                                            string='Customer Company')
    team_id = fields.Many2one('axd.team', 'Team', tracking=True, index=True, default=lambda self: self._axd_default_team(),
                              domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    user_id = fields.Many2one('res.users', 'Assigned To', tracking=True, index=True,
                              domain=[('share', '=', False)])
    user_ids = fields.Many2many('res.users', 'axd_ticket_user_rel', 'ticket_id', 'user_id', 'Also Assigned To',
                                domain=[('share', '=', False)],
                                help='Other users working on the ticket. They see it and are notified.')
    stage_id = fields.Many2one('axd.stage', 'Stage', tracking=True, index=True, copy=False,
                               group_expand='_read_group_stage_ids', default=lambda self: self._axd_default_stage(),
                               ondelete='restrict')
    is_closed = fields.Boolean(related='stage_id.is_closed', store=True, string='Closed')
    type_id = fields.Many2one('axd.ticket.type', 'Type', tracking=True)
    subject_id = fields.Many2one('axd.subject', 'Subject Type')
    category_id = fields.Many2one('axd.category', 'Category', tracking=True)
    subcategory_id = fields.Many2one('axd.subcategory', 'Sub-category',
                                     domain="[('category_id', '=', category_id)]")
    priority_id = fields.Many2one('axd.priority', 'Priority', tracking=True,
                                  default=lambda self: self.env['axd.priority'].search([('is_default', '=', True)], limit=1))
    priority_sequence = fields.Integer(related='priority_id.sequence', store=True)
    tag_ids = fields.Many2many('axd.tag', 'axd_ticket_tag_rel', 'ticket_id', 'tag_id', 'Tags')
    product_ids = fields.Many2many('product.product', 'axd_ticket_product_rel', 'ticket_id', 'product_id',
                                   'Products')
    channel = fields.Selection([('backend', 'Backend'), ('portal', 'Portal'), ('email', 'Email')], default='backend',
                               readonly=True, copy=False)

    close_date = fields.Datetime('Closed On', readonly=True, copy=False)
    stage_date = fields.Datetime('Last Stage Change', readonly=True, copy=False, default=fields.Datetime.now)
    assign_date = fields.Datetime('Assigned On', readonly=True, copy=False)
    reply_status = fields.Selection([('customer', 'Customer Replied'), ('staff', 'Staff Replied')], 'Reply Status',
                                    readonly=True, copy=False, tracking=True)
    replied_date = fields.Datetime('Replied On', readonly=True, copy=False)
    last_staff_reply = fields.Datetime('Last Staff Reply', readonly=True, copy=False)
    last_customer_reply = fields.Datetime('Last Customer Reply', readonly=True, copy=False)
    resolution_hours = fields.Float('Resolution Time (hours)', compute='_compute_resolution', store=True,
                                    group_operator='avg')
    history_ids = fields.One2many('axd.stage.history', 'ticket_id', 'Stage History')

    sla_ids = fields.One2many('axd.ticket.sla', 'ticket_id', 'SLA')
    sla_deadline = fields.Datetime('SLA Deadline', compute='_compute_sla', store=True, index=True)
    sla_status = fields.Selection([('none', 'No SLA'), ('ongoing', 'On Track'), ('reached', 'Met'),
                                   ('failed', 'Failed')], 'SLA Status', compute='_compute_sla', store=True)
    sla_count = fields.Integer(compute='_compute_sla_count')
    alarm_sent_ids = fields.Many2many('axd.alarm', 'axd_ticket_alarm_rel', 'ticket_id', 'alarm_id', copy=False)

    rating = fields.Selection([('1', 'Very unhappy'), ('2', 'Unhappy'), ('3', 'Neutral'), ('4', 'Happy'),
                               ('5', 'Very happy')], 'Customer Rating', readonly=True, copy=False,
                              groups='axs_helpdesk.group_leader')
    rating_value = fields.Integer('Rating (1-5)', readonly=True, copy=False, group_operator='avg',
                                  groups='axs_helpdesk.group_leader')
    rating_comment = fields.Text('Customer Comment', readonly=True, copy=False, groups='axs_helpdesk.group_leader')
    rating_date = fields.Datetime('Rated On', readonly=True, copy=False, groups='axs_helpdesk.group_leader')

    merged_into_id = fields.Many2one('axd.ticket', 'Merged Into', readonly=True, copy=False)
    partner_ticket_count = fields.Integer(compute='_compute_partner_ticket_count')

    _sql_constraints = [('name_company_uniq', 'unique (name, company_id)', 'The ticket number must be unique.')]

    # ------------------------------------------------------------------ defaults and computes

    @api.model
    def _axd_default_team(self):
        company = self.env.company
        return self.env['axd.team'].search([('is_default', '=', True), ('company_id', 'in', [company.id, False])],
                                           limit=1) or self.env['axd.team'].search(
            [('company_id', 'in', [company.id, False])], limit=1)

    @api.model
    def _axd_default_stage(self):
        team_id = self.env.context.get('default_team_id')
        domain = [('is_closed', '=', False)]
        if team_id:
            domain += ['|', ('team_ids', '=', False), ('team_ids', 'in', [team_id])]
        return self.env['axd.stage'].search(domain, limit=1)

    @api.model
    def _read_group_stage_ids(self, stages, domain, order=None):
        team_id = self.env.context.get('default_team_id')
        search = [('id', 'in', stages.ids)]
        if team_id:
            search = ['|', ('id', 'in', stages.ids), '|', ('team_ids', '=', False), ('team_ids', 'in', [team_id])]
        else:
            search = ['|', ('id', 'in', stages.ids), ('fold', '=', False)]
        return stages.search(search, order='sequence, id')

    @api.depends('partner_id')
    def _compute_partner_info(self):
        from .tools import phone_of
        for ticket in self:
            if ticket.partner_id:
                ticket.partner_name = ticket.partner_id.name
                ticket.partner_email = ticket.partner_id.email
                ticket.partner_phone = phone_of(ticket.partner_id)

    @api.depends('close_date')
    def _compute_resolution(self):
        for ticket in self:
            if ticket.close_date and ticket.create_date:
                ticket.resolution_hours = round((ticket.close_date - ticket.create_date).total_seconds() / 3600.0, 2)
            else:
                ticket.resolution_hours = 0.0

    @api.depends('sla_ids.deadline', 'sla_ids.status')
    def _compute_sla(self):
        for ticket in self:
            slas = ticket.sla_ids
            ongoing = slas.filtered(lambda s: s.status == 'ongoing')
            ticket.sla_deadline = min(ongoing.mapped('deadline')) if ongoing else False
            if not slas:
                ticket.sla_status = 'none'
            elif 'failed' in slas.mapped('status'):
                ticket.sla_status = 'failed'
            elif ongoing:
                ticket.sla_status = 'ongoing'
            else:
                ticket.sla_status = 'reached'

    def _compute_sla_count(self):
        for ticket in self:
            ticket.sla_count = len(ticket.sla_ids)

    def _compute_partner_ticket_count(self):
        from .tools import group_count
        partners = self.mapped('commercial_partner_id')
        counts = group_count(self.env['axd.ticket'], [('commercial_partner_id', 'in', partners.ids)],
                             'commercial_partner_id') if partners else {}
        for ticket in self:
            ticket.partner_ticket_count = counts.get(ticket.commercial_partner_id.id, 0)

    def _compute_access_url(self):
        super()._compute_access_url()
        for ticket in self:
            ticket.access_url = '/my/ticket/%s' % ticket.id

    @api.onchange('category_id')
    def _onchange_category(self):
        if self.subcategory_id and self.subcategory_id.category_id != self.category_id:
            self.subcategory_id = False

    @api.constrains('subcategory_id', 'category_id')
    def _check_subcategory(self):
        for ticket in self:
            if ticket.subcategory_id and ticket.subcategory_id.category_id != ticket.category_id:
                raise ValidationError(_('The sub-category must belong to the category of the ticket.'))

    # ------------------------------------------------------------------ create and write

    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        for vals in vals_list:
            company_id = vals.get('company_id') or self.env.company.id
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].with_company(company_id).next_by_code('axd.ticket') or '/'
            if not vals.get('team_id'):
                team = self.with_company(company_id)._axd_default_team()
                if team:
                    vals['team_id'] = team.id
            if not vals.get('stage_id'):
                vals['stage_id'] = self.with_context(default_team_id=vals.get('team_id'))._axd_default_stage().id
            if not vals.get('user_id') and vals.get('team_id') and not self.env.context.get('axd_no_assign'):
                team = self.env['axd.team'].sudo().browse(vals['team_id'])
                user = team._axd_next_user()
                if user:
                    vals['user_id'] = user.id
                    team.last_assigned_user_id = user.id
            if vals.get('user_id'):
                vals['assign_date'] = now
            vals.setdefault('stage_date', now)
        tickets = super().create(vals_list)
        for ticket in tickets:
            self.env['axd.stage.history'].sudo().create({'ticket_id': ticket.id, 'stage_id': ticket.stage_id.id})
            if ticket.stage_id.is_closed:
                ticket.close_date = now
        tickets._axd_compute_sla_lines()
        if get_param(self.env, 'add_customer_follower'):
            for ticket in tickets.filtered('partner_id'):
                ticket.message_subscribe(partner_ids=ticket.partner_id.ids)
        if not self.env.context.get('axd_no_mail'):
            tickets._axd_mail_created()
            tickets._axd_notify_assigned(tickets.mapped('user_id') | tickets.mapped('user_ids'))
        return tickets

    def write(self, vals):
        now = fields.Datetime.now()
        if 'stage_id' in vals:
            stage = self.env['axd.stage'].browse(vals['stage_id'])
            self._axd_check_stage_move(stage)
            vals['stage_date'] = now
            vals['close_date'] = now if stage.is_closed else False
        if vals.get('user_id'):
            vals['assign_date'] = now
        previous = {ticket.id: (ticket.stage_id, ticket.stage_date, ticket.user_id | ticket.user_ids,
                                (ticket.team_id, ticket.type_id, ticket.priority_id, ticket.category_id))
                    for ticket in self}
        result = super().write(vals)
        if 'stage_id' in vals:
            History = self.env['axd.stage.history'].sudo()
            for ticket in self:
                old_stage, old_date, _users, _keys = previous[ticket.id]
                if old_stage == ticket.stage_id:
                    continue
                hours = (now - old_date).total_seconds() / 3600.0 if old_date else 0.0
                History.create({'ticket_id': ticket.id, 'stage_id': ticket.stage_id.id,
                                'previous_stage_id': old_stage.id, 'hours_in_previous': round(hours, 2)})
                ticket._axd_reach_slas()
                if ticket.stage_id.is_closed and not old_stage.is_closed and not self.env.context.get('axd_no_mail'):
                    ticket._axd_mail_feedback()
        if {'team_id', 'type_id', 'priority_id', 'category_id'} & set(vals):
            changed = self.filtered(lambda t: previous[t.id][3] != (t.team_id, t.type_id, t.priority_id,
                                                                     t.category_id))
            changed._axd_compute_sla_lines()
        if ('user_id' in vals or 'user_ids' in vals) and not self.env.context.get('axd_no_mail'):
            for ticket in self:
                new_users = (ticket.user_id | ticket.user_ids) - previous[ticket.id][2]
                if new_users:
                    ticket._axd_notify_assigned(new_users)
        return result

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault('subject', _('%s (copy)', self.subject))
        return super().copy(default)

    # ------------------------------------------------------------------ stages

    def _axd_is_manager(self):
        return self.env.su or self.env.user.has_group('axs_helpdesk.group_manager')

    def _axd_check_stage_move(self, stage):
        if self.env.context.get('axd_skip_stage_check') or self._axd_is_manager():
            return
        user_groups = self.env.user[('group_ids' if 'group_ids' in self.env.user._fields else 'groups_id')]
        if 'all_group_ids' in self.env.user._fields:
            user_groups = self.env.user.all_group_ids
        if stage.group_ids and not (stage.group_ids & user_groups):
            raise UserError(_('You are not allowed to move tickets to the stage "%s".', stage.name))
        for ticket in self:
            current = ticket.stage_id
            if current and current != stage and current.next_stage_ids and stage not in current.next_stage_ids:
                raise UserError(_('A ticket in "%(current)s" can only move to: %(allowed)s.', current=current.name,
                                  allowed=', '.join(current.next_stage_ids.mapped('name'))))

    def _axd_closing_stage(self):
        self.ensure_one()
        stage = param_record(self.env, 'auto_close_stage_id', 'axd.stage')
        if stage and stage.is_closed:
            return stage
        return self.env['axd.stage'].search([('is_closed', '=', True), '|', ('team_ids', '=', False),
                                             ('team_ids', 'in', self.team_id.ids)], limit=1)

    def _axd_next_stage(self):
        self.ensure_one()
        if self.stage_id.next_stage_ids:
            return self.stage_id.next_stage_ids.sorted(lambda s: (s.sequence, s.id))[:1]
        return self.env['axd.stage'].search([('sequence', '>', self.stage_id.sequence), '|', ('team_ids', '=', False),
                                             ('team_ids', 'in', self.team_id.ids)], order='sequence, id', limit=1)

    def action_axd_next_stage(self):
        for ticket in self:
            stage = ticket._axd_next_stage()
            if not stage:
                raise UserError(_('Ticket %s is already in the last stage.', ticket.name))
            ticket.stage_id = stage
        return True

    def action_axd_close(self):
        for ticket in self.filtered(lambda t: not t.is_closed):
            stage = ticket._axd_closing_stage()
            if not stage:
                raise UserError(_('Create a closing stage first.'))
            ticket.stage_id = stage
        return True

    def action_axd_reopen(self):
        for ticket in self.filtered('is_closed'):
            stage = self.env['axd.stage'].search([('is_closed', '=', False), '|', ('team_ids', '=', False),
                                                  ('team_ids', 'in', ticket.team_id.ids)], limit=1)
            ticket.with_context(axd_skip_stage_check=True).stage_id = stage
        return True

    def action_axd_assign_me(self):
        self.write({'user_id': self.env.user.id})
        return True

    # ------------------------------------------------------------------ SLA

    def _axd_compute_sla_lines(self):
        """Create the SLA lines that apply and remove those that no longer apply (unless already reached)."""
        policies = self.env['axd.sla.policy'].sudo().search([])
        Sla = self.env['axd.ticket.sla'].sudo()
        for ticket in self:
            applicable = policies.filtered(lambda p: p._axd_applies(ticket))
            ticket.sudo().sla_ids.filtered(lambda s: s.policy_id not in applicable and not s.reached_date).unlink()
            current = ticket.sudo().sla_ids
            start = ticket.create_date or fields.Datetime.now()
            for policy in applicable - current.mapped('policy_id'):
                Sla.create({'ticket_id': ticket.id, 'policy_id': policy.id,
                            'deadline': policy._axd_deadline(ticket, start)})
            for sla in ticket.sudo().sla_ids.filtered(lambda s: not s.reached_date and s.policy_id in applicable):
                deadline = sla.policy_id._axd_deadline(ticket, start)
                if deadline != sla.deadline:
                    sla.write({'deadline': deadline, 'status': 'ongoing'})
            ticket.sudo().alarm_sent_ids = [(5, 0, 0)]
            ticket._axd_reach_slas()

    def _axd_reach_slas(self):
        for ticket in self:
            slas = ticket.sudo().sla_ids.filtered(
                lambda s: not s.reached_date and (ticket.stage_id.is_closed
                                                  or (ticket.stage_id.sequence, ticket.stage_id.id)
                                                  >= (s.stage_id.sequence, s.stage_id.id)))
            slas._axd_reach()

    def action_axd_open_slas(self):
        action = self.env['ir.actions.act_window']._for_xml_id('axs_helpdesk.action_ticket_slas')
        action.update({'domain': [('ticket_id', 'in', self.ids)], 'context': {'create': False}})
        return action

    # ------------------------------------------------------------------ mail

    def _axd_send_template(self, xmlid, setting=None, recipients=None):
        if setting and not get_param(self.env, setting):
            return False
        template = self.env.ref(xmlid, raise_if_not_found=False)
        if not template:
            return False
        ctx = {}
        if recipients is not None:
            ctx['axd_recipients'] = ','.join(str(p) for p in recipients.ids)
        for ticket in self:
            template.sudo().with_context(**ctx).send_mail(ticket.id, force_send=False)
        return True

    def _axd_mail_created(self):
        self.filtered(lambda t: t.partner_email)._axd_send_template('axs_helpdesk.mail_ticket_new', 'mail_new')

    def _axd_notify_assigned(self, users):
        users = users.filtered(lambda u: u.partner_id.email and u != self.env.user)
        if users:
            self._axd_send_template('axs_helpdesk.mail_ticket_assigned', 'mail_assign', users.mapped('partner_id'))

    def _axd_mail_feedback(self):
        self.filtered(lambda t: t.partner_email)._axd_send_template('axs_helpdesk.mail_ticket_feedback',
                                                                    'mail_feedback')

    def _track_template(self, changes):
        res = super()._track_template(changes)
        ticket = self[0]
        if 'stage_id' in changes and ticket.stage_id.template_id and ticket.partner_email:
            res['stage_id'] = (ticket.stage_id.template_id, {
                'auto_delete_keep_log': False,
                'subtype_id': self.env['ir.model.data']._xmlid_to_res_id('mail.mt_note'),
                'email_layout_xmlid': 'mail.mail_notification_light',
            })
        return res

    def _axd_feedback_url(self):
        self.ensure_one()
        base = self.get_base_url()
        return '%s/helpdesk/feedback/%s/%s' % (base, self.id, self._portal_ensure_token())

    def _axd_portal_url(self):
        self.ensure_one()
        return '%s/my/ticket/%s?access_token=%s' % (self.get_base_url(), self.id, self._portal_ensure_token())

    def _axd_backend_url(self):
        self.ensure_one()
        return '%s/web#id=%s&model=axd.ticket&view_type=form' % (self.get_base_url(), self.id)

    def action_axd_reply(self):
        """Email composer with the reply template: a reply that includes the link to the ticket."""
        self.ensure_one()
        template = self.env.ref('axs_helpdesk.mail_ticket_reply', raise_if_not_found=False)
        ctx = {
            'default_model': 'axd.ticket', 'default_res_ids': self.ids,
            'default_template_id': template.id if template else False, 'default_composition_mode': 'comment',
            'default_email_layout_xmlid': 'mail.mail_notification_light', 'force_email': True,
            'mark_so_as_sent': False,
        }
        return {'type': 'ir.actions.act_window', 'res_model': 'mail.compose.message', 'view_mode': 'form',
                'views': [(False, 'form')], 'target': 'new', 'context': ctx, 'name': _('Reply to Customer')}

    def action_axd_send_ticket(self):
        """Email the ticket summary with its PDF to the customer."""
        self.ensure_one()
        action = self.action_axd_reply()
        template = self.env.ref('axs_helpdesk.mail_ticket_summary', raise_if_not_found=False)
        action['context']['default_template_id'] = template.id if template else False
        action['name'] = _('Send Ticket')
        return action

    def action_axd_whatsapp(self):
        self.ensure_one()
        if not get_param(self.env, 'whatsapp'):
            raise UserError(_('WhatsApp messages are turned off in the helpdesk settings.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'axd.whatsapp.wizard', 'view_mode': 'form',
                'views': [(False, 'form')], 'target': 'new', 'name': _('Send by WhatsApp'),
                'context': {'default_ticket_id': self.id}}

    def message_post(self, **kwargs):
        message = super().message_post(**kwargs)
        if self.env.context.get('axd_no_reply_tracking') or len(self) != 1:
            return message
        if message.message_type not in ('comment', 'email') or (message.subtype_id and message.subtype_id.internal):
            return message
        author = message.author_id
        staff = author and any(not user.share for user in author.with_context(active_test=False).user_ids)
        now = fields.Datetime.now()
        values = {'replied_date': now}
        if staff:
            values.update(reply_status='staff', last_staff_reply=now)
            stage = param_record(self.env, 'staff_reply_stage_id', 'axd.stage')
        else:
            values.update(reply_status='customer', last_customer_reply=now)
            stage = param_record(self.env, 'customer_reply_stage_id', 'axd.stage')
            if self.is_closed and stage:
                values['close_date'] = False
        if stage and stage != self.stage_id:
            values['stage_id'] = stage.id
        self.sudo().with_context(axd_skip_stage_check=True, axd_no_reply_tracking=True).write(values)
        return message

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """Ticket created from an incoming email (team alias)."""
        values = dict(custom_values or {})
        email_from = msg_dict.get('email_from') or ''
        emails = tools.email_split(email_from)
        partner = self.env['res.partner']
        if emails:
            partner = partner.search([('email', '=ilike', emails[0])], limit=1)
        name = tools.parse_contact_from_email(email_from)[0] if hasattr(tools, 'parse_contact_from_email') else ''
        values.update({
            'subject': msg_dict.get('subject') or _('No subject'),
            'description': msg_dict.get('body'),
            'channel': 'email',
            'partner_id': partner.id or values.get('partner_id'),
        })
        if not partner and emails:
            values.update(partner_email=emails[0], partner_name=name or emails[0])
        ticket = super(AxdTicket, self.with_context(axd_no_reply_tracking=True)).message_new(msg_dict,
                                                                                            custom_values=values)
        return ticket

    # ------------------------------------------------------------------ feedback

    def _axd_set_rating(self, value, comment):
        self.ensure_one()
        value = int(value)
        if value < 1 or value > 5:
            raise ValidationError(_('The rating must be between 1 and 5.'))
        self.sudo().write({'rating': str(value), 'rating_value': value, 'rating_comment': comment or False,
                           'rating_date': fields.Datetime.now()})
        label = dict(self.sudo()._fields['rating']._description_selection(self.env))[str(value)]
        self.sudo().message_post(body=_('Customer rating: %(value)s / 5 (%(label)s)', value=value, label=label)
                                 + (('<br/>' + tools.html_escape(comment)) if comment else ''),
                                 subtype_xmlid='mail.mt_note', author_id=self.partner_id.id or None)

    # ------------------------------------------------------------------ scheduled actions

    @api.model
    def _axd_cron_auto_close(self):
        """Close tickets waiting for the customer longer than the configured number of days."""
        if not get_param(self.env, 'auto_close'):
            return self.browse()
        days = max(get_param(self.env, 'auto_close_days'), 1)
        limit = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        tickets = self.search([('is_closed', '=', False), ('reply_status', '=', 'staff'),
                               ('last_staff_reply', '<', limit)])
        for ticket in tickets:
            stage = ticket._axd_closing_stage()
            if stage:
                ticket.with_context(axd_skip_stage_check=True).stage_id = stage
                ticket.message_post(body=_('Closed automatically: no reply from the customer for %s days.', days),
                                    subtype_xmlid='mail.mt_note')
        return tickets

    # ------------------------------------------------------------------ smart buttons

    def action_axd_partner_tickets(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('axs_helpdesk.action_tickets')
        action.update({'name': _('Tickets of %s', self.commercial_partner_id.display_name),
                       'domain': [('commercial_partner_id', '=', self.commercial_partner_id.id)], 'context': {}})
        return action

    def _get_report_base_filename(self):
        self.ensure_one()
        return 'Ticket %s' % self.name
