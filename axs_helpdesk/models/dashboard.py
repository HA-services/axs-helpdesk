from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .tools import group_avg, group_count

PERIODS = {'week': 7, 'month': 30, 'quarter': 90, 'year': 365}


class AxdDashboard(models.AbstractModel):
    _name = 'axd.dashboard'
    _description = 'Helpdesk Dashboard'

    @api.model
    def axd_data(self, period='month', team_id=False, user_id=False):
        """All the figures of the dashboard in one call. Record rules apply: users see their tickets, team leaders
        the tickets of their teams and managers every ticket."""
        user = self.env.user
        if not user.has_group('axs_helpdesk.group_user'):
            raise AccessError(_('Only helpdesk users can open the dashboard.'))
        leader = user.has_group('axs_helpdesk.group_leader')
        Ticket = self.env['axd.ticket']
        now = fields.Datetime.now()
        days = PERIODS.get(period, 30)
        start = now - timedelta(days=days)
        previous_start = start - timedelta(days=days)
        scope = []
        if team_id:
            scope.append(('team_id', '=', int(team_id)))
        if user_id:
            scope.append(('user_id', '=', int(user_id)))
        open_domain = scope + [('is_closed', '=', False)]

        def count(domain):
            return Ticket.search_count(scope + domain)

        def change(current, before):
            if not before:
                return None
            return round((current - before) * 100.0 / before, 1)

        new_now = count([('create_date', '>=', start)])
        new_before = count([('create_date', '>=', previous_start), ('create_date', '<', start)])
        closed_now = count([('close_date', '>=', start)])
        closed_before = count([('close_date', '>=', previous_start), ('close_date', '<', start)])
        resolution = group_avg(Ticket, scope + [('close_date', '>=', start)], 'company_id', 'resolution_hours')
        res_total = sum(avg * n for avg, n in resolution.values())
        res_count = sum(n for _avg, n in resolution.values())
        cards = [
            {'key': 'open', 'label': _('Open tickets'), 'value': count([('is_closed', '=', False)]), 'change': None,
             'domain': open_domain},
            {'key': 'unassigned', 'label': _('Unassigned'), 'value': count([('is_closed', '=', False),
                                                                             ('user_id', '=', False)]),
             'change': None, 'domain': open_domain + [('user_id', '=', False)]},
            {'key': 'overdue', 'label': _('SLA failed'), 'value': count([('is_closed', '=', False),
                                                                          ('sla_status', '=', 'failed')]),
             'change': None, 'domain': open_domain + [('sla_status', '=', 'failed')]},
            {'key': 'new', 'label': _('New tickets'), 'value': new_now, 'change': change(new_now, new_before),
             'domain': scope + [('create_date', '>=', fields.Datetime.to_string(start))]},
            {'key': 'closed', 'label': _('Closed tickets'), 'value': closed_now,
             'change': change(closed_now, closed_before),
             'domain': scope + [('close_date', '>=', fields.Datetime.to_string(start))]},
            {'key': 'resolution', 'label': _('Avg. resolution (hours)'),
             'value': round(res_total / res_count, 1) if res_count else 0, 'change': None, 'domain': False},
        ]
        rating = None
        if leader:
            rated = group_avg(Ticket, scope + [('rating_date', '>=', start)], 'company_id', 'rating_value')
            rated_count = sum(n for _avg, n in rated.values())
            rating = round(sum(avg * n for avg, n in rated.values()) / rated_count, 2) if rated_count else None
            cards.append({'key': 'rating', 'label': _('Customer rating'),
                          'value': rating if rating is not None else '-', 'change': None, 'suffix': ' / 5',
                          'domain': scope + [('rating_date', '>=', fields.Datetime.to_string(start))]})

        def breakdown(field, model):
            counts = group_count(Ticket, open_domain, field)
            records = self.env[model].browse([key for key in counts if key]).exists()
            rows = [{'id': r.id, 'name': r.display_name, 'count': counts[r.id]} for r in records]
            if counts.get(False):
                rows.append({'id': False, 'name': _('None'), 'count': counts[False]})
            return sorted(rows, key=lambda r: -r['count'])

        stage_counts = group_count(Ticket, open_domain, 'stage_id')
        stages = self.env['axd.stage'].search([('is_closed', '=', False)])
        by_stage = [{'id': s.id, 'name': s.name, 'count': stage_counts.get(s.id, 0)} for s in stages]

        # one line per user: open, overdue, closed in the period and rating
        open_by_user = group_count(Ticket, open_domain, 'user_id')
        overdue_by_user = group_count(Ticket, open_domain + [('sla_status', '=', 'failed')], 'user_id')
        closed_by_user = group_count(Ticket, scope + [('close_date', '>=', start)], 'user_id')
        rating_by_user = group_avg(Ticket, scope + [('rating_date', '>=', start)], 'user_id',
                                   'rating_value') if leader else {}
        user_ids = {key for key in list(open_by_user) + list(closed_by_user) if key}
        users = []
        for person in self.env['res.users'].sudo().browse(sorted(user_ids)).exists():
            users.append({'id': person.id, 'name': person.name, 'open': open_by_user.get(person.id, 0),
                          'overdue': overdue_by_user.get(person.id, 0), 'closed': closed_by_user.get(person.id, 0),
                          'rating': round(rating_by_user[person.id][0], 2) if person.id in rating_by_user else None})
        users.sort(key=lambda r: (-r['open'], r['name']))
        if open_by_user.get(False):
            users.append({'id': False, 'name': _('Unassigned'), 'open': open_by_user[False],
                          'overdue': overdue_by_user.get(False, 0), 'closed': closed_by_user.get(False, 0),
                          'rating': None})

        recent = []
        for ticket in Ticket.search(scope, order='create_date desc, id desc', limit=8):
            recent.append({'id': ticket.id, 'name': ticket.name, 'subject': ticket.subject,
                           'customer': ticket.partner_id.display_name or ticket.partner_name or '',
                           'stage': ticket.stage_id.name, 'user': ticket.user_id.name or '',
                           'sla': ticket.sla_status, 'closed': ticket.is_closed,
                           'date': fields.Date.to_string(fields.Datetime.context_timestamp(self, ticket.create_date))})
        teams = self.env['axd.team'].search([])
        member_ids = teams.mapped('member_ids') | teams.mapped('leader_id')
        return {
            'period': period if period in PERIODS else 'month',
            'team_id': int(team_id) if team_id else False,
            'user_id': int(user_id) if user_id else False,
            'leader': leader,
            'manager': user.has_group('axs_helpdesk.group_manager'),
            'cards': cards,
            'by_stage': by_stage,
            'by_team': breakdown('team_id', 'axd.team'),
            'by_priority': breakdown('priority_id', 'axd.priority'),
            'users': users,
            'recent': recent,
            'teams': [{'id': t.id, 'name': t.name} for t in teams],
            'members': [{'id': u.id, 'name': u.name} for u in member_ids.sorted('name')] if leader else [],
        }
