from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    axd_whatsapp_signature = fields.Text('WhatsApp Signature',
                                         help='Added at the end of the WhatsApp messages you send from tickets.',
                                         user_writeable=True)
