from datetime import timedelta

from markupsafe import Markup

from odoo import _, fields, http
from odoo.exceptions import AccessError, MissingError
from odoo.http import request
from odoo.tools import consteq

from odoo.addons.portal.controllers.portal import CustomerPortal, pager as portal_pager

from ..models.tools import get_param

PAGE_SIZE = 20


class AxdPortal(CustomerPortal):

    # ------------------------------------------------------------------ helpers

    def _axd_sortings(self):
        return {
            'date': {'label': _('Newest'), 'order': 'create_date desc, id desc'},
            'update': {'label': _('Last update'), 'order': 'write_date desc, id desc'},
            'name': {'label': _('Number'), 'order': 'name desc'},
            'stage': {'label': _('Status'), 'order': 'stage_id, id desc'},
        }

    def _axd_filters(self):
        now = fields.Datetime.now()
        return {
            'all': {'label': _('All'), 'domain': []},
            'open': {'label': _('Open'), 'domain': [('is_closed', '=', False)]},
            'closed': {'label': _('Closed'), 'domain': [('is_closed', '=', True)]},
            'week': {'label': _('Created in the last 7 days'),
                     'domain': [('create_date', '>=', fields.Datetime.to_string(now - timedelta(days=7)))]},
            'month': {'label': _('Created in the last 30 days'),
                      'domain': [('create_date', '>=', fields.Datetime.to_string(now - timedelta(days=30)))]},
        }

    def _axd_groupings(self):
        return {'none': _('None'), 'stage': _('Status'), 'team': _('Team'), 'type': _('Type')}

    def _axd_max_bytes(self):
        return int(get_param(request.env, 'portal_attachment_mb') * 1024 * 1024)

    # ------------------------------------------------------------------ list

    @http.route(['/my/tickets', '/my/tickets/page/<int:page>'], type='http', auth='user', website=True)
    def axd_portal_tickets(self, page=1, sortby='date', filterby='all', groupby='none', search=None, **kw):
        Ticket = request.env['axd.ticket']
        sortings, filters, groupings = self._axd_sortings(), self._axd_filters(), self._axd_groupings()
        sortby = sortby if sortby in sortings else 'date'
        filterby = filterby if filterby in filters else 'all'
        groupby = groupby if groupby in groupings else 'none'
        domain = list(filters[filterby]['domain'])
        if search:
            domain += ['|', '|', ('name', 'ilike', search), ('subject', 'ilike', search), ('description', 'ilike', search)]
        total = Ticket.search_count(domain)
        url_args = {'sortby': sortby, 'filterby': filterby, 'groupby': groupby}
        if search:
            url_args['search'] = search
        pager = portal_pager(url='/my/tickets', total=total, page=page, step=PAGE_SIZE, url_args=url_args)
        order = sortings[sortby]['order']
        group_field = {'stage': 'stage_id', 'team': 'team_id', 'type': 'type_id'}.get(groupby)
        if group_field:
            order = '%s, %s' % (group_field, order)
        tickets = Ticket.search(domain, order=order, limit=PAGE_SIZE, offset=pager['offset'])
        groups = []
        if group_field:
            for ticket in tickets:
                key = ticket[group_field]
                if not groups or groups[-1][0] != key:
                    groups.append((key, ticket))
                else:
                    groups[-1] = (key, groups[-1][1] | ticket)
        else:
            groups = [(False, tickets)]
        request.session['my_tickets_history'] = tickets.ids[:100]
        return request.render('axs_helpdesk.portal_tickets', {
            'page_name': 'axd_tickets', 'tickets': tickets, 'groups': groups, 'group_field': group_field,
            'pager': pager, 'sortings': sortings, 'filters': filters, 'groupings': groupings, 'sortby': sortby,
            'filterby': filterby, 'groupby': groupby, 'search': search or '', 'total': total,
            'default_url': '/my/tickets',
        })

    # ------------------------------------------------------------------ detail

    @http.route(['/my/ticket/<int:ticket_id>'], type='http', auth='public', website=True)
    def axd_portal_ticket(self, ticket_id, access_token=None, report_type=None, download=False, message=None, **kw):
        try:
            ticket = self._document_check_access('axd.ticket', ticket_id, access_token)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if report_type in ('html', 'pdf', 'text'):
            return self._show_report(model=ticket, report_type=report_type,
                                     report_ref='axs_helpdesk.action_report_ticket', download=download)
        values = self._get_page_view_values(ticket, access_token, {
            'page_name': 'axd_ticket', 'ticket': ticket, 'object': ticket, 'message': message,
            'can_close': get_param(request.env, 'portal_close'),
        }, 'my_tickets_history', False)
        return request.render('axs_helpdesk.portal_ticket', values)

    @http.route(['/my/ticket/<int:ticket_id>/<any(close,reopen):action>'], type='http', auth='public',
                methods=['POST'], website=True)
    def axd_portal_ticket_action(self, ticket_id, action, access_token=None, **kw):
        try:
            ticket = self._document_check_access('axd.ticket', ticket_id, access_token)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if not get_param(request.env, 'portal_close'):
            return request.redirect(ticket.get_portal_url())
        ticket = ticket.sudo()
        author = request.env.user.partner_id if not request.env.user._is_public() else ticket.partner_id
        if action == 'close' and not ticket.is_closed:
            ticket.with_context(axd_skip_stage_check=True).action_axd_close()
            ticket.with_context(axd_no_reply_tracking=True).message_post(
                body=_('Closed by the customer.'), author_id=author.id, subtype_xmlid='mail.mt_note')
        elif action == 'reopen' and ticket.is_closed:
            ticket.action_axd_reopen()
            ticket.with_context(axd_no_reply_tracking=True).message_post(
                body=_('Reopened by the customer.'), author_id=author.id, subtype_xmlid='mail.mt_note')
        return request.redirect(ticket.get_portal_url())

    # ------------------------------------------------------------------ new ticket

    def _axd_form_values(self, values=None, error=None):
        env = request.env
        return {
            'page_name': 'axd_new_ticket',
            'teams': env['axd.team'].sudo().search([('portal_visible', '=', True),
                                                    ('company_id', 'in', [env.company.id, False])]),
            'types': env['axd.ticket.type'].sudo().search([('portal_visible', '=', True)]),
            'categories': env['axd.category'].sudo().search([]),
            'subcategories': env['axd.subcategory'].sudo().search([]),
            'priorities': env['axd.priority'].sudo().search([]),
            'values': values or {},
            'error': error,
            'max_mb': get_param(env, 'portal_attachment_mb'),
        }

    @http.route(['/my/tickets/new'], type='http', auth='user', methods=['GET', 'POST'], website=True)
    def axd_portal_new_ticket(self, **post):
        if request.httprequest.method != 'POST':
            return request.render('axs_helpdesk.portal_new_ticket', self._axd_form_values())
        env = request.env
        values = {key: (post.get(key) or '').strip() for key in
                  ('subject', 'description', 'team_id', 'type_id', 'category_id', 'subcategory_id', 'priority_id')}
        form = self._axd_form_values(values)
        if not values['subject']:
            form['error'] = _('Enter a subject.')
            return request.render('axs_helpdesk.portal_new_ticket', form)
        files = [f for f in request.httprequest.files.getlist('attachments') if f and f.filename]
        limit = self._axd_max_bytes()
        contents = []
        for upload in files[:10]:
            data = upload.read()
            if limit and len(data) > limit:
                form['error'] = _('The file %(name)s is larger than %(size)s MB.', name=upload.filename,
                                  size=form['max_mb'])
                return request.render('axs_helpdesk.portal_new_ticket', form)
            contents.append((upload.filename, data, upload.mimetype))

        def pick(key, records):
            value = values.get(key)
            return int(value) if value and value.isdigit() and int(value) in records.ids else False

        category = pick('category_id', form['categories'])
        subcategory = pick('subcategory_id', form['subcategories'].filtered(lambda s: s.category_id.id == category))
        partner = env.user.partner_id
        description = Markup('<p>%s</p>') % Markup('<br/>').join(values['description'].splitlines()) \
            if values['description'] else False
        ticket_values = {
            'subject': values['subject'][:200], 'description': description, 'partner_id': partner.id,
            'company_id': env.company.id, 'channel': 'portal', 'category_id': category,
            'subcategory_id': subcategory, 'type_id': pick('type_id', form['types']),
            'priority_id': pick('priority_id', form['priorities']) or None,
        }
        team = pick('team_id', form['teams'])
        if team:
            ticket_values['team_id'] = team
        ticket_values = {k: v for k, v in ticket_values.items() if v is not None}
        ticket = env['axd.ticket'].sudo().with_context(axd_no_reply_tracking=True).create(ticket_values)
        if contents:
            attachments = env['ir.attachment'].sudo().create([{
                'name': name, 'raw': data, 'mimetype': mimetype,
                'res_model': 'axd.ticket', 'res_id': ticket.id} for name, data, mimetype in contents])
            ticket.with_context(axd_no_reply_tracking=True).message_post(
                body=_('Attachments sent with the ticket.'), attachment_ids=attachments.ids, author_id=partner.id,
                subtype_xmlid='mail.mt_note')
        return request.redirect('/my/ticket/%s?message=created' % ticket.id)

    # ------------------------------------------------------------------ feedback

    @http.route(['/helpdesk/feedback/<int:ticket_id>/<string:token>'], type='http', auth='public',
                methods=['GET', 'POST'], website=True)
    def axd_feedback(self, ticket_id, token, rating=None, comment=None, **kw):
        ticket = request.env['axd.ticket'].sudo().browse(ticket_id).exists()
        if not ticket or not ticket.access_token or not consteq(ticket.access_token, token):
            raise request.not_found()
        done = False
        error = None
        if request.httprequest.method == 'POST':
            if rating in ('1', '2', '3', '4', '5'):
                ticket._axd_set_rating(rating, (comment or '').strip()[:2000])
                done = True
            else:
                error = _('Choose a rating from 1 to 5.')
        return request.render('axs_helpdesk.feedback_page', {
            'ticket': ticket, 'token': token, 'done': done, 'error': error,
            'current': ticket.rating or rating or '', 'comment': ticket.rating_comment or '',
        })
