from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    axd_whatsapp_signature = fields.Text('WhatsApp Signature',
                                         help='Added at the end of the WhatsApp messages you send from tickets.')

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['axd_whatsapp_signature']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['axd_whatsapp_signature']
