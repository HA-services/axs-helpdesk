import re
from urllib.parse import quote

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.tools import phone_of


class AxdWhatsappWizard(models.TransientModel):
    _name = 'axd.whatsapp.wizard'
    _description = 'Send a Ticket by WhatsApp'

    ticket_id = fields.Many2one('axd.ticket', 'Ticket', required=True)
    partner_id = fields.Many2one('res.partner', 'Contact')
    phone = fields.Char('WhatsApp Number', required=True,
                        help='International number with the country code, for example +971 50 123 4567.')
    message = fields.Text(required=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        ticket = self.env['axd.ticket'].browse(values.get('ticket_id') or self.env.context.get('default_ticket_id'))
        if ticket:
            partner = ticket.partner_id
            phone = phone_of(partner) if partner else (ticket.partner_phone or '')
            if not phone:
                raise UserError(_('Add a mobile or phone number to the customer of %s first.', ticket.name))
            lines = [_('Hello %s,', partner.name or ticket.partner_name or ''), '',
                     _('About your ticket %(number)s: %(subject)s', number=ticket.name, subject=ticket.subject),
                     _('Status: %s', ticket.stage_id.name), '', _('View your ticket: %s', ticket._axd_portal_url())]
            signature = self.env.user.axd_whatsapp_signature
            if signature:
                lines += ['', signature]
            values.update(partner_id=partner.id, phone=phone, message='\n'.join(lines))
        return values

    def action_send(self):
        self.ensure_one()
        digits = re.sub(r'[^0-9]', '', self.phone or '')
        if len(digits) < 7:
            raise UserError(_('The WhatsApp number is not valid.'))
        self.ticket_id.message_post(
            body=Markup('<p><b>%s</b> %s</p><p>%s</p>') % (
                _('WhatsApp message to'), self.phone, Markup('<br/>').join(self.message.split('\n'))),
            subtype_xmlid='mail.mt_note')
        return {'type': 'ir.actions.act_url', 'url': 'https://wa.me/%s?text=%s' % (digits, quote(self.message)),
                'target': 'new'}
