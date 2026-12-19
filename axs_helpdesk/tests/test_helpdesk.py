import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields, http
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged

from odoo.addons.axs_helpdesk.models.tools import groups_field, set_param

MAIL = """Return-Path: <carla@example.com>
To: {to}
From: Carla Customer <carla@example.com>
Subject: {subject}
Message-ID: <{msgid}@example.com>
{extra}Content-Type: text/plain; charset="utf-8"

{body}
"""


@tagged('post_install', '-at_install', 'axs_helpdesk')
class TestHelpdesk(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True))
        for key, value in (('auto_close', 'False'), ('auto_close_days', '7'), ('add_customer_follower', 'True'),
                           ('portal_attachment_mb', '1'), ('portal_close', 'True'), ('mail_new', 'True'),
                           ('mail_assign', 'True'), ('mail_feedback', 'True'), ('whatsapp', 'True')):
            set_param(cls.env, key, value)
        set_param(cls.env, 'customer_reply_stage_id', str(cls.env.ref('axs_helpdesk.stage_in_progress').id))
        set_param(cls.env, 'staff_reply_stage_id', str(cls.env.ref('axs_helpdesk.stage_waiting').id))
        set_param(cls.env, 'auto_close_stage_id', str(cls.env.ref('axs_helpdesk.stage_solved').id))
        field = groups_field(cls.env)
        Users = cls.env['res.users'].with_context(no_reset_password=True)

        def user(login, group, name):
            return Users.create({'name': name, 'login': login, 'password': login + '_pw1', 'email': login + '@example.com',
                                 field: [(6, 0, [cls.env.ref(group).id])]})
        cls.manager = user('axd_manager', 'axs_helpdesk.group_manager', 'Mona Manager')
        cls.leader = user('axd_leader', 'axs_helpdesk.group_leader', 'Leo Leader')
        cls.agent = user('axd_agent', 'axs_helpdesk.group_user', 'Ana Agent')
        cls.agent2 = user('axd_agent2', 'axs_helpdesk.group_user', 'Bob Agent')
        cls.outsider = user('axd_outsider', 'axs_helpdesk.group_user', 'Otto Outsider')
        cls.portal = user('axd_portal', 'base.group_portal', 'Carla Customer')
        cls.portal2 = user('axd_portal2', 'base.group_portal', 'Dan Stranger')
        cls.customer = cls.portal.partner_id
        cls.customer.write({'email': 'carla@example.com', 'phone': '+971 50 123 4567'})
        cls.team = cls.env['axd.team'].create({'name': 'Support QA', 'leader_id': cls.leader.id,
                                               'member_ids': [(6, 0, (cls.agent | cls.agent2).ids)],
                                               'alias_name': 'axd-support-qa'})
        cls.other_team = cls.env['axd.team'].create({'name': 'Billing QA', 'member_ids': [(6, 0, cls.outsider.ids)]})
        cls.stage_new = cls.env.ref('axs_helpdesk.stage_new')
        cls.stage_progress = cls.env.ref('axs_helpdesk.stage_in_progress')
        cls.stage_waiting = cls.env.ref('axs_helpdesk.stage_waiting')
        cls.stage_solved = cls.env.ref('axs_helpdesk.stage_solved')
        cls.urgent = cls.env.ref('axs_helpdesk.priority_urgent')
        cls.normal = cls.env.ref('axs_helpdesk.priority_normal')

    def _flush_tracking(self):
        self.env.flush_all()
        self.env.cr.precommit.run()

    def _ticket(self, **values):
        values.setdefault('subject', 'Printer offline')
        values.setdefault('partner_id', self.customer.id)
        values.setdefault('team_id', self.team.id)
        return self.env['axd.ticket'].create(values)

    # ------------------------------------------------------------------ creation and assignment

    def test_create_defaults_and_mails(self):
        ticket = self._ticket(user_id=self.agent.id)
        self.assertTrue(ticket.name.startswith('HD/'))
        self.assertEqual((ticket.stage_id, ticket.priority_id), (self.stage_new, self.normal))
        self.assertEqual(ticket.partner_email, 'carla@example.com')
        self.assertIn(self.customer, ticket.message_partner_ids, 'the customer follows the ticket')
        mails = self.env['mail.mail'].search([('model', '=', 'axd.ticket'), ('res_id', '=', ticket.id)])
        subjects = mails.mapped('subject')
        self.assertTrue(any('We received your request' in s for s in subjects), subjects)
        self.assertTrue(any('assigned to you' in s for s in subjects), subjects)
        self.assertEqual(len(ticket.history_ids), 1)
        default = self.env['axd.ticket'].create({'subject': 'No team'})
        self.assertEqual(default.team_id, self.env['axd.ticket']._axd_default_team())

    def test_assignment_methods(self):
        self.team.assign_method = 'round_robin'
        users = [self._ticket().user_id for _i in range(4)]
        self.assertEqual(len(set(users)), 2)
        self.assertNotEqual(users[0], users[1])
        self.assertEqual(users[0], users[2])
        self.team.assign_method = 'balanced'
        self.env['axd.ticket'].search([('user_id', '=', self.agent.id)]).write({'stage_id': self.stage_solved.id})
        self.assertEqual(self._ticket().user_id, self.agent, 'the member with the fewest open tickets')
        self.team.assign_method = 'manual'
        self.assertFalse(self._ticket().user_id)

    # ------------------------------------------------------------------ stages and replies

    def test_stages_history_and_feedback(self):
        ticket = self._ticket(user_id=self.agent.id)
        ticket.stage_date = fields.Datetime.now() - timedelta(hours=3)
        self._flush_tracking()  # creation and stage change happen in separate requests
        ticket.with_user(self.agent).action_axd_next_stage()
        self._flush_tracking()
        self.assertEqual(ticket.stage_id, self.stage_progress)
        line = ticket.history_ids.filtered(lambda h: h.stage_id == self.stage_progress)
        self.assertAlmostEqual(line.hours_in_previous, 3.0, delta=0.1)
        self.assertTrue(self.env['mail.message'].search([('res_id', '=', ticket.id), ('model', '=', 'axd.ticket'),
                                                         ('subject', 'ilike', 'working on your request')]),
                        'stage email template')
        ticket.with_user(self.agent).action_axd_close()
        self.assertTrue(ticket.is_closed and ticket.close_date)
        self.assertGreaterEqual(ticket.resolution_hours, 0)
        self.assertTrue(self.env['mail.mail'].search([('res_id', '=', ticket.id), ('model', '=', 'axd.ticket'),
                                                      ('subject', 'ilike', 'How did we do')]))
        ticket.with_user(self.agent).action_axd_reopen()
        self.assertFalse(ticket.is_closed or ticket.close_date)
        # restrictions
        self.stage_solved.group_ids = [(6, 0, self.env.ref('axs_helpdesk.group_leader').ids)]
        with self.assertRaises(UserError):
            ticket.with_user(self.agent).write({'stage_id': self.stage_solved.id})
        ticket.with_user(self.leader).write({'stage_id': self.stage_solved.id})
        self.stage_solved.group_ids = False
        self.stage_new.next_stage_ids = [(6, 0, self.stage_progress.ids)]
        fresh = self._ticket(user_id=self.agent.id)
        with self.assertRaises(UserError):
            fresh.with_user(self.agent).write({'stage_id': self.stage_waiting.id})
        fresh.with_user(self.manager).write({'stage_id': self.stage_waiting.id})
        self.assertEqual(fresh.stage_id, self.stage_waiting, 'managers move tickets freely')

    def test_reply_tracking(self):
        ticket = self._ticket(user_id=self.agent.id)
        ticket.with_user(self.agent).message_post(body='Internal check', subtype_xmlid='mail.mt_note')
        self.assertFalse(ticket.reply_status, 'notes are not replies')
        ticket.with_user(self.agent).message_post(body='Please restart it', message_type='comment',
                                                  subtype_xmlid='mail.mt_comment')
        self.assertEqual((ticket.reply_status, ticket.stage_id), ('staff', self.stage_waiting))
        self.assertTrue(ticket.last_staff_reply and ticket.replied_date)
        # the portal chatter posts as superuser, with the customer as author
        ticket.sudo().message_post(body='Still offline', message_type='comment', subtype_xmlid='mail.mt_comment',
                                   author_id=self.customer.id)
        self.assertEqual((ticket.reply_status, ticket.stage_id), ('customer', self.stage_progress))
        self.assertTrue(ticket.last_customer_reply)

    def test_auto_close(self):
        ticket = self._ticket(user_id=self.agent.id)
        ticket.with_user(self.agent).message_post(body='Done?', message_type='comment', subtype_xmlid='mail.mt_comment')
        ticket.last_staff_reply = fields.Datetime.now() - timedelta(days=9)
        self.assertFalse(self.env['axd.ticket']._axd_cron_auto_close(), 'off by default')
        set_param(self.env, 'auto_close', 'True')
        closed = self.env['axd.ticket']._axd_cron_auto_close()
        self.assertIn(ticket, closed)
        self.assertEqual(ticket.stage_id, self.stage_solved)
        recent = self._ticket()
        recent.with_user(self.agent).message_post(body='Hi', message_type='comment', subtype_xmlid='mail.mt_comment')
        self.assertNotIn(recent, self.env['axd.ticket']._axd_cron_auto_close())

    # ------------------------------------------------------------------ SLA and alarms

    def test_sla(self):
        self.env['axd.sla.policy'].search([]).write({'active': False})
        policy = self.env['axd.sla.policy'].create({'name': 'Urgent in 4h', 'team_ids': [(6, 0, self.team.ids)],
                                                    'priority_ids': [(6, 0, self.urgent.ids)],
                                                    'stage_id': self.stage_progress.id, 'time_hours': 4,
                                                    'working_hours': False})
        normal = self._ticket()
        self.assertEqual(normal.sla_status, 'none')
        ticket = self._ticket(priority_id=self.urgent.id, user_id=self.agent.id)
        self.assertEqual(len(ticket.sla_ids), 1)
        self.assertEqual(ticket.sla_status, 'ongoing')
        self.assertAlmostEqual((ticket.sla_deadline - ticket.create_date).total_seconds(), 4 * 3600, delta=60)
        normal.priority_id = self.urgent
        self.assertEqual(normal.sla_ids.policy_id, policy, 'recomputed when the priority changes')
        normal.priority_id = self.normal
        self.assertFalse(normal.sla_ids, 'removed when it no longer applies')
        # working hours: 4 working hours from a Saturday end on Monday
        policy.working_hours = True
        values = {'name': 'QA working hours'}
        if 'tz' in self.env['resource.calendar']._fields:
            values['tz'] = 'UTC'
        calendar = self.env['resource.calendar'].create(values)
        self.team.resource_calendar_id = calendar
        saturday = fields.Datetime.to_datetime('2026-12-12 10:00:00')
        deadline = policy._axd_deadline(ticket, saturday)
        self.assertEqual(deadline.weekday(), 0, deadline)
        # reached, failed and approval
        ticket.with_user(self.agent).write({'stage_id': self.stage_progress.id})
        self.assertEqual((ticket.sla_ids.status, ticket.sla_status), ('reached', 'reached'))
        late = self._ticket(priority_id=self.urgent.id)
        late.sla_ids.deadline = fields.Datetime.now() - timedelta(hours=1)
        self.env['axd.ticket.sla']._axd_cron_failed()
        self.assertEqual(late.sla_status, 'failed')
        with self.assertRaises(UserError):
            ticket.sla_ids.with_user(self.agent).action_axd_approve()
        ticket.sla_ids.with_user(self.leader).action_axd_approve()
        self.assertTrue(ticket.sla_ids.approved)
        self.assertEqual(ticket.stage_id, self.stage_solved, 'all policies approved: the ticket is done')
        self.assertEqual(self.team.sla_policy_count, 1)

    def test_alarms(self):
        self.env['axd.sla.policy'].search([]).write({'active': False})
        self.env['axd.alarm'].search([]).write({'active': False})
        popup = self.env['axd.alarm'].create({'alarm_type': 'popup', 'duration': 2, 'interval': 'hours'})
        email = self.env['axd.alarm'].create({'alarm_type': 'email', 'duration': 1, 'interval': 'days',
                                              'team_ids': [(6, 0, self.team.ids)]})
        self.assertIn('2 hours before', popup.name)
        self.env['axd.sla.policy'].create({'name': 'All in 1h', 'stage_id': self.stage_progress.id, 'time_hours': 1,
                                           'working_hours': False, 'team_ids': [(6, 0, self.team.ids)]})
        ticket = self._ticket(user_id=self.agent.id)
        sent = []
        with patch.object(type(self.env['bus.bus']), '_sendone', lambda bus, target, kind, payload: sent.append((target, kind, payload))):
            due = self.env['axd.alarm']._axd_cron_alarms()
        self.assertIn(ticket, due)
        self.assertEqual(ticket.alarm_sent_ids, popup | email)
        self.assertTrue(any(target == self.agent.partner_id and kind == 'simple_notification' for target, kind, _p in sent))
        self.assertTrue(self.env['mail.mail'].search([('res_id', '=', ticket.id), ('model', '=', 'axd.ticket'),
                                                      ('subject', 'ilike', 'is due soon')]))
        with patch.object(type(self.env['bus.bus']), '_sendone', lambda *a: None):
            self.assertNotIn(ticket, self.env['axd.alarm']._axd_cron_alarms(), 'once per ticket and alarm')

    # ------------------------------------------------------------------ wizards

    def test_merge(self):
        first = self._ticket(subject='Cannot log in', user_id=self.agent.id, description='<p>First</p>')
        second = self._ticket(subject='Login fails again', description='<p>Second</p>',
                              tag_ids=[(0, 0, {'name': 'login-qa'})])
        second.message_post(body='Second conversation', message_type='comment', subtype_xmlid='mail.mt_note')
        wizard = self.env['axd.merge'].with_context(active_model='axd.ticket', active_ids=(first | second).ids).create({})
        self.assertEqual(wizard.target_id, first)
        wizard.action_merge()
        self.assertFalse(second.active)
        self.assertEqual(second.merged_into_id, first)
        self.assertIn('Second', first.description)
        self.assertIn('login-qa', first.tag_ids.mapped('name'))
        self.assertTrue(any('Second conversation' in (m.body or '') for m in first.message_ids))

    def test_mass_update(self):
        tickets = self._ticket() | self._ticket()
        tag = self.env['axd.tag'].create({'name': 'mass-qa'})
        wizard = self.env['axd.mass.update'].with_context(active_model='axd.ticket', active_ids=tickets.ids).create({
            'user_id': self.agent2.id, 'priority_id': self.urgent.id, 'tag_ids': [(6, 0, tag.ids)], 'note': 'Bulk'})
        wizard.action_apply()
        self.assertEqual(set(tickets.mapped('user_id')), {self.agent2})
        self.assertEqual(set(tickets.mapped('priority_id')), {self.urgent})
        self.assertTrue(all(tag in t.tag_ids for t in tickets))
        with self.assertRaises(UserError):
            self.env['axd.mass.update'].with_context(active_model='axd.ticket', active_ids=tickets.ids).create({}).action_apply()

    def test_whatsapp(self):
        self.agent.axd_whatsapp_signature = 'Ana, Support'
        ticket = self._ticket(user_id=self.agent.id)
        action = ticket.with_user(self.agent).action_axd_whatsapp()
        wizard = self.env['axd.whatsapp.wizard'].with_user(self.agent).with_context(action['context']).create({})
        self.assertEqual(wizard.phone, '+971 50 123 4567')
        self.assertIn('Ana, Support', wizard.message)
        self.assertIn(ticket.name, wizard.message)
        url = wizard.action_send()['url']
        self.assertTrue(url.startswith('https://wa.me/971501234567?text='))
        self.assertTrue(any('WhatsApp message' in (m.body or '') for m in ticket.message_ids))
        nophone = self._ticket(partner_id=self.portal2.partner_id.id)
        with self.assertRaises(UserError):
            self.env['axd.whatsapp.wizard'].with_context(default_ticket_id=nophone.id).create({})
        set_param(self.env, 'whatsapp', 'False')
        with self.assertRaises(UserError):
            ticket.action_axd_whatsapp()

    def test_reply_and_send_actions(self):
        ticket = self._ticket()
        action = ticket.action_axd_reply()
        self.assertEqual(action['res_model'], 'mail.compose.message')
        self.assertEqual(action['context']['default_template_id'], self.env.ref('axs_helpdesk.mail_ticket_reply').id)
        composer = self.env['mail.compose.message'].with_context(action['context']).create({})
        if hasattr(composer, '_onchange_template_id_wrapper'):
            composer._onchange_template_id_wrapper()  # Odoo 16 applies the template in the form
        self.assertIn('Re: [%s]' % ticket.name, composer.subject)
        self.assertIn('/my/ticket/%s' % ticket.id, composer.body)
        composer._action_send_mail() if hasattr(composer, '_action_send_mail') else composer.action_send_mail()
        self.assertEqual(ticket.reply_status, 'staff', 'a reply sent from the composer counts as a staff reply')
        self.assertEqual(ticket.action_axd_send_ticket()['context']['default_template_id'],
                         self.env.ref('axs_helpdesk.mail_ticket_summary').id)
        pdf = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'axs_helpdesk.action_report_ticket', ticket.ids)[0]
        self.assertTrue(pdf.startswith(b'%PDF'))

    # ------------------------------------------------------------------ incoming email

    def test_incoming_email(self):
        alias = self.team.alias_id
        if 'alias_domain_id' in alias._fields:
            # Odoo 17 and later: alias domains are records
            if not alias.alias_domain_id:
                domain = self.env['mail.alias.domain'].search([], limit=1) or \
                    self.env['mail.alias.domain'].create({'name': 'example.com'})
                alias.alias_domain_id = domain
            to = alias.alias_full_name
        else:
            self.env['ir.config_parameter'].sudo().set_param('mail.catchall.domain', 'example.com')
            to = '%s@example.com' % alias.alias_name
        self.env['mail.thread'].message_process(None, MAIL.format(to=to, subject='Router keeps rebooting',
                                                                  msgid='axd-qa-1', extra='', body='It reboots every hour.'))
        ticket = self.env['axd.ticket'].search([('subject', '=', 'Router keeps rebooting')])
        self.assertEqual(len(ticket), 1)
        self.assertEqual((ticket.team_id, ticket.partner_id, ticket.channel), (self.team, self.customer, 'email'))
        self.env['mail.thread'].message_process(None, MAIL.format(
            to=to, subject='Re: Router keeps rebooting', msgid='axd-qa-2',
            extra='In-Reply-To: <axd-qa-1@example.com>\n', body='Now every minute.'))
        self.assertEqual(ticket.reply_status, 'customer')
        self.assertEqual(len(self.env['axd.ticket'].search([('subject', 'ilike', 'Router keeps rebooting')])), 1)

    # ------------------------------------------------------------------ security

    def test_access_rules(self):
        mine = self._ticket(user_id=self.agent.id)
        unassigned = self.env['axd.ticket'].with_context(axd_no_assign=True).create(
            {'subject': 'Nobody yet', 'team_id': self.team.id, 'partner_id': self.customer.id})
        colleague = self._ticket(user_id=self.agent2.id)
        other = self._ticket(team_id=self.other_team.id, user_id=self.outsider.id)
        stranger = self._ticket(partner_id=self.portal2.partner_id.id)
        Ticket = self.env['axd.ticket']
        seen = Ticket.with_user(self.agent).search([])
        self.assertIn(mine, seen)
        self.assertIn(unassigned, seen)
        self.assertNotIn(colleague, seen)
        self.assertNotIn(other, seen)
        seen = Ticket.with_user(self.leader).search([])
        self.assertTrue((mine | unassigned | colleague) <= seen)
        self.assertNotIn(other, seen)
        self.assertTrue((mine | other | stranger) <= Ticket.with_user(self.manager).search([]))
        seen = Ticket.with_user(self.portal).search([])
        self.assertIn(mine, seen)
        self.assertNotIn(stranger, seen)
        with self.assertRaises(AccessError):
            colleague.with_user(self.agent).read(['subject'])
        with self.assertRaises(AccessError):
            mine.with_user(self.portal).write({'subject': 'changed'})
        mine._axd_set_rating(2, 'Slow answer')
        with self.assertRaises(AccessError):
            mine.with_user(self.agent).read(['rating_comment'])
        self.assertEqual(mine.with_user(self.leader).rating_comment, 'Slow answer')
        with self.assertRaises(AccessError):
            self.env['axd.stage'].with_user(self.agent).create({'name': 'Nope'})

    def test_dashboard(self):
        self._ticket(user_id=self.agent.id)
        self._ticket(team_id=self.other_team.id, user_id=self.outsider.id)
        data = self.env['axd.dashboard'].with_user(self.manager).axd_data('month')
        cards = {c['key']: c['value'] for c in data['cards']}
        self.assertGreaterEqual(cards['open'], 2)
        self.assertIn('rating', cards)
        self.assertTrue(data['manager'])
        agent = self.env['axd.dashboard'].with_user(self.agent).axd_data('week')
        self.assertNotIn('rating', {c['key'] for c in agent['cards']})
        self.assertEqual({u['id'] for u in agent['users']} - {False}, {self.agent.id}, 'agents see their own workload')
        team = self.env['axd.dashboard'].with_user(self.manager).axd_data('year', self.other_team.id)
        self.assertEqual({c['key']: c['value'] for c in team['cards']}['open'],
                         self.env['axd.ticket'].search_count([('team_id', '=', self.other_team.id), ('is_closed', '=', False)]))
        with self.assertRaises(AccessError):
            self.env['axd.dashboard'].with_user(self.portal).axd_data()

    def test_settings(self):
        settings = self.env['res.config.settings'].create({})
        self.assertEqual((settings.axd_mail_new, settings.axd_customer_reply_stage_id), (True, self.stage_progress))
        settings.write({'axd_mail_new': False, 'axd_auto_close': True, 'axd_auto_close_days': 3,
                        'axd_portal_attachment_mb': 0, 'axd_customer_reply_stage_id': False})
        settings.execute()
        again = self.env['res.config.settings'].create({})
        self.assertEqual((again.axd_mail_new, again.axd_auto_close, again.axd_auto_close_days,
                          again.axd_portal_attachment_mb, again.axd_customer_reply_stage_id),
                         (False, True, 3, 0.0, self.env['axd.stage']))
        ticket = self._ticket()
        self.assertFalse(self.env['mail.mail'].search([('res_id', '=', ticket.id), ('model', '=', 'axd.ticket'),
                                                       ('subject', 'ilike', 'We received your request')]))

    # ------------------------------------------------------------------ portal

    def _csrf(self):
        if callable(getattr(type(self), 'csrf_token', None)):
            return self.csrf_token()  # Odoo 20
        return http.Request.csrf_token(self)

    def test_portal(self):
        mine = self._ticket(subject='Portal visible ticket')
        stranger = self._ticket(subject='Hidden ticket', partner_id=self.portal2.partner_id.id)
        category = self.env['axd.category'].create({'name': 'Hardware QA', 'subcategory_ids': [(0, 0, {'name': 'Printers QA'})]})
        self.authenticate('axd_portal', 'axd_portal_pw1')
        home = self.url_open('/my/home').text
        self.assertIn('/my/tickets/new', home)
        page = self.url_open('/my/tickets').text
        self.assertIn('Portal visible ticket', page)
        self.assertNotIn('Hidden ticket', page)
        self.assertIn('Portal visible ticket', self.url_open('/my/tickets?groupby=stage&filterby=open&search=visible').text)
        self.assertIn('Portal visible ticket', self.url_open('/my/ticket/%s' % mine.id).text)
        self.assertNotIn('Hidden ticket', self.url_open('/my/ticket/%s' % stranger.id).text)
        pdf = self.url_open('/my/ticket/%s?report_type=pdf&download=true' % mine.id)
        self.assertEqual(pdf.headers.get('Content-Type'), 'application/pdf')
        # new ticket with an attachment, and the size limit
        response = self.url_open('/my/tickets/new', data={
            'subject': 'Screen flickers', 'description': 'Since the update', 'category_id': str(category.id),
            'subcategory_id': str(category.subcategory_ids.id), 'csrf_token': self._csrf()},
            files={'attachments': ('screen.txt', b'log line', 'text/plain')})
        self.assertEqual(response.status_code, 200)
        created = self.env['axd.ticket'].search([('subject', '=', 'Screen flickers')])
        self.assertEqual((created.partner_id, created.channel, created.subcategory_id),
                         (self.customer, 'portal', category.subcategory_ids))
        self.assertTrue(self.env['ir.attachment'].search([('res_model', '=', 'axd.ticket'), ('res_id', '=', created.id)]))
        self.assertIn('was created', response.text)
        big = self.url_open('/my/tickets/new', data={'subject': 'Too big', 'csrf_token': self._csrf()},
                            files={'attachments': ('big.bin', b'0' * (1024 * 1024 + 10), 'application/octet-stream')})
        self.assertIn('larger than', big.text)
        self.assertFalse(self.env['axd.ticket'].search([('subject', '=', 'Too big')]))
        # close and reopen
        self.url_open('/my/ticket/%s/close' % created.id, data={'csrf_token': self._csrf()})
        self.assertTrue(created.is_closed)
        self.url_open('/my/ticket/%s/reopen' % created.id, data={'csrf_token': self._csrf()})
        self.assertFalse(created.is_closed)
        # chatter post from the portal counts as a customer reply
        created.sudo().message_post(body='More details', message_type='comment', subtype_xmlid='mail.mt_comment',
                                    author_id=self.customer.id)
        self.assertEqual(created.reply_status, 'customer')

    def test_feedback_page(self):
        ticket = self._ticket()
        ticket.action_axd_close()
        token = ticket._portal_ensure_token()
        self.authenticate(None, None)
        self.assertEqual(self.url_open('/helpdesk/feedback/%s/wrong-token' % ticket.id).status_code, 404)
        page = self.url_open('/helpdesk/feedback/%s/%s?rating=5' % (ticket.id, token)).text
        self.assertIn('How satisfied are you', page)
        response = self.url_open('/helpdesk/feedback/%s/%s' % (ticket.id, token),
                                 data={'rating': '4', 'comment': 'Quick and friendly', 'csrf_token': self._csrf()})
        self.assertIn('Thank you for your feedback', response.text)
        self.assertEqual((ticket.sudo().rating_value, ticket.sudo().rating_comment), (4, 'Quick and friendly'))
        self.assertEqual(self.partner_tickets(), self.customer.axd_ticket_count)

    def partner_tickets(self):
        return self.env['axd.ticket'].search_count([('commercial_partner_id', '=', self.customer.id)])
